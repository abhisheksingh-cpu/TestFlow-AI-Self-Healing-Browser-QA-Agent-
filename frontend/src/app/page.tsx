"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { ApiError, cancelRun, createRun, fetchRunRecording, deleteRunRecording, getAccountSession, loginAccount, registerAccount, logoutAccount, type AccountSession } from "@/lib/api";
import { useConfig } from "@/hooks/useConfig";
import { useRunStream } from "@/hooks/useRunStream";
import { useRuns } from "@/hooks/useRuns";
import Screenshot from "@/components/Screenshot";
import StatusBadge from "@/components/StatusBadge";
import ApprovalBanner from "@/components/ApprovalBanner";
import { describeStep, timeAgo } from "@/lib/format";

export default function Home() {
  const config = useConfig();
  const [account, setAccount] = useState<AccountSession | null>(null);
  const [sessionReady, setSessionReady] = useState(false);
  const [sessionError, setSessionError] = useState("");
  const [authMode, setAuthMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [workspaceName, setWorkspaceName] = useState("My workspace");
  const [authError, setAuthError] = useState("");
  const [url, setUrl] = useState("");
  const [goal, setGoal] = useState("");
  const [formError, setFormError] = useState("");
  const [busy, setBusy] = useState(false);
  const [selectedRun, setSelectedRun] = useState<string | null>(null);
  const [rightTab, setRightTab] = useState<"agents" | "tests" | "bugs" | "screen">("screen");
  const [devTab, setDevTab] = useState<"console" | "network">("console");
  const [logFilter, setLogFilter] = useState("");
  const [recordingUrl, setRecordingUrl] = useState<string | null>(null);
  const [recordingLoading, setRecordingLoading] = useState(false);

  const checkSession = useCallback(async () => {
    setSessionReady(false);
    setSessionError("");
    try {
      setAccount(await getAccountSession());
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) setAccount(null);
      else setSessionError(error instanceof Error ? error.message : "Could not connect to TestFlow.");
    } finally { setSessionReady(true); }
  }, []);

  useEffect(() => {
    if (config && !config.demo_mode) void checkSession();
    else if (config?.demo_mode) setSessionReady(true);
  }, [config, checkSession]);

  const hasAccess = config?.demo_mode === true || (sessionReady && account !== null);
  const { runs, refresh } = useRuns(5000, hasAccess);
  const runState = useRunStream(hasAccess ? selectedRun : null, refresh);
  const active = runState.status === "running" || runState.status === "queued" || runState.status === "needs_approval";
  const latestScreenshot = runState.live?.screenshotUrl || [...runState.steps].reverse().find((step) => step.screenshot_url)?.screenshot_url || "";
  useEffect(() => {
    let cancelled = false;
    let objectUrl: string | null = null;
    setRecordingUrl(null);
    const terminal = runState.status !== null && ["passed", "failed", "inconclusive", "error", "cancelled"].includes(runState.status);
    if (selectedRun && terminal) {
      setRecordingLoading(true);
      void fetchRunRecording(selectedRun).then((blob) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setRecordingUrl(objectUrl);
      }).catch(() => {
        if (!cancelled) setRecordingUrl(null);
      }).finally(() => {
        if (!cancelled) setRecordingLoading(false);
      });
    } else {
      setRecordingLoading(false);
    }
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [selectedRun, runState.status]);
  useEffect(() => {
    return () => { if (selectedRun) void deleteRunRecording(selectedRun).catch(() => undefined); };
  }, [selectedRun]);
  const recentRuns = useMemo(() => runs.slice(0, 30), [runs]);

  async function submitAuth(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setAuthError("");
    try {
      const result = authMode === "login" ? await loginAccount(email, password) : await registerAccount(email, password, workspaceName);
      setAccount(result); setPassword("");
    } catch (error) { setAuthError(error instanceof Error ? error.message : "Could not sign in."); }
  }

  async function startRun(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setFormError("");
    let target: URL;
    try { target = new URL(url.trim()); } catch { setFormError("Enter a complete website URL, including https://"); return; }
    if (!["http:", "https:"].includes(target.protocol)) { setFormError("Only public HTTP and HTTPS websites are supported."); return; }
    if (goal.trim().length < 10) { setFormError("Describe the task in at least 10 characters."); return; }
    if (goal.trim().length > 500) { setFormError("Keep the task under 500 characters."); return; }
    setBusy(true);
    try {
      const result = await createRun({ url: target.toString(), goal: goal.trim(), max_steps: 20 });
      setSelectedRun(result.run_id);
      void refresh();
    } catch (error) { setFormError(error instanceof Error ? error.message : "Could not start the browser."); }
    finally { setBusy(false); }
  }

  async function signOut() {
    try { await logoutAccount(); } finally { setAccount(null); setSelectedRun(null); }
  }

  if (!config || (!config.demo_mode && !sessionReady)) return <main className="tf-loading"><div><span className="tf-spinner"/><p>Loading TestFlow...</p></div></main>;
  if (sessionError) return <main className="tf-auth"><h1>TestFlow</h1><p role="alert">{sessionError}</p><button onClick={() => void checkSession()}>Try again</button></main>;
  if (!config.demo_mode && !account) return (
    <main className="tf-auth">
      <h1>testflow</h1><p>AI browser agent</p><h2>{authMode === "login" ? "Sign in" : "Create account"}</h2>
      <form onSubmit={submitAuth}>
        <label>Email<input type="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
        {authMode === "register" && <label>Workspace name<input required value={workspaceName} onChange={(event) => setWorkspaceName(event.target.value)} /></label>}
        <label>Password<input type="password" minLength={12} required value={password} onChange={(event) => setPassword(event.target.value)} /></label>
        {authError && <p role="alert">{authError}</p>}<button type="submit">{authMode === "login" ? "Sign in" : "Create account"}</button>
      </form>
      <button className="tf-auth-switch" onClick={() => setAuthMode(authMode === "login" ? "register" : "login")}>{authMode === "login" ? "Create an account" : "Back to sign in"}</button>
    </main>
  );

  return (
    <main className="tf-momentic">
      <aside className="tf-left">
        <button className="tf-brand" onClick={() => { setSelectedRun(null); setGoal(""); setUrl(""); }}>testflow <span>⌄</span></button>
        <button className="tf-side-link" onClick={() => document.getElementById("tf-goal")?.focus()}>⌕ <span>Search</span><small>Ctrl+K</small></button>
        <div className="tf-team"><span>‹</span><b>Mo</b></div>
        <nav className="tf-side-nav">
          <button onClick={() => { setSelectedRun(null); setGoal(""); setUrl(""); }}>＋ <span>New session</span></button>
          <button onClick={() => setSelectedRun(null)}>▣ <span>Sessions</span></button>
          <a href="/pull-requests/" className="tf-main-nav-link">⑂ <span>Pull requests</span></a>
          <a href="/findings/" className="tf-main-nav-link">◌ <span>Findings</span></a>
          <a href="/schedules/" className="tf-main-nav-link">◷ <span>Schedules</span></a>
        </nav>
        <div className="tf-session-list">
          <div className="tf-session-heading">Your sessions <span>☷</span></div>
          {recentRuns.map((run) => (
            <button key={run.id} className={selectedRun === run.id ? "tf-session active" : "tf-session"} onClick={() => { setSelectedRun(run.id); setUrl(run.url); setGoal(""); setFormError(""); }}>
              <span className="tf-session-title">{run.goal}</span><small>{run.status} · Web <span>{timeAgo(run.created_at)}</span></small>
            </button>
          ))}
          {!recentRuns.length && <p className="tf-empty-sessions">Your runs will appear here.</p>}
        </div>
        <div className="tf-left-bottom">
          <div><b>Usage</b><span>Billing</span></div><div className="tf-usage-line"><i /></div><div><a href="/settings/" className="tf-left-action">⚙ Settings</a></div>
          <button disabled>ⓘ Help & updates</button>
          {account && <button onClick={() => void signOut()}>Sign out</button>}
        </div>
      </aside>

      <section className={selectedRun ? "tf-center tf-run-mode" : "tf-center tf-home-mode"}>
        {!selectedRun ? (
          <div className="tf-home-content">
            <div className="tf-platform-switch" aria-label="Choose test platform">
              <button className="selected" type="button">◎ Web</button>
              <button type="button" disabled title="Mobile testing is not available yet">● iOS</button>
              <button type="button" disabled title="Mobile testing is not available yet">◉ Android</button>
              <button type="button" disabled title="Desktop testing is not available yet">▱ Mac</button>
            </div>
            <form className="tf-home-composer" onSubmit={startRun}>
              <textarea id="tf-goal" value={goal} onChange={(event) => setGoal(event.target.value)} placeholder="Describe what to test..." rows={3} />
              <label className="tf-home-url" htmlFor="tf-website-url">Website URL <span>(required)</span><input id="tf-website-url" type="url" required value={url} onChange={(event) => setUrl(event.target.value)} placeholder="https://www.example.com" /></label>
              <p className="tf-composer-hint">Enter the website you want to test and describe the task in 10–500 characters.</p>
              {formError && <p role="alert" className="tf-form-error">{formError}</p>}
              <div className="tf-home-composer-tools">
                <button type="button" title="Focus website URL" aria-label="Focus website URL" onClick={() => document.getElementById("tf-website-url")?.focus()}>＋</button>
                <span className="tf-tool-spacer" />
                <span className="tf-effort">Medium effort</span>
                <button className="tf-home-send" type="submit" disabled={busy || active || !url.trim() || goal.trim().length < 10} aria-label="Start test" title="Start test — enter a website URL and a task of 10–500 characters">{busy ? "…" : "↑"}</button>
              </div>
            </form>
            <div className="tf-brief-label">Or start with a brief</div>
            <div className="tf-brief-grid">
              <button type="button" onClick={() => { setGoal("Test a user flow in this website. Explore the relevant pages, complete the flow, and report any issues."); }}><span className="tf-brief-icon purple">♧</span><b>Test a flow</b><small>Check a flow in the app.</small></button>
              <button type="button" onClick={() => { setGoal("Review this website for a pull-request-style change validation. Explore the main changed behavior and report regressions."); }}><span className="tf-brief-icon green">⑂</span><b>Test a PR</b><small>Check the changes in the app.</small></button>
              <button type="button" onClick={() => { setGoal("Explore this website thoroughly and find reproducible bugs. Report the steps and evidence for each issue."); }}><span className="tf-brief-icon green">♧</span><b>Bug bash an area</b><small>Explore a feature and find bugs.</small></button>
              <button type="button" onClick={() => { setGoal("Reproduce the reported bug on this website, capture the steps, and verify whether it still occurs."); }}><span className="tf-brief-icon gold">♧</span><b>Reproduce a bug</b><small>Try a reported issue in the app.</small></button>
              <button type="button" onClick={() => { setGoal("Verify the reported fix on this website and check nearby behavior for regressions."); }}><span className="tf-brief-icon teal">♢</span><b>Verify a fix</b><small>Recheck a bug and nearby behavior.</small></button>
              <button type="button" onClick={() => { setGoal("Test this website against the following specification: "); }}><span className="tf-brief-icon violet">▤</span><b>Test a spec</b><small>Check the app against a test plan.</small></button>
            </div>
          </div>
        ) : (
          <>
            <header className="tf-session-top">
              <div className="tf-session-name"><span className="tf-status-dot" />{runState.goal || goal || "Browser session"} <span className="tf-web-chip">◎ Web</span></div>
              <div className="tf-top-meta">{runState.outcome?.est_cost_usd != null ? "$" + runState.outcome.est_cost_usd.toFixed(4) : ""} {active && selectedRun && <button className="tf-stop-run" onClick={() => void cancelRun(selectedRun).catch(() => undefined)} title="Stop browser run">■</button>} <button disabled>⋯</button></div>
            </header>
            <div className="tf-conversation">
              <div className="tf-run-feed">
                <div className="tf-user-prompt">{runState.goal || goal || "Starting browser task..."}</div>
                <div className="tf-feed-line"><span>◇</span><div><b>Browser session</b><p>Opened {runState.url || url || "the requested website"}</p></div></div>
                {runState.steps.map((step) => (
                  <div className="tf-feed-line" key={step.index}>
                    <span className="tf-play">▷</span><div className="tf-feed-content">
                      <div className="tf-step-heading">{describeStep(step)} {step.status === "failed" ? <em>Failed</em> : step.healed ? <em>Recovered</em> : null}</div>
                      {step.reasoning && <p>{step.reasoning}</p>}
                      {step.error && <p className="tf-error-text">{step.error}</p>}
                      {step.evidence && <p className="tf-evidence">Verified: {step.evidence}</p>}
                      {step.screenshot_url && <details className="tf-step-evidence"><summary>View screenshot evidence</summary><Screenshot url={step.screenshot_url} alt={"Screenshot after step " + step.index} className="tf-step-screenshot" link /> </details>}
                    </div>
                  </div>
                ))}
                {runState.live && <div className="tf-feed-line tf-working"><span>▷</span><div><b>{runState.live.action ? describeStep({action:runState.live.action.action,element_label:runState.live.action.element_label,value_display:runState.live.action.value}) : "Observing the page and planning the next action"}</b><p>{runState.live.action?.reasoning || "Reading the current page..."}</p></div></div>}
                {runState.approval && <ApprovalBanner runId={selectedRun} approval={runState.approval} />}
                {runState.outcome && <div className="tf-final"><StatusBadge status={runState.outcome.status} /><b>{runState.outcome.summary}</b><small>{runState.outcome.steps} steps · {runState.outcome.heals} recoveries · {runState.outcome.duration_seconds.toFixed(1)} seconds</small></div>}
                {runState.connection === "reconnecting" && <p className="tf-muted">Reconnecting to browser session...</p>}
                {runState.connection === "closed" && active && <p className="tf-error-text">The live event stream closed. Check the session or start another run.</p>}
              </div>
            </div>
            <form className="tf-composer" onSubmit={(event) => { event.preventDefault(); }}>
              <textarea value={goal} onChange={(event) => setGoal(event.target.value)} disabled={active} placeholder={active ? "TestFlow is working in the browser..." : "Start a new session to run another task..."} rows={2} />
              <div className="tf-composer-bottom"><span>{active ? "Agent is running" : "This run is complete"}</span><button className="tf-run-button" type="button" onClick={() => { setSelectedRun(null); setGoal(""); setUrl(""); }}>＋</button></div>
            </form>
          </>
        )}
      </section>

      {selectedRun && (
        <section className="tf-right">
          <div className="tf-right-tabs">
            <button className={rightTab === "agents" ? "selected" : ""} onClick={() => setRightTab("agents")}>♙ Agents</button>
            <button className={rightTab === "tests" ? "selected" : ""} onClick={() => setRightTab("tests")}>☑ Test cases</button>
            <button className={rightTab === "bugs" ? "selected" : ""} onClick={() => setRightTab("bugs")}>⚙ Bugs</button>
            <button className={rightTab === "screen" ? "selected" : ""} onClick={() => setRightTab("screen")}>▣ TestFlow’s screen</button>
          </div>
          {rightTab === "screen" ? (
            <div className="tf-browser-panel">
              <h2>TestFlow’s screen</h2>
              <div className="tf-browser-frame">
                <div className="tf-browser-toolbar"><span>{runState.steps.at(-1)?.url || runState.url || url || "Browser preview"}</span><small>Viewport 1440 × 900</small></div>
                {recordingUrl ? <video className="tf-browser-video" src={recordingUrl} controls playsInline preload="metadata" aria-label="Temporary recording of this browser task" /> : latestScreenshot ? <Screenshot url={latestScreenshot} alt="Latest live browser screenshot" className="tf-browser-image" link={false} /> : <div className="tf-browser-empty"><span>▣</span><b>{recordingLoading ? "Preparing task recording…" : "Your browser will appear here"}</b><p>{recordingLoading ? "Finalizing the temporary browser recording." : "Start a session to watch TestFlow browse a website."}</p></div>}
              </div>
              <div className="tf-devtools">
                <div className="tf-devtools-tabs"><button className={devTab === "console" ? "selected" : ""} onClick={() => setDevTab("console")}>Console</button><button className={devTab === "network" ? "selected" : ""} onClick={() => setDevTab("network")}>Network</button></div>
                <label className="tf-log-filter">⌕ <input aria-label={devTab === "console" ? "Filter logs" : "Filter requests"} value={logFilter} onChange={(event) => setLogFilter(event.target.value)} placeholder={devTab === "console" ? "Filter recorded steps" : "Network data unavailable"} disabled={devTab === "network"} /></label>
                <div className="tf-log-table"><div className="tf-log-head"><span>Step</span><span>{devTab === "console" ? "Level" : "Type"}</span><span>Message</span></div>
                  {devTab === "console" ? runState.steps.slice(-12).filter((step) => !logFilter.trim() || describeStep(step).toLowerCase().includes(logFilter.toLowerCase()) || (step.error || "").toLowerCase().includes(logFilter.toLowerCase())).map((step) => <div className="tf-log-row" key={step.index}><span>{step.index}</span><span>{step.status === "failed" ? "ERROR" : "LOG"}</span><span>{describeStep(step)}</span></div>) : <p>Network request details are not yet available from the browser backend.</p>}
                  {!runState.steps.length && devTab === "console" && <p>No recorded browser steps yet.</p>}{devTab === "network" && <p>Network request capture is not exposed by the current browser backend.</p>}{devTab === "console" && runState.steps.length > 0 && !runState.steps.some((step) => !logFilter.trim() || describeStep(step).toLowerCase().includes(logFilter.toLowerCase()) || (step.error || "").toLowerCase().includes(logFilter.toLowerCase())) && <p>No recorded steps match this filter.</p>}
                </div>
              </div>
            </div>
          ) : <div className="tf-console-panel"><h2>{rightTab === "agents" ? "Agents" : rightTab === "tests" ? "Test cases" : "Bugs"}</h2><p>{rightTab === "agents" ? "The browser agent is running the current session." : rightTab === "tests" ? "Test cases can be defined through a browser task." : "Reported browser issues will appear in the run results."}</p><p>Live browser activity and evidence are available in TestFlow’s screen.</p></div>}
        </section>
      )}
    </main>
  );
}
