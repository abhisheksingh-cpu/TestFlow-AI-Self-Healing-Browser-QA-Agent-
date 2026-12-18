"use client";

import { useEffect, useState } from "react";
import {
  confirmContractDraft,
  createContractDraft,
  createQueuedRun,
} from "@/lib/api";
import type { ContractDraftResponse, SavedTest } from "@/lib/types";
import ContractReview from "@/components/ContractReview";

export default function SavedTestRunReview({
  test,
  onCancel,
  onCreated,
}: {
  test: SavedTest;
  onCancel: () => void;
  onCreated: (runId: string) => void;
}) {
  const [draft, setDraft] = useState<ContractDraftResponse | null>(null);
  const [busy, setBusy] = useState(true);
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    void createContractDraft({ url: test.url, goal: test.goal })
      .then((result) => {
        if (cancelled) return;
        if (result.status !== "draft" || !result.draft_id || !result.draft) {
          throw new Error(
            result.error_code === "compiler_unavailable"
              ? "TestFlow could not prepare independent verification checks. Retry in a moment."
              : `TestFlow could not prepare a reviewable verification contract (${result.error_code ?? result.status}).`,
          );
        }
        setDraft(result);
      })
      .catch((reason) => {
        if (!cancelled) setError(reason instanceof Error ? reason.message : "Could not prepare the verification contract.");
      })
      .finally(() => {
        if (!cancelled) setBusy(false);
      });
    return () => { cancelled = true; };
  }, [test.id, test.url, test.goal]);

  async function confirmAndRun() {
    if (!draft?.draft_id || !draft.draft?.contract_sha256) {
      setError("The verification contract is incomplete. Close this review and try again.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const confirmation = await confirmContractDraft(draft.draft_id);
      if (confirmation.status !== "confirmed" || !confirmation.draft?.contract_sha256) {
        throw new Error("TestFlow could not confirm this exact verification contract.");
      }
      setConfirmed(true);
      const idempotencyKey = `saved-test:${draft.draft_id}:${confirmation.draft.contract_sha256.slice(0, 32)}`;
      const result = await createQueuedRun(
        {
          draft_id: draft.draft_id,
          contract_sha256: confirmation.draft.contract_sha256,
          max_steps: 20,
        },
        idempotencyKey,
      );
      onCreated(result.run_id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not confirm and start this test.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="tf-product-section space-y-3" aria-live="polite">
      <div>
        <p className="tf-product-eyebrow">TEST CASE EXECUTION</p>
        <h2 className="text-lg font-semibold">{test.name}</h2>
        <p className="break-all text-sm text-gray-600">{test.url}</p>
      </div>
      {error && <p role="alert" className="tf-inline-error">{error}</p>}
      {busy && !draft ? (
        <p className="text-sm text-gray-600">Preparing independent verification checks…</p>
      ) : draft?.draft ? (
        <ContractReview
          contract={draft.draft}
          busy={busy}
          confirmed={confirmed}
          onConfirm={confirmAndRun}
          onCancel={onCancel}
        />
      ) : null}
      <div className="flex justify-end">
        <button type="button" onClick={onCancel} disabled={busy} className="tf-studio-secondary">
          Cancel
        </button>
      </div>
    </section>
  );
}
