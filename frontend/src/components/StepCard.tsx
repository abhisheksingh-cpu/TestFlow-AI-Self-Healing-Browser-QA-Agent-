import { describeStep } from "@/lib/format";
import type { StepRecord } from "@/lib/types";
import Screenshot from "./Screenshot";

function Pill({ text, style }: { text: string; style: string }) {
  return <span className={`rounded-full px-2 py-0.5 text-[11px] font-bold ${style}`}>{text}</span>;
}

function pillFor(step: StepRecord) {
  if (step.status === "inconclusive") return <Pill text="INCONCLUSIVE" style="bg-amber-100 text-amber-900" />;
  if (step.status === "failed") return <Pill text="FAILED" style="bg-red-100 text-red-800" />;
  if (step.healed) return <Pill text="HEALED" style="bg-amber-100 text-amber-900" />;
  if (step.action === "done") return <Pill text="DONE" style="bg-green-100 text-green-800" />;
  if (step.action === "report_bug") return <Pill text="POSSIBLE ISSUE" style="bg-amber-100 text-amber-900" />;
  return <Pill text="OK" style="bg-green-100 text-green-800" />;
}

export default function StepCard({ step }: { step: StepRecord }) {
  return (
    <li className={`flex gap-4 border-t border-gray-200 px-1 py-4 first:border-t-0 ${step.status === "failed" ? "bg-red-50" : step.status === "inconclusive" ? "bg-amber-50" : ""}`}>
      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-gray-200 text-sm font-semibold">
        {step.index}
      </span>

      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold">{describeStep(step)}</span>
          {pillFor(step)}
        </div>
        {step.reasoning && <p className="text-sm text-gray-700">{step.reasoning}</p>}
        {step.command && <div className="mt-2 overflow-hidden rounded-lg border border-slate-700 bg-slate-950 text-slate-100"><div className="border-b border-slate-700 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-400">Execution command · TestFlow trace</div><pre className="overflow-x-auto whitespace-pre-wrap break-words px-3 py-2 font-mono text-xs leading-5">{step.command}</pre></div>}
        {step.error && <p className={`text-sm ${step.status === "inconclusive" ? "text-amber-900" : "text-red-800"}`}>{step.error}</p>}
        {step.screenshot_url && (
          <figure className="mt-3 max-w-2xl overflow-hidden rounded-lg border border-gray-200 bg-gray-50">
            <figcaption className="border-b border-gray-200 px-3 py-2 text-[10px] font-bold uppercase tracking-wider text-gray-500">
              Page evidence · captured for step {step.index}
            </figcaption>
            <Screenshot
              url={step.screenshot_url}
              alt={`Browser page evidence for step ${step.index}: ${describeStep(step)}`}
              className="max-h-64 w-full object-contain"
            />
          </figure>
        )}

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
            {step.target_details && Object.keys(step.target_details).length > 0 && <><dt className="font-semibold">Resolved target</dt><dd className="min-w-0">{[step.target_details.tag, step.target_details.role].filter(Boolean).join(" · ")}{step.target_details.accessible_name && <div>Name: {step.target_details.accessible_name}</div>}{step.target_details.id_or_locator && <div className="break-all font-mono">{step.target_details.id_or_locator}</div>}{step.target_details.bounding_box && <div>Viewport: x {step.target_details.bounding_box.x}, y {step.target_details.bounding_box.y}, {step.target_details.bounding_box.width} × {step.target_details.bounding_box.height}px</div>}{step.target_details.context && <div className="mt-1 text-gray-500">Context: {step.target_details.context}</div>}{step.target_details.options && step.target_details.options.length > 0 && <div>Options: {step.target_details.options.join(", ")}</div>}{step.target_details.state && Object.entries(step.target_details.state).some(([, value]) => value !== null && value !== false && value !== "") && <div>State: {Object.entries(step.target_details.state).filter(([, value]) => value !== null && value !== false && value !== "").map(([key, value]) => `${key}=${String(value)}`).join(", ")}</div>}</dd></>}
            {step.execution_ms !== undefined && step.execution_ms > 0 && <><dt className="font-semibold">Browser execution</dt><dd>{(step.execution_ms / 1000).toFixed(2)} s</dd></>}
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
    </li>
  );
}
