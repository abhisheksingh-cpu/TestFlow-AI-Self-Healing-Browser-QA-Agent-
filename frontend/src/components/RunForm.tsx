"use client";

import { useEffect, useState, type FormEvent } from "react";
import type { ContractDraftResponse, SavedTest } from "@/lib/types";
import { ApiError, confirmContractDraft, createContractDraft, createQueuedRun, createRun } from "@/lib/api";
import ErrorBanner from "./ErrorBanner";
import ContractReview from "./ContractReview";

const KEY_PATTERN = /^[a-z][a-z0-9_]{0,30}$/;
const FIELD =
  "w-full rounded-lg border border-gray-500 bg-white px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-600";
const LABEL = "mb-1 mt-3 block text-sm font-semibold";
const MAX_GOAL_LENGTH = 5000;
const CONTRACT_FLOW_ENABLED = process.env.NEXT_PUBLIC_CONTRACT_FLOW === "1";

interface Credential {
  key: string;
  value: string;
}

export default function RunForm({ onCreated, selectedTest }: { onCreated: (runId: string) => void; selectedTest?: SavedTest | null }) {
  const [url, setUrl] = useState("http://localhost:8080");
  const [goal, setGoal] = useState(
    "Verify that the page title contains Home",
  );
  const [credentials, setCredentials] = useState<Credential[]>([]);
  const [maxSteps, setMaxSteps] = useState(15);
  const [busy, setBusy] = useState(false);
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [contractDraft, setContractDraft] = useState<ContractDraftResponse | null>(null);
  const [contractConfirmed, setContractConfirmed] = useState(false);
  const [idempotencyKey, setIdempotencyKey] = useState<string | null>(null);

  useEffect(() => {
    if (!selectedTest) return;
    setUrl(selectedTest.url);
    setGoal(selectedTest.goal);
    setMaxSteps(15);
    setCredentials([]);
    setContractDraft(null);
    setContractConfirmed(false);
    setIdempotencyKey(null);
  }, [selectedTest]);

  const updateCredential = (index: number, patch: Partial<Credential>) =>
    setCredentials((list) => list.map((c, i) => (i === index ? { ...c, ...patch } : c)));

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    try {
      new URL(url);
    } catch {
      return setError("Enter a full website address, for example http://localhost:8080");
    }
    if (goal.trim().length < 10) return setError("Describe the goal in at least 10 characters.");
    if (goal.length > MAX_GOAL_LENGTH) return setError(`Keep the goal under ${MAX_GOAL_LENGTH.toLocaleString()} characters.`);
    const filled = credentials.filter((c) => c.key.trim() || c.value);
    if (filled.some((c) => !KEY_PATTERN.test(c.key.trim()))) {
      return setError("Credential names use lowercase letters, digits and _ (for example password).");
    }

    setBusy(true);
    try {
      if (CONTRACT_FLOW_ENABLED) {
        const response = await createContractDraft({ url: url.trim(), goal: goal.trim() });
        if (response.status !== "draft" || !response.draft_id || !response.draft) {
          throw new Error(response.error_code === "compiler_unavailable"
            ? "The contract compiler is temporarily unavailable. No run was started."
            : response.error_code === "compiler_integrity_failure"
              ? "The generated contract failed its integrity check. No run was started."
              : "TestFlow could not create a reviewable contract. No run was started.");
        }
        setContractDraft(response);
        setContractConfirmed(false);
        setIdempotencyKey(null);
      } else {
        const response = await createRun({
          url: url.trim(),
          goal: goal.trim(),
          credentials: filled.length ? Object.fromEntries(filled.map((c) => [c.key.trim(), c.value])) : undefined,
          max_steps: maxSteps,
        });
        onCreated(response.run_id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not prepare the run");
    } finally {
      setBusy(false);
    }
  }

  async function confirmContract() {
    if (!contractDraft?.draft_id || !contractDraft.draft) return;
    setError(null);
    setConfirmBusy(true);
    let confirmedForQueue = contractDraft;
    let wasConfirmed = contractConfirmed;
    try {
      if (!wasConfirmed) {
        const response = await confirmContractDraft(contractDraft.draft_id);
        if (response.status !== "confirmed" || !response.draft?.contract_sha256) {
          throw new Error("The server did not confirm this exact contract. No run was started.");
        }
        confirmedForQueue = response;
        wasConfirmed = true;
        setContractDraft(response);
        setContractConfirmed(true);
      }

      const contractHash = confirmedForQueue.draft?.contract_sha256;
      if (!contractHash) throw new Error("The confirmed contract fingerprint is unavailable.");
      const key = idempotencyKey ?? crypto.randomUUID();
      if (!idempotencyKey) setIdempotencyKey(key);
      const queued = await createQueuedRun({
        draft_id: contractDraft.draft_id,
        contract_sha256: contractHash,
        max_steps: maxSteps,
      }, key);
      onCreated(queued.run_id);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409 && !wasConfirmed) {
        setError("This contract changed or failed its integrity check. Cancel this review and create a new draft.");
      } else if (err instanceof ApiError && err.status === 410 && !wasConfirmed) {
        setError("This contract draft has expired. Create a new draft.");
      } else if (err instanceof ApiError && err.status === 403 && !wasConfirmed) {
        setError("Your workspace session does not have permission to confirm this contract.");
      } else if (wasConfirmed) {
        setError("The contract is confirmed, but the run could not be queued. Retry starting the run; the same request key will prevent duplicate runs.");
      } else {
        setError(err instanceof Error ? err.message : "Could not confirm and start the run");
      }
    } finally {
      setConfirmBusy(false);
    }
  }

  if (contractDraft?.draft) {
    return (
      <div className="space-y-3">
        {error && <ErrorBanner message={error} />}
        <ContractReview
          contract={contractDraft.draft}
          busy={confirmBusy}
          confirmed={contractConfirmed}
          onConfirm={confirmContract}
          onCancel={() => { setContractDraft(null); setContractConfirmed(false); setIdempotencyKey(null); setError(null); }}
        />
      </div>
    );
  }

  return (
    <form onSubmit={submit} className="rounded-xl border border-gray-200 bg-white p-5">
      <h2 className="text-base font-semibold">New test run</h2>
      {CONTRACT_FLOW_ENABLED && <p className="mt-1 text-xs text-teal-800">Contract review is enabled. No browser starts before explicit confirmation.</p>}

      <label htmlFor="url" className={LABEL}>Website URL</label>
      <input id="url" type="text" value={url} onChange={(e) => setUrl(e.target.value)} className={FIELD} />

      <div className="mt-3 flex items-center justify-between gap-3">
        <label htmlFor="goal" className="text-sm font-semibold">What should the agent do?</label>
        <span id="goal-counter" aria-live="polite" className={`text-xs tabular-nums ${goal.length >= MAX_GOAL_LENGTH ? "font-semibold text-amber-700" : "text-gray-500"}`}>
          {goal.length.toLocaleString()} / {MAX_GOAL_LENGTH.toLocaleString()}
        </span>
      </div>
      <textarea
        id="goal"
        rows={5}
        maxLength={MAX_GOAL_LENGTH}
        aria-describedby="goal-help goal-counter"
        value={goal}
        onChange={(e) => setGoal(e.target.value)}
        className={`${FIELD} resize-y`}
      />
      <p id="goal-help" className="mt-1 text-xs text-gray-600">{CONTRACT_FLOW_ENABLED ? "Describe the observable checks for a public, unauthenticated website." : <>Describe the task in detail. Write {"{{name}}"} where a secret goes, and add it below.</>}</p>

      {!CONTRACT_FLOW_ENABLED && (
        <>
        <p className={LABEL}>Test credentials (the AI never sees the values)</p>
        <div className="space-y-2">
          {credentials.map((credential, index) => (
            <div key={index} className="flex gap-2">
              <input
                aria-label={`Credential ${index + 1} name`}
                value={credential.key}
                onChange={(e) => updateCredential(index, { key: e.target.value })}
                placeholder="name"
                className={`${FIELD} min-w-0 flex-1`}
              />
              <input
                aria-label={`Credential ${index + 1} value`}
                type="password"
                value={credential.value}
                onChange={(e) => updateCredential(index, { value: e.target.value })}
                placeholder="value"
                className={`${FIELD} min-w-0 flex-1`}
              />
              <button
                type="button"
                aria-label={`Remove credential ${index + 1}`}
                onClick={() => setCredentials((list) => list.filter((_, i) => i !== index))}
                className="rounded-lg border border-gray-400 px-2 text-sm hover:bg-gray-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-600"
              >
                x
              </button>
            </div>
          ))}
        </div>
        <button
          type="button"
          onClick={() => setCredentials((list) => [...list, { key: "", value: "" }])}
          className="mt-2 text-sm font-semibold text-teal-800 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-600"
        >
          Add a credential
        </button>
        </>
      )}
      <label htmlFor="max-steps" className={LABEL}>Maximum steps</label>
      <input
        id="max-steps" type="number" min={1} max={30} value={maxSteps}
        onChange={(e) => setMaxSteps(Math.min(30, Math.max(1, Number(e.target.value) || 1)))}
        className={`${FIELD} w-24`}
      />

      {error && <div className="mt-3"><ErrorBanner message={error} /></div>}

      <button
        type="submit"
        disabled={busy}
        className="mt-4 w-full rounded-lg bg-teal-700 px-4 py-3 text-sm font-semibold text-white hover:bg-teal-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-600 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60"
      >
        {busy ? (CONTRACT_FLOW_ENABLED ? "Preparing contract..." : "Starting...") : (CONTRACT_FLOW_ENABLED ? "Review test" : "Run test")}
      </button>
    </form>
  );
}
