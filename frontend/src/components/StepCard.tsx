import { describeStep } from "@/lib/format";
import Screenshot from "./Screenshot";
import type { StepRecord } from "@/lib/types";

function Pill({ text, style }: { text: string; style: string }) {
  return <span className={`rounded-full px-2 py-0.5 text-[11px] font-bold ${style}`}>{text}</span>;
}

function pillFor(step: StepRecord) {
  if (step.status === "failed") return <Pill text="FAILED" style="bg-red-100 text-red-800" />;
  if (step.healed) return <Pill text="HEALED" style="bg-amber-100 text-amber-900" />;
  if (step.action === "done") return <Pill text="DONE" style="bg-green-100 text-green-800" />;
  if (step.action === "report_bug") return <Pill text="BUG REPORTED" style="bg-red-100 text-red-800" />;
  return <Pill text="OK" style="bg-green-100 text-green-800" />;
}

export default function StepCard({ step }: { step: StepRecord }) {
  return (
    <li className={`flex gap-4 border-t border-gray-200 px-1 py-4 first:border-t-0 ${step.status === "failed" ? "bg-red-50" : ""}`}>
      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-gray-200 text-sm font-semibold">
        {step.index}
      </span>

      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold">{describeStep(step)}</span>
          {pillFor(step)}
        </div>
        {step.reasoning && <p className="text-sm text-gray-700">{step.reasoning}</p>}
        {step.error && <p className="text-sm text-red-800">{step.error}</p>}

        <details className="mt-1 text-xs text-gray-700">
          <summary className="cursor-pointer select-none font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-600">
            Details
          </summary>
          <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
            <dt className="font-semibold">Page</dt>
            <dd className="break-all">{step.url || "-"}</dd>
            {step.locator_used && (
              <>
                <dt className="font-semibold">Locator</dt>
                <dd className="break-all font-mono">{step.locator_used}</dd>
              </>
            )}
            {step.llm_ms !== undefined && step.llm_ms > 0 && (
              <>
                <dt className="font-semibold">AI wait</dt>
                <dd>{(step.llm_ms / 1000).toFixed(1)} s</dd>
              </>
            )}
            {step.evidence && (
              <>
                <dt className="font-semibold">Verified on the page</dt>
                <dd>&quot;{step.evidence}&quot;</dd>
              </>
            )}
            {step.issues && step.issues.length > 0 && (
              <>
                <dt className="font-semibold">Browser issues</dt>
                <dd>{step.issues.join("; ")}</dd>
              </>
            )}
          </dl>
        </details>
      </div>

      {step.screenshot_url && (
        <details className="mt-3 w-full">
          <summary className="w-fit cursor-pointer select-none rounded-md border border-gray-300 px-3 py-1.5 text-xs font-semibold text-gray-700 hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-600">
            View screenshot
          </summary>
          <Screenshot
            url={step.screenshot_url}
            alt={`Full page evidence at step ${step.index}`}
            className="mt-2 block max-h-80 w-full max-w-2xl rounded-lg border border-gray-300 object-contain object-top"
          />
        </details>
      )}
    </li>
  );
}
