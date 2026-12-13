"use client";

import { useCallback, useEffect, useState } from "react";
import {
  createSuite,
  deleteSuite,
  fetchSuiteExecution,
  listSavedTests,
  listSuites,
  listSuiteExecutions,
  startSuiteExecution,
} from "@/lib/api";
import type { SavedTest, SuiteExecution, TestSuite } from "@/lib/types";
import ErrorBanner from "./ErrorBanner";

const TERMINAL = new Set(["passed", "failed", "error", "cancelled"]);

type ExecutionMap = Record<string, SuiteExecution[]>;

export default function TestSuites() {
  const [tests, setTests] = useState<SavedTest[]>([]);
  const [suites, setSuites] = useState<TestSuite[]>([]);
  const [executions, setExecutions] = useState<ExecutionMap>({});
  const [name, setName] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState("");
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    const [saved, groups] = await Promise.all([listSavedTests(), listSuites()]);
    const history = await Promise.all(groups.map(async (suite) => [
      suite.id,
      await listSuiteExecutions(suite.id),
    ] as const));
    setTests(saved);
    setSuites(groups);
    setExecutions(Object.fromEntries(history));
  }, []);

  useEffect(() => {
    let active = true;
    refresh().catch((err) => {
      if (active) setError(err instanceof Error ? err.message : "Could not load suites");
    });
    return () => { active = false; };
  }, [refresh]);

  // Resume observing active executions after a dashboard refresh or tab revisit.
  useEffect(() => {
    const activeExecutions = Object.values(executions).flat().filter((item) => !TERMINAL.has(item.status));
    if (!activeExecutions.length) return;
    const timer = window.setInterval(() => {
      for (const item of activeExecutions) {
        void fetchSuiteExecution(item.id).then((updated) => {
          setExecutions((current) => ({
            ...current,
            [updated.suite_id]: [
              updated,
              ...(current[updated.suite_id] ?? []).filter((old) => old.id !== updated.id),
            ],
          }));
        }).catch(() => {
          // A temporary polling failure should not erase the last known execution state.
        });
      }
    }, 2000);
    return () => window.clearInterval(timer);
  }, [executions]);

  async function saveSuite(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!name.trim() || selected.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      await createSuite({ name: name.trim(), test_ids: selected });
      setName("");
      setSelected([]);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create suite");
    } finally {
      setBusy(false);
    }
  }

  async function runSuite(suite: TestSuite) {
    setBusy(true);
    setError(null);
    setProgress(`Starting ${suite.name} on the TestFlow server...`);
    try {
      let execution = await startSuiteExecution(suite.id);
      setExecutions((current) => ({
        ...current,
        [suite.id]: [execution, ...(current[suite.id] ?? [])],
      }));
      const deadline = Date.now() + 3_600_000;
      while (!TERMINAL.has(execution.status) && Date.now() < deadline) {
        const completed = execution.results.filter((result) => TERMINAL.has(result.status)).length;
        setProgress(`Running ${suite.name}: ${completed}/${suite.test_ids.length} tests finished. You can leave this page; the server will continue the suite.`);
        await new Promise((resolve) => window.setTimeout(resolve, 1500));
        execution = await fetchSuiteExecution(execution.id);
        setExecutions((current) => ({
          ...current,
          [suite.id]: [execution, ...(current[suite.id] ?? []).filter((item) => item.id !== execution.id)],
        }));
      }
      if (!TERMINAL.has(execution.status)) {
        setProgress("Still running on the server. Reopen the dashboard later to see the final result.");
      } else {
        setProgress(execution.summary ?? `Suite finished: ${execution.status.toUpperCase()}`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Suite execution could not be started");
    } finally {
      setBusy(false);
    }
  }

  async function removeSuite(id: string) {
    setBusy(true);
    setError(null);
    try {
      await deleteSuite(id);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete suite");
    } finally {
      setBusy(false);
    }
  }

  return (
    <details id="test-suites-nav" className="sidebar-disclosure">
      <summary><span>Test suites</span><span className="sidebar-disclosure-count">{suites.length}</span></summary>
      <section aria-labelledby="suites-title" className="sidebar-disclosure-content">
      <h2 id="suites-title" className="mb-2 text-base font-semibold">Test suites</h2>
      <p className="mb-3 text-xs text-gray-600">
        Group saved tests, run them sequentially on the server, and track every execution.
        Closing this page will not stop a suite.
      </p>
      {error && <ErrorBanner message={error} />}
      <form onSubmit={saveSuite} className="space-y-2">
        <label className="block text-sm font-medium" htmlFor="suite-name">Suite name</label>
        <input
          id="suite-name"
          value={name}
          onChange={(event) => setName(event.target.value)}
          maxLength={100}
          required
          placeholder="e.g. Checkout regression"
          className="w-full rounded-lg border border-gray-400 px-3 py-2 text-sm"
        />
        <p className="text-xs font-semibold text-gray-700">Choose tests to include</p>
        {tests.length === 0 ? (
          <div className="rounded-lg border border-dashed border-gray-300 bg-gray-50 p-3">
            <p className="text-sm font-medium text-gray-800">No saved tests yet</p>
            <p className="mt-1 text-xs text-gray-600">
              Create and run a test first. When it passes, choose “Save this test for reuse” in
              the Result panel. Save it once; adding it to a suite never requires rerunning it.
            </p>
          </div>
        ) : (
          <div className="max-h-40 space-y-2 overflow-y-auto rounded-lg border border-gray-200 p-2">
            {tests.map((test) => (
              <label key={test.id} className="flex items-start gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={selected.includes(test.id)}
                  onChange={(event) => setSelected((current) =>
                    event.target.checked
                      ? [...current, test.id]
                      : current.filter((id) => id !== test.id)
                  )}
                />
                <span className="min-w-0">
                  <span className="block font-medium">{test.name}</span>
                  <span className="block truncate text-xs text-gray-600">{test.goal}</span>
                </span>
              </label>
            ))}
          </div>
        )}
        <button
          type="submit"
          disabled={busy || tests.length === 0 || !name.trim() || selected.length === 0}
          className="w-full rounded-lg bg-teal-700 px-3 py-2 text-sm font-semibold text-white disabled:opacity-50"
        >
          Create suite
        </button>
      </form>

      {suites.length > 0 && (
        <div className="mt-4 space-y-3">
          <h3 className="text-sm font-semibold">Your suites</h3>
          {suites.map((suite) => {
            const latest = executions[suite.id]?.[0];
            return (
              <div key={suite.id} className="rounded-lg border border-gray-200 p-3">
                <p className="text-sm font-semibold">{suite.name}</p>
                <p className="text-xs text-gray-600">{suite.test_ids.length} saved tests</p>
                {latest && (
                  <div className="mt-2 rounded-md bg-gray-50 p-2">
                    <p className="text-xs font-semibold">
                      Latest execution: <span className="uppercase">{latest.status}</span>
                    </p>
                    {latest.summary && <p className="mt-1 text-xs text-gray-600">{latest.summary}</p>}
                    <ul className="mt-1 space-y-1">
                      {latest.results.map((result) => (
                        <li key={result.test_id} className="text-xs text-gray-700">
                          {result.test_name}: <span className="font-semibold">{result.status.replace("_", " ")}</span>
                          {result.run_id && <span className="text-gray-500"> · run {result.run_id.slice(0, 8)}</span>}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                <div className="mt-2 flex gap-3">
                  <button
                    type="button"
                    disabled={busy || (latest ? !TERMINAL.has(latest.status) : false)}
                    onClick={() => void runSuite(suite)}
                    className="text-xs font-semibold text-teal-800 hover:underline disabled:opacity-50"
                  >
                    Run suite
                  </button>
                  <button
                    type="button"
                    disabled={busy || (latest ? !TERMINAL.has(latest.status) : false)}
                    onClick={() => void removeSuite(suite.id)}
                    className="text-xs text-red-700 hover:underline disabled:opacity-50"
                  >
                    Delete
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
      {busy && <p role="status" className="mt-3 whitespace-pre-line rounded-lg bg-gray-100 p-3 text-xs text-gray-800">{progress || "Working..."}</p>}
      {!busy && progress && <p role="status" className="mt-3 whitespace-pre-line rounded-lg bg-gray-100 p-3 text-xs text-gray-800">{progress}</p>}
      </section>
    </details>
  );
}
