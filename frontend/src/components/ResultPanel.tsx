"use client";

import { useState } from "react";
import { ApiError, fetchReport, fetchScript } from "@/lib/api";
import { formatCount, formatSeconds, isActive, slug } from "@/lib/format";
import type { RunState } from "@/lib/runState";
import ErrorBanner from "./ErrorBanner";
import ReportViewer from "./ReportViewer";
import StatusBadge from "./StatusBadge";

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg bg-gray-100 px-3 py-2">
      <dt className="text-xs text-gray-700">{label}</dt>
      <dd className="text-lg font-bold">{value}</dd>
    </div>
  );
}

const VERDICT: Record<string, string> = {
  passed: "The agent completed the goal.",
  failed: "The agent could not complete the goal. This does not prove the site is broken.",
  error: "The run hit a technical problem. This is not a verdict on the site.",
  cancelled: "The run was cancelled before it finished.",
};

/** A 404 here means the backend has no script/report endpoints yet (it is the Week 1 backend). */
function exportError(err: unknown): string {
  if (err instanceof ApiError && err.status === 404) return "This export needs the Week 2 backend, which is not running.";
  return err instanceof Error ? err.message : "Something went wrong";
}

export default function ResultPanel({ state }: { state: RunState }) {
  const [report, setReport] = useState<string | null>(null);
  const [exportMessage, setExportMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const { outcome, runId } = state;
  if (!runId) return null;

  if (!outcome || isActive(state.status)) {
    return (
      <section className="rounded-xl border border-gray-200 bg-white p-5">
        <h2 className="text-base font-semibold">Result</h2>
        <p className="mt-1 text-sm text-gray-700">The result, the test script and the report appear when the run finishes.</p>
      </section>
    );
  }

  async function downloadScript() {
    setBusy(true);
    setExportMessage(null);
    try {
      const text = await fetchScript(runId as string);
      const link = document.createElement("a");
      const blobUrl = URL.createObjectURL(new Blob([text], { type: "text/x-python" }));
      link.href = blobUrl;
      link.download = `test_${slug(state.goal)}.py`;
      link.click();
      URL.revokeObjectURL(blobUrl);
    } catch (err) {
      setExportMessage(exportError(err));
    } finally {
      setBusy(false);
    }
  }

  async function toggleReport() {
    if (report !== null) return setReport(null);
    setBusy(true);
    setExportMessage(null);
    try {
      setReport(await fetchReport(runId as string));
    } catch (err) {
      setExportMessage(exportError(err));
    } finally {
      setBusy(false);
    }
  }

  const button =
    "rounded-lg px-3 py-2 text-sm font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-600 focus-visible:ring-offset-2 disabled:opacity-60";

  return (
    <section aria-labelledby="result-title" className="rounded-xl border border-gray-200 bg-white p-5">
      <div className="flex items-center justify-between gap-2">
        <h2 id="result-title" className="text-base font-semibold">Result</h2>
        <StatusBadge status={outcome.status} hasBug={outcome.bug !== null} />
      </div>
      <p className="mt-1 text-sm text-gray-800">{VERDICT[outcome.status] ?? ""}</p>
      {outcome.summary && <p className="mt-2 text-sm text-gray-700">{outcome.summary}</p>}

      {outcome.bug && (
        <div className="mt-3 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-950">
          <p className="font-semibold">Bug: {outcome.bug.title}</p>
          <p><span className="font-semibold">Expected:</span> {outcome.bug.expected}</p>
          <p><span className="font-semibold">Actual:</span> {outcome.bug.actual}</p>
        </div>
      )}

      <dl className="mt-4 grid grid-cols-2 gap-2">
        <Tile label="Duration" value={formatSeconds(outcome.duration_seconds)} />
        <Tile label="Steps / healed" value={`${outcome.steps} / ${outcome.heals}`} />
        {outcome.llm_calls ? <Tile label="AI calls" value={String(outcome.llm_calls)} /> : null}
        {outcome.llm_seconds ? <Tile label="AI wait" value={formatSeconds(outcome.llm_seconds)} /> : null}
        {outcome.input_tokens ? (
          <Tile label="Tokens in / out" value={`${formatCount(outcome.input_tokens)} / ${formatCount(outcome.output_tokens ?? 0)}`} />
        ) : null}
        {outcome.est_cost_usd !== null && outcome.est_cost_usd !== undefined ? (
          <Tile label="Estimated cost" value={`$${outcome.est_cost_usd}`} />
        ) : null}
      </dl>

      <div className="mt-4 flex flex-wrap gap-2">
        <button type="button" disabled={busy} onClick={downloadScript} className={`${button} bg-teal-700 text-white hover:bg-teal-800`}>
          Download test
        </button>
        <button type="button" disabled={busy} onClick={toggleReport} className={`${button} border border-gray-500 bg-white hover:bg-gray-100`}>
          {report !== null ? "Hide report" : "Show report"}
        </button>
      </div>
      {exportMessage && <div className="mt-3"><ErrorBanner message={exportMessage} /></div>}
      {report !== null && <div className="mt-3"><ReportViewer markdown={report} /></div>}
    </section>
  );
}
