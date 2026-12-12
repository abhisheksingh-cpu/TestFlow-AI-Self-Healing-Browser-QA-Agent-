"use client";

import { useEffect, useState } from "react";
import RecentRuns from "@/components/RecentRuns";
import ResultPanel from "@/components/ResultPanel";
import RunForm from "@/components/RunForm";
import RunView from "@/components/RunView";
import ScenarioPicker from "@/components/ScenarioPicker";
import SavedTests from "@/components/SavedTests";
import type { SavedTest } from "@/lib/types";
import { API_URL, getApiKey, setApiKey, clearApiKey } from "@/lib/api";
import { useConfig } from "@/hooks/useConfig";
import { useRunStream } from "@/hooks/useRunStream";
import { useRuns } from "@/hooks/useRuns";

export default function Home() {
  const [selected, setSelected] = useState<string | null>(null);
  const [keyReady, setKeyReady] = useState(false);
  const [hasKey, setHasKey] = useState(false);
  const [keyInput, setKeyInput] = useState("");
  const [savedTest, setSavedTest] = useState<SavedTest | null>(null);
  const [savedTestsVersion, setSavedTestsVersion] = useState(0);
  const config = useConfig();

  useEffect(() => {
    setHasKey(Boolean(getApiKey()));
    setKeyReady(true);
  }, []);

  const hasAccess = config?.demo_mode === true || (keyReady && hasKey);
  const { runs, loading, error, refresh } = useRuns(4000, hasAccess);
  const state = useRunStream(hasAccess ? selected : null, refresh);
  const passed = runs.filter((run) => run.status === "passed").length;
  const completed = runs.filter((run) => ["passed", "failed", "error", "cancelled"].includes(run.status)).length;
  const passRate = completed ? Math.round((passed / completed) * 100) : null;

  function handleCreated(runId: string) {
    setSavedTest(null);
    setSelected(runId);
    void refresh();
  }

  function handleKeySubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = keyInput.trim();
    if (!trimmed) return;
    setApiKey(trimmed);
    setHasKey(true);
    setKeyInput("");
    setSelected(null);
    void refresh();
  }

  function handleClearKey() {
    clearApiKey();
    setHasKey(false);
    setSelected(null);
  }

  const needsKey = config !== null && !config.demo_mode && keyReady && !hasKey;

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-20 border-b border-slate-800 bg-slate-950 text-white shadow-lg shadow-slate-950/10">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-4 px-5 py-3.5 sm:px-7">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-teal-500 text-lg font-black text-slate-950 shadow-lg shadow-teal-500/20">T</div>
            <div>
              <h1 className="text-base font-bold tracking-tight">TestFlow <span className="text-teal-400">AI</span></h1>
              <p className="text-[10px] font-medium tracking-[0.14em] text-slate-400">AUTONOMOUS QA WORKSPACE</p>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <span className="hidden rounded-full border border-slate-700 bg-slate-900 px-3 py-1.5 text-[11px] text-slate-400 sm:inline-flex">
              <span className="mr-2 mt-1 h-1.5 w-1.5 rounded-full bg-emerald-400" /> API · {API_URL || "same origin"}
            </span>
            {hasAccess && config && !config.demo_mode && (
              <button type="button" onClick={handleClearKey} className="rounded-lg border border-slate-700 px-3 py-2 text-xs font-semibold text-slate-300 transition hover:border-slate-500 hover:bg-slate-800">Sign out</button>
            )}
          </div>
        </div>
      </header>

      {config?.demo_mode && (
        <div className="border-b border-teal-200 bg-teal-50 px-5 py-2.5 text-center text-xs text-teal-900 sm:text-sm">
          <span className="font-semibold">Live demo</span> · A real browser runs the agent on a practice shop.
          {config.replay ? " AI responses are replayed from recordings, so the demo uses no AI quota." : ""}
        </div>
      )}

      {config === null ? (
        <main className="mx-auto max-w-xl px-6 py-16">
          <div aria-busy="true" className="h-64 animate-pulse rounded-2xl bg-slate-200" />
        </main>
      ) : needsKey ? (
        <main className="mx-auto max-w-md px-5 py-20">
          <section className="panel-card p-7">
            <div className="mb-5 flex h-12 w-12 items-center justify-center rounded-2xl bg-teal-50 text-xl font-black text-teal-800">T</div>
            <p className="eyebrow">SECURE WORKSPACE</p>
            <h2 className="mt-2 text-2xl font-bold tracking-tight text-slate-950">Connect to TestFlow</h2>
            <p className="mt-2 text-sm leading-6 text-slate-500">Enter the API key supplied by the TestFlow administrator. It stays in this browser session only.</p>
            <form onSubmit={handleKeySubmit} className="mt-6 space-y-4">
              <label htmlFor="api-key" className="block text-xs font-semibold text-slate-700">API key</label>
              <input id="api-key" type="password" autoComplete="off" value={keyInput} onChange={(event) => setKeyInput(event.target.value)} placeholder="Enter your API key" required className="field-control" />
              <button type="submit" className="w-full rounded-xl bg-slate-950 px-4 py-3 text-sm font-semibold text-white transition hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-teal-500/20">Connect workspace <span aria-hidden="true">→</span></button>
            </form>
          </section>
        </main>
      ) : (
        <main className="mx-auto max-w-[1600px] px-4 py-6 sm:px-7 lg:py-8">
          <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
            <div>
              <p className="eyebrow">QUALITY ENGINEERING / OVERVIEW</p>
              <h2 className="mt-1 text-2xl font-bold tracking-tight text-slate-950 sm:text-3xl">Testing workspace</h2>
              <p className="mt-1 text-sm text-slate-500">Plan, execute, and inspect browser tests powered by an adaptive AI agent.</p>
            </div>
            <div className="flex gap-2">
              <div className="rounded-xl border border-slate-200 bg-white px-4 py-2.5 shadow-sm">
                <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Recent runs</p>
                <p className="mt-0.5 text-xl font-bold tabular-nums text-slate-900">{runs.length}</p>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white px-4 py-2.5 shadow-sm">
                <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Pass rate</p>
                <p className="mt-0.5 text-xl font-bold tabular-nums text-emerald-700">{passRate === null ? "—" : `${passRate}%`}</p>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-[minmax(280px,340px)_minmax(420px,1fr)_minmax(290px,350px)]">
            <aside className="space-y-5">
              {config.demo_mode ? (
                <ScenarioPicker scenarios={config.scenarios} onCreated={handleCreated} />
              ) : (
                <RunForm onCreated={handleCreated} selectedTest={savedTest} />
              )}
              <SavedTests refreshToken={savedTestsVersion} onUse={setSavedTest} />
              <RecentRuns runs={runs} loading={loading} error={error} selected={selected} onSelect={setSelected} onRetry={refresh} />
            </aside>

            <section className="min-w-0 space-y-5">
              <div className="flex items-center justify-between gap-3 px-1">
                <div>
                  <p className="eyebrow">LIVE EXECUTION</p>
                  <h3 className="mt-1 text-base font-semibold text-slate-900">Run inspector</h3>
                </div>
                <span className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3 py-1.5 text-[11px] font-medium text-slate-500">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" /> Browser telemetry
                </span>
              </div>
              <RunView state={state} />
            </section>

            <aside className="min-w-0 xl:sticky xl:top-24">
              <div className="mb-3 px-1">
                <p className="eyebrow">VERIFICATION</p>
                <h3 className="mt-1 text-base font-semibold text-slate-900">Run outcome</h3>
              </div>
              <ResultPanel state={state} onSaved={() => setSavedTestsVersion((version) => version + 1)} />
            </aside>
          </div>
          <footer className="mt-10 border-t border-slate-200 py-5 text-center text-[11px] text-slate-400">
            TestFlow AI · Browser automation with verifiable execution evidence
          </footer>
        </main>
      )}
    </div>
  );
}
