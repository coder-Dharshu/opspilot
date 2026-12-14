import asyncio
import hashlib
import math
import re
import time
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from uuid import UUID

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from .config import Settings, get_settings


class ActionPayload(BaseModel):
    order_id: str | None = Field(
        default=None, description="UUID of the order to refund when action_type is issue_refund"
    )
    amount_paise: int | None = Field(
        default=None, description="Refund amount in paise when action_type is issue_refund"
    )
    extend_days: int | None = Field(
        default=None, description="Number of trial days to add when action_type is extend_trial"
    )
    policy_reference: str | None = Field(
        default=None, description="Section title of the policy supporting this decision"
    )


class TriageDecision(BaseModel):
    priority: Literal["low", "medium", "high", "urgent"]
    category: str = Field(description="Short support category e.g. refund, billing, trial, account")
    reasoning: str = Field(description="Step-by-step justification referencing user orders and policy chunks")
    draft_reply: str = Field(description="Polite, concrete response ready to send to the customer")
    action_type: Literal["none", "issue_refund", "extend_trial"]
    action_payload: ActionPayload = Field(default_factory=ActionPayload)


@dataclass(slots=True)
class TriageGenerationResult:
    decision: TriageDecision
    model_name: str
    tokens_used: int
    latency_ms: int


class AIClient(Protocol):
    async def embed_text(self, text: str) -> list[float]: ...
    async def generate_triage(
        self,
        *,
        ticket_subject: str,
        ticket_body: str,
        user_context: dict[str, Any],
        orders_context: list[dict[str, Any]],
        policy_chunks: list[dict[str, Any]],
    ) -> TriageGenerationResult: ...


