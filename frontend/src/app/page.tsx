"use client";

import { useEffect, useState } from "react";
import RecentRuns from "@/components/RecentRuns";
import ResultPanel from "@/components/ResultPanel";
import RunView from "@/components/RunView";
import ScenarioPicker from "@/components/ScenarioPicker";
import CompanionPanel from "@/components/CompanionPanel";
import SavedTests from "@/components/SavedTests";
import TestSuites from "@/components/TestSuites";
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
      <header className="app-header px-5 py-4 text-white sm:px-7">
        <div className="mx-auto flex max-w-[1480px] flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="brand-mark flex h-10 w-10 items-center justify-center rounded-none border border-white/30 bg-transparent text-xl font-black" aria-hidden="true">✳</div>
            <div>
              <h1 className="text-xl font-extrabold tracking-tight">TestFlow</h1>
              <p className="text-xs text-white/75">Your AI QA teammate</p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-none border border-white/25 bg-transparent px-3 py-1.5 text-[11px] text-white/85">API · {API_URL || "this site"}</span>
            {hasAccess && config && !config.demo_mode && <button type="button" onClick={handleClearKey} className="rounded-none border border-white/30 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-white/15">Sign out</button>}
          </div>
        </div>
      </header>

      {config?.demo_mode && <p className="bg-slate-800 px-6 py-2 text-center text-xs text-white">Live demo: a real browser runs the agent on a practice shop. {config.replay ? "AI responses are recorded so the demo uses no AI quota and behaves consistently." : ""}</p>}

      {config === null ? (
        <main className="mx-auto max-w-xl px-6 py-12"><div aria-busy="true" className="h-56 animate-pulse rounded-[28px] bg-blue-100" /></main>
      ) : needsKey ? (
        <main className="mx-auto max-w-md px-6 py-16">
          <section className="rounded-sm border border-neutral-200 bg-white p-7 shadow-none">
            <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-none border border-neutral-200 bg-white text-2xl text-neutral-950">✳</div>
            <h2 className="text-xl font-extrabold text-slate-900">Welcome to TestFlow</h2>
            <p className="mt-2 text-sm leading-relaxed text-slate-600">Connect your workspace with the API key supplied by the TestFlow administrator. It stays in this browser session only.</p>
            <form onSubmit={handleKeySubmit} className="mt-5 space-y-3">
              <label htmlFor="api-key" className="block text-sm font-bold text-slate-700">API key</label>
              <input id="api-key" type="password" autoComplete="off" value={keyInput} onChange={(event) => setKeyInput(event.target.value)} placeholder="Enter your API key" required className="w-full rounded-sm border border-neutral-300 bg-white px-4 py-3 text-sm text-slate-900 outline-none focus:border-neutral-950 focus:ring-1 focus:ring-neutral-950" />
              <button type="submit" className="companion-send w-full rounded-sm px-4 py-3 text-sm font-bold text-white shadow-lg">Connect workspace</button>
            </form>
          </section>
        </main>
      ) : (
        <main className="mx-auto flex max-w-[1480px] flex-wrap items-start gap-5 px-4 py-6 sm:px-6 lg:gap-6">
          <div className="flex w-full flex-col gap-5 lg:w-[340px] lg:shrink-0">
            {config.demo_mode ? <ScenarioPicker scenarios={config.scenarios} onCreated={handleCreated} /> : <CompanionPanel onCreated={handleCreated} selectedTest={savedTest} runState={state} />}
            <SavedTests refreshToken={savedTestsVersion} onUse={setSavedTest} />
            {!config.demo_mode && <TestSuites />}
            <RecentRuns runs={runs} loading={loading} error={error} selected={selected} onSelect={setSelected} onRetry={refresh} />
          </div>
          <div className="min-w-0 flex-1 basis-[420px] space-y-5">
            <div className="workspace-label flex items-center justify-between px-1">
              <div><p className="text-xs font-bold uppercase tracking-[0.18em] text-neutral-950">Live workspace</p><p className="text-sm font-semibold text-slate-700">Watch your agent think and act</p></div>
              <span className="rounded-none border border-neutral-200 bg-white px-3 py-1 text-[11px] font-bold tracking-wider text-neutral-600 shadow-none">REAL BROWSER</span>
            </div>
            <RunView state={state} />
          </div>
          <div className="w-full lg:w-[340px] lg:shrink-0">
            <div className="mb-3 px-1"><p className="text-xs font-bold uppercase tracking-[0.18em] text-neutral-950">Proof, not promises</p><p className="text-sm font-semibold text-slate-700">Results and evidence</p></div>
            <ResultPanel state={state} onSaved={() => setSavedTestsVersion((version) => version + 1)} />
          </div>
        </main>
      )}
      <footer className="mx-auto max-w-[1480px] px-6 pb-7 pt-2 text-center text-[11px] text-slate-400">TestFlow · AI-assisted browser QA with evidence-backed results</footer>
    </div>
  );
}
