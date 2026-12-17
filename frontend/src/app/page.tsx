"use client";

import { useCallback, useEffect, useState } from "react";
import RecentRuns from "@/components/RecentRuns";
import ResultPanel from "@/components/ResultPanel";
import RunView from "@/components/RunView";
import ScenarioPicker from "@/components/ScenarioPicker";
import CompanionPanel from "@/components/CompanionPanel";
import SavedTests from "@/components/SavedTests";
import TestSuites from "@/components/TestSuites";
import LearnedWorkflows from "@/components/LearnedWorkflows";
import LiveBrowserStage from "@/components/LiveBrowserStage";
import ReleaseReadiness from "@/components/ReleaseReadiness";
import QualityInsightsPanel from "@/components/QualityInsightsPanel";
import VisualRegressionPanel from "@/components/VisualRegressionPanel";
import CommandPalette from "@/components/CommandPalette";
import AppShell from "@/components/AppShell";
import SettingsPanel from "@/components/SettingsPanel";
import RunComments from "@/components/RunComments";
import type { SavedTest } from "@/lib/types";
import { API_URL, ApiError, clearFailedRuns, getAccountSession, loginAccount, registerAccount, logoutAccount, type AccountSession } from "@/lib/api";
import { useConfig } from "@/hooks/useConfig";
import { useRunStream } from "@/hooks/useRunStream";
import { useRuns } from "@/hooks/useRuns";

