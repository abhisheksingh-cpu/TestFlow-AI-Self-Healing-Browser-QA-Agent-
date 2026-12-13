"use client";

import { useEffect, useState } from "react";
import { createRun, createSuite, deleteSuite, fetchRun, listSavedTests, listSuites } from "@/lib/api";
import type { SavedTest, TestSuite } from "@/lib/types";
import ErrorBanner from "./ErrorBanner";

const TERMINAL = new Set(["passed", "failed", "error", "cancelled"]);

export default function TestSuites() {
  const [tests, setTests] = useState<SavedTest[]>([]);
  const [suites, setSuites] = useState<TestSuite[]>([]);
  const [name, setName] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    const [saved, groups] = await Promise.all([listSavedTests(), listSuites()]);
    setTests(saved);
    setSuites(groups);
  }

  useEffect(() => {
    let active = true;
    Promise.all([listSavedTests(), listSuites()])
      .then(([saved, groups]) => { if (active) { setTests(saved); setSuites(groups); } })
      .catch((err) => { if (active) setError(err instanceof Error ? err.message : "Could not load suites"); });
    return () => { active = false; };
  }, []);

  async function saveSuite(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!name.trim() || selected.length === 0) return;
    setBusy(true); setError(null);
    try {
      await createSuite({ name: name.trim(), test_ids: selected });
      setName(""); setSelected([]);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create suite");
    } finally { setBusy(false); }
  }

  async function runSuite(suite: TestSuite) {
    const suiteTests = suite.test_ids.map((id) => tests.find((test) => test.id === id)).filter((test): test is SavedTest => Boolean(test));
    if (!suiteTests.length) return setError("This suite has no available saved tests.");
    setBusy(true); setError(null);
    const results: string[] = [];
    try {
      for (let index = 0; index < suiteTests.length; index++) {
        const test = suiteTests[index];
        setProgress(`Running ${index + 1}/${suiteTests.length}: ${test.name}`);
        const started = await createRun({ url: test.url, goal: test.goal });
        let run = await fetchRun(started.run_id);
        // Approval pauses are still active runs. Keep waiting long enough for the
        // configured human-approval window and tell the user where to approve it.
        const deadline = Date.now() + 600_000;
        while (!TERMINAL.has(run.status) && Date.now() < deadline) {
          if (run.status === "needs_approval") {
            setProgress(`Waiting for approval on ${test.name}. Select this run in Recent runs and approve or reject the requested action.`);
          }
          await new Promise((resolve) => setTimeout(resolve, 1500));
          run = await fetchRun(started.run_id);
        }
        if (!TERMINAL.has(run.status)) {
          results.push(`${test.name}: TIMED OUT — suite stopped; this run may still be active`);
          break;
        }
        results.push(`${test.name}: ${run.status.toUpperCase()}`);
        if (run.status === "needs_approval") break;
      }
      setProgress(`Suite complete — ${results.filter((r) => r.endsWith("PASSED")).length}/${results.length} passed\n${results.join("\n")}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Suite execution stopped");
    } finally { setBusy(false); }
  }

  async function removeSuite(id: string) {
    setBusy(true); setError(null);
    try { await deleteSuite(id); await refresh(); }
    catch (err) { setError(err instanceof Error ? err.message : "Could not delete suite"); }
    finally { setBusy(false); }
  }

  return (
    <section aria-labelledby="suites-title" className="rounded-xl border border-gray-200 bg-white p-5">
      <h2 id="suites-title" className="mb-2 text-base font-semibold">Test suites</h2>
      <p className="mb-3 text-xs text-gray-600">Group saved tests and execute them sequentially. Each run is recorded in Recent runs.</p>
      {error && <ErrorBanner message={error} />}
      <form onSubmit={saveSuite} className="space-y-2">
        <label className="block text-sm font-medium" htmlFor="suite-name">Suite name</label>
        <input id="suite-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={100} required placeholder="e.g. Checkout regression" className="w-full rounded-lg border border-gray-400 px-3 py-2 text-sm" />
        <p className="text-xs font-semibold text-gray-700">Choose tests to include</p>
        {tests.length === 0 ? (
          <div className="rounded-lg border border-dashed border-gray-300 bg-gray-50 p-3">
            <p className="text-sm font-medium text-gray-800">No saved tests yet</p>
            <p className="mt-1 text-xs text-gray-600">Create and run a test first. When it passes, choose “Save this test for reuse” in the Result panel. You only need to save it once—adding it to a suite never requires rerunning it.</p>
          </div>
        ) : (
          <div className="max-h-40 space-y-2 overflow-y-auto rounded-lg border border-gray-200 p-2">
            {tests.map((test) => (
              <label key={test.id} className="flex items-start gap-2 text-sm">
                <input type="checkbox" checked={selected.includes(test.id)} onChange={(e) => setSelected((current) => e.target.checked ? [...current, test.id] : current.filter((id) => id !== test.id))} />
                <span className="min-w-0"><span className="block font-medium">{test.name}</span><span className="block truncate text-xs text-gray-600">{test.goal}</span></span>
              </label>
            ))}
          </div>
        )}
        <button type="submit" disabled={busy || tests.length === 0 || !name.trim() || selected.length === 0} className="w-full rounded-lg bg-teal-700 px-3 py-2 text-sm font-semibold text-white disabled:opacity-50">Create suite</button>
      </form>
      {suites.length > 0 && <div className="mt-4 space-y-2">
        <h3 className="text-sm font-semibold">Your suites</h3>
        {suites.map((suite) => (
          <div key={suite.id} className="rounded-lg border border-gray-200 p-3">
            <p className="text-sm font-semibold">{suite.name}</p>
            <p className="text-xs text-gray-600">{suite.test_ids.length} saved tests</p>
            <div className="mt-2 flex gap-3">
              <button type="button" disabled={busy} onClick={() => void runSuite(suite)} className="text-xs font-semibold text-teal-800 hover:underline disabled:opacity-50">Run suite</button>
              <button type="button" disabled={busy} onClick={() => void removeSuite(suite.id)} className="text-xs text-red-700 hover:underline disabled:opacity-50">Delete</button>
            </div>
          </div>
        ))}
      </div>}
      {busy && <p role="status" className="mt-3 whitespace-pre-line rounded-lg bg-gray-100 p-3 text-xs text-gray-800">{progress || "Working..."}</p>}
      {!busy && progress && <p role="status" className="mt-3 whitespace-pre-line rounded-lg bg-gray-100 p-3 text-xs text-gray-800">{progress}</p>}
    </section>
  );
}
