import { statusLabel } from "@/lib/format";
import type { RunStatus } from "@/lib/types";

const STYLES: Partial<Record<RunStatus, string>> = {
  queued: "border-neutral-300 bg-white text-neutral-600",
  running: "border-neutral-950 bg-neutral-950 text-white",
  needs_approval: "border-neutral-500 bg-neutral-100 text-neutral-950",
  needs_credentials: "border-amber-400 bg-amber-50 text-amber-950",
  passed: "border-green-800 bg-green-700 text-white ring-1 ring-green-800/30",
  failed: "border-red-700 bg-red-100 text-red-950 ring-1 ring-red-700/30",
  error: "border-red-800 bg-red-800 text-white ring-1 ring-red-900",
  inconclusive: "border-amber-300 bg-amber-50 text-amber-900",
  cancelled: "border-neutral-300 bg-white text-neutral-500",
};

export default function StatusBadge({ status, hasBug }: { status: RunStatus; hasBug?: boolean }) {
  const style = status === "failed" && hasBug ? "border-neutral-950 bg-neutral-950 text-white" : (STYLES[status] ?? "border-neutral-300 bg-neutral-50 text-neutral-700");
  return <span className={`inline-flex shrink-0 items-center rounded-sm border px-2 py-0.5 text-[10px] font-semibold tracking-wider ${style}`}>{statusLabel(status, hasBug).toUpperCase()}</span>;
}
