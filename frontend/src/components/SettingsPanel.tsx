"use client";

import { useEffect, useState } from "react";
import TeamWorkspace from "@/components/TeamWorkspace";
import { changeAccountPassword, fetchAccountSettings, renameWorkspace, type AccountSession, type RuntimeSettings } from "@/lib/api";

type Section = "account" | "workspace" | "ai" | "browser" | "appearance";
const sections: { id: Section; title: string; description: string }[] = [
  { id: "account", title: "Account", description: "Your sign-in and security" },
  { id: "workspace", title: "Workspace", description: "Name, members and access" },
  { id: "ai", title: "AI & providers", description: "Active model configuration" },
  { id: "browser", title: "Browser", description: "Execution defaults" },
  { id: "appearance", title: "Appearance", description: "Interface preferences" },
];

function Field({ label, value, note }: { label: string; value: string; note?: string }) {
  return <div className="settings-field"><span>{label}</span><strong>{value}</strong>{note && <small>{note}</small>}</div>;
}

export default function SettingsPanel({ account, onBack, onSignOut, onAccountUpdated }: {
  account: AccountSession;
  onBack: () => void;
  onSignOut: () => void;
  onAccountUpdated: (next: AccountSession) => void;
}) {
  const [active, setActive] = useState<Section>("account");
  const [runtime, setRuntime] = useState<RuntimeSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [workspaceName, setWorkspaceName] = useState(account.workspace.name);
  const [savingWorkspace, setSavingWorkspace] = useState(false);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [savingPassword, setSavingPassword] = useState(false);
  const [compact, setCompact] = useState(false);
  const canManageWorkspace = account.workspace.role === "owner" || account.workspace.role === "admin";

  useEffect(() => {
    fetchAccountSettings().then(setRuntime).catch(e => setError(e instanceof Error ? e.message : "Could not load runtime settings")).finally(() => setLoading(false));
    try { setCompact(window.localStorage.getItem("testflow_compact_settings") === "true"); } catch { /* storage may be unavailable */ }
  }, []);

  async function saveWorkspace(event: React.FormEvent) {
    event.preventDefault(); setError(""); setNotice(""); setSavingWorkspace(true);
    try {
      const result = await renameWorkspace(workspaceName.trim());
      onAccountUpdated({ ...account, workspace: result.workspace });
      setNotice("Workspace name updated.");
    } catch (e) { setError(e instanceof Error ? e.message : "Could not update workspace"); }
    finally { setSavingWorkspace(false); }
  }

  async function savePassword(event: React.FormEvent) {
    event.preventDefault(); setError(""); setNotice("");
    if (newPassword !== confirmPassword) { setError("The new passwords do not match."); return; }
    if (newPassword.length < 12) { setError("Use at least 12 characters for the new password."); return; }
    setSavingPassword(true);
    try {
      await changeAccountPassword(currentPassword, newPassword);
      setCurrentPassword(""); setNewPassword(""); setConfirmPassword("");
      setNotice("Password changed successfully.");
    } catch (e) { setError(e instanceof Error ? e.message : "Could not change password"); }
    finally { setSavingPassword(false); }
  }

  function setDensity(value: boolean) {
    setCompact(value);
    try { window.localStorage.setItem("testflow_compact_settings", String(value)); } catch { /* storage may be unavailable */ }
  }

  return <main className="settings-page">
    <header className="settings-topbar">
      <button type="button" onClick={onBack} className="settings-back">← Back to workspace</button>
      <div><p className="settings-kicker">TESTFLOW / PREFERENCES</p><h1>Settings</h1></div>
      <button type="button" onClick={onSignOut} className="settings-signout">Sign out</button>
    </header>
    <div className="settings-layout">
      <nav className="settings-nav" aria-label="Settings sections">
        {sections.map(section => <button key={section.id} type="button" onClick={() => { setActive(section.id); setError(""); setNotice(""); }} className={active === section.id ? "active" : ""}>
          <span>{section.title}</span><small>{section.description}</small>
        </button>)}
      </nav>
      <section className="settings-content">
        <div className="settings-section-heading"><div><p>SETTINGS</p><h2>{sections.find(s => s.id === active)?.title}</h2></div><span className="settings-role">{account.workspace.role}</span></div>
        {error && <p role="alert" className="settings-alert settings-error">{error}</p>}
        {notice && <p role="status" className="settings-alert settings-success">{notice}</p>}

        {active === "account" && <div className="settings-stack">
          <section className="settings-card"><h3>Profile</h3><p className="settings-muted">Your TestFlow identity and current session.</p>
            <Field label="Email address" value={account.user.email} note="Email changes are not currently supported." />
            <Field label="Workspace role" value={account.workspace.role} />
            <Field label="Session" value="Signed in" note="Your session uses a secure, HTTP-only cookie." />
          </section>
          <section className="settings-card"><h3>Change password</h3><p className="settings-muted">Use at least 12 characters. Your current password is required.</p>
            <form onSubmit={savePassword} className="settings-form">
              <label>Current password<input type="password" autoComplete="current-password" value={currentPassword} onChange={e=>setCurrentPassword(e.target.value)} required /></label>
              <label>New password<input type="password" autoComplete="new-password" minLength={12} value={newPassword} onChange={e=>setNewPassword(e.target.value)} required /></label>
              <label>Confirm new password<input type="password" autoComplete="new-password" minLength={12} value={confirmPassword} onChange={e=>setConfirmPassword(e.target.value)} required /></label>
              <button disabled={savingPassword} className="settings-primary">{savingPassword ? "Updating…" : "Update password"}</button>
            </form>
          </section>
        </div>}

        {active === "workspace" && <div className="settings-stack">
          <section className="settings-card"><h3>Workspace details</h3><p className="settings-muted">Manage the shared space your runs, tests and activity belong to.</p>
            <form onSubmit={saveWorkspace} className="settings-form">
              <label>Workspace name<input value={workspaceName} onChange={e=>setWorkspaceName(e.target.value)} maxLength={100} disabled={!canManageWorkspace} required /></label>
              <Field label="Workspace ID" value={account.workspace.id} note="Internal identifier; use it when contacting support." />
              <Field label="Your role" value={account.workspace.role} />
              {canManageWorkspace ? <button disabled={savingWorkspace || workspaceName.trim() === account.workspace.name || !workspaceName.trim()} className="settings-primary">{savingWorkspace ? "Saving…" : "Save workspace"}</button> : <p className="settings-muted">Only workspace owners and admins can rename this workspace.</p>}
            </form>
          </section>
          <section className="settings-card settings-team-card"><h3>People & access</h3><p className="settings-muted">Invite teammates, manage roles and review workspace activity.</p><TeamWorkspace role={account.workspace.role} /></section>
        </div>}

        {active === "ai" && <section className="settings-card"><h3>Active AI configuration</h3><p className="settings-muted">Provider credentials are managed securely by the deployment environment and are never exposed in this page.</p>
          {loading ? <p className="settings-muted">Loading runtime configuration…</p> : runtime ? <>
            <Field label="Provider" value={runtime.provider.toUpperCase()} />
            <Field label="Model" value={runtime.model} />
            <Field label="Vision" value={runtime.vision_enabled ? "Enabled" : "Disabled"} />
            <Field label="Provider credentials" value="Managed by deployment" note="API keys are not readable or editable from the browser." />
          </> : <p className="settings-muted">Runtime configuration could not be loaded.</p>}
        </section>}

        {active === "browser" && <section className="settings-card"><h3>Browser execution defaults</h3><p className="settings-muted">These are server-side defaults for the browser runner. Changes require deployment configuration.</p>
          {loading ? <p className="settings-muted">Loading runtime configuration…</p> : runtime ? <>
            <Field label="Browser engine" value={runtime.browser_engine} />
            <Field label="Execution mode" value={runtime.headless ? "Headless" : "Visible"} />
            <Field label="Page timeout" value={`${runtime.page_timeout_ms.toLocaleString()} ms`} />
            <Field label="Action timeout" value={`${runtime.action_timeout_ms.toLocaleString()} ms`} />
            <Field label="Default maximum steps" value={String(runtime.max_steps_default)} />
            <Field label="Concurrent runs" value={String(runtime.max_concurrent_runs)} />
          </> : <p className="settings-muted">Runtime configuration could not be loaded.</p>}
        </section>}

        {active === "appearance" && <section className="settings-card"><h3>Interface preferences</h3><p className="settings-muted">Preferences are stored in this browser on this device.</p>
          <div className="settings-toggle-row"><div><strong>Compact settings layout</strong><small>Reduce spacing inside the Settings center.</small></div><button type="button" role="switch" aria-checked={compact} onClick={() => setDensity(!compact)} className={compact ? "settings-switch on" : "settings-switch"}><span /></button></div>
          <Field label="Workspace theme" value="Charcoal" note="TestFlow currently uses its charcoal workspace theme." />
          <Field label="Motion" value="System preference" note="Reduced-motion settings from your operating system are respected." />
        </section>}
      </section>
    </div>
    {compact && <style jsx>{`.settings-card { padding: 15px; } .settings-stack { gap: 12px; } .settings-field { padding: 9px 0; }`}</style>}
  </main>;
}
