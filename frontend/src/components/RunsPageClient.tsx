"use client";

import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import AppShell from "@/components/AppShell";
import RunView from "@/components/RunView";
import StatusBadge from "@/components/StatusBadge";
import { useRuns } from "@/hooks/useRuns";
import { useRunStream } from "@/hooks/useRunStream";
import { timeAgo } from "@/lib/format";

export default function RunsPageClient() {
  const searchParams = useSearchParams();
  const [selected, setSelected] = useState<string | null>(null);
  const { runs, loading, error, refresh } = useRuns();
  const state = useRunStream(selected, refresh);

  useEffect(() => {
    const runId = searchParams.get("id");
    if (runId) setSelected(runId);
  }, [searchParams]);

  return (
    <AppShell active="Runs">
      <main className="tf-section-page">
        <header className="tf-section-header">
          <p className="tf-section-eyebrow">EXECUTION HISTORY</p>
          <h1>Runs</h1>
          <p>Open a run to inspect its actual browser steps, screenshots, and final backend status.</p>
          <a className="tf-section-action" href="/">Start a new test <span aria-hidden="true">→</span></a>
        </header>

        {error && <p role="alert" className="tf-section-note">{error}</p>}
        {loading && <p role="status">Loading run history…</p>}
        {!loading && !error && runs.length === 0 && (
          <p className="tf-section-note">No runs yet. Start a test from Home and it will appear here.</p>
        )}

        {runs.length > 0 && (
          <section aria-label="Run history" className="tf-section-grid">
            {runs.map((run) => (
              <button
                type="button"
                key={run.id}
                onClick={() => setSelected(run.id)}
                aria-pressed={selected === run.id}
                className="tf-section-card text-left"
              >
                <span className="flex items-center justify-between gap-3">
                  <strong>{run.goal}</strong>
                  <StatusBadge status={run.status} />
                </span>
                <span className="mt-2 block break-all text-sm">{run.url}</span>
                <span className="mt-2 block text-xs">{timeAgo(run.created_at)} · {run.id.slice(0, 8)}</span>
              </button>
            ))}
          </section>
        )}

        {selected && (
          <section className="mt-6" aria-label="Selected run details">
            <div className="mb-3 flex items-center justify-between gap-3">
              <h2 className="text-lg font-semibold">Run details</h2>
              <button type="button" onClick={() => setSelected(null)} className="underline">Close details</button>
            </div>
            <RunView state={state} />
            {state.connection === "closed" && !state.status && (
              <p role="alert" className="mt-3 text-sm">
                TestFlow could not load the saved event history for this run. Refresh the page or select another run.
              </p>
            )}
          </section>
        )}
      </main>
    </AppShell>
  );
}
