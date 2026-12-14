from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from opspilot_common.db import check_db_health, get_db_session
from opspilot_common.queue import get_queue_backend

router = APIRouter(tags=["health"])


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz")
async def readyz(
    response: Response,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    db_ok = False
    sqs_ok = False
    try:
        db_ok = await check_db_health(session)
    except Exception:
        db_ok = False

    try:
        sqs_ok = await get_queue_backend().health_check()
    except Exception:
        sqs_ok = False

    if not (db_ok and sqs_ok):
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {
            "status": "degraded",
            "database": "ok" if db_ok else "unreachable",
            "queue": "ok" if sqs_ok else "unreachable",
        }

    return {"status": "ready", "database": "ok", "queue": "ok"}
