"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import AppShell from "@/components/AppShell";
import { createExploration, fetchExploration, generateExplorationProposals, listExplorations, saveExplorationProposal } from "@/lib/api";
import type { ExplorationDetail, ExplorationSummary } from "@/lib/types";

const terminal = new Set(["passed", "failed", "inconclusive", "error", "cancelled"]);
const human = (value: string) => value.replace(/_/g, " ");

export default function ExplorationPage() {
  const [url, setUrl] = useState("https://");
  const [focus, setFocus] = useState("");
  const [history, setHistory] = useState<ExplorationSummary[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [detail, setDetail] = useState<ExplorationDetail | null>(null);
  const [starting, setStarting] = useState(false);
  const [loading, setLoading] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState("");
  const [savedIndexes, setSavedIndexes] = useState<number[]>([]);
  const [savingIndex, setSavingIndex] = useState<number | null>(null);
  const proposalRequested = useRef(false);

  async function refreshHistory() {
    try { setHistory(await listExplorations()); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Could not load exploration history."); }
  }
  useEffect(() => { void refreshHistory(); }, []);

  useEffect(() => {
    if (!selectedId) { setDetail(null); return; }
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    proposalRequested.current = false;
    setSavedIndexes([]);
    setLoading(true);
    setError("");
    const poll = async () => {
      try {
        const current = await fetchExploration(selectedId);
        if (cancelled) return;
        setDetail(current);
        setSavedIndexes(current.proposals.map((proposal, index) => proposal.saved_test_id ? index : -1).filter((index) => index >= 0));
        setLoading(false);
        if (!terminal.has(current.status)) {
          timer = setTimeout(poll, 2500);
          return;
        }
        if (!current.proposals.length && !proposalRequested.current) {
          proposalRequested.current = true;
          setGenerating(true);
          try {
            await generateExplorationProposals(selectedId);
            const refreshed = await fetchExploration(selectedId);
            if (!cancelled) setDetail(refreshed);
          } catch (reason) {
            if (!cancelled) setError(reason instanceof Error ? reason.message : "Could not generate test proposals.");
          } finally { if (!cancelled) setGenerating(false); }
        }
        void refreshHistory();
      } catch (reason) {
        if (!cancelled) { setLoading(false); setError(reason instanceof Error ? reason.message : "Could not load this exploration."); }
      }
    };
    void poll();
    return () => { cancelled = true; if (timer) clearTimeout(timer); };
  }, [selectedId]);

  async function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setStarting(true); setError(""); setDetail(null);
    try {
      const result = await createExploration({ url: url.trim(), focus: focus.trim() || undefined, max_steps: 22 });
      setSelectedId(result.id);
      await refreshHistory();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not start application exploration."); }
    finally { setStarting(false); }
  }

  async function saveProposal(index: number) {
    if (!detail || savingIndex !== null) return;
    setSavingIndex(index); setError("");
    try {
      await saveExplorationProposal(detail.id, index);
      const refreshed = await fetchExploration(detail.id);
      setDetail(refreshed);
      setSavedIndexes(refreshed.proposals.map((proposal, proposalIndex) => proposal.saved_test_id ? proposalIndex : -1).filter((proposalIndex) => proposalIndex >= 0));
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not save this proposed test case."); }
    finally { setSavingIndex(null); }
  }

  const isTerminal = detail ? terminal.has(detail.status) : false;
  return (
    <AppShell active="Explore">
      <main className="tf-product-page tf-explore-page">
        <header className="tf-product-header">
          <div><p className="tf-product-eyebrow">AUTONOMOUS APPLICATION DISCOVERY</p><h1>Explore an application</h1><p>Let TestFlow inspect safe user journeys and turn observed navigation into reusable test cases.</p></div>
          <div className="tf-header-actions"><a className="tf-studio-explore-link" href="/test-cases/">Open Test Case Studio</a></div>
        </header>

        <section className="tf-product-section tf-explore-launch">
          <div className="tf-explore-launch-copy"><span className="tf-explore-step">01 / DISCOVER</span><h2>Map the application before writing tests</h2><p>TestFlow launches a bounded browser session, explores visible navigation and records observed steps. It will not submit risky forms or perform destructive actions.</p></div>
          <form onSubmit={start} className="tf-explore-form">
            <label>Application URL<input type="url" required value={url} onChange={(event) => setUrl(event.target.value)} placeholder="https://app.example.com" /></label>
            <label>Focus area <span className="tf-studio-optional">Optional</span><input maxLength={300} value={focus} onChange={(event) => setFocus(event.target.value)} placeholder="e.g. product search, account settings read-only, onboarding" /></label>
            <button type="submit" disabled={starting}>{starting ? "Starting exploration…" : "Start autonomous exploration"}</button>
          </form>
        </section>

        {error && <p className="tf-inline-error" role="alert">{error}</p>}

        <div className="tf-explore-workspace">
          <aside className="tf-product-section tf-explore-history">
            <div className="tf-studio-section-head"><div><h2>Exploration history</h2><p>Recent discovery sessions in this workspace.</p></div><button type="button" onClick={() => void refreshHistory()}>Refresh</button></div>
            {history.length ? history.map((item) => <button key={item.id} type="button" className={selectedId === item.id ? "tf-explore-history-item active" : "tf-explore-history-item"} onClick={() => setSelectedId(item.id)}>
              <b>{new URL(item.url).hostname}</b><span>{human(item.status)} · {item.proposal_count} proposals</span><small>{new Date(item.created_at).toLocaleString()}</small>
            </button>) : <p className="tf-muted">No explorations yet.</p>}
          </aside>

          <section className="tf-product-section tf-explore-detail">
            {!selectedId ? <div className="tf-studio-empty"><b>Ready to discover workflows</b><p>Enter an application URL to begin. TestFlow will capture a bounded, read-only exploration session.</p></div> : loading && !detail ? <p className="tf-muted">Loading exploration…</p> : detail ? <>
              <div className="tf-explore-detail-head"><div><span className="tf-explore-step">02 / OBSERVE</span><h2>{new URL(detail.url).hostname}</h2><p>{detail.url}</p></div><span className={isTerminal ? "tf-explore-status complete" : "tf-explore-status"}>{human(detail.status)}</span></div>
              <div className="tf-explore-progress"><span style={{ width: isTerminal ? "100%" : `${Math.min(92, Math.max(12, detail.steps.length * 4))}%` }} /></div>
              <div className="tf-explore-step-heading"><h3>Observed browser activity</h3><span>{detail.steps.length} recorded steps</span></div>
              {detail.steps.length ? <ol className="tf-explore-observed-list">{detail.steps.map((step) => <li key={step.index}><span>{step.index}</span><div><b>{step.element_label || step.action}</b><small>{step.url}</small><p>{step.reasoning || step.evidence || step.error || "Browser action recorded."}</p></div><em>{human(step.status)}</em></li>)}</ol> : <p className="tf-muted">The browser session has not recorded any steps yet.</p>}
              {!isTerminal && <p className="tf-explore-running-note">Exploration is active. This view refreshes automatically while the browser session runs.</p>}
              {isTerminal && <section className="tf-explore-proposals"><div className="tf-explore-step-heading"><div><span className="tf-explore-step">03 / PROPOSE</span><h3>Proposed test cases</h3></div><span>{generating ? "Generating from observed evidence…" : `${detail.proposals.length} proposals`}</span></div>
                {generating ? <p className="tf-muted">Analyzing recorded navigation and actions to produce reviewable tests…</p> : detail.proposals.length ? detail.proposals.map((proposal, index) => <article className="tf-explore-proposal" key={index}>
                  <div className="tf-explore-proposal-top"><span>PROPOSAL {String(index + 1).padStart(2, "0")}</span><button type="button" disabled={savedIndexes.includes(index) || savingIndex !== null} onClick={() => void saveProposal(index)}>{savedIndexes.includes(index) ? "Saved to Test Studio" : savingIndex === index ? "Saving…" : "Save as test case"}</button></div>
                  <h4>{proposal.title}</h4><p>{proposal.objective}</p>
                  <div className="tf-explore-proposal-columns"><div><b>Steps</b><ol>{proposal.steps.map((step, i) => <li key={i}>{step}</li>)}</ol></div><div><b>Acceptance criteria</b><ul>{proposal.acceptance_criteria.map((criterion, i) => <li key={i}>{criterion}</li>)}</ul></div></div>
                  {proposal.risks.length > 0 && <p className="tf-explore-risk"><b>Risks to review:</b> {proposal.risks.join(" · ")}</p>}
                </article>) : <div className="tf-studio-empty"><b>No test proposals were generated</b><p>The exploration may not have captured enough actionable navigation evidence. Try a narrower focus or another starting URL.</p></div>}
              </section>}
              <div className="tf-explore-footer"><a href={`/runs/?id=${encodeURIComponent(detail.run_id)}`}>Open source browser run</a><a href="/test-cases/">Go to Test Case Studio</a></div>
            </> : null}
          </section>
        </div>
      </main>
    </AppShell>
  );
}
