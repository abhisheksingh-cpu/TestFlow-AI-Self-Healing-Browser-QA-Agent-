"use client";

import { useMemo, useState } from "react";
import { formatSeconds, timeAgo } from "@/lib/format";
import type { RunStatus, RunSummary } from "@/lib/types";
import ErrorBanner from "./ErrorBanner";
import StatusBadge from "./StatusBadge";

interface Props {
  runs: RunSummary[];
  loading: boolean;
  error: string | null;
  selected: string | null;
  onSelect: (runId: string) => void;
  onRetry: () => void;
}

type Filter = "all" | RunStatus;

const FILTERS: { label: string; value: Filter }[] = [
  { label: "All", value: "all" },
  { label: "Passed", value: "passed" },
  { label: "Failed", value: "failed" },
  { label: "Other", value: "error" },
];

export default function RecentRuns({ runs, loading, error, selected, onSelect, onRetry }: Props) {
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const counts = useMemo(() => ({
    passed: runs.filter((run) => run.status === "passed").length,
    failed: runs.filter((run) => run.status === "failed" || run.status === "error").length,
  }), [runs]);
  const filtered = useMemo(() => runs.filter((run) => {
    const matchesFilter = filter === "all"
      || (filter === "error" ? run.status === "error" || run.status === "cancelled" : run.status === filter);
    const term = query.trim().toLowerCase();
    return matchesFilter && (!term || [run.goal, run.url, run.summary ?? ""].some((value) => value.toLowerCase().includes(term)));
  }), [runs, filter, query]);

  return (
    <section aria-labelledby="recent-title" className="panel-card overflow-hidden">
      <div className="border-b border-slate-100 px-5 py-4">
        <div className="flex items-center justify-between gap-3">
          <div>
            <p className="eyebrow">RUN ACTIVITY</p>
            <h2 id="recent-title" className="mt-1 text-lg font-semibold tracking-tight text-slate-950">Execution history</h2>
          </div>
          <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-semibold tabular-nums text-slate-600">{runs.length} runs</span>
        </div>
        <div className="mt-4 grid grid-cols-2 gap-2">
          <div className="rounded-xl bg-emerald-50 px-3 py-2">
            <p className="text-[11px] font-medium uppercase tracking-wide text-emerald-700">Passed</p>
            <p className="mt-0.5 text-xl font-semibold tabular-nums text-emerald-950">{counts.passed}</p>
          </div>
          <div className="rounded-xl bg-rose-50 px-3 py-2">
            <p className="text-[11px] font-medium uppercase tracking-wide text-rose-700">Failed / errors</p>
            <p className="mt-0.5 text-xl font-semibold tabular-nums text-rose-950">{counts.failed}</p>
          </div>
        </div>
        <label htmlFor="history-search" className="sr-only">Search execution history</label>
        <input id="history-search" value={query} onChange={(event) => setQuery(event.target.value)}
          placeholder="Search goal or website..." className="field-control mt-4" />
        <div className="mt-3 flex flex-wrap gap-1.5" aria-label="Filter runs">
          {FILTERS.map((item) => (
            <button key={item.value} type="button" aria-pressed={filter === item.value}
              onClick={() => setFilter(item.value)}
              className={`rounded-full px-3 py-1.5 text-xs font-semibold transition ${filter === item.value ? "bg-slate-900 text-white shadow-sm" : "bg-slate-100 text-slate-600 hover:bg-slate-200"}`}>
              {item.label}
            </button>
          ))}
        </div>
      </div>

      {error && <div className="p-4"><ErrorBanner message={error} onRetry={onRetry} /></div>}
      {loading && !error && (
        <div aria-busy="true" className="space-y-2 p-4">
          {[0, 1, 2].map((n) => <div key={n} className="h-16 animate-pulse rounded-xl bg-slate-100" />)}
        </div>
      )}
      {!loading && !error && runs.length === 0 && (
        <div className="px-5 py-9 text-center">
          <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-2xl bg-slate-100 text-slate-500">↗</div>
          <p className="mt-3 text-sm font-semibold text-slate-800">No executions yet</p>
          <p className="mt-1 text-xs leading-5 text-slate-500">Your test runs will appear here with their results and evidence.</p>
        </div>
      )}
      {!loading && !error && runs.length > 0 && filtered.length === 0 && (
        <p className="px-5 py-8 text-center text-sm text-slate-500">No runs match this search.</p>
      )}
      {!loading && !error && filtered.length > 0 && (
        <ul className="max-h-[620px] space-y-1 overflow-y-auto p-2">
          {filtered.map((run) => (
            <li key={run.id}>
              <button type="button" aria-pressed={run.id === selected} onClick={() => onSelect(run.id)}
                className={`history-row ${run.id === selected ? "history-row-active" : ""}`}>
                <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${run.status === "passed" ? "bg-emerald-500" : run.status === "failed" || run.status === "error" ? "bg-rose-500" : "bg-slate-300"}`} />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-semibold text-slate-800">{run.goal}</span>
                  <span className="mt-1 block truncate text-xs text-slate-500">{run.url}</span>
                  <span className="mt-1.5 flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
                    <span>{timeAgo(run.created_at)}</span>
                    {run.duration_seconds != null && <span>· {formatSeconds(run.duration_seconds)}</span>}
                  </span>
                  {run.summary && <span className="mt-1 block line-clamp-2 text-xs leading-5 text-slate-500">{run.summary}</span>}
                </span>
                <span className="shrink-0"><StatusBadge status={run.status} /></span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="border-t border-slate-100 px-5 py-3 text-[11px] text-slate-400">
        Showing up to {runs.length} most recent runs · Select a run to inspect its steps and evidence
      </div>
    </section>
  );
}
