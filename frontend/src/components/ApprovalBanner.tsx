"use client";

import { useState } from "react";
import { decideApproval } from "@/lib/api";
import type { PendingApproval } from "@/lib/types";
import ErrorBanner from "./ErrorBanner";

/** Shown while the agent is paused before a risky click and waits for a person to decide. */
export default function ApprovalBanner({ runId, approval }: { runId: string; approval: PendingApproval }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function decide(approved: boolean) {
    setBusy(true);
    setError(null);
    try {
      await decideApproval(runId, approved);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send your answer");
    } finally {
      setBusy(false);
    }
  }

  const button =
    "rounded-lg px-4 py-2 text-sm font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 disabled:opacity-60";

  return (
    <div role="alert" className="mb-4 rounded-sm border border-neutral-300 bg-neutral-50 p-4">
      <p className="font-semibold text-neutral-950">The agent is waiting for your approval</p>
      <p className="text-sm text-neutral-950">
        It wants to {approval.action} <strong>&quot;{approval.element_label}&quot;</strong>. {approval.reasoning}
      </p>
      <div className="mt-3 flex gap-2">
        <button type="button" disabled={busy} onClick={() => decide(true)}
          className={`${button} bg-neutral-950 text-white hover:bg-neutral-800 focus-visible:ring-neutral-700`}>
          Approve
        </button>
        <button type="button" disabled={busy} onClick={() => decide(false)}
          className={`${button} border border-neutral-400 bg-white text-neutral-950 hover:bg-neutral-100 focus-visible:ring-neutral-700`}>
          Reject and stop
        </button>
      </div>
      {error && <div className="mt-2"><ErrorBanner message={error} /></div>}
    </div>
  );
}
