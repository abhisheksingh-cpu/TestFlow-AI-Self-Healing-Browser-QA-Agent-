"use client";
import type { RunData, RunStatus } from "@/hooks/useRun";
type BrowserPanelProps = { run: RunData; url: string; onCancel: () => void };
function statusLabel(status: RunStatus) {
  if (status === "PASS" || status === "FAIL" || status === "INCONCLUSIVE") return status;
  return "RUNNING";
}
export default function BrowserPanel({ run, url, onCancel }: BrowserPanelProps) {
  const activeTitle = run.steps[run.activeStep - 1]?.title ?? "Preparing isolated browser...";
  const markerMatched = run.status === "PASS";
  const isRunning = run.status === "RUNNING";
  return (
    <aside className="tf-browser-panel" aria-label="Browser run preview">
      <div className="tf-browser-chrome">
        <div className="tf-window-dots" aria-hidden="true"><i /><i /><i /></div>
        <div className="tf-browser-url">{url}</div>
        <span className={`tf-run-status tf-status-${run.status.toLowerCase()}`}><i />{statusLabel(run.status)}</span>
      </div>
      <div className="tf-browser-page"><div className="tf-page-content">
        <div className={markerMatched ? "tf-page-marker is-matched" : "tf-page-marker"}>
          <small>page.title@1 · {markerMatched ? "matched" : "pending"}</small><h2>Artificial intelligence</h2>
        </div>
        <div className="tf-page-line tf-line-wide" /><div className="tf-page-line" /><div className="tf-page-line tf-line-short" />
        <div className="tf-page-line tf-line-wide" /><div className="tf-page-line" />
      </div></div>
      <div className="tf-run-progress" aria-label={`Step ${run.activeStep} of 4`}>
        {[0, 1, 2, 3].map((step) => <span key={step} className={step < run.activeStep ? "is-complete" : step === run.activeStep && isRunning ? "is-current" : ""} />)}
      </div>
      <div className="tf-browser-caption"><div>
        <strong>{isRunning ? activeTitle : run.status === "PASS" ? "All checks completed." : run.status === "FAIL" ? "A verification failed." : run.status === "INCONCLUSIVE" ? `Run inconclusive: ${run.reason ?? "worker_lost"}.` : "Browser run"}</strong>
        <small>Step {run.activeStep} / 4</small>
      </div>{isRunning && <button className="tf-button tf-ghost" type="button" onClick={onCancel}>Cancel</button>}</div>
      {run.requirements.some((item) => !item.supported) && <p className="tf-browser-warning">Can't verify every requirement. This run can finish at most INCONCLUSIVE.</p>}
      <p className="tf-browser-note">Isolated Chromium · network-restricted · no credentials</p>
    </aside>
  );
}
