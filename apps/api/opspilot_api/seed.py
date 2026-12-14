import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete, select

from opspilot_common.ai import get_ai_client
from opspilot_common.db import get_session_factory
from opspilot_common.models import AuditLog, KnowledgeChunk, Order, ProposedAction, Ticket, User
from opspilot_common.rag import hybrid_search_knowledge

from .routers.knowledge import chunk_markdown_sections

SEED_USERS = [
    {
        "id": UUID("11111111-1111-1111-1111-111111111111"),
        "email": "ananya.sharma@acme.in",
        "plan_tier": "pro",
        "trial_ends_at": None,
    },
    {
        "id": UUID("22222222-2222-2222-2222-222222222222"),
        "email": "rohan.verma@startup.io",
        "plan_tier": "free",
        "trial_ends_at": datetime.now(timezone.utc) + timedelta(days=2),
    },
    {
        "id": UUID("33333333-3333-3333-3333-333333333333"),
        "email": "priya.nair@enterprise.co",
        "plan_tier": "enterprise",
        "trial_ends_at": None,
    },
]

SEED_ORDERS = [
    {
        "id": UUID("aaaa1042-1111-1111-1111-111111111042"),
        "user_id": UUID("11111111-1111-1111-1111-111111111111"),
        "amount_paise": 149900,  # ₹1,499.00
        "status": "delivered",
        "delivered_at": datetime.now(timezone.utc) - timedelta(days=2),
    },
    {
        "id": UUID("bbbb0815-1111-1111-1111-111111110815"),
        "user_id": UUID("11111111-1111-1111-1111-111111111111"),
        "amount_paise": 49900,
        "status": "delivered",
        "delivered_at": datetime.now(timezone.utc) - timedelta(days=45),
    },
    {
        "id": UUID("cccc0301-2222-2222-2222-222222220301"),
        "user_id": UUID("22222222-2222-2222-2222-222222222222"),
        "amount_paise": 299900,
        "status": "paid",
        "delivered_at": None,
    },
]


async def seed_database() -> None:
    factory = get_session_factory()
    ai_client = get_ai_client()
    candidate_dirs = [
        Path(__file__).resolve().parents[3] / "data" / "policies",
        Path("/app/data/policies"),
    ]
    policies_dir = next((p for p in candidate_dirs if p.exists()), candidate_dirs[0])

    async with factory() as session:
        async with session.begin():
            for u_data in SEED_USERS:
                existing = await session.get(User, u_data["id"])
                if existing is None:
                    session.add(User(**u_data))

            for o_data in SEED_ORDERS:
                existing = await session.get(Order, o_data["id"])
                if existing is None:
                    session.add(Order(**o_data))

        if policies_dir.exists():
            for md_file in sorted(policies_dir.glob("*.md")):
                doc_title = md_file.stem.replace("_", " ").title()
                content = md_file.read_text(encoding="utf-8")
                sections = chunk_markdown_sections(doc_title, content)
                vectors = [
                    await ai_client.embed_text(f"{doc_title} - {sec}\n{txt}")
                    for sec, txt in sections
                ]
                async with session.begin():
                    await session.execute(
                        delete(KnowledgeChunk).where(KnowledgeChunk.doc_title == doc_title)
                    )
                    for (sec, txt), vec in zip(sections, vectors, strict=True):
                        session.add(
                            KnowledgeChunk(
                                doc_title=doc_title,
                                section=sec,
                                content=txt,
                                embedding=vec,
                                chunk_metadata={"source_file": md_file.name},
                            )
                        )

        # Create one initial awaiting_approval ticket so the dashboard is populated right away
        sample_ticket_id = UUID("99999999-1111-1111-1111-111111111111")
        existing_ticket = await session.get(Ticket, sample_ticket_id)
        if existing_ticket is None:
            subject = "Damaged hardware sensor in order aaaa1042 — requesting refund"
            body = (
                "Hi team, my package delivered 2 days ago (₹1,499) arrived with a cracked housing. "
                "Please issue a full refund under your 7-day damaged item policy."
            )
            query_vec = await ai_client.embed_text(f"{subject}\n{body}")
            async with session.begin():
                chunks = await hybrid_search_knowledge(
                    session, query_text=f"{subject} {body}", query_embedding=query_vec, top_k=4
                )
                chunk_dicts = [c.to_dict() for c in chunks]
                ticket = Ticket(
                    id=sample_ticket_id,
                    user_id=UUID("11111111-1111-1111-1111-111111111111"),
                    subject=subject,
                    body=body,
                    status="awaiting_approval",
                    priority="high",
                    category="refund",
                )
                session.add(ticket)
                await session.flush()

                draft = (
                    "Hi ananya.sharma@acme.in,\n\n"
                    "We are sorry your recent delivery arrived with a cracked housing. "
                    "Under our 7-Day Damaged or Defective Item Refund policy, we have queued a full "
                    "refund of ₹1,499.00 for order aaaa1042-1111-1111-1111-111111111042."
                )
                action = ProposedAction(
                    ticket_id=ticket.id,
                    action_type="issue_refund",
                    payload={
                        "order_id": "aaaa1042-1111-1111-1111-111111111042",
                        "amount_paise": 149900,
                        "policy_reference": "7-Day Damaged or Defective Item Refund",
                    },
                    draft_reply=draft,
                    original_draft_reply=draft,
                    edited_by_human=False,
                    reasoning=(
                        "Order aaaa1042-1111-1111-1111-111111111042 was delivered 2 days ago "
                        "(within the 7-day window) and status is 'delivered'. Eligible for 100% refund."
                    ),
                    retrieved_chunks=chunk_dicts,
                    model_name="seed-bootstrap",
                    tokens_used=245,
                    latency_ms=42,
                    approval_status="pending",
                    triage_attempt=1,
                    idempotency_key=f"{ticket.id}:attempt:1",
                )
                session.add(action)
                await session.flush()

                session.add(
                    AuditLog(
                        ticket_id=ticket.id,
                        action_id=action.id,
                        actor_id="seed",
                        event_type="triage_proposed",
                        before_state={"status": "queued"},
                        after_state={
                            "status": "awaiting_approval",
                            "action_type": "issue_refund",
                            "approval_status": "pending",
                        },
                    )
                )

    print("OpsPilot database seeded successfully.")


if __name__ == "__main__":
    asyncio.run(seed_database())
