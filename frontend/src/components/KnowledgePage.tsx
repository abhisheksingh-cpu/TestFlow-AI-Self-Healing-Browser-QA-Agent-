"use client";

import { useEffect, useMemo, useState } from "react";
import AppShell from "@/components/AppShell";
import { fetchQualityInsights, listRuns } from "@/lib/api";
import type { QualityInsights, RunSummary } from "@/lib/types";

const dateLabel = (value: string) => new Date(value).toLocaleString();
const statusLabel = (status: string) => status.replaceAll("_", " ");

export default function KnowledgePage() {
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [insights, setInsights] = useState<QualityInsights | null>(null);
  const [selectedRunId, setSelectedRunId] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  async function load() {
    setLoading(true);
    setError("");
    try {
      const [history, quality] = await Promise.all([listRuns(), fetchQualityInsights()]);
      setRuns(history);
      setSelectedRunId((current) => history.some((run) => run.id === current) ? current : history[0]?.id ?? "");
      setInsights(quality);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not generate knowledge from run history.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void load(); }, []);

  const selectedRun = runs.find((run) => run.id === selectedRunId) ?? runs[0] ?? null;
  const markdown = useMemo(() => {
    const lines = [
      "# TestFlow Knowledge Base", "",
      `Generated: ${new Date().toISOString()}`, "",
      "## Workspace summary",
      `- Runs analyzed: ${insights?.analyzed_runs ?? runs.length}`,
      `- Flaky tests: ${insights?.flaky_tests ?? 0}`,
      `- Repeated tests: ${insights?.repeated_tests ?? 0}`, "",
      "## Repeated test signals",
      ...(insights?.tests ?? []).map((test) => `- **${test.goal}** (${test.url}): ${test.pass_rate ?? "unknown"}% pass rate, ${test.failed} failed, ${test.inconclusive} inconclusive, flaky: ${test.flaky}.`),
      "", "## Knowledge by test run",
      ...runs.map((run) => [
        `- **${run.goal}** — ${run.status.toUpperCase()}`,
        `  - URL: ${run.url}`,
        `  - Run: ${run.id} · ${dateLabel(run.created_at)}`,
        `  - Recorded result: ${run.summary || "No run summary was recorded."}`,
      ].join("\n")),
      "", "## Limitations",
      "- Run-derived knowledge reflects only goals, URLs, statuses and summaries stored by TestFlow.",
      "- It does not infer undocumented application behavior or invent root causes.",
      "- Repeated-test signals are based on retained run history.", "",
    ];
    return lines.join("\n");
  }, [runs, insights]);

  function download() {
    const blob = new Blob([markdown], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "testflow-knowledge.md";
    anchor.click();
    URL.revokeObjectURL(url);
  }

  return (
    <AppShell active="Knowledge">
      <main className="tf-product-page tf-knowledge-page">
        <header className="tf-product-header">
          <div>
            <p className="tf-product-eyebrow">GENERATED TEST KNOWLEDGE</p>
            <h1>Knowledge</h1>
            <p>Explore reusable signals and run-by-run knowledge captured from actual tests.</p>
          </div>
          <div className="tf-header-actions">
            <button onClick={() => void load()} disabled={loading}>Refresh</button>
            <button onClick={download} disabled={loading || runs.length === 0}>Download knowledge.md</button>
          </div>
        </header>

        {error && <p className="tf-inline-error" role="alert">{error}</p>}
        {loading ? <div className="tf-centered-loader"><span className="tf-spinner" />Generating knowledge…</div> : <>
          <div className="tf-metric-grid">
            <article className="tf-metric"><span>Runs used</span><strong>{runs.length}</strong></article>
            <article className="tf-metric"><span>Repeated signals</span><strong>{insights?.repeated_tests ?? 0}</strong></article>
            <article className="tf-metric"><span>Flaky tests</span><strong>{insights?.flaky_tests ?? 0}</strong></article>
          </div>

          <section className="tf-product-section tf-knowledge-run-section">
            <div className="tf-knowledge-section-heading">
              <div><h2>Knowledge from individual tests</h2><p>Select a test run to inspect exactly what TestFlow recorded.</p></div>
              <label className="tf-knowledge-run-picker">
                <span>Test run</span>
                <select aria-label="Choose a test run" value={selectedRun?.id ?? ""} onChange={(event) => setSelectedRunId(event.target.value)} disabled={!runs.length}>
                  {!runs.length && <option value="">No test runs available</option>}
                  {runs.map((run) => <option key={run.id} value={run.id}>{run.goal} · {statusLabel(run.status)} · {dateLabel(run.created_at)}</option>)}
                </select>
              </label>
            </div>

            {selectedRun ? <article className="tf-knowledge-source-card">
              <div className="tf-knowledge-source-top">
                <div><span className="tf-knowledge-source-label">SOURCE TEST</span><h3>{selectedRun.goal}</h3></div>
                <span className={`tf-knowledge-status tf-knowledge-status-${selectedRun.status}`}>{statusLabel(selectedRun.status)}</span>
              </div>
              <dl className="tf-knowledge-source-meta">
                <div><dt>Target URL</dt><dd><a href={selectedRun.url} target="_blank" rel="noreferrer">{selectedRun.url}</a></dd></div>
                <div><dt>Executed</dt><dd>{dateLabel(selectedRun.created_at)}</dd></div>
                <div><dt>Duration</dt><dd>{selectedRun.duration_seconds == null ? "Not recorded" : `${selectedRun.duration_seconds.toFixed(1)} seconds`}</dd></div>
                <div><dt>Run ID</dt><dd className="tf-knowledge-run-id">{selectedRun.id}</dd></div>
              </dl>
              <div className="tf-knowledge-recorded-result"><b>Recorded result</b><p>{selectedRun.summary || "No run summary was recorded for this test. The goal, target URL and execution status are available as source context."}</p></div>
              <a className="tf-knowledge-open-run" href={`/runs/?id=${encodeURIComponent(selectedRun.id)}`}>Open test run <span aria-hidden="true">→</span></a>
            </article> : <p className="tf-muted">Run a test to start building knowledge from individual executions.</p>}
          </section>

          <section className="tf-product-section">
            <h2>Learned test signals</h2>
            {insights?.tests.length ? insights.tests.map((test) => <article className="tf-knowledge-card" key={test.key}>
              <b>{test.goal}</b><small>{test.url}</small>
              <p>{test.total_runs} runs · {test.passed} passed · {test.failed + test.errors} failed/errors · {test.inconclusive} inconclusive</p>
              <span>{test.flaky ? "Potentially flaky" : "No flakiness detected in available history"}</span>
            </article>) : <p className="tf-muted">Run the same test more than once to build reusable stability knowledge.</p>}
          </section>

          <section className="tf-product-section">
            <h2>Generated report preview</h2>
            <pre className="tf-knowledge-preview">{markdown}</pre>
          </section>
        </>}
      </main>
    </AppShell>
  );
}
