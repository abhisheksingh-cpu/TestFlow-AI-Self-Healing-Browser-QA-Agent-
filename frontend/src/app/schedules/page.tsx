"use client";

import { useCallback, useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import { createSchedule, deleteSchedule, fetchSuiteExecution, listSchedules, listSuites, updateSchedule } from "@/lib/api";
import type { SuiteExecution, TestSchedule, TestSuite } from "@/lib/types";

const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const DONE = new Set(["passed", "failed", "error", "cancelled", "inconclusive"]);
const dateLabel = (value: string | null) => value ? new Date(value).toLocaleString() : "Never";

export default function SchedulesPage() {
  const [items, setItems] = useState<TestSchedule[]>([]);
  const [suites, setSuites] = useState<TestSuite[]>([]);
  const [executions, setExecutions] = useState<Record<string, SuiteExecution | null>>({});
  const [name, setName] = useState("");
  const [suiteId, setSuiteId] = useState("");
  const [frequency, setFrequency] = useState<"daily" | "weekly">("daily");
  const [time, setTime] = useState("09:00");
  const [weekday, setWeekday] = useState(1);
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [formOpen, setFormOpen] = useState(false);

  const refresh = useCallback(async () => {
    const [schedules, groups] = await Promise.all([listSchedules(), listSuites()]);
    setItems(schedules); setSuites(groups);
    setExecutions((current) => {
      const next = { ...current };
      for (const item of schedules) if (!(item.id in next)) next[item.id] = null;
      return next;
    });
  }, []);

  useEffect(() => { void refresh().catch((e) => setError(e instanceof Error ? e.message : "Could not load schedules")); }, [refresh]);

  useEffect(() => {
    let active = true;
    const missing = items.filter((item) => item.last_execution_id && !executions[item.id]);
    if (!missing.length) return;
    Promise.all(missing.map(async (item) => {
      try { return [item.id, await fetchSuiteExecution(item.last_execution_id!)] as const; }
      catch { return [item.id, null] as const; }
    })).then((rows) => { if (active) setExecutions((current) => ({ ...current, ...Object.fromEntries(rows) })); });
    return () => { active = false; };
  }, [items, executions]);

  useEffect(() => {
    const active = items.filter((item) => executions[item.id] && !DONE.has(executions[item.id]!.status));
    if (!active.length) return;
    const timer = window.setInterval(() => {
      for (const item of active) void fetchSuiteExecution(executions[item.id]!.id).then((run) => {
        setExecutions((current) => ({ ...current, [item.id]: run }));
      }).catch(() => undefined);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [items, executions]);

  async function create(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!name.trim() || !suiteId) return;
    setBusy("create"); setError(""); setNotice("");
    try {
      await createSchedule({ name: name.trim(), suite_id: suiteId, frequency, time_utc: time, ...(frequency === "weekly" ? { weekday } : {}) });
      setName(""); setSuiteId(""); setFormOpen(false); await refresh();
      setNotice("Schedule created. The selected time is UTC.");
    } catch (e) { setError(e instanceof Error ? e.message : "Could not create schedule"); }
    finally { setBusy(null); }
  }

  async function toggle(item: TestSchedule) {
    setBusy(item.id); setError("");
    try { await updateSchedule(item.id, !item.enabled); await refresh(); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not update schedule"); }
    finally { setBusy(null); }
  }

  async function remove(item: TestSchedule) {
    if (!window.confirm(`Delete "${item.name}"? Past suite execution records will remain.`)) return;
    setBusy(item.id); setError("");
    try { await deleteSchedule(item.id); await refresh(); setNotice("Schedule deleted."); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not delete schedule"); }
    finally { setBusy(null); }
  }

  return <AppShell active="Schedules">
    <main className="tf-mo-empty-page tf-schedules-page">
      <header className="tf-mo-page-header tf-schedules-header">
        <div><h1>Schedules</h1><p>Automate recurring runs of your saved test suites.</p></div>
        <button className="tf-schedule-primary" onClick={() => setFormOpen((open) => !open)}>＋ New schedule</button>
      </header>

      {formOpen && <form className="tf-schedule-form" onSubmit={(e) => void create(e)}>
        <div className="tf-schedule-form-title"><div><h2>New schedule</h2><p>Choose a suite and set its recurring run time.</p></div><button type="button" onClick={() => setFormOpen(false)} aria-label="Close">×</button></div>
        <div className="tf-schedule-fields">
          <label>Schedule name<input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} placeholder="Daily checkout regression" required /></label>
          <label>Test suite<select value={suiteId} onChange={(e) => setSuiteId(e.target.value)} required><option value="">Select a saved suite</option>{suites.map((s) => <option key={s.id} value={s.id}>{s.name} ({s.test_ids.length} tests)</option>)}</select></label>
          <label>Frequency<select value={frequency} onChange={(e) => setFrequency(e.target.value as "daily" | "weekly")}><option value="daily">Every day</option><option value="weekly">Every week</option></select></label>
          {frequency === "weekly" && <label>Day of week<select value={weekday} onChange={(e) => setWeekday(Number(e.target.value))}>{DAYS.map((day, i) => <option key={day} value={i}>{day}</option>)}</select></label>}
          <label>Time (UTC)<input type="time" value={time} onChange={(e) => setTime(e.target.value)} required /></label>
        </div>
        <p className="tf-schedule-help">Times are UTC. The scheduler checks for due jobs every 15 seconds while the TestFlow service is running.</p>
        <button className="tf-schedule-primary" disabled={busy !== null || !name.trim() || !suiteId || suites.length === 0}>{busy === "create" ? "Creating…" : "Create schedule"}</button>
      </form>}

      {error && <p className="tf-schedule-alert" role="alert">{error}</p>}
      {notice && <p className="tf-schedule-notice" role="status">{notice}</p>}
      <section className="tf-schedule-stats">
        <article><span>Total schedules</span><strong>{items.length}</strong></article>
        <article><span>Active</span><strong>{items.filter((s) => s.enabled).length}</strong></article>
        <article><span>Paused</span><strong>{items.filter((s) => !s.enabled).length}</strong></article>
      </section>

      {items.length === 0 ? <section className="tf-schedule-empty">
        <span className="tf-mo-empty-icon">◷</span><h2>No schedules yet</h2>
        <p>Schedule a saved suite to run automatically every day or week.</p>
        {suites.length ? <button className="tf-schedule-primary" onClick={() => setFormOpen(true)}>Create your first schedule</button> : <p className="tf-schedule-help">Create a test suite first from the Test suites section in your workspace.</p>}
      </section> : <section className="tf-schedule-list">
        <div className="tf-schedule-list-title"><h2>Your schedules</h2><button onClick={() => void refresh()} disabled={busy !== null}>Refresh</button></div>
        {items.map((item) => {
          const run = executions[item.id];
          return <article className="tf-schedule-card" key={item.id}>
            <div className="tf-schedule-card-top"><div><h3>{item.name}</h3><p>{item.suite_name} · {item.frequency === "daily" ? "Every day" : `Every ${DAYS[item.weekday ?? 0]}`} at {item.time_utc} UTC</p></div><span className={item.enabled ? "tf-schedule-status active" : "tf-schedule-status paused"}>{item.enabled ? "Active" : "Paused"}</span></div>
            <div className="tf-schedule-dates"><span>Next run <b>{item.enabled ? dateLabel(item.next_run_at) : "Paused"}</b></span><span>Last run <b>{dateLabel(item.last_run_at)}</b></span></div>
            {run && <div className="tf-schedule-run"><span>Latest execution: <b className={`tf-schedule-run-${run.status}`}>{run.status.toUpperCase()}</b></span><p>{run.summary || `${run.results.filter((r) => DONE.has(r.status)).length} of ${run.results.length} tests completed`}</p></div>}
            <div className="tf-schedule-actions"><button disabled={busy !== null} onClick={() => void toggle(item)}>{busy === item.id ? "Saving…" : item.enabled ? "Pause schedule" : "Resume schedule"}</button><button className="danger" disabled={busy !== null} onClick={() => void remove(item)}>Delete</button></div>
          </article>;
        })}
      </section>}
    </main>
  </AppShell>;
}
