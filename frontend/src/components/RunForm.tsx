"use client";

import { useEffect, useState, type FormEvent } from "react";
import {
  createContractDraft,
  confirmContractDraft,
  createQueuedRun,
} from "@/lib/api";
import type { ContractDraftResponse } from "@/lib/types";
import ErrorBanner from "./ErrorBanner";
import ContractReview from "./ContractReview";

const FIELD = "w-full rounded border border-gray-400 bg-white px-3 py-3 text-base";
const MAX_GOAL_LENGTH = 5000;

export default function RunForm({ onCreated, suggestedGoal = "" }: { onCreated: (runId: string) => void; suggestedGoal?: string }) {
  const [url, setUrl] = useState("");
  const [goal, setGoal] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [draftResponse, setDraftResponse] = useState<ContractDraftResponse | null>(null);
  const [confirmed, setConfirmed] = useState(false);

  useEffect(() => { if (suggestedGoal) setGoal(suggestedGoal); }, [suggestedGoal]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);

    let target: URL;
    try {
      target = new URL(url.trim());
    } catch {
      setError("Enter a complete website URL, including https://");
      return;
    }
    if (target.protocol !== "http:" && target.protocol !== "https:") {
      setError("Only http:// and https:// websites are supported.");
      return;
    }
    if (goal.trim().length < 10) {
      setError("Describe what TestFlow should do in at least 10 characters.");
      return;
    }

    setBusy(true);
    try {
      const draft = await createContractDraft({ url: target.toString(), goal: goal.trim() });
      if (draft.status !== "draft" || !draft.draft_id || !draft.draft) {
        throw new Error(
          draft.error_code === "compiler_unavailable"
            ? "TestFlow could not prepare independent verification checks. Retry in a moment."
            : `TestFlow could not prepare a reviewable verification contract (${draft.error_code ?? draft.status}).`,
        );
      }
      setDraftResponse(draft);
      setConfirmed(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not prepare the verification contract.");
    } finally {
      setBusy(false);
    }
  }

  async function confirmAndRun() {
    if (!draftResponse?.draft_id || !draftResponse.draft?.contract_sha256) {
      setError("The verification contract is incomplete. Create a new draft.");
      return;
    }

    setBusy(true);
    setError(null);
    try {
      const confirmation = await confirmContractDraft(draftResponse.draft_id);
      if (confirmation.status !== "confirmed" || !confirmation.draft?.contract_sha256) {
        throw new Error("TestFlow could not confirm this exact verification contract.");
      }
      setConfirmed(true);

      // A stable key makes retries idempotent if the run was queued but the
      // browser response was lost.
      const idempotencyKey = `run:${draftResponse.draft_id}:${confirmation.draft.contract_sha256.slice(0, 32)}`;
      const result = await createQueuedRun(
        {
          draft_id: draftResponse.draft_id,
          contract_sha256: confirmation.draft.contract_sha256,
          max_steps: 15,
        },
        idempotencyKey,
      );
      onCreated(result.run_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not confirm and start the browser run.");
    } finally {
      setBusy(false);
    }
  }

  function cancelReview() {
    setDraftResponse(null);
    setConfirmed(false);
    setError(null);
  }

  if (draftResponse?.draft) {
    return (
      <div className="space-y-3">
        {error && <ErrorBanner message={error} />}
        <ContractReview
          contract={draftResponse.draft}
          busy={busy}
          confirmed={confirmed}
          onConfirm={confirmAndRun}
          onCancel={cancelReview}
        />
      </div>
    );
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      <div>
        <label htmlFor="website-url" className="mb-2 block text-sm font-medium">Website URL</label>
        <input id="website-url" type="url" required placeholder="https://example.com" value={url} onChange={(event) => setUrl(event.target.value)} className={FIELD} />
      </div>
      <div>
        <label htmlFor="test-goal" className="mb-2 block text-sm font-medium">What should TestFlow do?</label>
        <textarea id="test-goal" required minLength={10} maxLength={MAX_GOAL_LENGTH} rows={4} placeholder="Example: Open the menu, visit the About page, and verify that the page heading is visible." value={goal} onChange={(event) => setGoal(event.target.value)} className={FIELD} />
      </div>
      {error && <ErrorBanner message={error} />}
      <button type="submit" disabled={busy} className="rounded bg-black px-6 py-3 font-medium text-white disabled:opacity-60">
        {busy ? "Preparing verification..." : "Review & continue"}
      </button>
      <p className="text-xs text-gray-600">TestFlow will show the exact independent checks before the browser starts.</p>
    </form>
  );
}
