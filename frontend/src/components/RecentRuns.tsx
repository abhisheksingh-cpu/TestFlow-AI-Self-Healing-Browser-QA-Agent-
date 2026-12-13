import { timeAgo } from "@/lib/format";
import type { RunSummary } from "@/lib/types";
import ErrorBanner from "./ErrorBanner";
import StatusBadge from "./StatusBadge";

interface Props {
  runs: RunSummary[];
  loading: boolean;
  error: string | null;
  selected: string | null;
  onSelect: (runId: string) => void;
  onRetry: () => void;
}

export default function RecentRuns({ runs, loading, error, selected, onSelect, onRetry }: Props) {
  return (
    <section aria-labelledby="recent-title" className="rounded-sm border border-neutral-200 bg-white p-5">
      <h2 id="recent-title" className="mb-2 text-base font-semibold">Recent runs</h2>

      {error && <ErrorBanner message={error} onRetry={onRetry} />}

      {loading && !error && (
        <div aria-busy="true" className="space-y-2">
          {[0, 1, 2].map((n) => <div key={n} className="h-10 animate-pulse rounded-lg bg-gray-200" />)}
        </div>
      )}

      {!loading && !error && runs.length === 0 && (
        <p className="text-sm text-gray-600">No runs yet. Start one with the form above.</p>
      )}

      <ul className="space-y-1">
        {runs.map((run) => (
          <li key={run.id}>
            <button
              type="button"
              aria-pressed={run.id === selected}
              onClick={() => onSelect(run.id)}
              className={`flex w-full items-center justify-between gap-2 rounded-sm border-b border-neutral-100 px-2 py-3 text-left text-sm hover:bg-neutral-50 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-neutral-950 ${
                run.id === selected ? "bg-neutral-100" : ""
              }`}
            >
              <span className="min-w-0">
                <span className="block truncate font-medium">{run.goal}</span>
                <span className="block text-xs text-gray-600">{timeAgo(run.created_at)}</span>
              </span>
              <StatusBadge status={run.status} />
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
