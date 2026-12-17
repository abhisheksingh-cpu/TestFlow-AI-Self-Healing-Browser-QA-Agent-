import { Suspense } from "react";
import RunsPageClient from "@/components/RunsPageClient";

export default function RunsPage() {
  return (
    <Suspense fallback={<div className="tf-section-page">Loading runs…</div>}>
      <RunsPageClient />
    </Suspense>
  );
}
