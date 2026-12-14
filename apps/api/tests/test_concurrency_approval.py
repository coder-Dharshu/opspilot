import asyncio
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from opspilot_common.auth import create_agent_token
from opspilot_common.config import get_settings
from opspilot_common.db import create_engine_and_sessionmaker
from opspilot_common.models import Order, ProposedAction, Ticket, User
from opspilot_api.main import create_app


def _pg_url() -> str | None:
    return os.getenv("TEST_DATABASE_URL") or os.getenv("DATABASE_URL")


@pytest.mark.asyncio
async def test_concurrent_approval_for_update_allows_only_one_winner() -> None:
    """
    Fires 5 concurrent POST /actions/{id}/approve requests against PostgreSQL.
    Row-level SELECT ... FOR UPDATE guarantees exactly 1 succeeds (200) and 4 return 409 Conflict.
    """
    db_url = _pg_url()
    if not db_url or "postgresql" not in db_url:
        pytest.skip("PostgreSQL TEST_DATABASE_URL / DATABASE_URL not configured")

    engine, factory = create_engine_and_sessionmaker(db_url)
    try:
        async with factory() as session:
            try:
                await session.execute(text("SELECT 1"))
            except Exception as exc:
                pytest.skip(f"PostgreSQL unreachable: {exc}")

        user_id = uuid4()
        order_id = uuid4()
        ticket_id = uuid4()
        action_id = uuid4()

        async with factory() as session:
            async with session.begin():
                session.add(User(id=user_id, email=f"race-{user_id}@test.local", plan_tier="pro"))
                session.add(
                    Order(
                        id=order_id,
                        user_id=user_id,
                        amount_paise=149900,
                        status="delivered",
                        delivered_at=datetime.now(timezone.utc) - timedelta(days=2),
                    )
                )
                session.add(
                    Ticket(
                        id=ticket_id,
                        user_id=user_id,
                        subject="Damaged unit",
                        body="Please refund order",
                        status="awaiting_approval",
                        priority="high",
                    )
                )
                session.add(
                    ProposedAction(
                        id=action_id,
                        ticket_id=ticket_id,
                        action_type="issue_refund",
                        payload={"order_id": str(order_id), "amount_paise": 149900},
                        draft_reply="Refund queued.",
                        original_draft_reply="Refund queued.",
                        edited_by_human=False,
                        reasoning="Within 7-day policy",
                        retrieved_chunks=[],
                        model_name="test-model",
                        tokens_used=100,
                        latency_ms=25,
                        approval_status="pending",
                        triage_attempt=1,
                        idempotency_key=f"{ticket_id}:attempt:1",
                    )
                )

        app = create_app()
        from opspilot_common import db as common_db

        async def _override_session():
            async with factory() as s:
                yield s

        app.dependency_overrides[common_db.get_db_session] = _override_session

        settings = get_settings()
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            responses = await asyncio.gather(
                *(
                    client.post(
                        f"/actions/{action_id}/approve",
                        headers={
                            "Authorization": f"Bearer {create_agent_token(actor_id=f'agent-{i}@opspilot.dev', role='agent', secret_key=settings.auth_secret_key)}"
                        },
                        json={"edited_draft_reply": "Refund approved!"},
                    )
                    for i in range(5)
                )
            )

        codes = sorted(r.status_code for r in responses)
        assert codes == [200, 409, 409, 409, 409]

        async with factory() as session:
            order = await session.get(Order, order_id)
            assert order is not None and order.status == "refunded"

            # Verify immutable audit_logs trigger rejects UPDATE
            with pytest.raises(Exception):
                async with session.begin():
                    await session.execute(
                        text("UPDATE audit_logs SET actor_id = 'tampered' WHERE ticket_id = :tid"),
                        {"tid": str(ticket_id)},
                    )
    finally:
        await engine.dispose()
