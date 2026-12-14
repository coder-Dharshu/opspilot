import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any


class AuthError(Exception):
    """Raised when a bearer token is missing, malformed, expired, or has an invalid signature."""


@dataclass(frozen=True, slots=True)
class AuthenticatedAgent:
    actor_id: str
    role: str = "agent"


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def create_agent_token(
    *,
    actor_id: str,
    role: str,
    secret_key: str,
    ttl_minutes: int = 480,
) -> str:
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload: dict[str, Any] = {
        "sub": actor_id,
        "role": role,
        "iat": now,
        "exp": now + (ttl_minutes * 60),
    }
    signing_input = (
        f"{_b64url_encode(json.dumps(header, separators=(',', ':')).encode('utf-8'))}."
        f"{_b64url_encode(json.dumps(payload, separators=(',', ':')).encode('utf-8'))}"
    )
    signature = hmac.new(
        secret_key.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{signing_input}.{_b64url_encode(signature)}"


def verify_agent_token(token: str, secret_key: str) -> AuthenticatedAgent:
    parts = token.split(".")
    if len(parts) != 3:
        raise AuthError("Invalid token format")

    signing_input = f"{parts[0]}.{parts[1]}"
    try:
        provided_sig = _b64url_decode(parts[2])
        expected_sig = hmac.new(
            secret_key.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256
        ).digest()
    except Exception as exc:
        raise AuthError("Malformed token encoding") from exc

    if not hmac.compare_digest(provided_sig, expected_sig):
        raise AuthError("Invalid token signature")

    try:
        payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    except Exception as exc:
        raise AuthError("Invalid token payload") from exc

    exp = payload.get("exp")
    if not isinstance(exp, int) or exp < int(time.time()):
        raise AuthError("Token expired")

    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        raise AuthError("Missing token subject")

    role = str(payload.get("role") or "agent")
    return AuthenticatedAgent(actor_id=sub.strip(), role=role)