export default function Home() {
  const [selected, setSelected] = useState<string | null>(null);
  const [contextTab, setContextTab] = useState<"browser" | "run" | "quality">("browser");
  const [keyReady, setKeyReady] = useState(false);
  const [hasKey, setHasKey] = useState(false);
  const [authCheckError, setAuthCheckError] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [workspaceName, setWorkspaceName] = useState("My workspace");
  const [authMode, setAuthMode] = useState<"login" | "register">("login");
  const [authError, setAuthError] = useState("");
  const [account, setAccount] = useState<AccountSession | null>(null);
  const [savedTest, setSavedTest] = useState<SavedTest | null>(null);
  const [savedTestsVersion, setSavedTestsVersion] = useState(0);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [clearingFailed, setClearingFailed] = useState(false);
  const config = useConfig();

  const checkSession = useCallback(async () => {
    setKeyReady(false);
    setAuthCheckError("");
    try {
      const session = await getAccountSession();
      setAccount(session);
      setHasKey(true);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        setAccount(null);
        setHasKey(false);
      } else {
        setAuthCheckError(error instanceof Error ? error.message : "TestFlow could not verify your session.");
      }
    } finally {
      setKeyReady(true);
    }
  }, []);

  useEffect(() => { void checkSession(); }, [checkSession]);

  const hasAccess = config?.demo_mode === true || (keyReady && hasKey);
  const { runs, loading, error, refresh } = useRuns(4000, hasAccess);
  const state = useRunStream(hasAccess ? selected : null, refresh);

  function handleCreated(runId: string) {
    setSavedTest(null);
    setSelected(runId);
    void refresh();
  }

  async function handleAuthSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAuthError("");
    try {
      const session = authMode === "login" ? await loginAccount(email, password) : await registerAccount(email, password, workspaceName);
      setAccount(session); setHasKey(true); setAuthCheckError(""); setPassword(""); setSelected(null); void refresh();
    } catch (error) {
      setAuthError(error instanceof Error ? error.message : "Could not sign in");
    }
  }

  async function handleClearFailedRuns() {
    if (!window.confirm("Permanently delete all failed and error runs in this workspace, including their steps, events, comments, and checkpoints? Successful and active runs will be kept.")) return;
    setClearingFailed(true);
    try {
      await clearFailedRuns();
      setSelected(null);
      await refresh();
    } catch (error) {
      window.alert(error instanceof Error ? error.message : "Could not clear failed runs.");
    } finally {
      setClearingFailed(false);
    }
  }

  async function handleSignOut() {
    await logoutAccount(); setAccount(null); setHasKey(false); setSelected(null);
  }

  const needsKey = config !== null && !config.demo_mode && keyReady && !hasKey && !authCheckError;

  if (settingsOpen && account) {
    return <SettingsPanel account={account} onBack={() => setSettingsOpen(false)} onSignOut={handleSignOut} onAccountUpdated={setAccount} />;
  }

  if (config === null || !keyReady && !config?.demo_mode) {
    return <main className="min-h-screen bg-[#141618] p-6"><div aria-busy="true" className="mx-auto h-56 max-w-xl animate-pulse rounded-xl bg-[#1a1d20]" /></main>;
  }

  if (authCheckError) {
    return (
      <main className="auth-page">
        <section className="auth-card w-full max-w-md rounded-2xl p-7">
          <div className="auth-brand">
            <span className="auth-flow-mark flow-mascot flow-mascot--idle"><img src="/flow-mark.svg" alt="Flow, your TestFlow QA companion" /></span>
            <span className="auth-brand-name">TESTFLOW</span>
          </div>
          <h1 className="mt-5 text-2xl font-semibold tracking-tight">Couldn't verify your session.</h1>
          <p className="mt-2 text-sm leading-relaxed">TestFlow couldn't reach the account service successfully. Your session has not been treated as signed out. Try again in a moment.</p>
          <p role="alert" className="mt-4 break-words text-sm text-red-400">{authCheckError}</p>
          <button type="button" onClick={() => void checkSession()} className="auth-submit mt-6 w-full rounded-lg px-4 py-3 text-sm font-semibold">Retry connection</button>
        </section>
      </main>
    );
  }

  if (needsKey) {
    return (
      <main className="auth-page">
        <section className="auth-card w-full max-w-md rounded-2xl p-7">
          <div className="auth-brand">
            <span className="auth-flow-mark flow-mascot flow-mascot--idle"><img src="/flow-mark.svg" alt="Flow, your TestFlow QA companion" /></span>
            <span className="auth-brand-name">TESTFLOW</span>
          </div>
          <h1 className="mt-5 text-2xl font-semibold tracking-tight">{authMode === "login" ? "Welcome back." : "Hey, welcome to TestFlow."}</h1>
          <p className="mt-2 text-sm leading-relaxed">{authMode === "login" ? "Good to see you again. Flow is ready when you are." : "Your new QA teammate is happy you're here. Let's make testing feel effortless."}</p>
          <form onSubmit={handleAuthSubmit} className="mt-6 space-y-3">
            <label className="auth-label block text-sm font-medium">Email</label>
            <input type="email" value={email} onChange={(event) => setEmail(event.target.value)} autoComplete="email" required className="auth-input w-full rounded-lg px-4 py-3 text-sm" />
            {authMode === "register" && <><label className="auth-label block text-sm font-medium">Workspace name</label><input value={workspaceName} onChange={(event) => setWorkspaceName(event.target.value)} maxLength={100} required className="auth-input w-full rounded-lg px-4 py-3 text-sm" /></>}
            <label className="auth-label block text-sm font-medium">Password</label>
            <input type="password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete={authMode === "login" ? "current-password" : "new-password"} minLength={12} required className="auth-input w-full rounded-lg px-4 py-3 text-sm" />
            {authError && <p role="alert" className="text-sm text-red-400">{authError}</p>}
            <button type="submit" className="auth-submit w-full rounded-lg px-4 py-3 text-sm font-semibold">{authMode === "login" ? "Sign in" : "Create account"}</button>
          </form>
          <button type="button" onClick={() => { setAuthMode(authMode === "login" ? "register" : "login"); setAuthError(""); }} className="auth-switch mt-5 text-sm font-medium">{authMode === "login" ? "New to TestFlow? Create an account" : "Already have an account? Sign in"}</button>
        </section>
      </main>
    );
  }

  return (
    <AppShell active="Home">
      <header id="workspace-top" className="coworker-topbar">
        <div className="flex min-w-0 items-center gap-3">
          <div className="brand-mark" aria-hidden="true"><img src="/flow-mark.svg" alt="" /></div>
          <div className="min-w-0">
            <h1 className="text-[15px] font-semibold tracking-tight text-[#17231b]">TestFlow</h1>
            <p className="text-[11px] text-[#7a887e]">AI QA coworker</p>
          </div>
          <span className="ml-3 hidden h-6 w-px bg-[#e5ebe6] sm:block" />
          <span className="hidden text-xs text-[#748178] sm:block">Workspace <span className="px-1 text-[#b0bab2]">/</span> {account?.workspace.name ?? "QA desk"}</span>
        </div>
        <div className="flex items-center gap-3">
          <CommandPalette />
          {!config.demo_mode && account && <button type="button" onClick={() => setSettingsOpen(true)} className="settings-launcher" aria-label="Open settings"><span aria-hidden="true">⚙</span> Settings</button>}
          <span className="hidden max-w-[240px] truncate text-[11px] text-[#87938a] md:block">API · {API_URL || "this site"}</span>
          <span className="connection-pill"><span /> {config.demo_mode ? "Demo workspace" : "Workspace connected"}</span>
          {hasAccess && !config.demo_mode && <button type="button" onClick={() => void handleSignOut()} className="text-xs font-medium text-[#647268] transition hover:text-[#17231b]">Sign out</button>}
        </div>
      </header>

      {config.demo_mode && <div className="border-b border-[#e4ece5] bg-[#f1f8f2] px-5 py-2 text-center text-xs text-[#42634b]">Live demo · A real browser runs against the practice shop. {config.replay ? "Recorded AI responses keep this demo consistent." : ""}</div>}

      <main className="coworker-grid">
        <aside className="coworker-sidebar" aria-label="Workspace navigation">
          <div className="sidebar-heading">
            <span className="sidebar-eyebrow">YOUR WORKSPACE</span>
            <span className="workspace-avatar">Q</span>
            <div className="min-w-0"><p className="truncate text-sm font-semibold text-[#26352b]">{account?.workspace.name ?? "QA workspace"}</p><p className="text-[11px] text-[#89958c]">{account?.workspace.role ?? "Personal workspace"}</p></div>
          </div>
          <div className="sidebar-section">
            <div className="sidebar-section-title">LIBRARY</div>
            {!config.demo_mode && <div className="sidebar-panel"><LearnedWorkflows onCreated={handleCreated} /></div>}
            <div className="sidebar-panel"><SavedTests refreshToken={savedTestsVersion} onUse={setSavedTest} /></div>
            {!config.demo_mode && <div className="sidebar-panel"><TestSuites /></div>}
          </div>
          <div className="sidebar-section recent-section">
            <div className="sidebar-section-title">RECENT ACTIVITY</div>
            <div id="recent-runs"><RecentRuns runs={runs} loading={loading} error={error} selected={selected} onSelect={setSelected} onRetry={refresh} onClearFailed={() => void handleClearFailedRuns()} clearingFailed={clearingFailed} /></div>
          </div>
          <div className="sidebar-footer">
            <span className="profile-dot">A</span>
            <div><p className="text-xs font-semibold text-[#35443a]">{account?.user.email ?? "QA workspace"}</p><p className="text-[10px] text-[#8b968e]">{account?.workspace.role ?? "TestFlow account"}</p></div>
            <span className="ml-auto text-[#9aa59d]" aria-hidden="true">···</span>
          </div>
        </aside>

        <section className="coworker-conversation" aria-label="Conversation with Flow, your QA friend">
          <div className="conversation-heading">
            <div><p className="text-sm font-semibold text-[#26352b]">Flow</p><p className="text-[11px] text-[#87938a]">Your QA friend</p></div>
            <span className="assistant-presence"><span /> Ready to work</span>
          </div>
          <div className="conversation-body">
            {config.demo_mode
              ? <ScenarioPicker scenarios={config.scenarios} onCreated={handleCreated} />
              : <CompanionPanel onCreated={handleCreated} selectedTest={savedTest} runState={state} />}
          </div>
          <div className="conversation-footnote">TestFlow can plan and execute browser tests. Review important actions and evidence before relying on a result.</div>
        </section>

        <aside className="coworker-context" aria-label="Live browser and run context">
          <div className="context-heading">
            <div><p className="text-sm font-semibold text-[#26352b]">Live workspace</p><p className="text-[11px] text-[#87938a]">Focused browser, run and quality views</p></div>
            <span className="browser-chip"><span /> {contextTab === "browser" ? "BROWSER" : contextTab === "run" ? "RUN" : "QUALITY"}</span>
          </div>
          <div className="context-tabs" role="tablist" aria-label="Workspace panels">
            <button type="button" role="tab" aria-selected={contextTab === "browser"} className={contextTab === "browser" ? "context-tab is-selected" : "context-tab"} onClick={() => setContextTab("browser")}>Browser</button>
            <button type="button" role="tab" aria-selected={contextTab === "run"} className={contextTab === "run" ? "context-tab is-selected" : "context-tab"} onClick={() => setContextTab("run")}>Run details</button>
            <button type="button" role="tab" aria-selected={contextTab === "quality"} className={contextTab === "quality" ? "context-tab is-selected" : "context-tab"} onClick={() => setContextTab("quality")}>Quality</button>
          </div>
          {contextTab === "browser" && <div role="tabpanel" className="context-tab-panel"><LiveBrowserStage state={state} /></div>}
          {contextTab === "run" && <div role="tabpanel" className="context-tab-panel">
            {state.runId ? <>
              <div className="context-card execution-timeline"><RunView state={state} /></div>
              <div className="context-card"><ResultPanel state={state} onSaved={() => setSavedTestsVersion((version) => version + 1)} /></div>
              {!config.demo_mode && <div className="context-card"><RunComments runId={state.runId} /></div>}
            </> : <div className="context-tab-empty"><strong>No run selected</strong><p>Start a test to see its steps, verdict and report here.</p></div>}
          </div>}
          {contextTab === "quality" && <div role="tabpanel" className="context-tab-panel">
            <QualityInsightsPanel enabled={!config.demo_mode && hasAccess} />
            <VisualRegressionPanel enabled={!config.demo_mode && hasAccess} runId={state.runId} steps={state.steps} />
            <ReleaseReadiness runs={runs} />
            <div className="context-bottom">
              <div className="sidebar-section-title">WORKSPACE STATUS</div>
              <div className="status-row"><span>Browser runner</span><strong>{state.runId ? (state.connection === "live" ? "Connected" : state.status ?? "Ready") : "Standby"}</strong></div>
              <div className="status-row"><span>Saved workflows</span><strong>Available in Library</strong></div>
              <div className="status-row"><span>Execution evidence</span><strong>{state.runId ? "Run details" : "Awaiting run"}</strong></div>
            </div>
          </div>}
        </aside>
      </main>
    </AppShell>
  );
}
