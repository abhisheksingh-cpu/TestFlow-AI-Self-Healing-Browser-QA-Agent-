import { Suspense } from "react";
import AppShell from "@/components/AppShell";
import RunsPageClient from "@/components/RunsPageClient";

export default function RunsPage() {
  return (
    <AppShell active="Runs">
      <Suspense fallback={<div className="tf-section-page">Loading runs…</div>}>
        <RunsPageClient />
      </Suspense>
    </AppShell>
  );
}
