"use client";

import type { VerificationContract } from "@/lib/types";

export default function ContractReview({
  contract,
  busy,
  confirmed,
  onConfirm,
  onCancel,
}: {
  contract: VerificationContract;
  busy: boolean;
  confirmed: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <section aria-labelledby="contract-review-title" className="rounded-xl border border-gray-200 bg-white p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-teal-800">Verification contract</p>
          <h2 id="contract-review-title" className="mt-1 text-lg font-semibold text-gray-950">Review before execution</h2>
          <p className="mt-1 text-sm text-gray-600">Check exactly what TestFlow will verify. Confirming this contract does not start a browser run.</p>
        </div>
        <span className="rounded-full border border-amber-300 bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-900">Not executed</span>
      </div>

      <div className="mt-5 space-y-3">
        <div>
          <h3 className="text-sm font-semibold text-gray-800">Requested goal</h3>
          <p className="mt-1 whitespace-pre-wrap rounded-lg bg-gray-50 p-3 text-sm text-gray-800">{contract.verbatim_goal}</p>
        </div>
        <div>
          <h3 className="text-sm font-semibold text-gray-800">Target URL</h3>
          <p className="mt-1 break-all text-sm text-gray-700">{contract.scope.start_url ?? contract.scope.target_origin ?? "Not specified"}</p>
        </div>
        <div>
          <h3 className="text-sm font-semibold text-gray-800">Checks ({contract.requirements.length})</h3>
          {contract.requirements.length === 0 ? (
            <p className="mt-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">No requirements were produced. This contract cannot establish a verified outcome.</p>
          ) : (
            <ul className="mt-2 space-y-2">
              {contract.requirements.map((requirement) => (
                <li key={requirement.requirement_id} className="rounded-lg border border-gray-200 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-sm font-medium text-gray-900">{requirement.display_text}</span>
                    <span className={requirement.support === "supported"
                      ? "rounded-full bg-teal-50 px-2 py-1 text-xs font-semibold text-teal-900"
                      : "rounded-full bg-amber-50 px-2 py-1 text-xs font-semibold text-amber-900"}>
                      {requirement.support === "supported" ? "Supported check" : "Not supported"}
                    </span>
                  </div>
                  {requirement.check && (
                    <p className="mt-2 break-all text-xs text-gray-600">
                      Verifier: {requirement.check.verifier_id}@{requirement.check.verifier_version}
                      {requirement.check.expected_json ? ` · Expected: ${requirement.check.expected_json}` : ""}
                    </p>
                  )}
                  {requirement.unsupported_reason && <p className="mt-2 text-xs text-amber-800">{requirement.unsupported_reason}</p>}
                  <p className="mt-1 text-xs text-gray-500">Type: {requirement.kind} · Origin: {requirement.origin}</p>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <h3 className="text-sm font-semibold text-gray-800">Contract fingerprint</h3>
          <code className="mt-1 block break-all rounded-lg bg-gray-50 p-3 text-xs text-gray-700">{contract.contract_sha256 ?? "Unavailable"}</code>
        </div>
      </div>

      {confirmed ? (
        <div role="status" aria-live="polite" className="mt-5 rounded-lg border border-teal-200 bg-teal-50 p-3 text-sm font-medium text-teal-950">
          Contract confirmed. Execution is not enabled yet.
        </div>
      ) : (
        <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <button type="button" onClick={onCancel} disabled={busy} className="rounded-lg border border-gray-300 px-4 py-2 text-sm font-semibold text-gray-800 hover:bg-gray-50 disabled:opacity-60">
            Cancel
          </button>
          <button type="button" onClick={onConfirm} disabled={busy || !contract.contract_sha256} className="rounded-lg bg-teal-700 px-4 py-2 text-sm font-semibold text-white hover:bg-teal-800 disabled:cursor-not-allowed disabled:opacity-60">
            {busy ? "Confirming..." : "Confirm contract"}
          </button>
        </div>
      )}
    </section>
  );
}
