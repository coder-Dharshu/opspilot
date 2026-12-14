import type {
  MetricsResponse,
  TicketDetail,
  TicketListItem,
  UserSummary,
} from "./types";

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
    cache: "no-store",
  });

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const json = await res.json();
      if (json?.detail) detail = String(json.detail);
    } catch {
      // ignore non-json error bodies
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export function formatINRFromPaise(paise: number): string {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(paise / 100);
}

export async function fetchTickets(status?: string): Promise<TicketListItem[]> {
  const qs = status && status !== "all" ? `?status=${encodeURIComponent(status)}` : "";
  return request<TicketListItem[]>(`/tickets${qs}`);
}

export async function fetchTicketDetail(id: string): Promise<TicketDetail> {
  return request<TicketDetail>(`/tickets/${id}`);
}

export async function fetchUsers(): Promise<UserSummary[]> {
  return request<UserSummary[]>("/users");
}

export async function createTicket(payload: {
  user_id: string;
  subject: string;
  body: string;
  priority: "low" | "medium" | "high" | "urgent";
}): Promise<{ id: string; status: string; sqs_message_id: string }> {
  return request("/tickets", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function approveAction(
  actionId: string,
  editedDraftReply?: string
): Promise<{ ticket_status: string; side_effect_applied: string }> {
  return request(`/actions/${actionId}/approve`, {
    method: "POST",
    body: JSON.stringify({
      edited_draft_reply: editedDraftReply,
      actor_id: "agent-ui",
    }),
  });
}

export async function rejectAction(
  actionId: string,
  reason: string
): Promise<{ ticket_status: string; side_effect_applied: string }> {
  return request(`/actions/${actionId}/reject`, {
    method: "POST",
    body: JSON.stringify({
      reason,
      actor_id: "agent-ui",
    }),
  });
}

export async function fetchMetrics(): Promise<MetricsResponse> {
  return request<MetricsResponse>("/metrics");
}
