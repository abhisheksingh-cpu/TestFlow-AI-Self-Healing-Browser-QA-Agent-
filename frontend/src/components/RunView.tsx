"use client";

import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { cancelRun, submitRunCredentials } from "@/lib/api";
import { describeStep, isActive } from "@/lib/format";
import type { RunState } from "@/lib/runState";
import ApprovalBanner from "./ApprovalBanner";
import ErrorBanner from "./ErrorBanner";
import StatusBadge from "./StatusBadge";
import StepCard from "./StepCard";
import BrowserAlerts from "./BrowserAlerts";

const CONNECTION_TEXT = {
  idle: "",
  connecting: "Connecting...",
  live: "Live",
  reconnecting: "Connection lost, reconnecting...",
  closed: "",
} as const;

export default function RunView({ state }: { state: RunState }) {
  const [cancelError, setCancelError] = useState<string | null>(null);
  const [credentials, setCredentials] = useState<Record<string, string>>({});
  const [credentialError, setCredentialError] = useState<string | null>(null);
  const [credentialBusy, setCredentialBusy] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);
  const active = isActive(state.status);

  // keep the newest step in view while the run is working
  useEffect(() => {
    if (active) endRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [active, state.steps.length, state.live?.action]);

  if (!state.runId || !state.status) {
    return (
      <section className="rounded-xl border border-dashed border-gray-400 bg-white p-10 text-center">
        <h2 className="text-base font-semibold">Nothing selected yet</h2>
        <p className="mt-1 text-sm text-gray-700">Start a run on the left, or pick one from Recent runs, to watch the agent work.</p>
      </section>
    );
  }

  async function cancel() {
    setCancelError(null);
    try {
      await cancelRun(state.runId as string);
    } catch (err) {
      setCancelError(err instanceof Error ? err.message : "Could not cancel the run");
    }
  }

  const connectionText = CONNECTION_TEXT[state.connection];

  async function submitCredentials(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!state.runId || !state.accessRequest) return;
    setCredentialBusy(true);
    setCredentialError(null);
    try {
      await submitRunCredentials(state.runId, credentials);
      setCredentials({});
    } catch (err) {
      setCredentialError(err instanceof Error ? err.message : "Could not submit credentials");
    } finally {
      setCredentialBusy(false);
    }
  }

  return (
    <section aria-labelledby="run-title" className="rounded-xl border border-gray-200 bg-white p-5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 id="run-title" className="text-base font-semibold">{state.goal || "Run in progress"}</h2>
          <p className="break-all text-xs text-gray-600">
            Run {state.runId.slice(0, 8)} {state.url && `· ${state.url}`} · {state.steps.length} steps
          </p>
        </div>
        <div className="flex items-center gap-2">
          {connectionText && (
            <span role="status" className={`text-xs ${state.connection === "reconnecting" ? "font-semibold text-amber-900" : "text-gray-600"}`}>
              {connectionText}
            </span>
          )}
          <StatusBadge status={state.status} hasBug={state.outcome ? state.outcome.bug !== null : undefined} />
          {active && (
            <button type="button" onClick={cancel}
              className="rounded-lg border border-gray-500 px-3 py-1 text-xs font-semibold hover:bg-gray-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-600">
              Cancel run
            </button>
          )}
        </div>
      </div>

      {cancelError && <div className="mt-3"><ErrorBanner message={cancelError} /></div>}
      <div className="mt-3 flex justify-end">
        <BrowserAlerts state={state} />
      </div>
      {(state.status === "inconclusive" || state.outcome?.bug) && (
        <div role="alert" className="mt-3 rounded-lg border border-amber-400 bg-amber-50 p-4">
          <h3 className="font-semibold text-amber-950">Human validation required</h3>
          <p className="mt-1 text-sm text-amber-900">
            TestFlow cannot independently establish this result. Review the run steps and screenshots before treating it as a confirmed pass or a website defect.
          </p>
        </div>
      )}
      <div className="mt-3">
        {state.approval && <ApprovalBanner runId={state.runId} approval={state.approval} />}
        {state.accessRequest && (
          <form onSubmit={submitCredentials} className="mt-3 rounded-xl border border-amber-300 bg-amber-50 p-4">
            <h3 className="font-semibold text-amber-950">Access required</h3>
            <p className="mt-1 text-sm text-amber-900">The browser reached a sign-in page. Enter the credentials needed for this website to continue the same session.</p>
            <p className="mt-1 break-all text-xs text-amber-900">{state.accessRequest.url}</p>
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              {state.accessRequest.fields.map(field => (
                <label key={field.name} className="grid gap-1 text-sm font-medium">
                  {field.label}
                  <input
                    type={field.type === "password" ? "password" : "text"}
                    autoComplete={field.type === "password" ? "current-password" : "username"}
                    value={credentials[field.name] ?? ""}
                    onChange={event => setCredentials(current => ({ ...current, [field.name]: event.target.value }))}
                    required
                    className="rounded-lg border border-amber-300 bg-white px-3 py-2"
                  />
                </label>
              ))}
            </div>
            {credentialError && <p role="alert" className="mt-2 text-sm text-red-700">{credentialError}</p>}
            <div className="mt-3 flex flex-wrap items-center gap-3">
              <button type="submit" disabled={credentialBusy || state.status !== "needs_credentials"} className="rounded-lg bg-black px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">
                {credentialBusy ? "Submitting…" : "Continue session"}
              </button>
              <span className="text-xs text-amber-900">Credentials are sent directly to this live run and are not added to session events or reports.</span>
            </div>
          </form>
        )}
      </div>

      {state.status === "queued" && state.steps.length === 0 && (
        <p className="rounded-lg bg-gray-100 p-3 text-sm text-gray-700">Waiting for a free browser...</p>
      )}

      <ol aria-live="polite" className="border-t border-gray-200">
        {state.steps.map((step) => <StepCard key={step.index} step={step} />)}

        {state.live && active && state.status !== "needs_approval" && (
          <li className="flex gap-4 border-t border-gray-200 px-1 py-4">
            <span className="flex h-7 w-7 shrink-0 animate-pulse items-center justify-center rounded-full bg-blue-100 text-sm font-semibold text-blue-900">
              {state.live.index}
            </span>
            <div className="min-w-0 flex-1">
              <p className="font-semibold">
                {state.live.action
                  ? `Next: ${describeStep({ action: state.live.action.action, element_label: state.live.action.element_label, value_display: state.live.action.value })}`
                  : "Reading the page and deciding what to do..."}
              </p>
              {state.live.action && <p className="text-sm text-gray-700">{state.live.action.reasoning}</p>}
              {state.live.title && <p className="text-xs text-gray-600">Page: {state.live.title}</p>}
            </div>
          </li>
        )}
      </ol>
      {state.outcome && (
        <div className="mt-4 border-t border-gray-200 pt-4" role="status">
          <h3 className="font-semibold">Final result: {state.outcome.status.toUpperCase()}</h3>
          <p className="mt-1 text-sm text-gray-700">{state.outcome.summary}</p>
          <p className="mt-2 text-xs text-gray-600">
            {state.outcome.steps} steps · {state.outcome.heals} recoveries · {state.outcome.duration_seconds.toFixed(1)} seconds
          </p>
        </div>
      )}
      <div ref={endRef} />
    </section>
  );
}
