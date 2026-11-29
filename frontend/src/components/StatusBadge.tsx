import { statusLabel } from "@/lib/format";
import type { RunStatus } from "@/lib/types";

const STYLES: Record<RunStatus, string> = {
  queued: "bg-gray-200 text-gray-800",
  running: "bg-blue-100 text-blue-900",
  needs_approval: "bg-indigo-100 text-indigo-900",
  passed: "bg-green-100 text-green-800",
  failed: "bg-amber-100 text-amber-900",
  error: "bg-red-100 text-red-800",
  cancelled: "bg-gray-200 text-gray-800",
};

export default function StatusBadge({ status, hasBug }: { status: RunStatus; hasBug?: boolean }) {
  const style = status === "failed" && hasBug ? "bg-red-100 text-red-800" : STYLES[status];
  return (
    <span className={`inline-flex shrink-0 items-center rounded-full px-2.5 py-0.5 text-xs font-bold ${style}`}>
      {statusLabel(status, hasBug).toUpperCase()}
    </span>
  );
}
