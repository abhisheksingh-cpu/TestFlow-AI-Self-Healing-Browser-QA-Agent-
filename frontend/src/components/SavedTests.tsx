"use client";

import { useEffect, useState } from "react";
import { deleteSavedTest, listSavedTests } from "@/lib/api";
import type { SavedTest } from "@/lib/types";
import ErrorBanner from "./ErrorBanner";

export default function SavedTests({
  refreshToken,
  onUse,
}: {
  refreshToken: number;
  onUse: (test: SavedTest) => void;
}) {
  const [tests, setTests] = useState<SavedTest[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void listSavedTests()
      .then((items) => { if (active) { setTests(items); setError(null); } })
      .catch((err) => { if (active) setError(err instanceof Error ? err.message : "Could not load saved tests"); });
    return () => { active = false; };
  }, [refreshToken]);

  async function remove(id: string) {
    setBusyId(id);
    setError(null);
    try {
      await deleteSavedTest(id);
      setTests((items) => items.filter((item) => item.id !== id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete saved test");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <details id="saved-tests-nav" className="sidebar-disclosure">
      <summary><span>Saved tests</span><span className="sidebar-disclosure-count">{tests.length}</span></summary>
      <section aria-labelledby="saved-tests-title" className="sidebar-disclosure-content">
      <h2 id="saved-tests-title" className="mb-2 text-base font-semibold">Saved tests</h2>
      {error && <ErrorBanner message={error} />}
      {!error && tests.length === 0 && <p className="text-sm text-gray-600">Save a successful run to reuse it later.</p>}
      <ul className="space-y-2">
        {tests.map((test) => (
          <li key={test.id} className="rounded-lg border border-gray-200 p-2">
            <p className="truncate text-sm font-semibold text-gray-900">{test.name}</p>
            <p className="mt-1 line-clamp-2 text-xs text-gray-600">{test.goal}</p>
            <div className="mt-2 flex gap-3">
              <button type="button" onClick={() => onUse(test)} className="text-xs font-semibold text-teal-800 hover:underline">
                Use test
              </button>
              <button type="button" disabled={busyId === test.id} onClick={() => void remove(test.id)} className="text-xs text-red-700 hover:underline disabled:opacity-50">
                {busyId === test.id ? "Deleting..." : "Delete"}
              </button>
            </div>
          </li>
        ))}
      </ul>
      </section>
    </details>
  );
}
