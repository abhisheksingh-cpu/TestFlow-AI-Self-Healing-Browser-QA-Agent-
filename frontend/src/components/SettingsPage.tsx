"use client";

import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { createRun, fetchAccountPreferences, saveAccountPreferences } from "@/lib/api";

type Section = "Profile" | "Notifications" | "Repositories" | "Integrations" | "General" | "Workspaces" | "PR testing" | "Network policies" | "Environments" | "Google sign-in" | "Plugins" | "Custom fields" | "Classification" | "Triage";
const groups: { title: string; items: Section[] }[] = [
  { title: "Personal", items: ["Profile", "Notifications"] },
  { title: "Organization", items: ["Repositories", "Integrations", "Notifications"] },
  { title: "Mo", items: ["General", "Workspaces", "PR testing", "Network policies", "Environments", "Google sign-in", "Plugins", "Custom fields"] },
  { title: "Test settings", items: ["Classification", "Triage"] },
];
const descriptions: Record<Section, string> = {
  Profile: "Your name and connected accounts.",
  Notifications: "Choose which updates you receive.",
  Repositories: "Connect source repositories to your workspace.",
  Integrations: "Connect the tools your team uses.",
  General: "Manage workspace defaults and preferences.",
  Workspaces: "Manage the workspaces available to your team.",
  "PR testing": "Configure how pull requests are tested.",
  "Network policies": "Control which destinations browser tests can access.",
  Environments: "Manage reusable test environments and variables.",
  "Google sign-in": "Configure Google authentication for your organization.",
  Plugins: "Connect Mo to MCP servers.",
  "Custom fields": "Define additional metadata for tests and findings.",
  Classification: "Configure how test failures are categorized.",
  Triage: "Set how the triage agent repairs failing tests and delivers fixes.",
};
type RepoInfo = { full_name: string; html_url: string; default_branch: string };
type Pull = { number: number; title: string; html_url: string; user: { login: string }; head: { ref: string }; base: { ref: string } };
const integrationItems = [
  ["GitHub", "Source control", "Connect repositories and inspect pull requests.", "https://github.com/settings/personal-access-tokens"],
  ["Slack", "Notifications", "Send run summaries, failure alerts and approvals.", "https://api.slack.com/apps"],
  ["Jira & Confluence", "Project management", "Manage issues and documentation.", "https://developer.atlassian.com/console/myapps/"],
  ["Linear", "Project management", "Create engineering issues from test findings.", "https://linear.app/settings/api"],
  ["Notion MCP", "Content and search", "Search and edit pages.", "https://developers.notion.com/docs/mcp"],
  ["Sentry", "Development", "Investigate errors and performance.", "https://sentry.io/"],
  ["PostHog", "Development", "Investigate events, errors, and session replays.", "https://posthog.com/"],
];
const plugins = [
  ["Design", [["Paper", "Read and edit designs."]]],
  ["Content and search", [["Notion MCP", "Search and edit pages."]]],
  ["Project management", [["Jira & Confluence", "Manage issues and docs."], ["Linear", "Manage issues and projects."]]],
  ["Development", [["Sentry", "Investigate errors and performance."], ["PostHog", "Investigate events, errors, and session replays."]]],
];
function SettingRow({ title, detail, children }: { title: string; detail?: string; children: ReactNode }) {
  return <div className="tf-setting-row"><div className="tf-setting-copy"><b>{title}</b>{detail && <p>{detail}</p>}</div><div className="tf-setting-control">{children}</div></div>;
}
function Toggle({ checked, onChange }: { checked: boolean; onChange: (v: boolean) => void }) {
  return <button type="button" role="switch" aria-checked={checked} className={checked ? "tf-toggle on" : "tf-toggle"} onClick={() => onChange(!checked)}><span /></button>;
}
export default function SettingsPage() {
  const [section, setSection] = useState<Section>("Profile");
  const [firstName, setFirstName] = useState("Abhishek");
  const [lastName, setLastName] = useState("");
  const [notice, setNotice] = useState("");
  const [repoUrl, setRepoUrl] = useState("");
  const [repoToken, setRepoToken] = useState("");
  const [repo, setRepo] = useState<RepoInfo | null>(null);
  const [pulls, setPulls] = useState<Pull[]>([]);
  const [repoBusy, setRepoBusy] = useState(false);
  const [previewUrl, setPreviewUrl] = useState("");
  const [testingPr, setTestingPr] = useState<number | null>(null);
  const [pluginTab, setPluginTab] = useState<"Marketplace" | "Installed">("Marketplace");
  const [pluginSearch, setPluginSearch] = useState("");
  const [customServer, setCustomServer] = useState(false);
  const [customServerName, setCustomServerName] = useState("");
  const [customServerUrl, setCustomServerUrl] = useState("");
  const [toggles, setToggles] = useState<Record<string, boolean>>({
    "run-complete": true, "run-failed": true, "approval": true, "weekly": false,
    "request-reviewers": false, "assign-authors": false, "allow-external": false,
  });
  const [selects, setSelects] = useState<Record<string, string>>({
    "successful-heal": "Pull request", "failed-heal": "Warn", "inactive-pr": "Off", "classification": "Automatic",
  });
  useEffect(() => {
    let active = true;
    fetchAccountPreferences().then(saved => {
      if (!active) return;
      setFirstName(saved.profile.firstName || "Abhishek");
      setLastName(saved.profile.lastName || "");
      if (saved.preferences.toggles) setToggles(v => ({ ...v, ...saved.preferences.toggles }));
      if (saved.preferences.selects) setSelects(v => ({ ...v, ...saved.preferences.selects }));
    }).catch(() => {
      if (active) setNotice("Sign in to load and save workspace settings.");
    });
    return () => { active = false; };
  }, []);
  async function saveSettings() {
    try {
      await saveAccountPreferences({
        profile: { firstName, lastName },
        preferences: { toggles, selects },
      });
      setNotice("Settings saved to your TestFlow workspace.");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Could not save settings.");
    }
  }
  function toggle(key: string, value: boolean) { setToggles(v => ({ ...v, [key]: value })); }
  function select(key: string, value: string) { setSelects(v => ({ ...v, [key]: value })); }
  async function inspectRepository() {
    setRepoBusy(true); setNotice(""); setRepo(null); setPulls([]);
    try {
      const parsed = new URL(repoUrl.trim()); const parts = parsed.pathname.split("/").filter(Boolean);
      if (parsed.hostname !== "github.com" || parts.length < 2) throw new Error("Enter a GitHub repository URL.");
      const slug = parts.slice(0, 2).join("/");
      const token = repoToken.trim() || sessionStorage.getItem("testflow_github_token") || "";
      const headers: HeadersInit = token ? { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json" } : { Accept: "application/vnd.github+json" };
      const response = await fetch(`https://api.github.com/repos/${slug}`, { headers });
      if (!response.ok) throw new Error(response.status === 404 ? "Repository not found or private. Add a read-only GitHub token." : `GitHub returned ${response.status}.`);
      setRepo(await response.json() as RepoInfo);
      const prs = await fetch(`https://api.github.com/repos/${slug}/pulls?state=open&per_page=30`, { headers });
      if (!prs.ok) throw new Error(`Could not load pull requests (${prs.status}).`);
      setPulls(await prs.json() as Pull[]); setNotice("Repository connected for this session. No credentials were sent to TestFlow.");
    } catch (error) { setNotice(error instanceof Error ? error.message : "Could not inspect repository."); }
    finally { setRepoBusy(false); }
  }
  async function runPrTest(pr: Pull) {
    try {
      const url = new URL(previewUrl.trim()); if (!["http:", "https:"].includes(url.protocol)) throw new Error();
      setTestingPr(pr.number);
      const run = await createRun({ url: url.toString(), goal: `Smoke-test the preview for PR #${pr.number}: ${pr.title}. Check navigation and primary flows, then report reproducible regressions.`, max_steps: 20 });
      setNotice(`Started browser run ${run.run_id} for PR #${pr.number}. Open Sessions to follow it.`);
    } catch (error) { setNotice(error instanceof Error ? error.message : "Enter a valid deployed preview URL."); }
    finally { setTestingPr(null); }
  }
  const heading = <header className="tf-settings-header"><h1>{section}</h1><p>{descriptions[section]}</p></header>;
  const row = (title: string, detail: string, control: React.ReactNode) => <SettingRow title={title} detail={detail}>{control}</SettingRow>;
  const toggleRow = (key: string, title: string, detail: string) => row(title, detail, <Toggle checked={Boolean(toggles[key])} onChange={v => toggle(key, v)} />);
  const selectRow = (key: string, title: string, detail: string, options: string[]) => row(title, detail, <select value={selects[key] || options[0]} onChange={e => select(key, e.target.value)}>{options.map(o => <option key={o}>{o}</option>)}</select>);
  return <div className="tf-settings-layout">
    <aside className="tf-settings-sidebar">
      <a className="tf-settings-brand" href="/">testflow <span>⌄</span></a>
      <a className="tf-settings-search" href="/runs/">⌕ <span>Search</span><small>Ctrl+K</small></a>
      <div className="tf-settings-back"><a href="/">‹</a><b>Settings</b></div>
      <nav aria-label="Settings navigation">
        {groups.map(group => <div className="tf-settings-group" key={group.title}><p>{group.title}</p>{group.items.map((item, i) => <button type="button" key={group.title + item + i} onClick={() => { setSection(item); setNotice(""); }} className={section === item ? "active" : ""}><span>{({Profile:"◎",Notifications:"♧",Repositories:"♧",Integrations:"▦",General:"☷",Workspaces:"▣","PR testing":"⑂","Network policies":"♧",Environments:"▤","Google sign-in":"↪",Plugins:"♧","Custom fields":"▤",Classification:"☷",Triage:"⚒"} as Record<Section,string>)[item]}</span>{item}{item === "Workspaces" && <small>Beta</small>}</button>)}</div>)}
      </nav>
      <div className="tf-settings-usage"><b>Usage</b><span>Billing</span><div>Usage <b>&lt;1%</b></div><i><span /></i></div>
    </aside>
    <main className="tf-settings-main"><div className="tf-settings-content">
      {heading}
      {notice && <p className="tf-settings-notice" role="status">{notice}</p>}
      {section === "Profile" && <>
        <h2>Name</h2><div className="tf-settings-card">{row("First name", "", <input value={firstName} onChange={e => setFirstName(e.target.value)} />)}{row("Last name", "", <input value={lastName} onChange={e => setLastName(e.target.value)} />)}</div>
        <h2>Connected accounts</h2><p className="tf-settings-muted">These connections apply only to you in the current organization.</p><div className="tf-settings-card">
          {row("GitHub account", "Connect your GitHub account so TestFlow can associate pull requests with you.", <a href="https://github.com/settings/connections/applications" target="_blank" rel="noreferrer">Connect ↗</a>)}
          {row("Slack account", "Connect Slack to receive direct messages and run notifications.", <a href="https://api.slack.com/apps" target="_blank" rel="noreferrer">Connect ↗</a>)}
        </div><button className="tf-settings-primary" onClick={saveSettings}>Save changes</button>
      </>}
      {section === "Notifications" && <><h2>Personal notifications</h2><div className="tf-settings-card">{toggleRow("run-complete","Run completed","Get notified when a browser run finishes.")}{toggleRow("run-failed","Run failed","Get notified when a run fails or becomes inconclusive.")}{toggleRow("approval","Approval required","Get notified when a run needs your input.")}{toggleRow("weekly","Weekly summary","Receive a weekly summary of workspace activity.")}</div><h2>Organization notifications</h2><div className="tf-settings-card">{toggleRow("org-failures","Workspace failure alerts","Notify workspace members about failed runs.")}</div><button className="tf-settings-primary" onClick={saveSettings}>Save changes</button></>}
      {section === "Repositories" && <><h2>Connected repositories</h2><p className="tf-settings-muted">Connect a GitHub repository to inspect pull requests and run browser tests against a deployed preview. Public repositories do not require a token.</p><div className="tf-settings-card tf-settings-form"><label>Repository URL<input value={repoUrl} onChange={e => setRepoUrl(e.target.value)} placeholder="https://github.com/owner/repository" /></label><label>GitHub token (optional)<input type="password" autoComplete="off" value={repoToken} onChange={e => setRepoToken(e.target.value)} placeholder="Fine-grained token with read-only repository access" /></label><button className="tf-settings-primary" onClick={() => void inspectRepository()} disabled={repoBusy || !repoUrl.trim()}>{repoBusy ? "Connecting…" : "Connect repository"}</button></div>{repo && <div className="tf-settings-card"><b>{repo.full_name}</b><a href={repo.html_url} target="_blank" rel="noreferrer">Open repository ↗</a><p className="tf-settings-muted">Default branch: {repo.default_branch} · {pulls.length} open pull requests</p>{pulls.map(p => <div className="tf-settings-pr" key={p.number}><div><b>#{p.number} {p.title}</b><small>{p.head.ref} → {p.base.ref} · {p.user.login}</small></div><a href={p.html_url} target="_blank" rel="noreferrer">Open</a></div>)}</div>}</>}
      {section === "Integrations" && <><h2>Available integrations</h2><p className="tf-settings-muted">Connect services to your workflow. A service is not marked connected until authorization is implemented and completed.</p><div className="tf-settings-integrations">{integrationItems.map(([name, category, detail, url]) => <article key={name}><small>{category}</small><b>{name}</b><p>{detail}</p><a href={url} target="_blank" rel="noreferrer">Open setup ↗</a></article>)}</div></>}
      {section === "General" && <><h2>Workspace preferences</h2><div className="tf-settings-card">{selectRow("default-browser","Default browser","Browser used for new web test runs.",["Chromium","Firefox","WebKit"])}{selectRow("timezone","Time zone","Time zone used to display schedules.",["Asia/Kolkata","UTC","America/Los_Angeles"])}{toggleRow("confirm-actions","Require approval for sensitive actions","Pause before actions that may submit, purchase, or delete data.")}{toggleRow("retain-evidence","Retain run evidence","Keep screenshots and run evidence with session history.")}</div><button className="tf-settings-primary" onClick={saveSettings}>Save changes</button></>}
      {section === "Workspaces" && <><h2>Current workspace</h2><div className="tf-settings-card">{row("Workspace name","The workspace currently selected in TestFlow.",<input defaultValue="My workspace" />)}{row("Members","Workspace membership and roles.",<span className="tf-settings-muted">Team management is not enabled in this deployment.</span>)}</div></>}
      {section === "PR testing" && <><h2>Pull request testing</h2><div className="tf-settings-card">{toggleRow("pr-auto-test","Automatically test pull requests","Automatic webhook-triggered runs require a connected GitHub app.")}{toggleRow("pr-comment","Comment on pull requests","Post a run summary after a browser test completes.")}{row("Preview URL","Deployed preview URL to test for the selected pull request.",<input value={previewUrl} onChange={e => setPreviewUrl(e.target.value)} placeholder="https://preview.example.com" />)}</div>{pulls.length > 0 && <div className="tf-settings-card">{pulls.map(p => <div className="tf-settings-pr" key={p.number}><b>#{p.number} {p.title}</b><button onClick={() => void runPrTest(p)} disabled={testingPr !== null || !previewUrl.trim()}>{testingPr === p.number ? "Starting…" : "Run browser test"}</button></div>)}</div>}<p className="tf-settings-muted">Webhook automation is not enabled yet. You can manually run a browser test against a deployed preview.</p><button className="tf-settings-primary" onClick={saveSettings}>Save changes</button></>}
      {section === "Network policies" && <><h2>Browser network access</h2><div className="tf-settings-card">{toggleRow("allow-external","Allow external websites","Permit browser sessions to navigate to public websites.")}{row("Blocked destinations","Private networks and local machine addresses remain blocked by the browser safety policy.",<span className="tf-settings-muted">Protected by default</span>)}</div><p className="tf-settings-muted">These controls describe workspace preferences; the server-side SSRF policy remains authoritative.</p><button className="tf-settings-primary" onClick={saveSettings}>Save changes</button></>}
      {section === "Environments" && <><h2>Environments</h2><p className="tf-settings-muted">Store reusable environment definitions for your test runs. Secrets should be supplied through a secure credential prompt, not saved in browser preferences.</p><div className="tf-settings-card">{row("Development","Environment URL",<input placeholder="https://dev.example.com" />)}{row("Staging","Environment URL",<input placeholder="https://staging.example.com" />)}{row("Production","Environment URL",<input placeholder="https://example.com" />)}</div><p className="tf-settings-muted">Environment persistence is not enabled in this deployment.</p></>}
      {section === "Google sign-in" && <><h2>Google sign-in</h2><div className="tf-settings-card"><p>Google OAuth is not configured for this deployment.</p><p className="tf-settings-muted">To enable it, the backend needs a Google OAuth client ID, client secret, redirect URI, and server-side session handling. No credentials are requested on this screen.</p><a href="https://console.cloud.google.com/apis/credentials" target="_blank" rel="noreferrer">Google Cloud credentials ↗</a></div></>}
      {section === "Plugins" && <><div className="tf-settings-plugin-head"><div><div className="tf-settings-tabs"><button className={pluginTab === "Marketplace" ? "active" : ""} onClick={() => setPluginTab("Marketplace")}>Marketplace</button><button className={pluginTab === "Installed" ? "active" : ""} onClick={() => setPluginTab("Installed")}>Installed</button></div></div><button className="tf-settings-primary" onClick={() => setCustomServer(v => !v)}>＋ Add custom server</button></div><input className="tf-settings-search" value={pluginSearch} onChange={e => setPluginSearch(e.target.value)} placeholder="⌕  Search plugins" />{customServer && <div className="tf-settings-card tf-settings-form"><label>Server name<input value={customServerName} onChange={e => setCustomServerName(e.target.value)} placeholder="My MCP server" /></label><label>Server URL<input value={customServerUrl} onChange={e => setCustomServerUrl(e.target.value)} placeholder="https://server.example.com/mcp" /></label><p className="tf-settings-muted">Custom MCP server connections require a server-side transport and authorization flow; this form does not establish a connection.</p><button onClick={() => { setNotice("MCP server connection is not available in this deployment."); setCustomServer(false); }}>Close</button></div>}{pluginTab === "Installed" ? <div className="tf-settings-card"><p>No plugins are connected.</p></div> : plugins.map(([category, items]) => { const visible = (items as string[][]).filter(([name, desc]) => (name + desc).toLowerCase().includes(pluginSearch.toLowerCase())); return visible.length ? <section className="tf-settings-plugin-group" key={category as string}><h2>{category as string}</h2><div>{visible.map(([name, desc]) => <article key={name}><span>▧</span><div><b>{name}</b><p>{desc}</p></div><span>›</span></article>)}</div></section> : null; })}</>}
      {section === "Custom fields" && <><h2>Custom fields</h2><div className="tf-settings-card"><p>Custom fields let your team add metadata to tests and findings.</p><p className="tf-settings-muted">Custom field definitions are not persisted by this deployment.</p><button className="tf-settings-primary" onClick={() => setNotice("Custom field management is not available yet.")}>＋ Add custom field</button></div></>}
      {section === "Classification" && <><h2>Failure classification</h2><div className="tf-settings-card">{selectRow("classification","Classification mode","How TestFlow categorizes test failures.",["Automatic","Manual review"])}{toggleRow("group-similar","Group similar failures","Combine recurring failures into a single finding.")}{toggleRow("include-console","Use console errors","Include browser console errors when classifying failures.")}</div><button className="tf-settings-primary" onClick={saveSettings}>Save changes</button></>}
      {section === "Triage" && <><h2>Repair behavior</h2><div className="tf-settings-card">{selectRow("successful-heal","On successful heal","What the healing agent does after it repairs a test in CI. Outside CI, healed changes are always left on disk.",["Pull request","Commit","Warn","Do nothing"])}{selectRow("failed-heal","On failed heal","What the healing agent does when it cannot repair a test.",["Warn","Create issue","Do nothing"])}</div><h2>Pull requests</h2><div className="tf-settings-card">{toggleRow("request-reviewers","Request commit authors as reviewers","Request a review from the authors of the commits behind a failure on its heal pull request.")}{toggleRow("assign-authors","Assign commit authors","Assign the authors of the commits behind a failure to its heal pull request.")}{row("Default reviewer","A GitHub username or org/team asked to review a repair when no reviewer is found.",<input placeholder="octocat or acme/devx" />)}{selectRow("inactive-pr","Auto-close inactive pull requests","Close heal pull requests after this many days with no activity.",["Off","7 days","14 days","30 days","60 days"])}</div><button className="tf-settings-primary" onClick={saveSettings}>Save changes</button></>}
    </div></main>
  </div>;
}
