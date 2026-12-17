import AppShell from "@/components/AppShell";

export default function PullRequestsPage() {
  return <AppShell active="Pull requests">
    <main className="tf-mo-empty-page">
      <header className="tf-mo-page-header"><h1>Pull requests</h1></header>
      <section className="tf-mo-empty-state">
        <span className="tf-mo-empty-icon">⑂</span>
        <h2>GitHub isn't connected</h2>
        <p>Connect a GitHub repository to inspect pull requests and run browser checks against a preview.</p>
        <a className="tf-mo-primary" href="/settings/">Connect GitHub <span aria-hidden="true">↗</span></a>
      </section>
    </main>
  </AppShell>;
}
