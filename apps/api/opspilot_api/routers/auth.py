import hmac

from fastapi import APIRouter, HTTPException, status

from opspilot_common.auth import create_agent_token
from opspilot_common.config import get_settings

from ..schemas import AuthTokenRequest, AuthTokenResponse

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/token", response_model=AuthTokenResponse)
async def issue_agent_token(payload: AuthTokenRequest) -> AuthTokenResponse:
    settings = get_settings()
    if not hmac.compare_digest(payload.passcode, settings.agent_demo_passcode):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid agent credentials",
        )

    actor_id = payload.email.strip().lower()
    token = create_agent_token(
        actor_id=actor_id,
        role="agent",
        secret_key=settings.auth_secret_key,
        ttl_minutes=settings.auth_token_ttl_minutes,
    )
    return AuthTokenResponse(
        access_token=token,
        token_type="bearer",
        actor_id=actor_id,
        role="agent",
        expires_in_seconds=settings.auth_token_ttl_minutes * 60,
    )
