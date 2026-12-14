from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from opspilot_api.main import create_app
from opspilot_api.routers import tickets as tickets_router
from opspilot_common import db as common_db
from opspilot_common.auth import create_agent_token
from opspilot_common.config import get_settings


@pytest.mark.asyncio
async def test_healthz_endpoint() -> None:
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_readyz_reports_503_when_dependencies_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    app = create_app()

    async def _fake_session():
        yield AsyncMock()

    async def _db_down(_session):
        return False

    class _DownQueue:
        async def health_check(self) -> bool:
            return False

    app.dependency_overrides[common_db.get_db_session] = _fake_session
    monkeypatch.setattr("opspilot_api.routers.health.check_db_health", _db_down)
    monkeypatch.setattr("opspilot_api.routers.health.get_queue_backend", lambda: _DownQueue())

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/readyz")
    assert resp.status_code == 503
    assert resp.json()["status"] == "degraded"


@pytest.mark.asyncio
async def test_create_ticket_returns_404_when_user_missing() -> None:
    app = create_app()

    class _FakeSession:
        def begin(self):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, _model, _pk):
            return None

    async def _override_session():
        yield _FakeSession()

    fake_queue = AsyncMock()
    app.dependency_overrides[common_db.get_db_session] = _override_session
    app.dependency_overrides[tickets_router.get_queue] = lambda: fake_queue

    settings = get_settings()
    token = create_agent_token(
        actor_id="test-agent@opspilot.dev",
        role="agent",
        secret_key=settings.auth_secret_key,
    )

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/tickets",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "user_id": str(uuid4()),
                "subject": "Need refund",
                "body": "My item is broken",
                "priority": "high",
            },
        )
    assert resp.status_code == 404
    fake_queue.enqueue_ticket.assert_not_awaited()
