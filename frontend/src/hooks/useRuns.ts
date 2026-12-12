
"use client";

import { useCallback, useEffect, useState } from "react";
import { listRuns } from "@/lib/api";
import type { RunSummary } from "@/lib/types";

export function useRuns(intervalMs = 4000, enabled = true) {
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    if (!enabled) return;

    try {
      setRuns(await listRuns());
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load runs");
    } finally {
      setLoading(false);
    }
  }, [enabled]);

  useEffect(() => {
    if (!enabled) return;

    void refresh();

    const timer = setInterval(() => {
      if (!document.hidden) void refresh();
    }, intervalMs);

    return () => clearInterval(timer);
  }, [refresh, intervalMs, enabled]);

  return { runs, loading, error, refresh };
}
