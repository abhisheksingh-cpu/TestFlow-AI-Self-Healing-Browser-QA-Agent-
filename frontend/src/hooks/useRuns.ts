"use client";

import { useCallback, useEffect, useState } from "react";
import { listRuns } from "@/lib/api";
import type { RunSummary } from "@/lib/types";

/** The list of recent runs, refreshed every few seconds while the tab is visible. */
export function useRuns(intervalMs = 4000) {
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setRuns(await listRuns());
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load runs");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = setInterval(() => {
      if (!document.hidden) void refresh();
    }, intervalMs);
    return () => clearInterval(timer);
  }, [refresh, intervalMs]);

  return { runs, loading, error, refresh };
}
