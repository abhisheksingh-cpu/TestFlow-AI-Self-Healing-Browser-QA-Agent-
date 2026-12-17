"use client";

import { useState, type FormEvent } from "react";
import { createRun } from "@/lib/api";
import ErrorBanner from "./ErrorBanner";

const FIELD = "w-full rounded border border-gray-400 bg-white px-3 py-3 text-base";
const MAX_GOAL_LENGTH = 5000;

export default function RunForm({ onCreated }: { onCreated: (runId: string) => void }) {
  const [url, setUrl] = useState("");
  const [goal, setGoal] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);

    let target: URL;
    try {
      target = new URL(url.trim());
    } catch {
      setError("Enter a complete website URL, including https://");
      return;
    }
    if (target.protocol !== "http:" && target.protocol !== "https:") {
      setError("Only http:// and https:// websites are supported.");
      return;
    }
    if (goal.trim().length < 10) {
      setError("Describe what TestFlow should do in at least 10 characters.");
      return;
    }

    setBusy(true);
    try {
      const result = await createRun({ url: target.toString(), goal: goal.trim(), max_steps: 15 });
      onCreated(result.run_id);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not start the browser run.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      <div>
        <label htmlFor="website-url" className="mb-2 block text-sm font-medium">Website URL</label>
        <input id="website-url" type="url" required placeholder="https://example.com" value={url} onChange={(event) => setUrl(event.target.value)} className={FIELD} />
      </div>
      <div>
        <label htmlFor="test-goal" className="mb-2 block text-sm font-medium">What should TestFlow do?</label>
        <textarea id="test-goal" required minLength={10} maxLength={MAX_GOAL_LENGTH} rows={4} placeholder="Example: Open the menu, visit the About page, and verify that the page heading is visible." value={goal} onChange={(event) => setGoal(event.target.value)} className={FIELD} />
      </div>
      {error && <ErrorBanner message={error} />}
      <button type="submit" disabled={busy} className="rounded bg-black px-6 py-3 font-medium text-white disabled:opacity-60">
        {busy ? "Starting browser..." : "Run"}
      </button>
    </form>
  );
}
