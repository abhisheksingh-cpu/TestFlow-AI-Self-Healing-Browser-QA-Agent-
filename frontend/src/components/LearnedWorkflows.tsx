"use client";

import { useCallback, useEffect, useState } from "react";
import { createRun, deleteWorkflow, listWorkflows } from "@/lib/api";
import type { LearnedWorkflow } from "@/lib/types";

export default function LearnedWorkflows({ onCreated }: { onCreated: (runId: string) => void }) {
  const [items, setItems] = useState<LearnedWorkflow[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try { setItems(await listWorkflows()); setError(null); }
    catch (err) { setError(err instanceof Error ? err.message : "Could not load learned workflows."); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  async function runAsTest(workflow: LearnedWorkflow) {
    setBusyId(workflow.id); setError(null);
    const actions = workflow.events.map((event, index) => {
      const label = event.label ? ` (“${event.label}”)` : "";
      const action = event.kind === "navigate" ? "Observe the page" : event.kind === "submit" ? "Inspect the form submission outcome" : "Interact with the page";
      return `${index + 1}. ${action}${label} at ${new URL(event.url).pathname || "/"}`;
    });
    const goal = [
      `Replay this observed workflow as a QA verification on ${workflow.origin}.`,
      "Follow the observed sequence and verify each visible state transition.",
      ...actions,
      "IMPORTANT SAFETY BOUNDARY: do not publish content, send messages, submit an order, make a payment, delete data, or perform another irreversible external action. Stop immediately before such a final action and report what approval or manual step is required.",
      "Report each verified step and any difference from the observed routine."
    ].join("\n");
    try {
      const result = await createRun({ url: workflow.origin, goal, max_steps: 20 });
      onCreated(result.run_id);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not start workflow test."); }
    finally { setBusyId(null); }
  }

  async function remove(workflow: LearnedWorkflow) {
    if (!window.confirm(`Delete the saved workflow “${workflow.name}”?`)) return;
    try { await deleteWorkflow(workflow.id); setItems((current) => current.filter((item) => item.id !== workflow.id)); }
    catch (err) { setError(err instanceof Error ? err.message : "Could not delete workflow."); }
  }

  return (
    <section className="learned-workflows" aria-label="Learned browser workflows">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-xs font-semibold text-[#35443a]">Learned workflows</h2>
        <button type="button" onClick={() => void refresh()} className="text-[10px] text-[#718076] hover:text-[#287747]">Refresh</button>
      </div>
      <p className="mt-1 text-[10px] leading-relaxed text-[#8a968d]">Routines you explicitly saved with the Chrome observer.</p>
      {loading ? <p className="py-3 text-xs text-[#87938a]">Loading workflows…</p> : items.length === 0 ? (
        <p className="py-3 text-xs leading-relaxed text-[#87938a]">No learned workflows yet. Install the TestFlow Observer extension and record a routine.</p>
      ) : (
        <div className="mt-2 space-y-2">
          {items.map((item) => (
            <div key={item.id} className="rounded-lg border border-[#e5ece6] bg-white p-2.5">
              <p className="truncate text-xs font-semibold text-[#35443a]">{item.name}</p>
              <p className="mt-0.5 truncate text-[10px] text-[#87938a]">{item.origin} · {item.events.length} observed events</p>
              <div className="mt-2 flex items-center gap-2">
                <button type="button" disabled={busyId !== null} onClick={() => void runAsTest(item)} className="rounded-md bg-[#287747] px-2.5 py-1.5 text-[10px] font-semibold text-white disabled:opacity-50">{busyId === item.id ? "Starting…" : "Run as QA test"}</button>
                <button type="button" onClick={() => void remove(item)} className="text-[10px] text-[#89958c] hover:text-red-700">Delete</button>
              </div>
            </div>
          ))}
        </div>
      )}
      {error && <p role="alert" className="mt-2 text-[10px] text-red-700">{error}</p>}
    </section>
  );
}
