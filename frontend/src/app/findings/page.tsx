"use client";

import { useCallback, useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import { ApiError, createRunReproduction, fetchQualityInsights, fetchRunReproductions } from "@/lib/api";
import type { QualityInsights, ReproductionHistoryItem } from "@/lib/types";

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
  const [reproducing, setReproducing] = useState<string | null>(null);
  const [reproductionError, setReproductionError] = useState("");
  const [reproductionHistory, setReproductionHistory] = useState<Record<string, ReproductionHistoryItem[]>>({});

  const refresh = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const nextData = await fetchQualityInsights();
      setData(nextData);
      const sourceIds = Array.from(new Set([
        ...nextData.recent_failures.map((run) => run.id),
        ...nextData.tests.map((test) => test.reproduction_source_run_id).filter((id): id is string => Boolean(id)),
      ]));
      const histories = await Promise.all(sourceIds.map(async (id) => {
        try { return [id, (await fetchRunReproductions(id)).reproductions] as const; }
        catch { return [id, []] as const; }
      }));
      setReproductionHistory(Object.fromEntries(histories));
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "Could not load quality signals.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const reproduce = async (key: string, sourceRunId: string) => {
    setReproducing(key);
    setReproductionError("");
    try {
      const created = await createRunReproduction(sourceRunId);
      window.location.assign(`/runs/?id=${encodeURIComponent(created.reproduction_run_id)}`);
    } catch (cause) {
      setReproductionError(cause instanceof ApiError ? cause.message : "Could not start an independent reproduction run.");
      setReproducing(null);
    }
  };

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
        {reproductionError && <div className="tf-findings-error" role="alert">{reproductionError}</div>}

        {loading && !data ? <div className="tf-findings-loading">Analyzing recent session history…</div> : data ? (
          <>
            <section className="tf-findings-metrics" aria-label="Quality overview">
              <article><span>Analyzed sessions</span><strong>{data.analyzed_runs}</strong><small>{data.completed_runs} completed</small></article>
              <article><span>Flaky tests</span><strong>{data.flaky_tests}</strong><small>Repeated tests with inconsistent outcomes</small></article>
              <article><span>Repeated tests</span><strong>{data.repeated_tests}</strong><small>Same URL and goal seen more than once</small></article>
            </section>

            <section className="tf-findings-section">
              <div className="tf-findings-section-head"><div><h2>Flaky test signals</h2><p>Repeated test histories with inconsistent results. Launch a fresh browser session to check whether the failure repeats; a single reproduction is not proof of a product defect.</p></div><span>{flaky.length}</span></div>
              {flaky.length ? <div className="tf-findings-list">
                {flaky.map((test) => <article className="tf-findings-row" key={test.key}>
                  <div className="tf-findings-status" aria-hidden="true">◌</div>
                  <div className="tf-findings-main"><strong>{test.goal}</strong><a href={test.url} target="_blank" rel="noreferrer">{test.url}</a><small>{test.total_runs} runs · latest {dateLabel(test.latest_at)}</small>{test.reproduction_source_run_id && (reproductionHistory[test.reproduction_source_run_id] ?? []).length > 0 && <p>{reproductionHistory[test.reproduction_source_run_id].length} independent reproduction(s) · latest: {reproductionHistory[test.reproduction_source_run_id][0].verdict.replaceAll("_", " ")}</p>}</div>
                  <div className="tf-findings-rate"><strong>{rate(test.pass_rate)}</strong><small>pass rate</small></div>
                  <button className="tf-findings-open" type="button" disabled={reproducing === `flaky:${test.key}`} disabled={!test.reproduction_source_run_id} onClick={() => test.reproduction_source_run_id && void reproduce(`flaky:${test.key}`, test.reproduction_source_run_id)}>{reproducing === `flaky:${test.key}` ? "Starting…" : "Reproduce independently"}</button>
                </article>)}
              </div> : <div className="tf-findings-empty"><strong>No flaky test signals detected</strong><p>Run the same test more than once to start detecting inconsistent outcomes.</p></div>}
            </section>

            <section className="tf-findings-section">
              <div className="tf-findings-section-head"><div><h2>Recent failed sessions</h2><p>Failures and errors from the latest analyzed runs. Reproduction starts a new isolated run with the same URL and goal, without reusing prior browser state or credentials.</p></div><span>{failures.length}</span></div>
              {failures.length ? <div className="tf-findings-list">
                {failures.map((run) => <article className="tf-findings-row" key={run.id}>
                  <div className="tf-findings-status failed" aria-hidden="true">!</div>
                  <div className="tf-findings-main"><strong>{run.goal}</strong><a href={run.url} target="_blank" rel="noreferrer">{run.url}</a><small>{run.status} · {dateLabel(run.created_at)}</small>{run.summary && <p>{run.summary}</p>}{(reproductionHistory[run.id] ?? []).length > 0 && <p>{reproductionHistory[run.id].length} reproduction(s) · latest: {reproductionHistory[run.id][0].verdict.replaceAll("_", " ")}</p>}</div>
                  <div className="tf-findings-actions"><a className="tf-findings-open" href={`/runs/?id=${encodeURIComponent(run.id)}`}>View session ↗</a><button className="tf-findings-open" type="button" disabled={reproducing === run.id} onClick={() => void reproduce(run.id, run.id)}>{reproducing === run.id ? "Starting…" : "Reproduce independently"}</button></div>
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
