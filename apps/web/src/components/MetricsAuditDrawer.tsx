"use client";

import { useEffect, useState } from "react";
import { Activity, BarChart3, Clock, ShieldCheck, X } from "lucide-react";
import { fetchMetrics } from "@/lib/api";
import type { MetricsResponse } from "@/lib/types";

interface Props {
  open: boolean;
  onClose: () => void;
}

export function MetricsAuditDrawer({ open, onClose }: Props) {
  const [metrics, setMetrics] = useState<MetricsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!open) return;
    let active = true;
    setLoading(true);
    setError(null);
    fetchMetrics()
      .then((data) => {
        if (active) setMetrics(data);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Failed to load metrics");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [open]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/60 backdrop-blur-sm">
      <div className="flex h-full w-full max-w-xl flex-col border-l border-slate-800 bg-slate-950 shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-800 px-6 py-4">
          <div className="flex items-center gap-2.5">
            <BarChart3 className="h-5 w-5 text-indigo-400" />
            <h2 className="text-lg font-semibold text-white">Metrics &amp; Immutable Audit Log</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 space-y-6 overflow-y-auto p-6">
          {loading && <p className="text-sm text-slate-400">Loading telemetry...</p>}
          {error && (
            <div className="rounded-lg border border-rose-800 bg-rose-950/50 p-3 text-sm text-rose-300">
              {error}
            </div>
          )}

          {metrics && (
            <>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                <StatCard label="Total Tickets" value={String(metrics.total_tickets)} />
                <StatCard label="Awaiting Approval" value={String(metrics.awaiting_approval)} accent="amber" />
                <StatCard label="Resolved" value={String(metrics.resolved)} accent="emerald" />
                <StatCard label="Avg AI Latency" value={`${metrics.avg_latency_ms} ms`} />
                <StatCard label="Total Tokens" value={metrics.total_tokens_used.toLocaleString()} />
                <StatCard
                  label="Approval / Edit Rate"
                  value={`${metrics.approval_rate}% / ${metrics.human_edit_rate}%`}
                />
              </div>

              <div>
                <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-200">
                  <ShieldCheck className="h-4 w-4 text-emerald-400" />
                  <span>Recent Audit Events (Append-Only PostgreSQL)</span>
                </div>
                <div className="space-y-2.5">
                  {metrics.recent_audit_logs.length === 0 ? (
                    <p className="text-sm text-slate-500">No audit events recorded yet.</p>
                  ) : (
                    metrics.recent_audit_logs.map((log) => (
                      <div
                        key={log.id}
                        className="rounded-lg border border-slate-800 bg-slate-900/70 p-3 text-xs"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="inline-flex items-center gap-1.5 font-mono font-medium text-indigo-300">
                            <Activity className="h-3.5 w-3.5" />
                            {log.event_type}
                          </span>
                          <span className="inline-flex items-center gap-1 text-slate-400">
                            <Clock className="h-3 w-3" />
                            {new Date(log.created_at).toLocaleString()}
                          </span>
                        </div>
                        <div className="mt-1.5 text-slate-400">
                          Actor: <span className="text-slate-200">{log.actor_id}</span> · Ticket:{" "}
                          <span className="font-mono text-slate-300">{log.ticket_id.slice(0, 8)}</span>
                        </div>
                        <div className="mt-2 grid grid-cols-2 gap-2 font-mono text-[11px]">
                          <div className="rounded bg-slate-950 p-2 text-slate-400">
                            <div className="mb-1 text-[10px] uppercase text-slate-500">Before</div>
                            <pre className="whitespace-pre-wrap break-all">
                              {JSON.stringify(log.before_state, null, 2)}
                            </pre>
                          </div>
                          <div className="rounded bg-slate-950 p-2 text-emerald-300/90">
                            <div className="mb-1 text-[10px] uppercase text-slate-500">After</div>
                            <pre className="whitespace-pre-wrap break-all">
                              {JSON.stringify(log.after_state, null, 2)}
                            </pre>
                          </div>
                        </div>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function StatCard({
  label,
  value,
  accent,
}: {
  label: string;
  value: string;
  accent?: "amber" | "emerald";
}) {
  const valueColor =
    accent === "amber"
      ? "text-amber-300"
      : accent === "emerald"
        ? "text-emerald-300"
        : "text-white";
  return (
    <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-3">
      <div className="text-xs text-slate-400">{label}</div>
      <div className={`mt-1 text-lg font-semibold ${valueColor}`}>{value}</div>
    </div>
  );
}
