from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from opspilot_common.auth import AuthenticatedAgent
from opspilot_common.db import get_db_session
from opspilot_common.models import AuditLog, Order, OutboxEvent, ProposedAction, Ticket, User
from opspilot_common.queue import QueueBackend, get_queue_backend

from ..deps import get_current_agent
from ..schemas import (
    AuditLogRead,
    OrderSummary,
    ProposedActionRead,
    ResolveTicketRequest,
    TicketCreate,
    TicketCreateResponse,
    TicketDetailResponse,
    TicketListItem,
    UserSummary,
)

router = APIRouter(tags=["tickets"])


def get_queue() -> QueueBackend:
    return get_queue_backend()


async def _try_publish_outbox(
    *,
    session: AsyncSession,
    outbox_id: UUID,
    ticket_id: UUID,
    queue: QueueBackend,
) -> str | None:
    """
    Best-effort immediate publish after DB commit.
    If SQS fails or the API crashes mid-call, the outbox sweeper in opspilot-worker retries it.
    """
    try:
        message_id = await queue.enqueue_ticket(ticket_id)
        async with session.begin():
            row = await session.get(OutboxEvent, outbox_id)
            if row is not None and row.published_at is None:
                row.published_at = datetime.now(timezone.utc)
        return message_id
    except Exception as exc:
        async with session.begin():
            row = await session.get(OutboxEvent, outbox_id)
            if row is not None:
                row.attempts += 1
                row.last_error = str(exc)
        return None


@router.get("/users", response_model=list[UserSummary])
async def list_users(session: AsyncSession = Depends(get_db_session)) -> list[UserSummary]:
    rows = (await session.execute(select(User).order_by(User.created_at.asc()))).scalars().all()
    return [UserSummary.model_validate(u) for u in rows]


@router.post("/tickets", response_model=TicketCreateResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_ticket(
    payload: TicketCreate,
    agent: AuthenticatedAgent = Depends(get_current_agent),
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

        outbox = OutboxEvent(
            aggregate_type="ticket",
            aggregate_id=ticket.id,
            event_type="ticket.queued",
            payload={"ticket_id": str(ticket.id)},
        )
        session.add(outbox)
        await session.flush()

        session.add(
            AuditLog(
                ticket_id=ticket.id,
                action_id=None,
                actor_id=agent.actor_id,
                event_type="ticket_created",
                before_state={},
                after_state={"status": "queued", "priority": ticket.priority},
            )
        )

    sqs_message_id = await _try_publish_outbox(
        session=session,
        outbox_id=outbox.id,
        ticket_id=ticket.id,
        queue=queue,
    )
    return TicketCreateResponse(
        id=ticket.id,
        status="queued",
        outbox_event_id=outbox.id,
        sqs_message_id=sqs_message_id,
    )


@router.post(
    "/tickets/{ticket_id}/retriage",
    response_model=TicketCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def retriage_ticket(
    ticket_id: UUID,
    agent: AuthenticatedAgent = Depends(get_current_agent),
    session: AsyncSession = Depends(get_db_session),
    queue: QueueBackend = Depends(get_queue),
) -> TicketCreateResponse:
    async with session.begin():
        ticket = (
            (await session.execute(select(Ticket).where(Ticket.id == ticket_id).with_for_update()))
            .scalars()
            .first()
        )
        if ticket is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

        if ticket.status not in {"needs_manual_review", "failed"}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Ticket in status '{ticket.status}' cannot be re-triaged",
            )

        prev_status = ticket.status
        ticket.status = "queued"
        outbox = OutboxEvent(
            aggregate_type="ticket",
            aggregate_id=ticket.id,
            event_type="ticket.retriage",
            payload={"ticket_id": str(ticket.id)},
        )
        session.add(outbox)
        await session.flush()

        session.add(
            AuditLog(
                ticket_id=ticket.id,
                action_id=None,
                actor_id=agent.actor_id,
                event_type="ticket_retriage_queued",
                before_state={"status": prev_status},
                after_state={"status": "queued"},
            )
        )

    sqs_message_id = await _try_publish_outbox(
        session=session,
        outbox_id=outbox.id,
        ticket_id=ticket.id,
        queue=queue,
    )
    return TicketCreateResponse(
        id=ticket.id,
        status="queued",
        outbox_event_id=outbox.id,
        sqs_message_id=sqs_message_id,
    )


@router.post("/tickets/{ticket_id}/resolve")
async def resolve_ticket_manually(
    ticket_id: UUID,
    body: ResolveTicketRequest,
    agent: AuthenticatedAgent = Depends(get_current_agent),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    async with session.begin():
        ticket = (
            (await session.execute(select(Ticket).where(Ticket.id == ticket_id).with_for_update()))
            .scalars()
            .first()
        )
        if ticket is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")
        if ticket.status == "resolved":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Ticket is already resolved"
            )

        prev_status = ticket.status
        ticket.status = "resolved"
        session.add(
            AuditLog(
                ticket_id=ticket.id,
                action_id=None,
                actor_id=agent.actor_id,
                event_type="ticket_resolved_manually",
                before_state={"status": prev_status},
                after_state={
                    "status": "resolved",
                    "resolution_note": body.resolution_note.strip(),
                },
            )
        )
    return {"id": str(ticket_id), "status": "resolved"}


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
