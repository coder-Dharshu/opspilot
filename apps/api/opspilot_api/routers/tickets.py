from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from opspilot_common.db import get_db_session
from opspilot_common.models import AuditLog, Order, ProposedAction, Ticket, User
from opspilot_common.queue import QueueBackend, get_queue_backend

from ..schemas import (
    AuditLogRead,
    OrderSummary,
    ProposedActionRead,
    TicketCreate,
    TicketCreateResponse,
    TicketDetailResponse,
    TicketListItem,
    UserSummary,
)

router = APIRouter(tags=["tickets"])


def get_queue() -> QueueBackend:
    return get_queue_backend()


@router.get("/users", response_model=list[UserSummary])
async def list_users(session: AsyncSession = Depends(get_db_session)) -> list[UserSummary]:
    rows = (await session.execute(select(User).order_by(User.created_at.asc()))).scalars().all()
    return [UserSummary.model_validate(u) for u in rows]


@router.post("/tickets", response_model=TicketCreateResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_ticket(
    payload: TicketCreate,
    session: AsyncSession = Depends(get_db_session),
    queue: QueueBackend = Depends(get_queue),
) -> TicketCreateResponse:
    async with session.begin():
        user = await session.get(User, payload.user_id)
        if user is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

        ticket = Ticket(
            user_id=payload.user_id,
            subject=payload.subject.strip(),
            body=payload.body.strip(),
            status="queued",
            priority=payload.priority,
        )
        session.add(ticket)
        await session.flush()

        session.add(
            AuditLog(
                ticket_id=ticket.id,
                action_id=None,
                actor_id="api",
                event_type="ticket_created",
                before_state={},
                after_state={"status": "queued", "priority": ticket.priority},
            )
        )

    # Enqueue only after DB commit so the worker always sees the persisted ticket row.
    try:
        message_id = await queue.enqueue_ticket(ticket.id)
    except Exception as exc:
        async with session.begin():
            db_ticket = await session.get(Ticket, ticket.id)
            if db_ticket is not None:
                db_ticket.status = "failed"
                session.add(
                    AuditLog(
                        ticket_id=ticket.id,
                        action_id=None,
                        actor_id="api",
                        event_type="ticket_enqueue_failed",
                        before_state={"status": "queued"},
                        after_state={"status": "failed", "error": str(exc)},
                    )
                )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Failed to enqueue ticket to SQS: {exc}",
        ) from exc

    return TicketCreateResponse(id=ticket.id, status="queued", sqs_message_id=message_id)


@router.get("/tickets", response_model=list[TicketListItem])
async def list_tickets(
    ticket_status: str | None = Query(default=None, alias="status"),
    priority: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
) -> list[TicketListItem]:
    stmt = (
        select(Ticket, User.email)
        .join(User, User.id == Ticket.user_id)
        .order_by(desc(Ticket.created_at))
        .limit(limit)
    )
    if ticket_status:
        stmt = stmt.where(Ticket.status == ticket_status)
    if priority:
        stmt = stmt.where(Ticket.priority == priority)

    ticket_rows = (await session.execute(stmt)).all()
    if not ticket_rows:
        return []

    ticket_ids = [t.id for t, _ in ticket_rows]
    actions_stmt = (
        select(ProposedAction)
        .where(ProposedAction.ticket_id.in_(ticket_ids))
        .order_by(desc(ProposedAction.created_at))
    )
    actions = (await session.execute(actions_stmt)).scalars().all()
    latest_action_by_ticket: dict[UUID, ProposedAction] = {}
    for act in actions:
        latest_action_by_ticket.setdefault(act.ticket_id, act)

    items: list[TicketListItem] = []
    for ticket, user_email in ticket_rows:
        act = latest_action_by_ticket.get(ticket.id)
        items.append(
            TicketListItem(
                id=ticket.id,
                user_id=ticket.user_id,
                user_email=user_email,
                subject=ticket.subject,
                status=ticket.status,
                priority=ticket.priority,
                category=ticket.category,
                created_at=ticket.created_at,
                updated_at=ticket.updated_at,
                action_id=act.id if act else None,
                action_type=act.action_type if act else None,
                approval_status=act.approval_status if act else None,
                latency_ms=act.latency_ms if act else None,
                tokens_used=act.tokens_used if act else None,
            )
        )
    return items


@router.get("/tickets/{ticket_id}", response_model=TicketDetailResponse)
async def get_ticket_detail(
    ticket_id: UUID,
    session: AsyncSession = Depends(get_db_session),
) -> TicketDetailResponse:
    ticket = await session.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

    user = await session.get(User, ticket.user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    orders = (
        (
            await session.execute(
                select(Order)
                .where(Order.user_id == ticket.user_id)
                .order_by(desc(Order.created_at))
            )
        )
        .scalars()
        .all()
    )

    latest_action = (
        (
            await session.execute(
                select(ProposedAction)
                .where(ProposedAction.ticket_id == ticket.id)
                .order_by(desc(ProposedAction.created_at))
                .limit(1)
            )
        )
        .scalars()
        .first()
    )

    logs = (
        (
            await session.execute(
                select(AuditLog)
                .where(AuditLog.ticket_id == ticket.id)
                .order_by(desc(AuditLog.created_at))
            )
        )
        .scalars()
        .all()
    )

    return TicketDetailResponse(
        id=ticket.id,
        subject=ticket.subject,
        body=ticket.body,
        status=ticket.status,
        priority=ticket.priority,
        category=ticket.category,
        created_at=ticket.created_at,
        updated_at=ticket.updated_at,
        user=UserSummary.model_validate(user),
        orders=[OrderSummary.model_validate(o) for o in orders],
        retrieved_chunks=latest_action.retrieved_chunks if latest_action else [],
        proposed_action=ProposedActionRead.model_validate(latest_action) if latest_action else None,
        audit_logs=[AuditLogRead.model_validate(log) for log in logs],
    )
