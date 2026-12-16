"use client";

import { useState } from "react";
import { ApiError, createSavedTest, fetchEvidenceBundle, fetchReport, fetchScript } from "@/lib/api";
import { formatCount, formatSeconds, isActive, slug } from "@/lib/format";
import type { RunState } from "@/lib/runState";
import ErrorBanner from "./ErrorBanner";
import ReportViewer from "./ReportViewer";
import StatusBadge from "./StatusBadge";

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <div className="result-metric rounded-lg px-3 py-2">
      <dt className="text-xs text-gray-700">{label}</dt>
      <dd className="text-lg font-bold">{value}</dd>
    </div>
  );
}

const VERDICT: Record<string, string> = {
  passed: "The agent completed the goal.",
  failed: "Valid evidence shows that at least one requirement was not met.",
  inconclusive: "Couldn’t verify the requested outcome. The available evidence was incomplete or insufficient.",
  error: "The run hit a technical problem. This is not a verdict on the site.",
  cancelled: "The run was cancelled before it finished.",
};

/** A 404 here means the backend has no script/report endpoints yet (it is the Week 1 backend). */
function exportError(err: unknown): string {
  if (err instanceof ApiError && err.status === 404) return "This export needs the Week 2 backend, which is not running.";
  return err instanceof Error ? err.message : "Something went wrong";
}

export default function ResultPanel({ state, onSaved }: { state: RunState; onSaved?: () => void }) {
  const [report, setReport] = useState<string | null>(null);
  const [exportMessage, setExportMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [testName, setTestName] = useState("");
  const [saveMessage, setSaveMessage] = useState<string | null>(null);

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

  async function downloadEvidence() {
    setBusy(true);
    setExportMessage(null);
    try {
      const blob = await fetchEvidenceBundle(runId as string);
      const blobUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = blobUrl;
      link.download = `testflow-evidence-${(runId as string).slice(0, 8)}.zip`;
      link.click();
      URL.revokeObjectURL(blobUrl);
    } catch (err) {
      setExportMessage(exportError(err));
    } finally {
      setBusy(false);
    }
  }

  async function saveCurrentTest() {
    if (!testName.trim()) {
      setSaveMessage("Enter a name for this test.");
      return;
    }
    setBusy(true);
    setSaveMessage(null);
    try {
      await createSavedTest({ name: testName.trim(), url: state.url, goal: state.goal });
      setSaveMessage("Test saved. You can reuse it from Saved tests.");
      setTestName("");
      onSaved?.();
    } catch (err) {
      setSaveMessage(err instanceof Error ? err.message : "Could not save test");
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
    <section aria-labelledby="result-title" className="result-panel rounded-xl border p-5">
      <div className="flex items-center justify-between gap-2">
        <h2 id="result-title" className="text-base font-semibold">Run report</h2>
        <StatusBadge status={outcome.status} hasBug={outcome.bug !== null} />
      </div>
      <p className="mt-1 text-sm text-gray-800">{VERDICT[outcome.status] ?? ""}</p>
      {outcome.summary && <p className="mt-2 text-sm text-gray-700">{outcome.summary}</p>}
      {outcome.reason_code && <p className="mt-1 text-xs text-gray-600">Reason: {outcome.reason_code.replaceAll("_", " ")}</p>}
      {outcome.requirement_results?.length ? <div className="mt-3 rounded-lg border border-neutral-200 p-3"><h3 className="text-sm font-semibold">Requirement verification</h3><ul className="mt-2 space-y-2">{outcome.requirement_results.map((item, index) => <li key={`${index}-${item.requirement}`} className="text-xs"><span className="font-semibold">{item.result.toUpperCase()}</span> · {item.requirement}{item.resolution ? <p className="mt-1 text-gray-600">To resolve: {item.resolution}</p> : null}</li>)}</ul></div> : null}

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

      {outcome.status === "passed" && (
        <div className="result-save mt-4 rounded-lg border p-3">
          <label htmlFor="saved-test-name" className="block text-sm font-semibold text-gray-900">Save this test for reuse</label>
          <div className="mt-2 flex gap-2">
            <input id="saved-test-name" value={testName} onChange={(event) => setTestName(event.target.value)} maxLength={100} placeholder="e.g. Verify article title" className="result-save-input min-w-0 flex-1 rounded-lg border px-3 py-2 text-sm" />
            <button type="button" disabled={busy} onClick={() => void saveCurrentTest()} className="result-save-button rounded-lg px-3 py-2 text-sm font-semibold text-white disabled:opacity-60">Save</button>
          </div>
          <p className="mt-1 text-xs text-gray-700">Only the URL and instructions are saved. Credential values are never stored.</p>
          {saveMessage && <p role="status" className="mt-2 text-xs text-gray-800">{saveMessage}</p>}
        </div>
      )}

      <div className="mt-4 flex flex-wrap gap-2">
        <button type="button" disabled={busy} onClick={downloadEvidence} className={`${button} bg-teal-700 text-white hover:bg-teal-800`}>
          Download evidence (.zip)
        </button>
        <button type="button" disabled={busy} onClick={downloadScript} className={`${button} border border-gray-500 bg-white hover:bg-gray-100`}>
          Download test script
        </button>
        <button type="button" disabled={busy} onClick={toggleReport} className={`${button} border border-gray-500 bg-white hover:bg-gray-100`}>
          {report !== null ? "Close report" : "View full report"}
        </button>
      </div>
      {exportMessage && <div className="mt-3"><ErrorBanner message={exportMessage} /></div>}
      {report !== null && <div className="mt-3"><ReportViewer markdown={report} /></div>}
    </section>
  );
}
