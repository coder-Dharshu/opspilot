from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from opspilot_api.main import create_app
from opspilot_common.auth import AuthError, create_agent_token, verify_agent_token
from opspilot_common.config import get_settings
from opspilot_common.models import Order, User
from opspilot_common.policy import (
    PolicyViolationError,
    validate_refund_policy,
    validate_trial_extension_policy,
)


@pytest.mark.asyncio
async def test_protected_endpoints_reject_missing_or_tampered_jwt() -> None:
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r1 = await client.post(f"/actions/{uuid4()}/approve", json={})
        assert r1.status_code == 401

        r2 = await client.post(
            f"/actions/{uuid4()}/approve",
            headers={"Authorization": "Bearer invalid.jwt.token"},
            json={},
        )
        assert r2.status_code == 401


@pytest.mark.asyncio
async def test_auth_token_endpoint_issues_verifiable_jwt() -> None:
    settings = get_settings()
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        bad = await client.post(
            "/auth/token",
            json={"email": "agent@opspilot.dev", "passcode": "wrong-passcode"},
        )
        assert bad.status_code == 401

        ok = await client.post(
            "/auth/token",
            json={"email": "Lead.Agent@OpsPilot.dev", "passcode": settings.agent_demo_passcode},
        )
        assert ok.status_code == 200
        body = ok.json()
        verified = verify_agent_token(body["access_token"], settings.auth_secret_key)
        assert verified.actor_id == "lead.agent@opspilot.dev"

    with pytest.raises(AuthError):
        verify_agent_token(body["access_token"], "wrong-secret")


def test_refund_policy_guardrails_block_expired_window_and_amount_tampering() -> None:
    user_id = uuid4()
    now = datetime.now(timezone.utc)

    old_order = Order(
        id=uuid4(),
        user_id=user_id,
        amount_paise=149900,
        status="delivered",
        delivered_at=now - timedelta(days=15),
        created_at=now - timedelta(days=20),
    )
    with pytest.raises(PolicyViolationError, match="exceeds 7-day refund window"):
        validate_refund_policy(
            order=old_order,
            ticket_user_id=user_id,
            requested_amount_paise=149900,
            now=now,
        )

    fresh_order = Order(
        id=uuid4(),
        user_id=user_id,
        amount_paise=149900,
        status="delivered",
        delivered_at=now - timedelta(days=2),
        created_at=now - timedelta(days=4),
    )
    with pytest.raises(PolicyViolationError, match="does not match order amount"):
        validate_refund_policy(
            order=fresh_order,
            ticket_user_id=user_id,
            requested_amount_paise=999900,
            now=now,
        )

    with pytest.raises(PolicyViolationError, match="does not belong"):
        validate_refund_policy(
            order=fresh_order,
            ticket_user_id=uuid4(),
            requested_amount_paise=149900,
            now=now,
        )

    validate_refund_policy(
        order=fresh_order,
        ticket_user_id=user_id,
        requested_amount_paise=149900,
        now=now,
    )


def test_trial_extension_guardrails_block_enterprise_and_excess_days() -> None:
    ent_user = User(id=uuid4(), email="vip@corp.co", plan_tier="enterprise")
    with pytest.raises(PolicyViolationError, match="Enterprise"):
        validate_trial_extension_policy(user=ent_user, extend_days=7)

    free_user = User(id=uuid4(), email="founder@startup.io", plan_tier="free")
    with pytest.raises(PolicyViolationError, match="between 1 and 14"):
        validate_trial_extension_policy(user=free_user, extend_days=30)

    validate_trial_extension_policy(user=free_user, extend_days=7)
