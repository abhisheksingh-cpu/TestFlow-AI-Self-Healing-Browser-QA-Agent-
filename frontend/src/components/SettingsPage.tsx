"use client";

import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";

type Integration={name:string;category:string;description:string;docs:string;mode:string};
const integrations:Integration[]=[
{name:"GitHub",category:"Source control",description:"Inspect repositories and pull requests. Public repository discovery works without a token; private repositories require a GitHub token.",docs:"https://github.com/settings/personal-access-tokens",mode:"public + optional token"},
{name:"Slack",category:"Notifications",description:"Send run summaries, failure alerts and approvals to a Slack workspace.",docs:"https://api.slack.com/apps",mode:"OAuth app setup required"},
{name:"Jira",category:"Issue tracking",description:"Create and link Jira issues from verified TestFlow failures.",docs:"https://developer.atlassian.com/console/myapps/",mode:"Atlassian app setup required"},
{name:"Notion",category:"Knowledge",description:"Publish generated test knowledge and run reports to Notion.",docs:"https://www.notion.so/profile/integrations",mode:"Notion integration token required"},
{name:"Notion MCP",category:"MCP server",description:"Expose Notion pages and databases as tools to a compatible MCP client.",docs:"https://developers.notion.com/docs/mcp",mode:"MCP authorization required"},
{name:"Linear",category:"Issue tracking",description:"Create engineering issues from browser-test findings.",docs:"https://linear.app/settings/api",mode:"API key required"},
{name:"Microsoft Teams",category:"Notifications",description:"Send test completion and failure notifications to a Teams channel.",docs:"https://learn.microsoft.com/microsoftteams/platform/webhooks-and-connectors/how-to/add-incoming-webhook",mode:"Webhook or app setup required"}
];
type RepoInfo={full_name:string;html_url:string;open_issues_count:number;default_branch:string};
type Pull={number:number;title:string;html_url:string;state:string;user:{login:string};head:{ref:string};base:{ref:string}};
export default function SettingsPage(){
 const [repoUrl,setRepoUrl]=useState("");const [repo,setRepo]=useState<RepoInfo|null>(null);const [pulls,setPulls]=useState<Pull[]>([]);const [token,setToken]=useState("");const [savedToken,setSavedToken]=useState(false);const [message,setMessage]=useState("");const [busy,setBusy]=useState(false);
 useEffect(()=>{try{setSavedToken(Boolean(sessionStorage.getItem("testflow_github_token")));}catch{}},[]);
 async function inspectRepository(event:React.FormEvent){event.preventDefault();setBusy(true);setMessage("");setRepo(null);setPulls([]);try{
  const parsed=new URL(repoUrl.trim());const parts=parsed.pathname.split("/").filter(Boolean);if(parsed.hostname!=="github.com"||parts.length<2)throw new Error("Enter a GitHub repository URL, for example https://github.com/owner/repo.");
  const slug=parts.slice(0,2).join("/");const key=token.trim()||sessionStorage.getItem("testflow_github_token")||"";const headers:HeadersInit=key?{Authorization:`Bearer ${key}`,Accept:"application/vnd.github+json"}:{Accept:"application/vnd.github+json"};
  const response=await fetch(`https://api.github.com/repos/${slug}`,{headers});if(!response.ok)throw new Error(response.status===404?"Repository not found or private. Add a GitHub token for private repositories.":`GitHub API returned ${response.status}.`);
  const info=await response.json() as RepoInfo;setRepo(info);const prResponse=await fetch(`https://api.github.com/repos/${slug}/pulls?state=open&per_page=30`,{headers});if(!prResponse.ok)throw new Error(`Repository found, but PR list returned ${prResponse.status}.`);setPulls(await prResponse.json() as Pull[]);setMessage("Repository inspected. Open pull requests are listed below.");
 }catch(e){setMessage(e instanceof Error?e.message:"Could not inspect repository.");}finally{setBusy(false);}}
 function saveToken(){try{if(token.trim())sessionStorage.setItem("testflow_github_token",token.trim());else sessionStorage.removeItem("testflow_github_token");setSavedToken(Boolean(token.trim()));setToken("");setMessage("GitHub token stored for this browser session only.");}catch{setMessage("This browser does not allow session storage.");}}
 return <AppShell active="Settings"><main className="tf-product-page"><header className="tf-product-header"><div><p className="tf-product-eyebrow">WORKSPACE CONFIGURATION</p><h1>Settings</h1><p>Connect services and configure how TestFlow fits into your development workflow.</p></div></header>
 <section className="tf-product-section"><h2>GitHub repository and pull requests</h2><p className="tf-muted">Public repositories can be inspected without credentials. A token is optional for private repositories and higher API limits. Tokens are held in this browser session only.</p>
 <div className="tf-settings-form"><label>GitHub repository URL<input value={repoUrl} onChange={e=>setRepoUrl(e.target.value)} placeholder="https://github.com/owner/repository"/></label><label>GitHub token (optional)<input type="password" autoComplete="off" value={token} onChange={e=>setToken(e.target.value)} placeholder={savedToken?"Token saved for this session":"Fine-grained token with repository read access"}/></label><div className="tf-header-actions"><button onClick={saveToken} disabled={!token.trim()&&!savedToken}>Save token for session</button><button onClick={e=>void inspectRepository(e as unknown as React.FormEvent)} disabled={busy||!repoUrl.trim()}>{busy?"Checking…":"Inspect repository and PRs"}</button></div></div>
 {message&&<p className="tf-inline-message" role="status">{message}</p>}{repo&&<div className="tf-repo-card"><b>{repo.full_name}</b><a href={repo.html_url} target="_blank" rel="noreferrer">Open repository</a><small>Default branch: {repo.default_branch} · Open pull requests: {pulls.length}</small></div>}
 {pulls.map(p=><article className="tf-pr-row" key={p.number}><div><b>#{p.number} {p.title}</b><small>{p.head.ref} → {p.base.ref} · {p.user.login}</small></div><a href={p.html_url} target="_blank" rel="noreferrer">Open PR</a></article>)}
 <p className="tf-muted">PR listing is live. Automated PR checkout and code-level test execution are not enabled in this release; browser testing still requires a reachable deployed preview URL.</p>
 </section>
 <section className="tf-product-section"><h2>Integrations</h2><p className="tf-muted">Choose a service to see its connection requirements. No service is shown as connected until authentication is actually completed.</p><div className="tf-integration-grid">{integrations.map(item=><article className="tf-integration-card" key={item.name}><div><span>{item.category}</span><h3>{item.name}</h3></div><p>{item.description}</p><small>{item.mode}</small><a href={item.docs} target="_blank" rel="noreferrer">Open setup guide ↗</a></article>)}</div></section>
 <section className="tf-product-section"><h2>Plugins and MCP</h2><p className="tf-muted">MCP tools require an MCP client connection and authorization. These entries are a catalog, not active tools in the browser agent yet.</p><a href="https://modelcontextprotocol.io/docs" target="_blank" rel="noreferrer">MCP documentation ↗</a></section>
 </main></AppShell>;
}
