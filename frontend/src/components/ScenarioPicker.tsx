"use client";

import { useState, type FormEvent } from "react";
import { createScenarioRun } from "@/lib/api";
import type { ScenarioInfo } from "@/lib/types";
import ErrorBanner from "./ErrorBanner";

/** The public demo's replacement for the run form: choose one of the built-in scenarios. */
export default function ScenarioPicker({
  scenarios,
  onCreated,
}: {
  scenarios: ScenarioInfo[];
  onCreated: (runId: string) => void;
}) {
  const [selected, setSelected] = useState(scenarios[0]?.id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const chosen = scenarios.find((s) => s.id === selected);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await createScenarioRun(selected);
      onCreated(response.run_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start the run");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="rounded-xl border border-gray-200 bg-white p-5">
      <fieldset>
        <legend className="text-base font-semibold">Choose a scenario</legend>
        <div className="mt-3 space-y-2">
          {scenarios.map((scenario) => (
            <label
              key={scenario.id}
              className={`block cursor-pointer rounded-lg border p-3 text-sm focus-within:ring-2 focus-within:ring-teal-600 ${
                scenario.id === selected ? "border-teal-700 bg-teal-50" : "border-gray-300 hover:bg-gray-50"
              }`}
            >
              <input
                type="radio"
                name="scenario"
                value={scenario.id}
                checked={scenario.id === selected}
                onChange={() => setSelected(scenario.id)}
                className="mr-2 accent-teal-700"
              />
              <span className="font-semibold">{scenario.title}</span>
              <span className="mt-1 block text-gray-700">{scenario.description}</span>
            </label>
          ))}
        </div>
      </fieldset>

      {chosen && (
        <p className="mt-3 text-xs text-gray-700">
          <span className="font-semibold">Goal given to the agent:</span> {chosen.goal}
        </p>
      )}
      {error && <div className="mt-3"><ErrorBanner message={error} /></div>}

      <button
        type="submit"
        disabled={busy || !selected}
        className="mt-4 w-full rounded-lg bg-teal-700 px-4 py-3 text-sm font-semibold text-white hover:bg-teal-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-600 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60"
      >
        {busy ? "Starting..." : "Run scenario"}
      </button>
    </form>
  );
}
