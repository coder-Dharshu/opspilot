"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  ArrowRight,
  BarChart3,
  Bot,
  KeyRound,
  LogOut,
  Plus,
  RefreshCw,
} from "lucide-react";
import { clearAgentSession, fetchTickets, getStoredAgentSession, loginAgent } from "@/lib/api";
import type { TicketListItem } from "@/lib/types";
import { MetricsAuditDrawer } from "./MetricsAuditDrawer";
import { NewTicketModal } from "./NewTicketModal";

const STATUS_TABS = [
  { key: "all", label: "All" },
  { key: "awaiting_approval", label: "Awaiting Approval" },
  { key: "needs_manual_review", label: "Manual Review" },
  { key: "queued", label: "Queued" },
  { key: "processing", label: "Processing" },
  { key: "resolved", label: "Resolved" },
  { key: "failed", label: "Failed" },
];

export function TicketQueue() {
  const [statusFilter, setStatusFilter] = useState("all");
  const [tickets, setTickets] = useState<TicketListItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [agentEmail, setAgentEmail] = useState<string | null>(null);
  const [loginOpen, setLoginOpen] = useState(false);
  const [loginEmail, setLoginEmail] = useState("ops.lead@opspilot.dev");
  const [loginPasscode, setLoginPasscode] = useState("opspilot-dev");
  const [authError, setAuthError] = useState<string | null>(null);

  const loadTickets = useCallback(async () => {
    setError(null);
    try {
      const data = await fetchTickets(statusFilter);
      setTickets(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to fetch tickets");
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    const { actorId } = getStoredAgentSession();
    setAgentEmail(actorId);
    loadTickets();
    const timer = setInterval(loadTickets, 5000);
    return () => clearInterval(timer);
  }, [loadTickets]);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setAuthError(null);
    try {
      const session = await loginAgent(loginEmail, loginPasscode);
      setAgentEmail(session.actor_id);
      setLoginOpen(false);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Sign-in failed");
    }
  }

  return (
    <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
      <header className="flex flex-col justify-between gap-4 border-b border-slate-800 pb-6 sm:flex-row sm:items-center">
        <div>
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600/20 text-indigo-400 ring-1 ring-indigo-500/40">
              <Bot className="h-5 w-5" />
            </div>
            <h1 className="text-2xl font-bold tracking-tight text-white">OpsPilot Control Plane</h1>
          </div>
          <p className="mt-1 text-sm text-slate-400">
            Human-in-the-loop AI triage grounded in PostgreSQL + pgvector Hybrid RAG
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {agentEmail ? (
            <button
              type="button"
              onClick={() => {
                clearAgentSession();
                setAgentEmail(null);
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-700/50 bg-emerald-950/40 px-3 py-2 text-xs text-emerald-300 hover:bg-emerald-900/40"
              title="Signed in via Bearer JWT (click to sign out)"
            >
              <LogOut className="h-3.5 w-3.5" />
              {agentEmail}
            </button>
          ) : (
            <button
              type="button"
              onClick={() => setLoginOpen((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-600/50 bg-amber-950/40 px-3 py-2 text-xs font-medium text-amber-300 hover:bg-amber-900/40"
            >
              <KeyRound className="h-3.5 w-3.5" />
              Agent Sign-In
            </button>
          )}
          <button
            type="button"
            onClick={() => loadTickets()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw className="h-4 w-4" />
            Refresh
          </button>
          <button
            type="button"
            onClick={() => setDrawerOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-200 hover:bg-slate-800"
          >
            <BarChart3 className="h-4 w-4 text-indigo-400" />
            Metrics &amp; Audit
          </button>
          <button
            type="button"
            onClick={() => setModalOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-indigo-500"
          >
            <Plus className="h-4 w-4" />
            New Test Ticket
          </button>
        </div>
      </header>

      {loginOpen && (
        <form
          onSubmit={handleLogin}
          className="mt-4 flex flex-wrap items-end gap-3 rounded-xl border border-slate-800 bg-slate-900/80 p-4"
        >
          <div>
            <label className="mb-1 block text-xs text-slate-400">Agent Email</label>
            <input
              type="email"
              required
              value={loginEmail}
              onChange={(e) => setLoginEmail(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">Passcode</label>
            <input
              type="password"
              required
              value={loginPasscode}
              onChange={(e) => setLoginPasscode(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
            />
          </div>
          <button
            type="submit"
            className="rounded-lg bg-indigo-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-indigo-500"
          >
            Issue JWT
          </button>
          {authError && <span className="text-xs text-rose-300">{authError}</span>}
        </form>
      )}

      <div className="mt-6 flex flex-wrap gap-2">
        {STATUS_TABS.map((tab) => (
          <button
            key={tab.key}
            type="button"
            onClick={() => setStatusFilter(tab.key)}
            className={`rounded-full px-3.5 py-1.5 text-xs font-medium transition ${
              statusFilter === tab.key
                ? "bg-indigo-600 text-white"
                : "border border-slate-800 bg-slate-900 text-slate-300 hover:bg-slate-800"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {error && (
        <div className="mt-4 rounded-lg border border-rose-800 bg-rose-950/60 p-3 text-sm text-rose-300">
          API Error: {error}
        </div>
      )}

      <div className="mt-5 overflow-hidden rounded-xl border border-slate-800 bg-slate-900/50">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-800 text-left text-sm">
            <thead className="bg-slate-900/90 text-xs uppercase tracking-wider text-slate-400">
              <tr>
                <th className="px-4 py-3.5">Ticket</th>
                <th className="px-4 py-3.5">Customer</th>
                <th className="px-4 py-3.5">Status</th>
                <th className="px-4 py-3.5">Priority</th>
                <th className="px-4 py-3.5">Proposed Action</th>
                <th className="px-4 py-3.5">AI Latency</th>
                <th className="px-4 py-3.5 text-right">Review</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/80">
              {loading ? (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center text-slate-400">
                    Loading triage queue...
                  </td>
                </tr>
              ) : tickets.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center text-slate-400">
                    No tickets match this filter. Submit a test ticket to trigger the SQS + LangGraph worker.
                  </td>
                </tr>
              ) : (
                tickets.map((t) => (
                  <tr key={t.id} className="hover:bg-slate-800/40">
                    <td className="px-4 py-3.5">
                      <div className="font-medium text-white">{t.subject}</div>
                      <div className="mt-0.5 font-mono text-xs text-slate-500">
                        {t.id.slice(0, 8)} {t.category ? `· ${t.category}` : ""}
                      </div>
                    </td>
                    <td className="px-4 py-3.5 text-slate-300">{t.user_email}</td>
                    <td className="px-4 py-3.5">
                      <StatusBadge status={t.status} />
                    </td>
                    <td className="px-4 py-3.5">
                      <PriorityBadge priority={t.priority} />
                    </td>
                    <td className="px-4 py-3.5 font-mono text-xs text-slate-300">
                      {t.action_type ? (
                        <span className="rounded bg-slate-800 px-2 py-1 text-indigo-300">
                          {t.action_type}
                        </span>
                      ) : (
                        <span className="text-slate-500">pending triage</span>
                      )}
                    </td>
                    <td className="px-4 py-3.5 font-mono text-xs text-slate-400">
                      {t.latency_ms != null ? `${t.latency_ms} ms` : "—"}
                    </td>
                    <td className="px-4 py-3.5 text-right">
                      <Link
                        href={`/tickets/${t.id}`}
                        className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/10 px-3 py-1.5 text-xs font-medium text-indigo-300 hover:bg-indigo-500/20"
                      >
                        Inspect
                        <ArrowRight className="h-3.5 w-3.5" />
                      </Link>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      <MetricsAuditDrawer open={drawerOpen} onClose={() => setDrawerOpen(false)} />
      <NewTicketModal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        onCreated={loadTickets}
      />
    </div>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const styles: Record<string, string> = {
    awaiting_approval: "bg-amber-500/15 text-amber-300 border-amber-500/30",
    needs_manual_review: "bg-purple-500/15 text-purple-300 border-purple-500/30",
    queued: "bg-slate-700/40 text-slate-300 border-slate-600/40",
    processing: "bg-sky-500/15 text-sky-300 border-sky-500/30",
    resolved: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
    failed: "bg-rose-500/15 text-rose-300 border-rose-500/30",
  };
  return (
    <span
      className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-medium ${
        styles[status] || styles.queued
      }`}
    >
      {status}
    </span>
  );
}

export function PriorityBadge({ priority }: { priority: string }) {
  const styles: Record<string, string> = {
    urgent: "bg-rose-500/20 text-rose-300",
    high: "bg-orange-500/20 text-orange-300",
    medium: "bg-indigo-500/20 text-indigo-300",
    low: "bg-slate-700 text-slate-300",
  };
  return (
    <span
      className={`inline-flex rounded px-2 py-0.5 text-xs font-semibold uppercase ${
        styles[priority] || styles.medium
      }`}
    >
      {priority}
    </span>
  );
}
