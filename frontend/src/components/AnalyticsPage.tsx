"use client";

import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import { fetchQualityInsights, listRuns } from "@/lib/api";
import type { QualityInsights, RunSummary } from "@/lib/types";

export default function AnalyticsPage() {
  const [data, setData] = useState<QualityInsights | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  async function load() {
    setLoading(true); setError("");
    try {
      const [insights, history] = await Promise.all([fetchQualityInsights(), listRuns()]);
      setData(insights); setRuns(history);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not load analytics."); }
    finally { setLoading(false); }
  }
  useEffect(() => { void load(); }, []);
  const finished = runs.filter((r) => ["passed","failed","error","inconclusive","cancelled"].includes(r.status));
  const failures = runs.filter((r) => ["failed","error"].includes(r.status));
  const avgDuration = finished.length ? finished.reduce((n,r) => n + (r.duration_seconds ?? 0),0) / finished.length : 0;
  const passRate = finished.length ? Math.round(finished.filter((r) => r.status === "passed").length / finished.length * 100) : 0;
  return <AppShell active="Analytics"><main className="tf-product-page">
    <header className="tf-product-header"><div><p className="tf-product-eyebrow">QUALITY INTELLIGENCE</p><h1>Analytics</h1><p>Health, failures and performance from real TestFlow executions.</p></div><button onClick={() => void load()} disabled={loading}>{loading ? "Refreshing…" : "Refresh data"}</button></header>
    {error && <p className="tf-inline-error" role="alert">{error}</p>}
    {loading && !data ? <div className="tf-centered-loader"><span className="tf-spinner"/>Loading analytics…</div> : <>
      <section className="tf-analytics-tabs"><a href="#health">Health</a><a href="#failures">Failures</a><a href="#performance">Performance</a></section>
      <section id="health" className="tf-product-section"><h2>Health</h2><div className="tf-metric-grid">
        <Metric label="Runs analyzed" value={data?.analyzed_runs ?? runs.length}/><Metric label="Pass rate" value={`${passRate}%`}/><Metric label="Flaky tests" value={data?.flaky_tests ?? 0}/><Metric label="Inconclusive" value={runs.filter(r=>r.status==="inconclusive").length}/>
      </div></section>
      <section id="failures" className="tf-product-section"><h2>Failures</h2><div className="tf-metric-grid"><Metric label="Failed / error" value={failures.length}/><Metric label="Repeated tests" value={data?.repeated_tests ?? 0}/></div>
        {failures.length ? <div className="tf-data-list">{failures.slice(0,20).map(r=><article key={r.id}><b>{r.goal}</b><span className="tf-status-error">{r.status}</span><small>{r.url} · {r.summary || "No failure summary was recorded."}</small></article>)}</div> : <p className="tf-muted">No failed runs in the available history.</p>}
      </section>
      <section id="performance" className="tf-product-section"><h2>Performance</h2><div className="tf-metric-grid"><Metric label="Average run duration" value={`${avgDuration.toFixed(1)}s`}/><Metric label="Completed runs" value={finished.length}/></div>
        <div className="tf-data-list">{runs.slice(0,15).map(r=><article key={r.id}><b>{r.goal}</b><span>{r.duration_seconds == null ? "—" : `${r.duration_seconds.toFixed(1)}s`}</span><small>{r.url} · {r.status}</small></article>)}</div>
      </section>
      <p className="tf-muted">{data?.note || "Metrics reflect only runs retained by this workspace."}</p>
    </>}
  </main></AppShell>;
}
function Metric({label,value}:{label:string;value:string|number}) { return <article className="tf-metric"><span>{label}</span><strong>{value}</strong></article>; }
