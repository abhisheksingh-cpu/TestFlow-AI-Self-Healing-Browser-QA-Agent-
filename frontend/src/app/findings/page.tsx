"use client";

import { useCallback, useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import { ApiError, fetchQualityInsights } from "@/lib/api";
import type { QualityInsights } from "@/lib/types";

function dateLabel(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Unknown time" : date.toLocaleString();
}

function rate(value: number | null): string {
  return value === null ? "—" : `${Math.round(value * 100)}%`;
}

export default function FindingsPage() {
  const [data, setData] = useState<QualityInsights | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setData(await fetchQualityInsights());
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "Could not load quality signals.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const flaky = data?.tests.filter((test) => test.flaky) ?? [];
  const failures = data?.recent_failures ?? [];

  return (
    <AppShell active="Findings">
      <main className="tf-mo-empty-page tf-findings-page">
        <header className="tf-mo-page-header">
          <div><h1>Findings</h1><p>Quality signals detected across your browser sessions.</p></div>
          <button className="tf-findings-refresh" type="button" onClick={() => void refresh()} disabled={loading}>
            {loading ? "Refreshing…" : "↻ Refresh"}
          </button>
        </header>

        {error && <div className="tf-findings-error" role="alert">{error} <button type="button" onClick={() => void refresh()}>Retry</button></div>}

        {loading && !data ? <div className="tf-findings-loading">Analyzing recent session history…</div> : data ? (
          <>
            <section className="tf-findings-metrics" aria-label="Quality overview">
              <article><span>Analyzed sessions</span><strong>{data.analyzed_runs}</strong><small>{data.completed_runs} completed</small></article>
              <article><span>Flaky tests</span><strong>{data.flaky_tests}</strong><small>Repeated tests with inconsistent outcomes</small></article>
              <article><span>Repeated tests</span><strong>{data.repeated_tests}</strong><small>Same URL and goal seen more than once</small></article>
            </section>

            <section className="tf-findings-section">
              <div className="tf-findings-section-head"><div><h2>Flaky test signals</h2><p>Repeated test histories with inconsistent results. These are signals for investigation, not confirmed defects.</p></div><span>{flaky.length}</span></div>
              {flaky.length ? <div className="tf-findings-list">
                {flaky.map((test) => <article className="tf-findings-row" key={test.key}>
                  <div className="tf-findings-status" aria-hidden="true">◌</div>
                  <div className="tf-findings-main"><strong>{test.goal}</strong><a href={test.url} target="_blank" rel="noreferrer">{test.url}</a><small>{test.total_runs} runs · latest {dateLabel(test.latest_at)}</small></div>
                  <div className="tf-findings-rate"><strong>{rate(test.pass_rate)}</strong><small>pass rate</small></div>
                  <a className="tf-findings-open" href="/runs/">Sessions ↗</a>
                </article>)}
              </div> : <div className="tf-findings-empty"><strong>No flaky test signals detected</strong><p>Run the same test more than once to start detecting inconsistent outcomes.</p></div>}
            </section>

            <section className="tf-findings-section">
              <div className="tf-findings-section-head"><div><h2>Recent failed sessions</h2><p>Failures and errors from the latest analyzed runs. A failed session is not automatically a verified product bug.</p></div><span>{failures.length}</span></div>
              {failures.length ? <div className="tf-findings-list">
                {failures.map((run) => <article className="tf-findings-row" key={run.id}>
                  <div className="tf-findings-status failed" aria-hidden="true">!</div>
                  <div className="tf-findings-main"><strong>{run.goal}</strong><a href={run.url} target="_blank" rel="noreferrer">{run.url}</a><small>{run.status} · {dateLabel(run.created_at)}</small>{run.summary && <p>{run.summary}</p>}</div>
                  <a className="tf-findings-open" href={`/runs/?id=${encodeURIComponent(run.id)}`}>View session ↗</a>
                </article>)}
              </div> : <div className="tf-findings-empty"><strong>No recent failed sessions</strong><p>When a run fails, its session and evidence will be available here.</p></div>}
            </section>
            {data.note && <p className="tf-findings-note">{data.note}</p>}
          </>
        ) : !error ? <div className="tf-findings-empty">No quality data is available yet.</div> : null}
      </main>
    </AppShell>
  );
}
