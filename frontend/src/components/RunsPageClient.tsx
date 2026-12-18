"use client";

import { Suspense, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import AppShell from "@/components/AppShell";
import RunWorkspace from "@/components/RunWorkspace";
import StatusBadge from "@/components/StatusBadge";
import { useRuns } from "@/hooks/useRuns";
import { useRunStream } from "@/hooks/useRunStream";
import { timeAgo } from "@/lib/format";

function SessionsContent() {
  const searchParams = useSearchParams();
  const [selected, setSelected] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [view, setView] = useState<"all" | "active" | "completed">("all");
  const { runs, loading, error, refresh } = useRuns();
  const state = useRunStream(selected, refresh);

  useEffect(() => {
    const runId = searchParams.get("id");
    if (runId) setSelected(runId);
  }, [searchParams]);

  const filtered = useMemo(() => runs.filter((run) => {
    const matchesQuery = !query.trim() || [run.goal, run.url, run.status].some((value) => value.toLowerCase().includes(query.toLowerCase()));
    const active = ["queued", "running", "needs_approval"].includes(run.status);
    return matchesQuery && (view === "all" || (view === "active" ? active : !active));
  }), [runs, query, view]);

  return <AppShell active="Runs">
    <main className="tf-mo-sessions-page">
      <header className="tf-mo-page-header"><h1>Sessions</h1></header>
      <div className="tf-mo-session-toolbar">
        <input aria-label="Search sessions" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="⌕  Search sessions..." />
        <label>View <select value={view} onChange={(event) => setView(event.target.value as typeof view)}><option value="all">All</option><option value="active">Active</option><option value="completed">Completed</option></select></label>
        <button type="button" onClick={() => void refresh()} disabled={loading}>↻</button>
      </div>
      {error && <p className="tf-mo-inline-error" role="alert">{error}</p>}
      {loading && <p className="tf-mo-muted">Loading sessions…</p>}
      {!loading && !error && filtered.length === 0 && <div className="tf-mo-sessions-empty">{runs.length ? "No sessions match this search." : "No sessions yet. Start a new browser session."}</div>}
      <div className="tf-mo-session-rows">
        {filtered.map((run) => <button type="button" key={run.id} className={selected === run.id ? "tf-mo-session-row selected" : "tf-mo-session-row"} onClick={() => setSelected(run.id)}>
          <span className="tf-mo-session-status" aria-hidden="true">◌</span>
          <span className="tf-mo-session-description"><b>{run.goal}</b><small>{run.url}</small></span>
          <span className="tf-mo-session-kind">◎ Web</span>
          <span className="tf-mo-session-time">{timeAgo(run.created_at)}</span>
          <StatusBadge status={run.status} />
        </button>)}
      </div>
      {selected && <section className="tf-mo-selected-run">
        <div className="tf-mo-selected-run-heading"><h2>Session details</h2><button type="button" onClick={() => setSelected(null)}>Close</button></div>
        <RunWorkspace state={state} />
        {state.connection === "closed" && !state.status && <p role="alert" className="tf-mo-inline-error">TestFlow could not load the saved event history for this session.</p>}
      </section>}
    </main>
  </AppShell>;
}

export default function RunsPageClient() {
  return <Suspense fallback={<div className="tf-mo-muted">Loading sessions…</div>}><SessionsContent /></Suspense>;
}
