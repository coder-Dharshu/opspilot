from fastapi import APIRouter, Depends
from sqlalchemy import case, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from opspilot_common.db import get_db_session
from opspilot_common.models import AuditLog, ProposedAction, Ticket

from ..schemas import AuditLogRead, MetricsResponse

router = APIRouter(tags=["metrics"])


@router.get("/metrics", response_model=MetricsResponse)
async def get_metrics(session: AsyncSession = Depends(get_db_session)) -> MetricsResponse:
    ticket_agg = (
        await session.execute(
            select(
                func.count(Ticket.id).label("total"),
                func.coalesce(
                    func.sum(case((Ticket.status == "awaiting_approval", 1), else_=0)), 0
                ).label("awaiting_approval"),
                func.coalesce(
                    func.sum(case((Ticket.status == "needs_manual_review", 1), else_=0)), 0
                ).label("needs_manual_review"),
                func.coalesce(func.sum(case((Ticket.status == "queued", 1), else_=0)), 0).label(
                    "queued"
                ),
                func.coalesce(
                    func.sum(case((Ticket.status == "processing", 1), else_=0)), 0
                ).label("processing"),
                func.coalesce(func.sum(case((Ticket.status == "resolved", 1), else_=0)), 0).label(
                    "resolved"
                ),
                func.coalesce(func.sum(case((Ticket.status == "failed", 1), else_=0)), 0).label(
                    "failed"
                ),
            )
        )
    ).one()

    action_agg = (
        await session.execute(
            select(
                func.coalesce(func.avg(ProposedAction.latency_ms), 0.0).label("avg_latency_ms"),
                func.coalesce(func.sum(ProposedAction.tokens_used), 0).label("total_tokens_used"),
                func.coalesce(
                    func.sum(
                        case(
                            (ProposedAction.approval_status.in_(["approved", "executed"]), 1),
                            else_=0,
                        )
                    ),
                    0,
                ).label("approved_count"),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                ProposedAction.approval_status.in_(
                                    ["approved", "executed", "rejected"]
                                ),
                                1,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("decided_count"),
                func.coalesce(
                    func.sum(case((ProposedAction.edited_by_human.is_(True), 1), else_=0)), 0
                ).label("edited_count"),
            )
        )
    ).one()

    decided_count = int(action_agg.decided_count or 0)
    approved_count = int(action_agg.approved_count or 0)
    edited_count = int(action_agg.edited_count or 0)

    approval_rate = round((approved_count / decided_count) * 100, 1) if decided_count > 0 else 0.0
    human_edit_rate = round((edited_count / approved_count) * 100, 1) if approved_count > 0 else 0.0

    logs = (
        (await session.execute(select(AuditLog).order_by(desc(AuditLog.created_at)).limit(20)))
        .scalars()
        .all()
    )

    return MetricsResponse(
        total_tickets=int(ticket_agg.total or 0),
        awaiting_approval=int(ticket_agg.awaiting_approval or 0),
        needs_manual_review=int(ticket_agg.needs_manual_review or 0),
        queued=int(ticket_agg.queued or 0),
        processing=int(ticket_agg.processing or 0),
        resolved=int(ticket_agg.resolved or 0),
        failed=int(ticket_agg.failed or 0),
        avg_latency_ms=round(float(action_agg.avg_latency_ms or 0.0), 1),
        total_tokens_used=int(action_agg.total_tokens_used or 0),
        approval_rate=approval_rate,
        human_edit_rate=human_edit_rate,
        recent_audit_logs=[AuditLogRead.model_validate(log) for log in logs],
    )
