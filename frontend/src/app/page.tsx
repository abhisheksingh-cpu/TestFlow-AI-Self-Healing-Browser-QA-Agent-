"use client";

import { useCallback, useEffect, useState } from "react";
import RunForm from "@/components/RunForm";
import RunView from "@/components/RunView";
import { ApiError, getAccountSession, loginAccount, registerAccount, logoutAccount, type AccountSession } from "@/lib/api";
import { useConfig } from "@/hooks/useConfig";
import { useRunStream } from "@/hooks/useRunStream";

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
  const [runId, setRunId] = useState<string | null>(null);

  const checkSession = useCallback(async () => {
    setSessionReady(false);
    setSessionError("");
    try {
      setAccount(await getAccountSession());
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        setAccount(null);
      } else {
        setSessionError(error instanceof Error ? error.message : "Could not connect to TestFlow.");
      }
    } finally {
      setSessionReady(true);
    }
  }, []);

  useEffect(() => {
    if (config && !config.demo_mode) void checkSession();
    else if (config?.demo_mode) setSessionReady(true);
  }, [config, checkSession]);

  const hasAccess = config?.demo_mode === true || (sessionReady && account !== null);
  const runState = useRunStream(hasAccess ? runId : null);

  async function submitAuth(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAuthError("");
    try {
      const result = authMode === "login"
        ? await loginAccount(email, password)
        : await registerAccount(email, password, workspaceName);
      setAccount(result);
      setPassword("");
    } catch (error) {
      setAuthError(error instanceof Error ? error.message : "Could not sign in.");
    }
  }

  async function signOut() {
    try {
      await logoutAccount();
    } finally {
      setAccount(null);
      setRunId(null);
    }
  }

  if (!config || (!config.demo_mode && !sessionReady)) {
    return <main className="mx-auto max-w-3xl p-8 text-base">Loading TestFlow...</main>;
  }

  if (sessionError) {
    return (
      <main className="mx-auto max-w-xl p-8">
        <h1 className="text-2xl font-semibold">TestFlow</h1>
        <p className="mt-3" role="alert">{sessionError}</p>
        <button className="mt-4 rounded border px-4 py-2" onClick={() => void checkSession()}>Try again</button>
      </main>
    );
  }

  if (!config.demo_mode && !account) {
    return (
      <main className="mx-auto max-w-md p-8">
        <h1 className="text-2xl font-semibold">TestFlow</h1>
        <p className="mt-2 text-gray-600">AI browser QA agent</p>
        <h2 className="mt-8 text-xl font-semibold">{authMode === "login" ? "Sign in" : "Create account"}</h2>
        <form onSubmit={submitAuth} className="mt-4 space-y-3">
          <label className="block text-sm font-medium" htmlFor="email">Email</label>
          <input id="email" type="email" required value={email} onChange={(event) => setEmail(event.target.value)} className="w-full rounded border p-3" />
          {authMode === "register" && <>
            <label className="block text-sm font-medium" htmlFor="workspace">Workspace name</label>
            <input id="workspace" required value={workspaceName} onChange={(event) => setWorkspaceName(event.target.value)} className="w-full rounded border p-3" />
          </>}
          <label className="block text-sm font-medium" htmlFor="password">Password</label>
          <input id="password" type="password" minLength={12} required value={password} onChange={(event) => setPassword(event.target.value)} className="w-full rounded border p-3" />
          {authError && <p role="alert" className="text-red-700">{authError}</p>}
          <button type="submit" className="w-full rounded bg-black px-4 py-3 text-white">{authMode === "login" ? "Sign in" : "Create account"}</button>
        </form>
        <button className="mt-4 text-sm underline" onClick={() => { setAuthMode(authMode === "login" ? "register" : "login"); setAuthError(""); }}>
          {authMode === "login" ? "Create an account" : "Back to sign in"}
        </button>
      </main>
    );
  }

  return (
    <main className="mx-auto max-w-4xl space-y-8 p-6 sm:p-10">
      <header className="flex items-center justify-between border-b pb-4">
        <div>
          <h1 className="text-2xl font-semibold">TestFlow</h1>
          <p className="text-sm text-gray-600">AI browser QA agent</p>
        </div>
        {account && <button onClick={() => void signOut()} className="text-sm underline">Sign out</button>}
      </header>

      <section>
        <h2 className="mb-3 text-lg font-semibold">Test a website</h2>
        <RunForm onCreated={setRunId} />
      </section>

      {runId && (
        <section>
          <h2 className="mb-3 text-lg font-semibold">Execution</h2>
          <RunView state={runState} />
        </section>
      )}
    </main>
  );
}
