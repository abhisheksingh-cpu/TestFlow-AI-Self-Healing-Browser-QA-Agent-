import { statusLabel } from "@/lib/format";
import type { RunStatus } from "@/lib/types";

const STYLES: Record<RunStatus, string> = {
  queued: "border-neutral-300 bg-white text-neutral-600",
  running: "border-neutral-950 bg-neutral-950 text-white",
  needs_approval: "border-neutral-500 bg-neutral-100 text-neutral-950",
  passed: "border-neutral-700 bg-neutral-100 text-neutral-950",
  failed: "border-neutral-700 bg-neutral-100 text-neutral-950",
  error: "border-neutral-950 bg-neutral-950 text-white",
  cancelled: "border-neutral-300 bg-white text-neutral-500",
};

export default function StatusBadge({ status, hasBug }: { status: RunStatus; hasBug?: boolean }) {
  const style = status === "failed" && hasBug ? "border-neutral-950 bg-neutral-950 text-white" : STYLES[status];
  return <span className={`inline-flex shrink-0 items-center rounded-sm border px-2 py-0.5 text-[10px] font-semibold tracking-wider ${style}`}>{statusLabel(status, hasBug).toUpperCase()}</span>;
}