"use client";

import { useState } from "react";
import RecentRuns from "@/components/RecentRuns";
import ResultPanel from "@/components/ResultPanel";
import RunForm from "@/components/RunForm";
import RunView from "@/components/RunView";
import ScenarioPicker from "@/components/ScenarioPicker";
import { API_URL } from "@/lib/api";
import { useConfig } from "@/hooks/useConfig";
import { useRunStream } from "@/hooks/useRunStream";
import { useRuns } from "@/hooks/useRuns";

export default function Home() {
  const [selected, setSelected] = useState<string | null>(null);
  const config = useConfig();
  const { runs, loading, error, refresh } = useRuns();
  const state = useRunStream(selected, refresh); // refresh the list when a run finishes

  function handleCreated(runId: string) {
    setSelected(runId);
    void refresh();
  }

  return (
    <div className="min-h-screen">
      <header className="flex flex-wrap items-center justify-between gap-2 bg-gray-900 px-6 py-3 text-white">
        <div className="flex flex-wrap items-baseline gap-3">
          <h1 className="text-xl font-bold">TestFlow AI</h1>
          <span className="text-sm text-gray-300">Plain-English tests for any website</span>
        </div>
        <span className="rounded-full border border-gray-400 px-3 py-1 text-xs text-gray-200">API: {API_URL || "this site"}</span>
      </header>

      {config?.demo_mode && (
        <p className="bg-teal-900 px-6 py-2 text-sm text-teal-50">
          Live demo: a real browser runs the agent on a practice shop you can see in the screenshots.
          {config.replay
            ? " The AI's answers are recordings of earlier runs, so the demo uses no AI quota and always behaves the same."
            : ""}
        </p>
      )}

      <main className="mx-auto flex max-w-[1360px] flex-wrap items-start gap-5 px-6 py-5">
        <div className="flex w-full flex-col gap-5 lg:w-80 lg:shrink-0">
          {config === null ? (
            <div aria-busy="true" className="h-72 animate-pulse rounded-xl bg-gray-200" />
          ) : config.demo_mode ? (
            <ScenarioPicker scenarios={config.scenarios} onCreated={handleCreated} />
          ) : (
            <RunForm onCreated={handleCreated} />
          )}
          <RecentRuns
            runs={runs} loading={loading} error={error}
            selected={selected} onSelect={setSelected} onRetry={refresh}
          />
        </div>

        <div className="min-w-0 flex-1 basis-[420px]">
          <RunView state={state} />
        </div>

        <div className="w-full lg:w-96 lg:shrink-0">
          <ResultPanel state={state} />
        </div>
      </main>
    </div>
  );
}
