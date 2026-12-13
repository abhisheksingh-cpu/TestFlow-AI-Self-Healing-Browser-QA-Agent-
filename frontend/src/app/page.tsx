"use client";

import { useEffect, useState } from "react";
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
import type { SavedTest } from "@/lib/types";
import { API_URL, getAccountSession, loginAccount, registerAccount, logoutAccount, type AccountSession } from "@/lib/api";
import { useConfig } from "@/hooks/useConfig";
import { useRunStream } from "@/hooks/useRunStream";
import { useRuns } from "@/hooks/useRuns";

export default function Home() {
  const [selected, setSelected] = useState<string | null>(null);
  const [keyReady, setKeyReady] = useState(false);
  const [hasKey, setHasKey] = useState(false);
  const [keyInput, setKeyInput] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [workspaceName, setWorkspaceName] = useState("My workspace");
  const [authMode, setAuthMode] = useState<"login" | "register">("login");
  const [authError, setAuthError] = useState("");
  const [account, setAccount] = useState<AccountSession | null>(null);
  const [savedTest, setSavedTest] = useState<SavedTest | null>(null);
  const [savedTestsVersion, setSavedTestsVersion] = useState(0);
  const config = useConfig();

  useEffect(() => {
    getAccountSession().then((session) => { setAccount(session); setHasKey(true); }).catch(() => setHasKey(false)).finally(() => setKeyReady(true));
  }, []);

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
      const session = authMode === "login"
        ? await loginAccount(email, password)
        : await registerAccount(email, password, workspaceName);
      setAccount(session);
      setHasKey(true);
      setPassword("");
      setSelected(null);
      void refresh();
    } catch (error) {
      setAuthError(error instanceof Error ? error.message : "Could not sign in");
    }
  }

  async function handleSignOut() {
    await logoutAccount();
    setAccount(null);
    setHasKey(false);
    setSelected(null);
  }

  const needsKey = config !== null && !config.demo_mode && keyReady && !hasKey;

  if (config === null) {
    return <main className="min-h-screen bg-[#f7faf7] p-6"><div aria-busy="true" className="mx-auto h-56 max-w-xl animate-pulse rounded-xl bg-white" /></main>;
  }

  if (needsKey) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#f7faf7] px-6 py-12">
        <section className="w-full max-w-md rounded-2xl border border-[#e2eae3] bg-white p-7">
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-[#398457]">TestFlow workspace</p>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight text-[#17231b]">{authMode === "login" ? "Welcome back." : "Create your workspace."}</h1>
          <p className="mt-2 text-sm leading-relaxed text-[#68766c]">Sign in to your account or create a private workspace. Your tests and runs stay isolated from other workspaces.</p>
          <form onSubmit={handleAuthSubmit} className="mt-6 space-y-3">
            <label className="block text-sm font-medium text-[#26352b]">Email</label>
            <input type="email" value={email} onChange={(event) => setEmail(event.target.value)} autoComplete="email" required className="w-full rounded-lg border border-[#d8e2da] bg-white px-4 py-3 text-sm text-[#17231b]" />
            {authMode === "register" && <><label className="block text-sm font-medium text-[#26352b]">Workspace name</label><input value={workspaceName} onChange={(event) => setWorkspaceName(event.target.value)} maxLength={100} required className="w-full rounded-lg border border-[#d8e2da] bg-white px-4 py-3 text-sm text-[#17231b]" /></>}
            <label className="block text-sm font-medium text-[#26352b]">Password</label>
            <input type="password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete={authMode === "login" ? "current-password" : "new-password"} minLength={12} required className="w-full rounded-lg border border-[#d8e2da] bg-white px-4 py-3 text-sm text-[#17231b]" />
            {authError && <p role="alert" className="text-sm text-red-600">{authError}</p>}
            <button type="submit" className="w-full rounded-lg bg-[#287747] px-4 py-3 text-sm font-semibold text-white">{authMode === "login" ? "Sign in" : "Create account"}</button>
          </form>
          <button type="button" onClick={() => { setAuthMode(authMode === "login" ? "register" : "login"); setAuthError(""); }} className="mt-4 text-sm font-medium text-[#287747]">{authMode === "login" ? "New to TestFlow? Create an account" : "Already have an account? Sign in"}</button>
        </section>
      </main>
    );
  }
