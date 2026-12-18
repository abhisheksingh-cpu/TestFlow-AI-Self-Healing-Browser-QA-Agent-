"use client";
import { useEffect, useState } from "react";
export type RunStatus = "QUEUED" | "RUNNING" | "PASS" | "FAIL" | "INCONCLUSIVE";
export type RunStep = { id: string; title: string; status: RunStatus };
export type Requirement = { id: string; description: string; verifier: string; supported: boolean; claim?: boolean };
export type Evidence = { id: string; kind: "screenshot"; label: string; hash: string };
export type RunData = { status: RunStatus; steps: RunStep[]; requirements: Requirement[]; evidence: Evidence[]; reason?: string; activeStep: number };
const stepTitles = ["Opening the page...", "Looking around carefully...", "Taking a screenshot. Say cheese!", "Checking the title with a deterministic verifier..."];
// This mock keeps the same data shape that the real run API will provide.
export function useRun() {
  const [run, setRun] = useState<RunData>({
    status: "QUEUED", steps: [],
    requirements: [
      { id: "req-title", description: "Title is “Artificial intelligence”", verifier: "page.title@1 · exact", supported: true },
      { id: "req-screenshot", description: "Capture a screenshot", verifier: "evidence.screenshot@1 · min 1", supported: true },
      { id: "req-action", description: "Open the page · report the result", verifier: "action and harness output", supported: true, claim: false },
    ],
    evidence: [], activeStep: 0,
  });
  useEffect(() => {
    if (run.status !== "RUNNING") return;
    // Reduced-motion users get the completed mock state without animated steps.
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setRun((current) => ({ ...current, status: "PASS", activeStep: 4,
        steps: stepTitles.map((title) => ({ id: title, title, status: "PASS" })),
        evidence: [{ id: "ev_01", kind: "screenshot", label: "Screenshot · ev_01", hash: "7c1e…a90f" }] }));
      return;
    }
    let step = 0;
    const timer = window.setInterval(() => {
      step += 1;
      setRun((current) => ({ ...current, activeStep: step,
        steps: stepTitles.slice(0, step).map((title) => ({ id: title, title, status: "PASS" })),
        ...(step === stepTitles.length ? { status: "PASS" as const,
          evidence: [{ id: "ev_01", kind: "screenshot" as const, label: "Screenshot · ev_01", hash: "7c1e…a90f" }] } : {}) }));
      if (step === stepTitles.length) window.clearInterval(timer);
    }, 900);
    return () => window.clearInterval(timer);
  }, [run.status]);
  function startRun() {
    if (run.status === "RUNNING") return;
    setRun((current) => ({ ...current, status: "RUNNING", reason: undefined, activeStep: 0, steps: [], evidence: [] }));
  }
  function cancelRun() {
    if (run.status !== "RUNNING") return;
    setRun((current) => ({ ...current, status: "INCONCLUSIVE", reason: "cancelled" }));
  }
  return { run, startRun, cancelRun, stepTitles };
}
