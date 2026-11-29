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
    <section aria-labelledby="recent-title" className="rounded-xl border border-gray-200 bg-white p-5">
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
              className={`flex w-full items-center justify-between gap-2 rounded-lg px-2 py-2 text-left text-sm hover:bg-gray-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-600 ${
                run.id === selected ? "bg-indigo-50" : ""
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
