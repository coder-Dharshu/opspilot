from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from opspilot_common.ai import validate_uuid
from opspilot_common.auth import AuthenticatedAgent
from opspilot_common.db import get_db_session
from opspilot_common.models import AuditLog, Order, ProposedAction, Ticket, User
from opspilot_common.policy import (
    PolicyViolationError,
    validate_refund_policy,
    validate_trial_extension_policy,
)

from ..deps import get_current_agent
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
    agent: AuthenticatedAgent = Depends(get_current_agent),
    session: AsyncSession = Depends(get_db_session),
) -> ActionDecisionResponse:
    """
    Transactional approval with:
    1. Verified Bearer JWT identity (actor_id cannot be spoofed by client body)
    2. Pessimistic row-level locking (SELECT ... FOR UPDATE) -> 409 Conflict on races
    3. Server-side policy guardrails (window, amount cap, ownership, plan tier) -> 422 on violation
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
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Proposed action not found"
            )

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
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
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
            if order is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Target order not found"
                )
            raw_amt = action.payload.get("amount_paise")
            requested_amt = int(raw_amt) if raw_amt is not None else None
            try:
                validate_refund_policy(
                    order=order,
                    ticket_user_id=ticket.user_id,
                    requested_amount_paise=requested_amt,
                )
            except PolicyViolationError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Refund policy guardrail blocked execution: {exc}",
                ) from exc

            before_state["order_status"] = order.status
            order.status = "refunded"
            after_state["order_id"] = str(order.id)
            after_state["order_status"] = "refunded"
            side_effect_applied = f"refunded_order:{order.id}"

        elif action.action_type == "extend_trial":
            extend_days = int(action.payload.get("extend_days") or 7)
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
            try:
                validate_trial_extension_policy(user=user, extend_days=extend_days)
            except PolicyViolationError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Trial policy guardrail blocked execution: {exc}",
                ) from exc

            now = datetime.now(timezone.utc)
            base_dt = user.trial_ends_at if user.trial_ends_at and user.trial_ends_at > now else now
            before_state["trial_ends_at"] = (
                user.trial_ends_at.isoformat() if user.trial_ends_at else None
            )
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
                actor_id=agent.actor_id,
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
    agent: AuthenticatedAgent = Depends(get_current_agent),
    session: AsyncSession = Depends(get_db_session),
) -> ActionDecisionResponse:
    """
    Rejects the AI proposal and moves the ticket to 'needs_manual_review'
    so the customer request remains open for manual handling or retriage.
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
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Proposed action not found"
            )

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
        ticket.status = "needs_manual_review"

        session.add(
            AuditLog(
                ticket_id=ticket.id,
                action_id=action.id,
                actor_id=agent.actor_id,
                event_type="action_rejected",
                before_state=before_state,
                after_state={
                    "approval_status": "rejected",
                    "ticket_status": "needs_manual_review",
                    "rejection_reason": action.rejection_reason,
                },
            )
        )

    await session.refresh(action)
    return ActionDecisionResponse(
        action=ProposedActionRead.model_validate(action),
        ticket_status="needs_manual_review",
        side_effect_applied="none_rejected",
    )
