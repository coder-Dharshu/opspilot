from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from opspilot_common.ai import validate_uuid
from opspilot_common.db import get_db_session
from opspilot_common.models import AuditLog, Order, ProposedAction, Ticket, User

from ..schemas import (
    ActionDecisionResponse,
    ApproveActionRequest,
    ProposedActionRead,
    RejectActionRequest,
)

router = APIRouter(tags=["actions"])


@router.post("/actions/{action_id}/approve", response_model=ActionDecisionResponse)
async def approve_action(
    action_id: UUID,
    body: ApproveActionRequest,
    session: AsyncSession = Depends(get_db_session),
) -> ActionDecisionResponse:
    """
    Transactional approval with pessimistic row-level locking (SELECT ... FOR UPDATE).
    Guarantees exactly-once side-effect execution under concurrent double-clicks/retries.
    """
    async with session.begin():
        action = (
            (
                await session.execute(
                    select(ProposedAction)
                    .where(ProposedAction.id == action_id)
                    .with_for_update()
                )
            )
            .scalars()
            .first()
        )
        if action is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposed action not found")

        if action.approval_status != "pending":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Action already in terminal state '{action.approval_status}'",
            )

        ticket = (
            (
                await session.execute(
                    select(Ticket).where(Ticket.id == action.ticket_id).with_for_update()
                )
            )
            .scalars()
            .first()
        )
        if ticket is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

        before_state = {
            "approval_status": action.approval_status,
            "ticket_status": ticket.status,
            "action_type": action.action_type,
            "payload": action.payload,
        }
        after_state: dict[str, object] = {}
        side_effect_applied = "reply_only"

        if action.action_type == "issue_refund":
            order_uuid = validate_uuid(action.payload.get("order_id"))
            if order_uuid is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Proposed refund action is missing a valid order_id",
                )
            order = (
                (
                    await session.execute(
                        select(Order).where(Order.id == order_uuid).with_for_update()
                    )
                )
                .scalars()
                .first()
            )
            if order is None or order.user_id != ticket.user_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Target order does not belong to the ticket user",
                )
            if order.status == "refunded":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Order {order.id} is already refunded",
                )
            before_state["order_status"] = order.status
            order.status = "refunded"
            after_state["order_id"] = str(order.id)
            after_state["order_status"] = "refunded"
            side_effect_applied = f"refunded_order:{order.id}"

        elif action.action_type == "extend_trial":
            extend_days = int(action.payload.get("extend_days") or 7)
            if extend_days <= 0 or extend_days > 30:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="extend_days must be between 1 and 30",
                )
            user = (
                (
                    await session.execute(
                        select(User).where(User.id == ticket.user_id).with_for_update()
                    )
                )
                .scalars()
                .first()
            )
            if user is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
            now = datetime.now(timezone.utc)
            base_dt = user.trial_ends_at if user.trial_ends_at and user.trial_ends_at > now else now
            before_state["trial_ends_at"] = user.trial_ends_at.isoformat() if user.trial_ends_at else None
            user.trial_ends_at = base_dt + timedelta(days=extend_days)
            after_state["trial_ends_at"] = user.trial_ends_at.isoformat()
            side_effect_applied = f"extended_trial_days:{extend_days}"

        if body.edited_draft_reply is not None:
            cleaned = body.edited_draft_reply.strip()
            if cleaned and cleaned != action.original_draft_reply.strip():
                action.edited_by_human = True
            if cleaned:
                action.draft_reply = cleaned

        now = datetime.now(timezone.utc)
        action.approval_status = "executed"
        action.decided_at = now
        ticket.status = "resolved"

        after_state.update(
            {
                "approval_status": action.approval_status,
                "ticket_status": ticket.status,
                "edited_by_human": action.edited_by_human,
                "side_effect_applied": side_effect_applied,
            }
        )

        session.add(
            AuditLog(
                ticket_id=ticket.id,
                action_id=action.id,
                actor_id=body.actor_id,
                event_type="action_approved_and_executed",
                before_state=before_state,
                after_state=after_state,
            )
        )

    await session.refresh(action)
    return ActionDecisionResponse(
        action=ProposedActionRead.model_validate(action),
        ticket_status="resolved",
        side_effect_applied=side_effect_applied,
    )


@router.post("/actions/{action_id}/reject", response_model=ActionDecisionResponse)
async def reject_action(
    action_id: UUID,
    body: RejectActionRequest,
    session: AsyncSession = Depends(get_db_session),
) -> ActionDecisionResponse:
    async with session.begin():
        action = (
            (
                await session.execute(
                    select(ProposedAction)
                    .where(ProposedAction.id == action_id)
                    .with_for_update()
                )
            )
            .scalars()
            .first()
        )
        if action is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposed action not found")

        if action.approval_status != "pending":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Action already in terminal state '{action.approval_status}'",
            )

        ticket = (
            (
                await session.execute(
                    select(Ticket).where(Ticket.id == action.ticket_id).with_for_update()
                )
            )
            .scalars()
            .first()
        )
        if ticket is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

        before_state = {
            "approval_status": action.approval_status,
            "ticket_status": ticket.status,
        }
        action.approval_status = "rejected"
        action.rejection_reason = body.reason.strip()
        action.decided_at = datetime.now(timezone.utc)
        ticket.status = "resolved"

        session.add(
            AuditLog(
                ticket_id=ticket.id,
                action_id=action.id,
                actor_id=body.actor_id,
                event_type="action_rejected",
                before_state=before_state,
                after_state={
                    "approval_status": "rejected",
                    "ticket_status": "resolved",
                    "rejection_reason": action.rejection_reason,
                },
            )
        )

    await session.refresh(action)
    return ActionDecisionResponse(
        action=ProposedActionRead.model_validate(action),
        ticket_status="resolved",
        side_effect_applied="none_rejected",
    )
