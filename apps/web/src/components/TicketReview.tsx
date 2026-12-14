"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Database,
  FileSearch,
  ShieldAlert,
  Sparkles,
  XCircle,
} from "lucide-react";
import {
  approveAction,
  fetchTicketDetail,
  formatINRFromPaise,
  rejectAction,
  resolveTicketManually,
  retriageTicket,
} from "@/lib/api";
import type { TicketDetail } from "@/lib/types";
import { PriorityBadge, StatusBadge } from "./TicketQueue";

export function TicketReview({ ticketId }: { ticketId: string }) {
  const [detail, setDetail] = useState<TicketDetail | null>(null);
  const [draftReply, setDraftReply] = useState("");
  const [rejectReason, setRejectReason] = useState("");
  const [resolutionNote, setResolutionNote] = useState("");
  const [showRejectBox, setShowRejectBox] = useState(false);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [banner, setBanner] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const data = await fetchTicketDetail(ticketId);
      setDetail(data);
      if (data.proposed_action) {
        setDraftReply((prev) => prev || data.proposed_action!.draft_reply);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load ticket");
    } finally {
      setLoading(false);
    }
  }, [ticketId]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleApprove() {
    if (!detail?.proposed_action) return;
    setSubmitting(true);
    setError(null);
    setBanner(null);
    try {
      const res = await approveAction(detail.proposed_action.id, draftReply);
      setBanner(`Approved & executed (${res.side_effect_applied}). Ticket marked ${res.ticket_status}.`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Approval failed");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleReject() {
    if (!detail?.proposed_action || !rejectReason.trim()) return;
    setSubmitting(true);
    setError(null);
    setBanner(null);
    try {
      await rejectAction(detail.proposed_action.id, rejectReason.trim());
      setBanner("Proposal rejected. Ticket moved to needs_manual_review.");
      setShowRejectBox(false);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Rejection failed");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleRetriage() {
    if (!detail) return;
    setSubmitting(true);
    setError(null);
    setBanner(null);
    try {
      await retriageTicket(detail.id);
      setBanner("Ticket re-queued via transactional outbox for fresh AI triage.");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Re-triage failed");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleManualResolve() {
    if (!detail || resolutionNote.trim().length < 3) return;
    setSubmitting(true);
    setError(null);
    setBanner(null);
    try {
      await resolveTicketManually(detail.id, resolutionNote.trim());
      setBanner("Ticket resolved manually and logged to immutable audit trail.");
      setResolutionNote("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Manual resolution failed");
    } finally {
      setSubmitting(false);
    }
  }

  if (loading) {
    return (
      <div className="mx-auto max-w-7xl px-6 py-12 text-sm text-slate-400">
        Loading ticket review workspace...
      </div>
    );
  }

  if (!detail) {
    return (
      <div className="mx-auto max-w-7xl px-6 py-12">
        <Link href="/" className="inline-flex items-center gap-1.5 text-sm text-indigo-400">
          <ArrowLeft className="h-4 w-4" /> Back to queue
        </Link>
        <p className="mt-4 text-rose-300">{error || "Ticket not found"}</p>
      </div>
    );
  }

  const action = detail.proposed_action;
  const isPending = action?.approval_status === "pending";
  const wasEdited = action ? draftReply.trim() !== action.original_draft_reply.trim() : false;

  return (
    <div className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-4">
        <div className="flex items-center gap-3">
          <Link
            href="/"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-300 hover:bg-slate-800"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Queue
          </Link>
          <div>
            <h1 className="text-lg font-semibold text-white">{detail.subject}</h1>
            <div className="mt-0.5 flex items-center gap-2 text-xs text-slate-400">
              <span className="font-mono">{detail.id}</span>
              <span>·</span>
              <span>{detail.user.email}</span>
              <span>·</span>
              <span className="uppercase">{detail.user.plan_tier}</span>
            </div>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <PriorityBadge priority={detail.priority} />
          <StatusBadge status={detail.status} />
        </div>
      </div>

      {banner && (
        <div className="mb-4 flex items-center gap-2 rounded-lg border border-emerald-700 bg-emerald-950/60 p-3 text-sm text-emerald-300">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{banner}</span>
        </div>
      )}

      {error && (
        <div className="mb-4 flex items-center gap-2 rounded-lg border border-rose-700 bg-rose-950/60 p-3 text-sm text-rose-300">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Left Pane: Customer Message + Postgres Order History + Hybrid RAG Policy Chunks */}
        <div className="space-y-6 lg:col-span-6">
          <section className="rounded-xl border border-slate-800 bg-slate-900/60 p-5">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-400">
              Customer Ticket
            </h2>
            <p className="mt-3 whitespace-pre-wrap text-sm leading-relaxed text-slate-200">
              {detail.body}
            </p>
          </section>

          <section className="rounded-xl border border-slate-800 bg-slate-900/60 p-5">
            <div className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wider text-slate-400">
              <Database className="h-4 w-4 text-sky-400" />
              <span>PostgreSQL Order History</span>
            </div>
            {detail.orders.length === 0 ? (
              <p className="mt-3 text-sm text-slate-500">No orders on record.</p>
            ) : (
              <div className="mt-3 overflow-x-auto">
                <table className="min-w-full text-left text-xs">
                  <thead className="border-b border-slate-800 text-slate-400">
                    <tr>
                      <th className="py-2 pr-3">Order ID</th>
                      <th className="py-2 pr-3">Amount</th>
                      <th className="py-2 pr-3">Status</th>
                      <th className="py-2">Delivered</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {detail.orders.map((ord) => (
                      <tr key={ord.id}>
                        <td className="py-2 pr-3 font-mono text-slate-300">{ord.id.slice(0, 13)}...</td>
                        <td className="py-2 pr-3 font-medium text-white">
                          {formatINRFromPaise(ord.amount_paise)}
                        </td>
                        <td className="py-2 pr-3">
                          <span
                            className={`rounded px-2 py-0.5 font-mono ${
                              ord.status === "refunded"
                                ? "bg-amber-500/15 text-amber-300"
                                : "bg-slate-800 text-slate-200"
                            }`}
                          >
                            {ord.status}
                          </span>
                        </td>
                        <td className="py-2 text-slate-400">
                          {ord.delivered_at ? new Date(ord.delivered_at).toLocaleDateString() : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="rounded-xl border border-slate-800 bg-slate-900/60 p-5">
            <div className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wider text-slate-400">
              <FileSearch className="h-4 w-4 text-indigo-400" />
              <span>Hybrid RAG Policy Chunks (pgvector + FTS RRF)</span>
            </div>
            {detail.retrieved_chunks.length === 0 ? (
              <p className="mt-3 text-sm text-slate-500">No policy chunks retrieved yet.</p>
            ) : (
              <div className="mt-3 space-y-3">
                {detail.retrieved_chunks.map((chunk) => (
                  <div
                    key={chunk.id}
                    className="rounded-lg border border-slate-800 bg-slate-950/70 p-3.5"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-indigo-300">
                        {chunk.doc_title} · {chunk.section}
                      </span>
                      <span className="font-mono text-[11px] text-emerald-300">
                        sim={chunk.cosine_similarity.toFixed(3)} · rrf={chunk.rrf_score.toFixed(4)}
                      </span>
                    </div>
                    <p className="mt-2 text-xs leading-relaxed text-slate-300">{chunk.content}</p>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>

        {/* Right Pane: Structured AI Action + Editable Draft Reply + Approve/Reject */}
        <div className="space-y-6 lg:col-span-6">
          <section className="rounded-xl border border-slate-800 bg-slate-900/60 p-5">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wider text-slate-400">
                <Sparkles className="h-4 w-4 text-amber-400" />
                <span>AI Proposed Action</span>
              </div>
              {action && (
                <span className="font-mono text-xs text-slate-400">
                  {action.model_name} · {action.latency_ms}ms · {action.tokens_used} tok
                </span>
              )}
            </div>

            {!action ? (
              <div className="mt-4 rounded-lg border border-slate-800 bg-slate-950/60 p-4 text-sm text-slate-400">
                Ticket is currently <span className="font-mono text-white">{detail.status}</span>.
                Waiting for the LangGraph worker to generate a proposal.
              </div>
            ) : (
              <div className="mt-4 space-y-4">
                <div className="rounded-lg border border-indigo-500/30 bg-indigo-950/20 p-4">
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-sm font-semibold text-indigo-300">
                      {action.action_type}
                    </span>
                    <span className="rounded bg-slate-900 px-2 py-0.5 font-mono text-xs text-slate-300">
                      status: {action.approval_status}
                    </span>
                  </div>
                  <p className="mt-2 text-xs leading-relaxed text-slate-300">{action.reasoning}</p>
                  <pre className="mt-3 overflow-x-auto rounded bg-slate-950 p-2.5 font-mono text-xs text-sky-300">
                    {JSON.stringify(action.payload, null, 2)}
                  </pre>
                  <div className="mt-2 font-mono text-[11px] text-slate-500">
                    idempotency_key: {action.idempotency_key}
                  </div>
                </div>

                <div>
                  <div className="mb-1.5 flex items-center justify-between">
                    <label className="text-xs font-medium text-slate-300">
                      Customer Draft Reply
                    </label>
                    {wasEdited && (
                      <span className="rounded bg-amber-500/15 px-2 py-0.5 text-[11px] text-amber-300">
                        Edited by human
                      </span>
                    )}
                  </div>
                  <textarea
                    rows={6}
                    disabled={!isPending}
                    value={draftReply}
                    onChange={(e) => setDraftReply(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 p-3 text-sm text-white focus:border-indigo-500 focus:outline-none disabled:opacity-70"
                  />
                </div>

                {isPending ? (
                  <div className="space-y-3">
                    <div className="flex flex-wrap gap-3">
                      <button
                        type="button"
                        disabled={submitting}
                        onClick={handleApprove}
                        className="inline-flex flex-1 items-center justify-center gap-2 rounded-lg bg-emerald-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                      >
                        <CheckCircle2 className="h-4 w-4" />
                        {submitting ? "Executing..." : "Approve & Execute"}
                      </button>
                      <button
                        type="button"
                        disabled={submitting}
                        onClick={() => setShowRejectBox((v) => !v)}
                        className="inline-flex items-center justify-center gap-2 rounded-lg border border-rose-700/70 bg-rose-950/40 px-4 py-2.5 text-sm font-medium text-rose-300 hover:bg-rose-900/40 disabled:opacity-50"
                      >
                        <XCircle className="h-4 w-4" />
                        Reject
                      </button>
                    </div>

                    {showRejectBox && (
                      <div className="rounded-lg border border-rose-800/70 bg-slate-950 p-3">
                        <label className="mb-1 block text-xs text-rose-300">
                          Rejection Reason (logged for evals)
                        </label>
                        <input
                          type="text"
                          value={rejectReason}
                          onChange={(e) => setRejectReason(e.target.value)}
                          placeholder="e.g., Order outside 7-day policy window"
                          className="w-full rounded border border-slate-700 bg-slate-900 px-3 py-1.5 text-sm text-white"
                        />
                        <button
                          type="button"
                          disabled={submitting || rejectReason.trim().length < 3}
                          onClick={handleReject}
                          className="mt-2 rounded bg-rose-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-500 disabled:opacity-50"
                        >
                          Confirm Rejection
                        </button>
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="space-y-3">
                    <div className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs text-slate-400">
                      Decision finalized at{" "}
                      {action.decided_at ? new Date(action.decided_at).toLocaleString() : "—"}.
                      {action.rejection_reason && (
                        <div className="mt-1 text-rose-300">Reason: {action.rejection_reason}</div>
                      )}
                    </div>

                    {(detail.status === "needs_manual_review" || detail.status === "failed") && (
                      <div className="space-y-2.5 rounded-lg border border-purple-700/40 bg-purple-950/20 p-3.5">
                        <div className="text-xs font-medium text-purple-200">
                          Ticket Open for Manual Handling / Re-triage
                        </div>
                        <div className="flex flex-wrap gap-2">
                          <button
                            type="button"
                            disabled={submitting}
                            onClick={handleRetriage}
                            className="rounded-lg border border-indigo-500/50 bg-indigo-500/15 px-3 py-1.5 text-xs font-medium text-indigo-300 hover:bg-indigo-500/25 disabled:opacity-50"
                          >
                            Re-run AI Triage
                          </button>
                        </div>
                        <div className="flex gap-2">
                          <input
                            type="text"
                            value={resolutionNote}
                            onChange={(e) => setResolutionNote(e.target.value)}
                            placeholder="Manual resolution summary..."
                            className="flex-1 rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-white"
                          />
                          <button
                            type="button"
                            disabled={submitting || resolutionNote.trim().length < 3}
                            onClick={handleManualResolve}
                            className="rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                          >
                            Resolve Manually
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </section>

          <section className="rounded-xl border border-slate-800 bg-slate-900/60 p-5">
            <div className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wider text-slate-400">
              <ShieldAlert className="h-4 w-4 text-emerald-400" />
              <span>Ticket Audit Log</span>
            </div>
            <div className="mt-3 space-y-2">
              {detail.audit_logs.map((log) => (
                <div
                  key={log.id}
                  className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-medium text-indigo-300">{log.event_type}</span>
                    <span className="text-slate-500">
                      {new Date(log.created_at).toLocaleString()}
                    </span>
                  </div>
                  <div className="mt-1 text-slate-400">Actor: {log.actor_id}</div>
                </div>
              ))}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
