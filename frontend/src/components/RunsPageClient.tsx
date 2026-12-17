"use client";

import { useSearchParams } from "next/navigation";
import WorkspacePage from "@/components/WorkspacePage";

function RunDetail() {
  const searchParams = useSearchParams();
  const runId = searchParams.get("id");

  if (!runId) {
    return <WorkspacePage section="Runs" />;
  }

  return (
    <main className="tf-section-page">
      <a className="tf-section-back" href="/runs/">← All runs</a>
      <header className="tf-section-header">
        <p className="tf-section-eyebrow">RUN DETAIL · PREVIEW</p>
        <h1>Run details</h1>
        <p className="tf-run-id">Run ID: {runId}</p>
        <p>This route is ready for the live run-detail data connection. No execution result is being simulated or presented as a real verdict here.</p>
      </header>
      <section className="tf-detail-grid">
        <article className="tf-section-card">
          <h2>Browser evidence</h2>
          <div className="tf-evidence-placeholder">
            <span aria-hidden="true">▣</span>
            <strong>No screenshot loaded</strong>
            <p>When connected to a real run, its captured browser evidence will appear here.</p>
          </div>
        </article>
        <article className="tf-section-card">
          <h2>Execution trace</h2>
          <p>Step events and verifier assessments will be shown here when this run is loaded from the API.</p>
        </article>
        <article className="tf-section-card">
          <h2>Contract results</h2>
          <p>Requirement-level PASS, FAIL, or INCONCLUSIVE assessments will be displayed from the backend response.</p>
        </article>
        <article className="tf-section-card">
          <h2>Verdict integrity</h2>
          <p>The final verdict must come from the backend verification path, not from frontend presentation state.</p>
        </article>
      </section>
    </main>
  );
}

export default function RunsPageClient() {
  return <RunDetail />;
}
