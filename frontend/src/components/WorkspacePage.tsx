import AppShell from "@/components/AppShell";

type Section = "Runs" | "Contracts" | "Evidence" | "Credentials" | "Settings";

const sectionContent: Record<Section, { title: string; description: string; eyebrow: string; items: { title: string; description: string }[] }> = {
  Runs: {
    eyebrow: "EXECUTION HISTORY",
    title: "Runs",
    description: "Review browser test executions and open a run to inspect its steps and evidence.",
    items: [
      { title: "Run history is connected to your workspace", description: "Start a test from Home. Completed runs will appear here when the run-history API is connected to this page." },
      { title: "Need to start a run?", description: "Create and confirm a test contract from the Home workspace." },
    ],
  },
  Contracts: {
    eyebrow: "VERIFICATION SPECIFICATIONS",
    title: "Contracts",
    description: "A contract defines what TestFlow is allowed to verify and which deterministic verifiers support each claim.",
    items: [
      { title: "Title verification", description: "page.title@1 · Exact match against the expected page title." },
      { title: "Screenshot evidence", description: "evidence.screenshot@1 · Requires at least one captured screenshot." },
      { title: "Unsupported requirements", description: "Requirements without a supported verifier must not produce a PASS verdict." },
    ],
  },
  Evidence: {
    eyebrow: "AUDIT TRAIL",
    title: "Evidence",
    description: "Inspect the browser artifacts associated with a run. Evidence should be traceable to its execution and verification contract.",
    items: [
      { title: "Screenshots", description: "Captured browser screenshots are attached to their originating run." },
      { title: "DOM snapshots", description: "Contract evidence records the observed page state used by supported verifiers." },
      { title: "Integrity", description: "Evidence records include hashes so stored artifacts can be checked for integrity." },
    ],
  },
  Credentials: {
    eyebrow: "COMING SOON",
    title: "Credentials",
    description: "Secure credential management is not available in this release.",
    items: [
      { title: "No credentials are stored here", description: "Do not enter passwords, API keys, or other secrets on this page." },
    ],
  },
  Settings: {
    eyebrow: "WORKSPACE",
    title: "Settings",
    description: "Workspace configuration and account controls.",
    items: [
      { title: "AI provider", description: "TestFlow is configured to use the Gemini provider for browser-agent planning." },
      { title: "Execution mode", description: "Queued-v1 is the current run execution mode." },
      { title: "Account controls", description: "Account sign-in and workspace management remain available through the existing account flow." },
    ],
  },
};

export default function WorkspacePage({ section }: { section: Section }) {
  const content = sectionContent[section];
  return (
    <AppShell active={section}>
      <main className="tf-section-page">
        <header className="tf-section-header">
          <p className="tf-section-eyebrow">{content.eyebrow}</p>
          <h1>{content.title}</h1>
          <p>{content.description}</p>
        </header>
        <div className="tf-section-grid">
          {content.items.map((item) => (
            <article className="tf-section-card" key={item.title}>
              <h2>{item.title}</h2>
              <p>{item.description}</p>
            </article>
          ))}
        </div>
        {section === "Runs" && (
          <a className="tf-section-action" href="/">Start a new test <span aria-hidden="true">→</span></a>
        )}
        {section === "Credentials" && (
          <p className="tf-section-note">This destination is available so navigation no longer leads to a 404.</p>
        )}
      </main>
    </AppShell>
  );
}
