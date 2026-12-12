
"use client";

import { useEffect, useState } from "react";
import RecentRuns from "@/components/RecentRuns";
import ResultPanel from "@/components/ResultPanel";
import RunForm from "@/components/RunForm";
import RunView from "@/components/RunView";
import ScenarioPicker from "@/components/ScenarioPicker";
import SavedTests from "@/components/SavedTests";
import TestSuites from "@/components/TestSuites";
import type { SavedTest } from "@/lib/types";
import {
  API_URL,
  getApiKey,
  setApiKey,
  clearApiKey,
} from "@/lib/api";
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

  const hasAccess =
    config?.demo_mode === true || (keyReady && hasKey);

  const { runs, loading, error, refresh } = useRuns(
    4000,
    hasAccess,
  );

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

  const needsKey =
    config !== null && !config.demo_mode && keyReady && !hasKey;

  return (
    <div className="min-h-screen">
      <header className="flex flex-wrap items-center justify-between gap-2 bg-gray-900 px-6 py-3 text-white">
        <div className="flex flex-wrap items-baseline gap-3">
          <h1 className="text-xl font-bold">TestFlow AI</h1>
          <span className="text-sm text-gray-300">
            Plain-English tests for any website
          </span>
        </div>

        <div className="flex items-center gap-3">
          <span className="rounded-full border border-gray-400 px-3 py-1 text-xs text-gray-200">
            API: {API_URL || "this site"}
          </span>

          {hasAccess && config && !config.demo_mode && (
            <button
              type="button"
              onClick={handleClearKey}
              className="rounded border border-gray-500 px-3 py-1 text-xs text-gray-200 hover:bg-gray-700"
            >
              Sign out
            </button>
          )}
        </div>
      </header>

      {config?.demo_mode && (
        <p className="bg-teal-900 px-6 py-2 text-sm text-teal-50">
          Live demo: a real browser runs the agent on a practice shop you can see in the screenshots.
          {config.replay
            ? " The AI's answers are recordings of earlier runs, so the demo uses no AI quota and always behaves the same."
            : ""}
        </p>
      )}

      {config === null ? (
        <main className="mx-auto max-w-xl px-6 py-12">
          <div
            aria-busy="true"
            className="h-56 animate-pulse rounded-xl bg-gray-200"
          />
        </main>
      ) : needsKey ? (
        <main className="mx-auto max-w-md px-6 py-16">
          <section className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm">
            <h2 className="text-xl font-semibold text-gray-900">
              Authenticate with TestFlow
            </h2>

            <p className="mt-2 text-sm text-gray-600">
              Enter the API key supplied by the TestFlow administrator.
              It will remain in this browser session only.
            </p>

            <form onSubmit={handleKeySubmit} className="mt-5 space-y-4">
              <label
                htmlFor="api-key"
                className="block text-sm font-medium text-gray-700"
              >
                API key
              </label>

              <input
                id="api-key"
                type="password"
                autoComplete="off"
                value={keyInput}
                onChange={(event) => setKeyInput(event.target.value)}
                placeholder="Enter your API key"
                required
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm text-gray-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
              />

              <button
                type="submit"
                className="w-full rounded-lg bg-gray-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-gray-700"
              >
                Connect
              </button>
            </form>
          </section>
        </main>
      ) : (
        <main className="mx-auto flex max-w-[1360px] flex-wrap items-start gap-5 px-6 py-5">
          <div className="flex w-full flex-col gap-5 lg:w-80 lg:shrink-0">
            {config.demo_mode ? (
              <ScenarioPicker
                scenarios={config.scenarios}
                onCreated={handleCreated}
              />
            ) : (
              <RunForm onCreated={handleCreated} selectedTest={savedTest} />
            )}

            <SavedTests refreshToken={savedTestsVersion} onUse={setSavedTest} />
            <TestSuites />

            <RecentRuns
              runs={runs}
              loading={loading}
              error={error}
              selected={selected}
              onSelect={setSelected}
              onRetry={refresh}
            />
          </div>

          <div className="min-w-0 flex-1 basis-[420px]">
            <RunView state={state} />
          </div>

          <div className="w-full lg:w-96 lg:shrink-0">
            <ResultPanel state={state} onSaved={() => setSavedTestsVersion((version) => version + 1)} />
          </div>
        </main>
      )}
    </div>
  );
}
