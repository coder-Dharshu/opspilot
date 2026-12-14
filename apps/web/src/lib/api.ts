import type {
  MetricsResponse,
  TicketDetail,
  TicketListItem,
  UserSummary,
} from "./types";

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

const TOKEN_STORAGE_KEY = "opspilot_agent_token";
const ACTOR_STORAGE_KEY = "opspilot_agent_actor";

export function getStoredAgentSession(): { token: string | null; actorId: string | null } {
  if (typeof window === "undefined") return { token: null, actorId: null };
  return {
    token: window.sessionStorage.getItem(TOKEN_STORAGE_KEY),
    actorId: window.sessionStorage.getItem(ACTOR_STORAGE_KEY),
  };
}

export function clearAgentSession(): void {
  if (typeof window === "undefined") return;
  window.sessionStorage.removeItem(TOKEN_STORAGE_KEY);
  window.sessionStorage.removeItem(ACTOR_STORAGE_KEY);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const { token } = getStoredAgentSession();
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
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

export async function loginAgent(
  email: string,
  passcode: string
): Promise<{ actor_id: string; access_token: string }> {
  const data = await request<{ actor_id: string; access_token: string }>("/auth/token", {
    method: "POST",
    body: JSON.stringify({ email, passcode }),
  });
  if (typeof window !== "undefined") {
    window.sessionStorage.setItem(TOKEN_STORAGE_KEY, data.access_token);
    window.sessionStorage.setItem(ACTOR_STORAGE_KEY, data.actor_id);
  }
  return data;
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
}): Promise<{ id: string; status: string; sqs_message_id: string | null }> {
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
    }),
  });
}

export async function retriageTicket(
  ticketId: string
): Promise<{ id: string; status: string }> {
  return request(`/tickets/${ticketId}/retriage`, {
    method: "POST",
  });
}

export async function resolveTicketManually(
  ticketId: string,
  resolutionNote: string
): Promise<{ id: string; status: string }> {
  return request(`/tickets/${ticketId}/resolve`, {
    method: "POST",
    body: JSON.stringify({ resolution_note: resolutionNote }),
  });
}

export async function fetchMetrics(): Promise<MetricsResponse> {
  return request<MetricsResponse>("/metrics");
}
