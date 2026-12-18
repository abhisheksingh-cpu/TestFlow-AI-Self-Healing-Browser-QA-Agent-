import AppShell from "@/components/AppShell";

export default function FindingsPage() {
  return <AppShell active="Findings">
    <main className="tf-mo-empty-page">
      <header className="tf-mo-page-header"><h1>Findings</h1><a href="/analytics/">Analytics</a></header>
      <section className="tf-mo-empty-state">
        <span className="tf-mo-empty-icon">◌</span>
        <h2>No findings yet</h2>
        <p>Verified bugs reported during browser sessions will appear here for review and triage.</p>
      </section>
    </main>
  </AppShell>;
}
