"use client";

import { useEffect, useMemo, useState } from "react";
import AppShell from "@/components/AppShell";
import { createSchedule, deleteSchedule, listSavedTests, listSchedules, listSuites, updateSchedule, type TestSchedule } from "@/lib/api";
import type { SavedTest, TestSuite } from "@/lib/types";

const intervals = [
  { label: "Every 15 minutes", value: 15 }, { label: "Every hour", value: 60 },
  { label: "Every 6 hours", value: 360 }, { label: "Daily", value: 1440 },
  { label: "Weekly", value: 10080 }, { label: "Monthly (30 days)", value: 43200 },
];
function cadence(value: number) { return intervals.find(x => x.value === value)?.label ?? (value % 1440 === 0 ? `Every ${value / 1440} days` : value % 60 === 0 ? `Every ${value / 60} hours` : `Every ${value} minutes`); }
function date(value: string | null) { return value ? new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value)) : "Never"; }

export default function SchedulesPage() {
  const [items, setItems] = useState<TestSchedule[]>([]);
  const [tests, setTests] = useState<SavedTest[]>([]);
  const [suites, setSuites] = useState<TestSuite[]>([]);
  const [name, setName] = useState("");
  const [targetType, setTargetType] = useState<"test" | "suite">("test");
  const [targetId, setTargetId] = useState("");
  const [interval, setInterval] = useState(1440);
  const [showCreate, setShowCreate] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState("");
  const targets = useMemo(() => targetType === "test" ? tests.map(x => ({ id: x.id, name: x.name })) : suites.map(x => ({ id: x.id, name: x.name })), [targetType, tests, suites]);

  async function refresh() {
    setLoading(true);
    try { const [rows, saved, suiteRows] = await Promise.all([listSchedules(), listSavedTests(), listSuites()]); setItems(rows); setTests(saved); setSuites(suiteRows); }
    catch (error) { setNotice(error instanceof Error ? error.message : "Could not load schedules."); }
    finally { setLoading(false); }
  }
  useEffect(() => { void refresh(); }, []);
  useEffect(() => { setTargetId(""); }, [targetType]);

  async function submit() {
    if (!name.trim() || !targetId) return;
    setBusy(true); setNotice("");
    try { await createSchedule({ name: name.trim(), target_type: targetType, target_id: targetId, interval_minutes: interval }); setName(""); setShowCreate(false); await refresh(); setNotice("Schedule created. Its first run is queued for the next scheduler cycle."); }
    catch (error) { setNotice(error instanceof Error ? error.message : "Could not create schedule."); }
    finally { setBusy(false); }
  }
  async function toggle(item: TestSchedule) {
    setBusy(true); setNotice("");
    try { await updateSchedule(item.id, { enabled: !item.enabled }); await refresh(); }
    catch (error) { setNotice(error instanceof Error ? error.message : "Could not update schedule."); }
    finally { setBusy(false); }
  }
  async function remove(item: TestSchedule) {
    if (!window.confirm(`Delete schedule "${item.name}"? Existing runs will not be affected.`)) return;
    setBusy(true); setNotice("");
    try { await deleteSchedule(item.id); await refresh(); }
    catch (error) { setNotice(error instanceof Error ? error.message : "Could not delete schedule."); }
    finally { setBusy(false); }
  }

  return <AppShell active="Schedules">
    <main className="tf-mo-empty-page tf-schedules">
      <header className="tf-mo-page-header"><div><h1>Schedules</h1><p>Keep critical journeys covered with recurring, evidence-backed browser tests.</p></div><button className="tf-mo-primary" onClick={() => setShowCreate(v => !v)}>＋ New schedule</button></header>
      <section className="tf-schedule-summary"><article><span>All schedules</span><strong>{items.length}</strong></article><article><span>Active</span><strong>{items.filter(x => x.enabled).length}</strong></article><article><span>Paused</span><strong>{items.filter(x => !x.enabled).length}</strong></article></section>
      {showCreate && <section className="tf-schedule-create">
        <div><h2>Create a recurring test</h2><p>Choose a saved test or suite. TestFlow will start it automatically on this interval.</p></div>
        <label>Schedule name<input value={name} onChange={e => setName(e.target.value)} placeholder="Daily checkout regression" maxLength={100}/></label>
        <div className="tf-schedule-fields">
          <label>Run target<select value={targetType} onChange={e => setTargetType(e.target.value as "test" | "suite")}><option value="test">Saved test</option><option value="suite">Test suite</option></select></label>
          <label>Choose {targetType}<select value={targetId} onChange={e => setTargetId(e.target.value)}><option value="">Select a {targetType}</option>{targets.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
          <label>Frequency<select value={interval} onChange={e => setInterval(Number(e.target.value))}>{intervals.map(x => <option key={x.value} value={x.value}>{x.label}</option>)}</select></label>
        </div>
        {!targets.length && <p className="tf-schedule-help">No {targetType === "test" ? "saved tests" : "suites"} found. Create one in Tests or Suites first.</p>}
        <div className="tf-schedule-form-actions"><button onClick={() => setShowCreate(false)} className="tf-schedule-secondary">Cancel</button><button onClick={() => void submit()} className="tf-mo-primary" disabled={busy || !name.trim() || !targetId}>{busy ? "Creating…" : "Create schedule"}</button></div>
      </section>}
      {notice && <p className="tf-schedule-notice" role="status">{notice}</p>}
      <div className="tf-schedule-list-head"><div><h2>Recurring runs</h2><span>{items.length} configured</span></div><button onClick={() => void refresh()} disabled={loading || busy}>{loading ? "Loading…" : "Refresh"}</button></div>
      {loading ? <div className="tf-schedule-empty">Loading schedules…</div> : !items.length ? <section className="tf-schedule-empty"><div className="tf-schedule-clock">◷</div><h2>No schedules yet</h2><p>Automate a saved test or suite to catch regressions before your users do.</p><button className="tf-mo-primary" onClick={() => setShowCreate(true)}>＋ Create your first schedule</button><small>Save a test or create a suite before scheduling it.</small></section> :
        <section className="tf-schedule-table">{items.map(item => <article className="tf-schedule-row" key={item.id}><div className="tf-schedule-state"><i className={item.enabled ? "active" : ""}/></div><div className="tf-schedule-main"><strong>{item.name}</strong><span>{item.target_name} · {item.target_type === "test" ? "Saved test" : "Suite"} · {cadence(item.interval_minutes)}</span><small>Last run: {date(item.last_run_at)} · Next run: {item.enabled ? date(item.next_run_at) : "Paused"}</small></div><div className="tf-schedule-status">{item.enabled ? "Active" : "Paused"}</div><div className="tf-schedule-actions"><button disabled={busy} onClick={() => void toggle(item)}>{item.enabled ? "Pause" : "Resume"}</button><button disabled={busy} onClick={() => void remove(item)}>Delete</button></div></article>)}</section>}
      <p className="tf-schedule-footnote">Schedules run while the TestFlow service is available. On a sleeping free-tier instance, due work starts after the service wakes; due items are claimed once to prevent duplicate triggers.</p>
    </main>
  </AppShell>;
}
