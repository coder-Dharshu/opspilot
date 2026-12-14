import time
from typing import Any, TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from sqlalchemy import desc, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from opspilot_common.ai import AIClient, TriageDecision, validate_uuid
from opspilot_common.models import AuditLog, Order, ProposedAction, Ticket, User
from opspilot_common.policy import (
    PolicyViolationError,
    validate_refund_policy,
    validate_trial_extension_policy,
)
from opspilot_common.rag import hybrid_search_knowledge


class TriageState(TypedDict, total=False):
    ticket_id: UUID
    ticket_subject: str
    ticket_body: str
    ticket_priority: str
    user_context: dict[str, Any]
    orders_context: list[dict[str, Any]]
    retrieved_chunks: list[dict[str, Any]]
    decision: dict[str, Any]
    model_name: str
    tokens_used: int
    latency_ms: int
    action_id: str | None


def build_triage_graph(
    session_factory: async_sessionmaker[AsyncSession],
    ai_client: AIClient,
):
    """Build the 4-node LangGraph human-in-the-loop triage state machine."""

    async def fetch_context(state: TriageState) -> TriageState:
        ticket_id = state["ticket_id"]
        async with session_factory() as session:
            async with session.begin():
                ticket = (
                    (
                        await session.execute(
                            select(Ticket).where(Ticket.id == ticket_id).with_for_update()
                        )
                    )
                    .scalars()
                    .first()
                )
                if ticket is None:
                    raise ValueError(f"Ticket {ticket_id} not found")

                ticket.status = "processing"
                user = await session.get(User, ticket.user_id)
                if user is None:
                    raise ValueError(f"User {ticket.user_id} not found")

                orders = (
                    (
                        await session.execute(
                            select(Order)
                            .where(Order.user_id == user.id)
                            .order_by(desc(Order.created_at))
                            .limit(10)
                        )
                    )
                    .scalars()
                    .all()
                )

                return {
                    "ticket_subject": ticket.subject,
                    "ticket_body": ticket.body,
                    "ticket_priority": ticket.priority,
                    "user_context": {
                        "id": str(user.id),
                        "email": user.email,
                        "plan_tier": user.plan_tier,
                        "trial_ends_at": user.trial_ends_at.isoformat() if user.trial_ends_at else None,
                    },
                    "orders_context": [
                        {
                            "id": str(o.id),
                            "amount_paise": o.amount_paise,
                            "status": o.status,
                            "delivered_at": o.delivered_at.isoformat() if o.delivered_at else None,
                            "created_at": o.created_at.isoformat(),
                        }
                        for o in orders
                    ],
                }

    async def hybrid_rag(state: TriageState) -> TriageState:
        query_text = f"{state['ticket_subject']}\n{state['ticket_body']}"
        query_embedding = await ai_client.embed_text(query_text)

        async with session_factory() as session:
            async with session.begin():
                chunks = await hybrid_search_knowledge(
                    session,
                    query_text=query_text,
                    query_embedding=query_embedding,
                    top_k=4,
                )
        return {"retrieved_chunks": [c.to_dict() for c in chunks]}

    async def structured_triage(state: TriageState) -> TriageState:
        started = time.perf_counter()
        result = await ai_client.generate_triage(
            ticket_subject=state["ticket_subject"],
            ticket_body=state["ticket_body"],
            user_context=state["user_context"],
            orders_context=state["orders_context"],
            policy_chunks=state.get("retrieved_chunks", []),
        )
        total_latency_ms = max(result.latency_ms, int((time.perf_counter() - started) * 1000))
        return {
            "decision": result.decision.model_dump(),
            "model_name": result.model_name,
            "tokens_used": result.tokens_used,
            "latency_ms": total_latency_ms,
        }

    async def persist_and_interrupt(state: TriageState) -> TriageState:
        ticket_id = state["ticket_id"]
        decision = TriageDecision.model_validate(state["decision"])
        action_type = decision.action_type
        payload = decision.action_payload.model_dump(exclude_none=True)
        reasoning = decision.reasoning

        async with session_factory() as session:
            async with session.begin():
                ticket = (
                    (
                        await session.execute(
                            select(Ticket).where(Ticket.id == ticket_id).with_for_update()
                        )
                    )
                    .scalars()
                    .first()
                )
                if ticket is None:
                    raise ValueError(f"Ticket {ticket_id} not found")

                # Server-side policy guardrail before persisting proposed mutations (prompt-injection defense)
                if action_type == "issue_refund":
                    order_uuid = validate_uuid(payload.get("order_id"))
                    order = await session.get(Order, order_uuid) if order_uuid else None
                    try:
                        if order is None:
                            raise PolicyViolationError("Referenced order_id does not exist")
                        raw_amt = payload.get("amount_paise")
                        validate_refund_policy(
                            order=order,
                            ticket_user_id=ticket.user_id,
                            requested_amount_paise=int(raw_amt) if raw_amt is not None else None,
                        )
                    except PolicyViolationError as exc:
                        reasoning = f"[POLICY GUARDRAIL BLOCKED REFUND: {exc}] {reasoning}"
                        action_type = "none"
                        payload = {"blocked_action": "issue_refund", "block_reason": str(exc)}

                elif action_type == "extend_trial":
                    user = await session.get(User, ticket.user_id)
                    extend_days = int(payload.get("extend_days") or 7)
                    try:
                        if user is None:
                            raise PolicyViolationError("User not found")
                        validate_trial_extension_policy(user=user, extend_days=extend_days)
                    except PolicyViolationError as exc:
                        reasoning = f"[POLICY GUARDRAIL BLOCKED TRIAL EXTENSION: {exc}] {reasoning}"
                        action_type = "none"
                        payload = {"blocked_action": "extend_trial", "block_reason": str(exc)}

                max_attempt = (
                    await session.execute(
                        select(func.coalesce(func.max(ProposedAction.triage_attempt), 0)).where(
                            ProposedAction.ticket_id == ticket_id
                        )
                    )
                ).scalar_one()
                attempt = int(max_attempt) + 1
                idempotency_key = f"{ticket_id}:attempt:{attempt}"

                # Partial unique index uq_proposed_actions_one_pending_per_ticket enforces at most
                # one pending proposal per ticket even if SQS redelivery yields a different action_type.
                stmt = (
                    pg_insert(ProposedAction)
                    .values(
                        ticket_id=ticket_id,
                        action_type=action_type,
                        payload=payload,
                        draft_reply=decision.draft_reply,
                        original_draft_reply=decision.draft_reply,
                        edited_by_human=False,
                        reasoning=reasoning,
                        retrieved_chunks=state.get("retrieved_chunks", []),
                        model_name=state["model_name"],
                        tokens_used=state["tokens_used"],
                        latency_ms=state["latency_ms"],
                        approval_status="pending",
                        triage_attempt=attempt,
                        idempotency_key=idempotency_key,
                    )
                    .on_conflict_do_nothing(
                        index_elements=["ticket_id"],
                        index_where=text("approval_status = 'pending'"),
                    )
                    .returning(ProposedAction.id)
                )
                inserted_id = (await session.execute(stmt)).scalar_one_or_none()
                if inserted_id is None:
                    existing_action = (
                        (
                            await session.execute(
                                select(ProposedAction).where(
                                    ProposedAction.ticket_id == ticket_id,
                                    ProposedAction.approval_status == "pending",
                                )
                            )
                        )
                        .scalars()
                        .first()
                    )
                    action_id = existing_action.id if existing_action else None
                else:
                    action_id = inserted_id

                prev_status = ticket.status
                ticket.status = "awaiting_approval"
                ticket.priority = decision.priority
                ticket.category = decision.category

                if inserted_id is not None:
                    session.add(
                        AuditLog(
                            ticket_id=ticket.id,
                            action_id=action_id,
                            actor_id="langgraph-worker",
                            event_type="triage_proposed",
                            before_state={"status": prev_status},
                            after_state={
                                "status": "awaiting_approval",
                                "action_type": action_type,
                                "approval_status": "pending",
                                "triage_attempt": attempt,
                                "model_name": state["model_name"],
                                "tokens_used": state["tokens_used"],
                            },
                        )
                    )

        return {"action_id": str(action_id) if action_id else None}

    graph = StateGraph(TriageState)
    graph.add_node("fetch_context", fetch_context)
    graph.add_node("hybrid_rag", hybrid_rag)
    graph.add_node("structured_triage", structured_triage)
    graph.add_node("persist_and_interrupt", persist_and_interrupt)

    graph.add_edge(START, "fetch_context")
    graph.add_edge("fetch_context", "hybrid_rag")
    graph.add_edge("hybrid_rag", "structured_triage")
    graph.add_edge("structured_triage", "persist_and_interrupt")
    graph.add_edge("persist_and_interrupt", END)

    return graph.compile()
