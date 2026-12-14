from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AuthTokenRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    passcode: str = Field(min_length=4, max_length=128)


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    actor_id: str
    role: str
    expires_in_seconds: int


class UserSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    plan_tier: str
    trial_ends_at: datetime | None
    created_at: datetime


class OrderSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    amount_paise: int
    status: str
    delivered_at: datetime | None
    created_at: datetime


class RetrievedChunkRead(BaseModel):
    id: str
    doc_title: str
    section: str
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    cosine_similarity: float
    fts_rank: float
    rrf_score: float


class ProposedActionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    ticket_id: UUID
    action_type: str
    payload: dict[str, Any]
    draft_reply: str
    original_draft_reply: str
    edited_by_human: bool
    reasoning: str
    retrieved_chunks: list[dict[str, Any]]
    model_name: str
    tokens_used: int
    latency_ms: int
    approval_status: str
    rejection_reason: str | None
    triage_attempt: int
    idempotency_key: str
    created_at: datetime
    decided_at: datetime | None


class AuditLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    ticket_id: UUID
    action_id: UUID | None
    actor_id: str
    event_type: str
    before_state: dict[str, Any]
    after_state: dict[str, Any]
    created_at: datetime


class TicketCreate(BaseModel):
    user_id: UUID
    subject: str = Field(min_length=3, max_length=255)
    body: str = Field(min_length=5)
    priority: Literal["low", "medium", "high", "urgent"] = "medium"


class TicketCreateResponse(BaseModel):
    id: UUID
    status: str
    outbox_event_id: UUID
    sqs_message_id: str | None = None


class TicketListItem(BaseModel):
    id: UUID
    user_id: UUID
    user_email: str
    subject: str
    status: str
    priority: str
    category: str | None
    created_at: datetime
    updated_at: datetime
    action_id: UUID | None = None
    action_type: str | None = None
    approval_status: str | None = None
    latency_ms: int | None = None
    tokens_used: int | None = None


class TicketDetailResponse(BaseModel):
    id: UUID
    subject: str
    body: str
    status: str
    priority: str
    category: str | None
    created_at: datetime
    updated_at: datetime
    user: UserSummary
    orders: list[OrderSummary]
    retrieved_chunks: list[dict[str, Any]]
    proposed_action: ProposedActionRead | None
    audit_logs: list[AuditLogRead]


class ApproveActionRequest(BaseModel):
    edited_draft_reply: str | None = None


class RejectActionRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class ResolveTicketRequest(BaseModel):
    resolution_note: str = Field(min_length=3, max_length=1000)


class ActionDecisionResponse(BaseModel):
    action: ProposedActionRead
    ticket_status: str
    side_effect_applied: str


class KnowledgeIngestRequest(BaseModel):
    doc_title: str = Field(min_length=2, max_length=255)
    markdown_content: str = Field(min_length=10)
    metadata: dict[str, Any] = Field(default_factory=dict)


class KnowledgeIngestResponse(BaseModel):
    doc_title: str
    chunks_upserted: int
    sections: list[str]


class KnowledgeChunkSummary(BaseModel):
    id: UUID
    doc_title: str
    section: str
    content: str
    metadata: dict[str, Any]
    updated_at: datetime


class MetricsResponse(BaseModel):
    total_tickets: int
    awaiting_approval: int
    needs_manual_review: int
    queued: int
    processing: int
    resolved: int
    failed: int
    avg_latency_ms: float
    total_tokens_used: int
    approval_rate: float
    human_edit_rate: float
    recent_audit_logs: list[AuditLogRead]
