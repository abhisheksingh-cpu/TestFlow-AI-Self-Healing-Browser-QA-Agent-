"use client";

import { useState } from "react";

export type RunStatus = "QUEUED" | "RUNNING" | "PASS" | "FAIL" | "INCONCLUSIVE";

export type RunStep = { id: string; title: string; status: RunStatus };
export type Requirement = { id: string; description: string; verifier: string; supported: boolean };
export type Evidence = { id: string; kind: "screenshot"; label: string; hash: string };

export type RunData = {
  status: RunStatus;
  steps: RunStep[];
  requirements: Requirement[];
  evidence: Evidence[];
};

// This mock keeps the same data shape that the real run API will provide.
export function useRun() {
  const [run] = useState<RunData>({
    status: "QUEUED",
    steps: [],
    requirements: [
      { id: "req-title", description: "Title is “Artificial intelligence”", verifier: "page.title@1 · exact", supported: true },
      { id: "req-screenshot", description: "Capture a screenshot", verifier: "evidence.screenshot@1 · min 1", supported: true },
      { id: "req-action", description: "Open the page · report the result", verifier: "action and harness output", supported: false },
    ],
    evidence: [],
  });

  return { run };
}