def _hash_feature_vector(text: str, dims: int = 768) -> list[float]:
    """Deterministic L2-normalized bag-of-tokens feature hash for offline local testing."""
    vec = [0.0] * dims
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    if not tokens:
        vec[0] = 1.0
        return vec
    features = list(tokens) + [f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)]
    for feat in features:
        digest = hashlib.sha256(feat.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % dims
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


class MockAIClient:
    """Offline deterministic AI adapter used when GEMINI_API_KEY is unset or LLM_PROVIDER=mock."""

    def __init__(self, dims: int = 768) -> None:
        self._dims = dims

    async def embed_text(self, text: str) -> list[float]:
        return _hash_feature_vector(text, self._dims)

    async def generate_triage(
        self,
        *,
        ticket_subject: str,
        ticket_body: str,
        user_context: dict[str, Any],
        orders_context: list[dict[str, Any]],
        policy_chunks: list[dict[str, Any]],
    ) -> TriageGenerationResult:
        started = time.perf_counter()
        combined = f"{ticket_subject}\n{ticket_body}".lower()
        top_section = policy_chunks[0]["section"] if policy_chunks else "General Support Policy"

        eligible_order = next(
            (o for o in orders_context if o.get("status") in {"delivered", "paid"}),
            None,
        )

        if any(kw in combined for kw in ("refund", "damaged", "defective", "broken", "return")) and eligible_order:
            amount_paise = int(eligible_order["amount_paise"])
            amount_inr = amount_paise / 100
            decision = TriageDecision(
                priority="high",
                category="refund",
                reasoning=(
                    f"Customer requested a refund and has eligible order {eligible_order['id']} "
                    f"(status={eligible_order['status']}, amount=₹{amount_inr:,.2f}). "
                    f"Matched policy section '{top_section}'."
                ),
                draft_reply=(
                    f"Hi {user_context.get('email', 'there')},\n\n"
                    f"We are sorry for the trouble with your order. Under our {top_section}, "
                    f"we have prepared a full refund of ₹{amount_inr:,.2f} for order {eligible_order['id']}. "
                    "Once approved, it will be processed immediately."
                ),
                action_type="issue_refund",
                action_payload=ActionPayload(
                    order_id=str(eligible_order["id"]),
                    amount_paise=amount_paise,
                    policy_reference=top_section,
                ),
            )
        elif any(kw in combined for kw in ("trial", "extend", "evaluation", "onboarding")):
            decision = TriageDecision(
                priority="medium",
                category="trial_extension",
                reasoning=(
                    f"Customer on plan '{user_context.get('plan_tier')}' requested a trial extension. "
                    f"Matched policy section '{top_section}' allowing a 7-day courtesy extension."
                ),
                draft_reply=(
                    f"Hi {user_context.get('email', 'there')},\n\n"
                    "We would be happy to give your team more time to evaluate OpsPilot. "
                    "We have queued a 7-day trial extension on your account."
                ),
                action_type="extend_trial",
                action_payload=ActionPayload(
                    extend_days=7,
                    policy_reference=top_section,
                ),
            )
        else:
            decision = TriageDecision(
                priority="medium",
                category="general_inquiry",
                reasoning=(
                    f"Ticket does not trigger automated refund or trial mutation rules. "
                    f"Grounded reply using '{top_section}'."
                ),
                draft_reply=(
                    f"Hi {user_context.get('email', 'there')},\n\n"
                    "Thanks for reaching out to OpsPilot support. We reviewed your account and our "
                    f"{top_section} guidelines and will follow up with the requested details shortly."
                ),
                action_type="none",
                action_payload=ActionPayload(policy_reference=top_section),
            )

        latency_ms = max(12, int((time.perf_counter() - started) * 1000))
        approx_tokens = max(120, (len(combined) + len(decision.draft_reply)) // 3)
        return TriageGenerationResult(
            decision=decision,
            model_name="mock-opspilot-triage-v1",
            tokens_used=approx_tokens,
            latency_ms=latency_ms,
        )


class GeminiAIClient:
    """Production Gemini client using google-genai with explicit 768-d embeddings and Pydantic structured outputs."""

    def __init__(self, settings: Settings) -> None:
        if not settings.gemini_api_key:
            raise ValueError("GEMINI_API_KEY is required when using GeminiAIClient")
        self._settings = settings
        self._client = genai.Client(api_key=settings.gemini_api_key)

    async def embed_text(self, text: str) -> list[float]:
        response = await asyncio.to_thread(
            self._client.models.embed_content,
            model=self._settings.embedding_model,
            contents=text,
            config=types.EmbedContentConfig(
                output_dimensionality=self._settings.embedding_dimensions
            ),
        )
        return list(response.embeddings[0].values)

    async def generate_triage(
        self,
        *,
        ticket_subject: str,
        ticket_body: str,
        user_context: dict[str, Any],
        orders_context: list[dict[str, Any]],
        policy_chunks: list[dict[str, Any]],
    ) -> TriageGenerationResult:
        started = time.perf_counter()
        prompt = (
            "You are OpsPilot, a meticulous customer support triage agent.\n"
            "Evaluate the customer's support ticket strictly against their PostgreSQL account/order records "
            "and the retrieved company policy chunks.\n"
            "Rules:\n"
            "- Only propose 'issue_refund' if the customer has a non-refunded order and the policy permits it.\n"
            "- Only propose 'extend_trial' if the customer requests an extension and policy permits it.\n"
            "- Otherwise propose 'none' and draft a helpful grounded response.\n"
            "- Express INR amounts neatly (100 paise = ₹1).\n\n"
            f"Customer:\n{user_context}\n\n"
            f"Orders:\n{orders_context}\n\n"
            f"Retrieved Policy Chunks:\n{policy_chunks}\n\n"
            f"Ticket Subject: {ticket_subject}\n"
            f"Ticket Body:\n{ticket_body}\n"
        )
        response = await asyncio.to_thread(
            self._client.models.generate_content,
            model=self._settings.gemini_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=TriageDecision,
                temperature=0.1,
            ),
        )
        latency_ms = int((time.perf_counter() - started) * 1000)
        parsed = response.parsed
        if not isinstance(parsed, TriageDecision):
            parsed = TriageDecision.model_validate_json(response.text)

        usage = getattr(response, "usage_metadata", None)
        tokens_used = int(getattr(usage, "total_token_count", 0) or 0)
        return TriageGenerationResult(
            decision=parsed,
            model_name=self._settings.gemini_model,
            tokens_used=tokens_used,
            latency_ms=latency_ms,
        )


def get_ai_client(settings: Settings | None = None) -> AIClient:
    cfg = settings or get_settings()
    provider = cfg.llm_provider.lower()
    if provider == "mock":
        return MockAIClient(dims=cfg.embedding_dimensions)
    if provider == "gemini":
        return GeminiAIClient(cfg)
    if cfg.gemini_api_key:
        return GeminiAIClient(cfg)
    return MockAIClient(dims=cfg.embedding_dimensions)


def format_vector_literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.8f}" for x in vec) + "]"


def validate_uuid(val: str | None) -> UUID | None:
    if not val:
        return None
    try:
        return UUID(str(val))
    except ValueError:
        return None
