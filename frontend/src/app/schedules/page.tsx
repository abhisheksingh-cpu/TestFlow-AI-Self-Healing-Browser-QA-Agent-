"use client";

import { useState } from "react";
import AppShell from "@/components/AppShell";

export default function SchedulesPage() {
  const [notice, setNotice] = useState("");
  return <AppShell active="Schedules">
    <main className="tf-mo-empty-page">
      <header className="tf-mo-page-header"><h1>Schedules</h1></header>
      <section className="tf-mo-empty-state">
        <span className="tf-mo-empty-icon">◷</span>
        <h2>No schedules yet</h2>
        <p>Run recurring QA sessions automatically instead of kicking each one off by hand.</p>
        <button className="tf-mo-primary" type="button" onClick={() => setNotice("Scheduled runs are not enabled in this deployment yet. Your existing manual browser sessions are unaffected.")}>＋ New schedule</button>
        {notice && <p className="tf-mo-notice" role="status">{notice}</p>}
      </section>
    </main>
  </AppShell>;
}
