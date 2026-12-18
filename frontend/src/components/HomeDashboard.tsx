"use client";
import { useState } from "react";
import { useRun } from "@/hooks/useRun";
import BrowserPanel from "@/components/BrowserPanel";
import type { RunStatus } from "@/hooks/useRun";

function Flo({ status, activeStep }: { status: RunStatus; activeStep: number }) {
  const message = status === "PASS" ? "Done! The verifiers say PASS."
    : status === "FAIL" ? "The verifier found a mismatch. The backend result is FAIL."
    : status === "INCONCLUSIVE" ? "I couldn't confirm every requirement. Check the run details."
    : status === "RUNNING" ? (activeStep === 1 ? "Opening the page..." : activeStep === 2 ? "Looking around carefully..." : "Taking a screenshot. Say cheese!")
    : "Hi! I'm Flo. Tell me what to test and I'll check it for you.";
  const antenna = status === "PASS" ? "#34D399" : status === "RUNNING" ? "#FBBF24" : "#71717A";
  return (
    <div className="tf-flo-row">
      <div className="tf-flo" role="img" aria-label="Flo, the TestFlow assistant">
        <svg viewBox="0 0 64 64" aria-hidden="true">
          <rect x="8" y="13" width="48" height="43" rx="14" fill="#FAFAFA" />
          <rect x="14" y="20" width="36" height="29" rx="9" fill="#18181B" />
          <circle cx="25" cy="33" r="3.5" fill="#34D399" /><circle cx="39" cy="33" r="3.5" fill="#34D399" />
          <path d={status === "RUNNING" ? "M26 43 H38" : "M25 40 Q32 48 39 40"} fill="none" stroke="#34D399" strokeWidth="2" strokeLinecap="round" />
          <circle cx="17" cy="42" r="2.5" fill="#F9A8D4" /><circle cx="47" cy="42" r="2.5" fill="#F9A8D4" />
          <path d="M32 13 V7" stroke="#A1A1AA" strokeWidth="2" strokeLinecap="round" /><circle cx="32" cy="5" r="3" fill={antenna} />
        </svg>
      </div>
      <div className="tf-flo-bubble">{message}</div>
    </div>
  );
}

function ContractReview({ requirements, onConfirm, status }: {
  requirements: ReturnType<typeof useRun>["run"]["requirements"];
  onConfirm: () => void;
  status: RunStatus;
}) {
  const running = status === "RUNNING";
  const completed = status === "PASS" || status === "FAIL" || status === "INCONCLUSIVE";
  return (
    <section className="tf-card tf-contract">
      <div className="tf-card-heading"><div><h2>Review contract</h2><p>Nothing runs until you confirm.</p></div><span className="tf-tag">Draft v1</span></div>
      {requirements.map((item) => (
        <div className="tf-requirement" key={item.id}>
          <div><strong>{item.description}</strong><small>{item.verifier}</small></div>
          <span className={!item.supported ? "tf-unverified" : item.claim === false ? "tf-no-claim" : "tf-verifiable"}>{!item.supported ? "Can’t verify" : item.claim === false ? "No claim" : "Verifiable"}</span>
        </div>
      ))}
      <div className="tf-contract-footer"><span>Best possible verdict: <strong>PASS</strong></span>
        <div><button className="tf-button tf-ghost" type="button" disabled={running}>Edit goal</button>
          <button className="tf-button tf-primary" type="button" disabled={running} onClick={onConfirm}>{completed ? "Run again" : "Confirm & run"}</button></div>
      </div>
    </section>
  );
}

export default function HomeDashboard() {
  const { run, startRun, cancelRun } = useRun();
  const [url, setUrl] = useState("https://en.wikipedia.org/wiki/Artificial_intelligence");
  const [goal, setGoal] = useState('Open the page and verify that its title is "Artificial intelligence". Capture a screenshot and report whether the title verification passed.');
  const [compiled, setCompiled] = useState(false);
  const isActive = run.status !== "QUEUED";
  return (
    <main className={isActive ? "tf-home tf-home-active" : "tf-home"}>
      <div className="tf-home-left">
        <Flo status={run.status} activeStep={run.activeStep} />
        <header className="tf-home-heading"><h1>What should we verify?</h1>
          <p>Describe a test in plain English. TestFlow compiles it into a contract you confirm before anything runs.</p></header>
        <section className="tf-card tf-composer">
          <label htmlFor="tf-target">Target URL</label>
          <input id="tf-target" className="tf-mono" value={url} disabled={run.status === "RUNNING"} onChange={(event) => { setUrl(event.target.value); setCompiled(false); }} />
          <label htmlFor="tf-goal">Goal</label>
          <textarea id="tf-goal" rows={4} value={goal} disabled={run.status === "RUNNING"} onChange={(event) => { setGoal(event.target.value); setCompiled(false); }} />
          <div className="tf-composer-footer"><div className="tf-tags"><span>Public site</span><span>No credentials</span><span>Screenshots on</span></div>
            <button className="tf-button tf-primary" type="button" disabled={!url.trim() || !goal.trim() || run.status === "RUNNING"} onClick={() => setCompiled(true)}>Compile contract →</button></div>
          {compiled && <p className="tf-compiled" role="status">Contract draft updated. Review the requirements below before running.</p>}
        </section>
        <ContractReview requirements={run.requirements} onConfirm={startRun} status={run.status} />
      </div>
      {isActive && <BrowserPanel run={run} url={url} onCancel={cancelRun} />}
    </main>
  );
}
