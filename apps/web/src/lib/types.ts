export interface UserSummary {
  id: string;
  email: string;
  plan_tier: string;
  trial_ends_at: string | null;
  created_at: string;
}

export interface OrderSummary {
  id: string;
  user_id: string;
  amount_paise: number;
  status: "paid" | "delivered" | "refunded" | "cancelled";
  delivered_at: string | null;
  created_at: string;
}

export interface RetrievedChunk {
  id: string;
  doc_title: string;
  section: string;
  content: string;
  metadata: Record<string, unknown>;
  cosine_similarity: number;
  fts_rank: number;
  rrf_score: number;
}

export interface ProposedAction {
  id: string;
  ticket_id: string;
  action_type: "none" | "issue_refund" | "extend_trial";
  payload: Record<string, unknown>;
  draft_reply: string;
  original_draft_reply: string;
  edited_by_human: boolean;
  reasoning: string;
  retrieved_chunks: RetrievedChunk[];
  model_name: string;
  tokens_used: number;
  latency_ms: number;
  approval_status: "pending" | "approved" | "rejected" | "executed";
  rejection_reason: string | null;
  triage_attempt: number;
  idempotency_key: string;
  created_at: string;
  decided_at: string | null;
}

export interface AuditLog {
  id: string;
  ticket_id: string;
  action_id: string | null;
  actor_id: string;
  event_type: string;
  before_state: Record<string, unknown>;
  after_state: Record<string, unknown>;
  created_at: string;
}

export interface TicketListItem {
  id: string;
  user_id: string;
  user_email: string;
  subject: string;
  status:
    | "queued"
    | "processing"
    | "awaiting_approval"
    | "needs_manual_review"
    | "resolved"
    | "failed";
  priority: "low" | "medium" | "high" | "urgent";
  category: string | null;
  created_at: string;
  updated_at: string;
  action_id: string | null;
  action_type: string | null;
  approval_status: string | null;
  latency_ms: number | null;
  tokens_used: number | null;
}

export interface TicketDetail {
  id: string;
  subject: string;
  body: string;
  status:
    | "queued"
    | "processing"
    | "awaiting_approval"
    | "needs_manual_review"
    | "resolved"
    | "failed";
  priority: "low" | "medium" | "high" | "urgent";
  category: string | null;
  created_at: string;
  updated_at: string;
  user: UserSummary;
  orders: OrderSummary[];
  retrieved_chunks: RetrievedChunk[];
  proposed_action: ProposedAction | null;
  audit_logs: AuditLog[];
}

export interface MetricsResponse {
  total_tickets: number;
  awaiting_approval: number;
  needs_manual_review: number;
  queued: number;
  processing: number;
  resolved: number;
  failed: number;
  avg_latency_ms: number;
  total_tokens_used: number;
  approval_rate: number;
  human_edit_rate: number;
  recent_audit_logs: AuditLog[];
}
