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
import RunForm from "@/components/RunForm";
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
      <main>
        <h1>TestFlow</h1>
        <p>AI browser QA agent</p>
        <h2>Start a test</h2>
        <RunForm onCreated={handleCreated} />
        <h2>Run activity</h2>
        <RunView state={state} />
        <h2>Recent runs</h2>
        <RecentRuns
          runs={runs}
          loading={loading}
          error={error}
          selected={selected}
          onSelect={setSelected}
          onRetry={() => void refresh()}
          onClearFailed={() => void handleClearFailedRuns()}
          clearingFailed={clearingFailed}
        />
      </main>
    </AppShell>
  );
}
