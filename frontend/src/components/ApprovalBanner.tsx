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
    <div role="alert" className="mb-4 rounded-lg border border-indigo-300 bg-indigo-50 p-4">
      <p className="font-semibold text-indigo-950">The agent is waiting for your approval</p>
      <p className="text-sm text-indigo-950">
        It wants to {approval.action} <strong>&quot;{approval.element_label}&quot;</strong>. {approval.reasoning}
      </p>
      <div className="mt-3 flex gap-2">
        <button type="button" disabled={busy} onClick={() => decide(true)}
          className={`${button} bg-teal-700 text-white hover:bg-teal-800 focus-visible:ring-teal-600`}>
          Approve
        </button>
        <button type="button" disabled={busy} onClick={() => decide(false)}
          className={`${button} border border-gray-500 bg-white text-gray-900 hover:bg-gray-100 focus-visible:ring-gray-600`}>
          Reject and stop
        </button>
      </div>
      {error && <div className="mt-2"><ErrorBanner message={error} /></div>}
    </div>
  );
}
