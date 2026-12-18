"use client";

import { useState } from "react";
import AppShell from "@/components/AppShell";
import { createRun } from "@/lib/api";

type PullRequest = {
  number: number; title: string; html_url: string; draft: boolean;
  user: { login: string }; head: { ref: string }; base: { ref: string }; updated_at: string;
};
type Repository = { full_name: string; html_url: string; default_branch: string; description: string | null };

export default function PullRequestsPage() {
  const [repositoryUrl, setRepositoryUrl] = useState("");
  const [token, setToken] = useState("");
  const [previewUrl, setPreviewUrl] = useState("");
  const [repository, setRepository] = useState<Repository | null>(null);
  const [pulls, setPulls] = useState<PullRequest[]>([]);
  const [busy, setBusy] = useState(false);
  const [running, setRunning] = useState<number | null>(null);
  const [notice, setNotice] = useState("");
  const [filter, setFilter] = useState<"open" | "all">("open");

  async function loadRepository() {
    setBusy(true); setNotice(""); setRepository(null); setPulls([]);
    try {
      const parsed = new URL(repositoryUrl.trim());
      const parts = parsed.pathname.split("/").filter(Boolean);
      if (parsed.hostname !== "github.com" || parts.length < 2) throw new Error("Enter a GitHub URL in owner/repository format.");
      const slug = parts.slice(0, 2).join("/");
      const headers: HeadersInit = { Accept: "application/vnd.github+json", ...(token.trim() ? { Authorization: `Bearer ${token.trim()}` } : {}) };
      const response = await fetch(`https://api.github.com/repos/${slug}`, { headers });
      if (!response.ok) throw new Error(response.status === 404 ? "Repository not found or private. A read-only token may be required." : `GitHub returned HTTP ${response.status}.`);
      const repo = await response.json() as Repository;
      setRepository(repo);
      await loadPulls(repo, filter, headers);
      setNotice(`Connected to ${repo.full_name}. GitHub credentials stay in this browser and are not sent to TestFlow.`);
    } catch (error) { setNotice(error instanceof Error ? error.message : "Could not connect to GitHub."); }
    finally { setBusy(false); }
  }

  async function loadPulls(repo: Repository, state: "open" | "all", headers?: HeadersInit) {
    const auth: HeadersInit = headers || { Accept: "application/vnd.github+json", ...(token.trim() ? { Authorization: `Bearer ${token.trim()}` } : {}) };
    const slug = new URL(repo.html_url).pathname.split("/").filter(Boolean).slice(0, 2).join("/");
    const response = await fetch(`https://api.github.com/repos/${slug}/pulls?state=${state}&per_page=50&sort=updated&direction=desc`, { headers: auth });
    if (!response.ok) throw new Error(`Could not load pull requests (HTTP ${response.status}).`);
    setPulls(await response.json() as PullRequest[]);
    setFilter(state);
  }

  async function refresh(state = filter) {
    if (!repository) return;
    setBusy(true); setNotice("");
    try { await loadPulls(repository, state); }
    catch (error) { setNotice(error instanceof Error ? error.message : "Could not refresh pull requests."); }
    finally { setBusy(false); }
  }

  async function testPreview(pr: PullRequest) {
    let target: URL;
    try {
      target = new URL(previewUrl.trim());
      if (!["http:", "https:"].includes(target.protocol) || target.username || target.password) throw new Error();
    } catch { setNotice("Enter a valid deployed HTTP(S) preview URL. A GitHub branch URL is not a browser-test target."); return; }
    setRunning(pr.number); setNotice("");
    try {
      const result = await createRun({
        url: target.toString(),
        goal: `Test the deployed preview for pull request #${pr.number} (${pr.title}). Explore the primary user journey, verify page loading and navigation, and report reproducible functional regressions with evidence. Do not submit purchases, destructive actions, or external messages.`,
        max_steps: 20,
      });
      window.location.assign(`/runs/?id=${encodeURIComponent(result.run_id)}`);
    } catch (error) { setNotice(error instanceof Error ? error.message : "Could not start the browser test."); }
    finally { setRunning(null); }
  }

  return <AppShell active="Pull requests">
    <main className="tf-mo-empty-page tf-pr-workspace">
      <header className="tf-mo-page-header"><div><h1>Pull requests</h1><p>Review code changes and run evidence-backed browser checks against deployed previews.</p></div>{repository && <a href={repository.html_url} target="_blank" rel="noreferrer">Open GitHub ↗</a>}</header>
      {!repository && <section className="tf-pr-connect">
        <div className="tf-pr-connect-icon">⑂</div><h2>Connect a repository</h2>
        <p>Load pull requests from GitHub, then run TestFlow against the preview deployment for a selected change.</p>
        <label>GitHub repository URL<input value={repositoryUrl} onChange={e => setRepositoryUrl(e.target.value)} placeholder="https://github.com/owner/repository" /></label>
        <label>GitHub token <span>(optional for public repositories)</span><input type="password" autoComplete="off" value={token} onChange={e => setToken(e.target.value)} placeholder="Fine-grained token with read-only repository access" /></label>
        <button className="tf-mo-primary" disabled={busy || !repositoryUrl.trim()} onClick={() => void loadRepository()}>{busy ? "Connecting…" : "Connect repository"}</button>
        <small>The token is used only for GitHub requests from this browser tab. TestFlow does not store it.</small>
      </section>}
      {repository && <>
        <section className="tf-pr-repo-bar"><div><b>{repository.full_name}</b><span>{repository.description || "GitHub repository"} · Default branch: {repository.default_branch}</span></div><button onClick={() => { setRepository(null); setPulls([]); setNotice(""); }}>Change repository</button></section>
        <section className="tf-pr-run-config"><label>Deployed preview URL<input value={previewUrl} onChange={e => setPreviewUrl(e.target.value)} placeholder="https://your-pr-preview.example.com" /></label><p>Use the preview deployment URL supplied by your hosting provider. TestFlow does not assume a branch URL is deployed.</p></section>
        <div className="tf-pr-toolbar"><div><h2>Changes</h2><span>{pulls.length} pull requests loaded</span></div><div className="tf-pr-actions"><button className={filter === "open" ? "active" : ""} onClick={() => void refresh("open")}>Open</button><button className={filter === "all" ? "active" : ""} onClick={() => void refresh("all")}>All</button><button onClick={() => void refresh()} disabled={busy}>{busy ? "Refreshing…" : "Refresh"}</button></div></div>
        <section className="tf-pr-list">{pulls.map(pr => <article className="tf-pr-item" key={pr.number}><div><div className="tf-pr-title"><a href={pr.html_url} target="_blank" rel="noreferrer">#{pr.number} {pr.title}</a>{pr.draft && <span>Draft</span>}</div><p>{pr.head.ref} → {pr.base.ref} · opened by {pr.user.login}</p><small>Updated {new Date(pr.updated_at).toLocaleString()}</small></div><button disabled={!previewUrl.trim() || running !== null} onClick={() => void testPreview(pr)}>{running === pr.number ? "Starting…" : "Run browser test"}</button></article>)}{!pulls.length && <div className="tf-pr-empty"><h3>No pull requests found</h3><p>There are no pull requests in this view, or GitHub returned an empty result.</p></div>}</section>
      </>}
      {notice && <p className="tf-pr-notice" role="status">{notice}</p>}
    </main>
  </AppShell>;
}
