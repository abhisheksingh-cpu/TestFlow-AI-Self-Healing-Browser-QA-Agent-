"use client";

import { useEffect, useMemo, useState } from "react";
import {
  createRunReproduction,
  fetchRunRecording,
  fetchRunReproductions,
} from "@/lib/api";
import type { ReproductionHistoryItem } from "@/lib/types";
import type { RunState } from "@/lib/runState";
import RunView from "./RunView";
import Screenshot from "./Screenshot";

type Tab = "agents" | "tests" | "bugs" | "screen" | "timeline";

const tabs: Array<{ id: Tab; label: string }> = [
  { id: "agents", label: "Agents" },
  { id: "tests", label: "Test cases" },
  { id: "bugs", label: "Bugs" },
  { id: "screen", label: "Screen" },
  { id: "timeline", label: "Timeline" },
];

function labelStatus(status: string) {
  return status.replaceAll("_", " ");
}

function Metric({ label, value }: { label: string; value: string | number }) {
  return <div className="tf-run-metric"><span>{label}</span><b>{value}</b></div>;
}

export default function RunWorkspace({ state }: { state: RunState }) {
  const [tab, setTab] = useState<Tab>("agents");
  const [reproductions, setReproductions] = useState<ReproductionHistoryItem[]>([]);
  const [reproductionBusy, setReproductionBusy] = useState(false);
  const [reproductionError, setReproductionError] = useState<string | null>(null);
  const [recordingUrl, setRecordingUrl] = useState<string | null>(null);
  const [recordingBusy, setRecordingBusy] = useState(false);
  const [recordingError, setRecordingError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setReproductions([]);
    setReproductionError(null);
    if (!state.runId) return;
    fetchRunReproductions(state.runId)
      .then((result) => { if (active) setReproductions(result.reproductions); })
      .catch((error) => { if (active) setReproductionError(error instanceof Error ? error.message : "Could not load reproduction history"); });
    return () => { active = false; };
  }, [state.runId]);

  useEffect(() => () => {
    if (recordingUrl) URL.revokeObjectURL(recordingUrl);
  }, [recordingUrl]);

  const failedSteps = useMemo(
    () => state.steps.filter((step) => step.status === "failed" || step.status === "inconclusive" || step.action === "report_bug"),
    [state.steps],
  );
  const latestScreenshot = [...state.steps].reverse().find((step) => step.screenshot_url)?.screenshot_url
    || state.live?.screenshotUrl
    || "";

  async function reproduce() {
    if (!state.runId || reproductionBusy) return;
    setReproductionBusy(true);
    setReproductionError(null);
    try {
      await createRunReproduction(state.runId);
      const result = await fetchRunReproductions(state.runId);
      setReproductions(result.reproductions);
    } catch (error) {
      setReproductionError(error instanceof Error ? error.message : "Could not start an independent reproduction");
    } finally {
      setReproductionBusy(false);
    }
  }

  async function loadRecording() {
    if (!state.runId || recordingBusy) return;
    setRecordingBusy(true);
    setRecordingError(null);
    try {
      const blob = await fetchRunRecording(state.runId);
      if (recordingUrl) URL.revokeObjectURL(recordingUrl);
      setRecordingUrl(URL.createObjectURL(blob));
    } catch (error) {
      setRecordingError(error instanceof Error ? error.message : "Recording is not available");
    } finally {
      setRecordingBusy(false);
    }
  }

  if (!state.runId) return <RunView state={state} />;

  return (
    <section className="tf-run-workspace" aria-label="Run workspace">
      <div className="tf-run-overview">
        <div className="tf-run-overview-copy">
          <span className="tf-run-eyebrow">TEST EXECUTION</span>
          <h2>{state.goal || "Browser session"}</h2>
          <p>{state.url || "Target URL pending"} <span>·</span> Run {state.runId.slice(0, 8)}</p>
        </div>
        <div className="tf-run-overview-metrics">
          <Metric label="Status" value={labelStatus(state.status || "queued")} />
          <Metric label="Steps" value={state.steps.length} />
          <Metric label="Recoveries" value={state.outcome?.heals ?? state.steps.filter((step) => step.healed).length} />
          <Metric label="Duration" value={state.outcome ? `${state.outcome.duration_seconds.toFixed(1)}s` : "In progress"} />
        </div>
      </div>

      <nav className="tf-run-tabs" aria-label="Run workspace sections">
        {tabs.map((item) => (
          <button key={item.id} type="button" className={tab === item.id ? "active" : ""} onClick={() => setTab(item.id)}>
            {item.label}
            {item.id === "bugs" && failedSteps.length > 0 && <span>{failedSteps.length}</span>}
          </button>
        ))}
      </nav>

      {tab === "agents" && (
        <div className="tf-run-tab-panel">
          <div className="tf-run-panel-heading">
            <div><h3>Agent activity</h3><p>Live browser observations, decisions, execution results and approval gates.</p></div>
            <span className={state.connection === "live" ? "tf-run-live" : "tf-run-connection"}>{state.connection === "live" ? "Live stream" : labelStatus(state.connection)}</span>
          </div>
          <RunView state={state} />
        </div>
      )}

      {tab === "tests" && (
        <div className="tf-run-tab-panel">
          <div className="tf-run-panel-heading"><div><h3>Test cases &amp; verification</h3><p>Assertions and outcomes recorded by the run's verification contract.</p></div></div>
          {state.outcome?.requirement_results?.length ? (
            <div className="tf-run-assertions">
              {state.outcome.requirement_results.map((item) => (
                <article key={item.requirement_id}>
                  <span className={`tf-run-verdict tf-run-verdict-${item.verdict}`}>{item.verdict}</span>
                  <div><b>{item.requirement}</b><p>{item.explanation || item.reason_code || "No additional verifier detail was recorded."}</p></div>
                </article>
              ))}
            </div>
          ) : (
            <div className="tf-run-empty-state"><b>No structured assertion results recorded</b><p>Step-by-step execution evidence is available in the Timeline tab. TestFlow will not invent assertions that were not produced by this run.</p></div>
          )}
          <div className="tf-run-step-summary">
            <h4>Executed steps <span>{state.steps.length}</span></h4>
            {state.steps.map((step) => <div key={step.index}><span>#{step.index}</span><b>{step.element_label || step.action}</b><em>{labelStatus(step.status)}</em></div>)}
          </div>
        </div>
      )}

      {tab === "bugs" && (
        <div className="tf-run-tab-panel">
          <div className="tf-run-panel-heading"><div><h3>Detected issues</h3><p>Observed failures are separated from unverified hypotheses.</p></div>
            <button type="button" className="tf-run-secondary-button" onClick={reproduce} disabled={reproductionBusy || !failedSteps.length}>
              {reproductionBusy ? "Starting…" : "Reproduce independently"}
            </button>
          </div>
          {state.outcome?.bug && (
            <article className="tf-run-bug-card">
              <span className="tf-run-bug-label">REPORTED BY RUN</span>
              <h4>{state.outcome.bug.title}</h4>
              <dl><dt>Expected</dt><dd>{state.outcome.bug.expected}</dd><dt>Observed</dt><dd>{state.outcome.bug.actual}</dd></dl>
            </article>
          )}
          {failedSteps.length ? <div className="tf-run-issue-list">{failedSteps.map((step) => (
            <article key={step.index}><div><b>Step {step.index}: {step.element_label || step.action}</b><span>{labelStatus(step.status)}</span></div><p>{step.error || step.evidence || step.reasoning || "No failure detail was recorded."}</p>{step.screenshot_url && <a href={step.screenshot_url} target="_blank" rel="noreferrer">Evidence captured for this step</a>}</article>
          ))}</div> : !state.outcome?.bug && <div className="tf-run-empty-state"><b>No issue signal recorded</b><p>This means no failed or inconclusive step has been recorded; it is not a guarantee that the application is defect-free.</p></div>}
          <div className="tf-run-step-summary">
            <h4>Independent reproduction history <span>{reproductions.length}</span></h4>
            {reproductionError && <p className="tf-run-error" role="alert">{reproductionError}</p>}
            {reproductions.map((item) => <div key={item.id}><span>{item.created_at ? new Date(item.created_at).toLocaleString() : "Reproduction"}</span><b>{item.summary || `Run ${item.reproduction_run_id.slice(0, 8)}`}</b><em>{labelStatus(item.verdict)}</em></div>)}
            {!reproductions.length && <p className="tf-run-muted">No independent reproduction has been started.</p>}
          </div>
        </div>
      )}

      {tab === "screen" && (
        <div className="tf-run-tab-panel">
          <div className="tf-run-panel-heading"><div><h3>Browser screen &amp; evidence</h3><p>Latest browser capture from the active or most recently completed step.</p></div>
            <button type="button" className="tf-run-secondary-button" onClick={loadRecording} disabled={recordingBusy}>{recordingBusy ? "Loading…" : recordingUrl ? "Reload recording" : "Load recording"}</button>
          </div>
          {latestScreenshot ? <figure className="tf-run-screen-capture"><Screenshot url={latestScreenshot} alt="Latest browser screenshot from this run" className="w-full object-contain" /><figcaption>{state.live ? `Live observation · step ${state.live.index}` : "Latest recorded step screenshot"}</figcaption></figure> : <div className="tf-run-empty-state"><b>No browser screenshot available yet</b><p>Captured screenshots appear here as the browser executes steps.</p></div>}
          {recordingError && <p className="tf-run-error" role="alert">{recordingError}</p>}
          {recordingUrl && <video className="tf-run-recording" controls playsInline src={recordingUrl}>Your browser does not support video playback.</video>}
          <p className="tf-run-muted">Browser recordings are temporary and may no longer be available after the worker or service restarts. Screenshots remain attached to persisted step evidence.</p>
        </div>
      )}

      {tab === "timeline" && (
        <div className="tf-run-tab-panel">
          <div className="tf-run-panel-heading"><div><h3>Execution timeline</h3><p>Ordered observations and step results from the persisted event stream.</p></div><span>{state.steps.length} steps</span></div>
          <ol className="tf-run-timeline">
            {state.steps.map((step) => (
              <li key={step.index} className={step.status === "failed" ? "failed" : step.status === "inconclusive" ? "uncertain" : ""}>
                <span className="tf-run-timeline-marker">{step.index}</span>
                <div><div className="tf-run-timeline-title"><b>{step.element_label || step.action}</b><em>{step.healed ? "Recovered" : labelStatus(step.status)}</em></div>
                  <p>{step.reasoning || step.evidence || step.error || "Browser action completed."}</p>
                  <small>{step.url}</small>
                  {step.screenshot_url && <details><summary>View step screenshot</summary><Screenshot url={step.screenshot_url} alt={`Screenshot for step ${step.index}`} className="mt-2 max-h-80 w-full object-contain" /></details>}
                </div>
              </li>
            ))}
            {state.live && <li className="current"><span className="tf-run-timeline-marker">{state.live.index}</span><div><b>Current observation</b><p>{state.live.action?.reasoning || "Inspecting the page and selecting the next action."}</p></div></li>}
            {!state.steps.length && !state.live && <li className="tf-run-muted">No execution events have been recorded yet.</li>}
          </ol>
          {state.outcome && <div className="tf-run-final-outcome"><b>Run finished · {labelStatus(state.outcome.status)}</b><p>{state.outcome.summary}</p></div>}
        </div>
      )}
    </section>
  );
}
