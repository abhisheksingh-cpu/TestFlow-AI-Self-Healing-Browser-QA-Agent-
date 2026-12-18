"use client";

import { useEffect, useMemo, useState } from "react";
import AppShell from "@/components/AppShell";
import { fetchQualityInsights, listRuns } from "@/lib/api";
import type { QualityInsights, RunSummary } from "@/lib/types";

export default function KnowledgePage() {
  const [runs,setRuns]=useState<RunSummary[]>([]);
  const [insights,setInsights]=useState<QualityInsights|null>(null);
  const [error,setError]=useState("");
  const [loading,setLoading]=useState(true);
  async function load(){setLoading(true);setError("");try{const [history,quality]=await Promise.all([listRuns(),fetchQualityInsights()]);setRuns(history);setInsights(quality);}catch(e){setError(e instanceof Error?e.message:"Could not generate knowledge from run history.");}finally{setLoading(false);}}
  useEffect(()=>{void load();},[]);
  const markdown=useMemo(()=>{
    const lines=["# TestFlow Knowledge Base","",`Generated: ${new Date().toISOString()}`,"", "## Workspace summary",`- Runs analyzed: ${insights?.analyzed_runs ?? runs.length}`,`- Flaky tests: ${insights?.flaky_tests ?? 0}`,`- Repeated tests: ${insights?.repeated_tests ?? 0}`,"","## Repeated test signals",...(insights?.tests ?? []).map(t=>`- **${t.goal}** (${t.url}): ${t.pass_rate ?? "unknown"}% pass rate, ${t.failed} failed, ${t.inconclusive} inconclusive, flaky: ${t.flaky}.`),"","## Failure and run notes",...runs.filter(r=>["failed","error","inconclusive"].includes(r.status)).map(r=>`- **${r.status.toUpperCase()}** — ${r.goal}\n  - URL: ${r.url}\n  - Result: ${r.summary || "No summary recorded."}`),"","## Recent successful tests",...runs.filter(r=>r.status==="passed").slice(0,30).map(r=>`- ${r.goal} — ${r.url}`),"","## Limitations","- This knowledge file is generated only from run summaries and quality signals currently stored by TestFlow.","- It does not invent root causes or claim a failure was fixed without verification.",""].join("\n");
    return lines;
  },[runs,insights]);
  function download(){const blob=new Blob([markdown],{type:"text/markdown;charset=utf-8"});const url=URL.createObjectURL(blob);const a=document.createElement("a");a.href=url;a.download="testflow-knowledge.md";a.click();URL.revokeObjectURL(url);}
  return <AppShell active="Knowledge"><main className="tf-product-page"><header className="tf-product-header"><div><p className="tf-product-eyebrow">GENERATED TEST KNOWLEDGE</p><h1>Knowledge</h1><p>Reusable findings and summaries generated from actual test runs.</p></div><div className="tf-header-actions"><button onClick={()=>void load()} disabled={loading}>Refresh</button><button onClick={download} disabled={loading||runs.length===0}>Download knowledge.md</button></div></header>
    {error&&<p className="tf-inline-error" role="alert">{error}</p>}{loading?<div className="tf-centered-loader"><span className="tf-spinner"/>Generating knowledge…</div>:<>
      <div className="tf-metric-grid"><article className="tf-metric"><span>Runs used</span><strong>{runs.length}</strong></article><article className="tf-metric"><span>Repeated signals</span><strong>{insights?.repeated_tests??0}</strong></article><article className="tf-metric"><span>Flaky tests</span><strong>{insights?.flaky_tests??0}</strong></article></div>
      <section className="tf-product-section"><h2>Learned test signals</h2>{insights?.tests.length?insights.tests.map(t=><article className="tf-knowledge-card" key={t.key}><b>{t.goal}</b><small>{t.url}</small><p>{t.total_runs} runs · {t.passed} passed · {t.failed+t.errors} failed/errors · {t.inconclusive} inconclusive</p><span>{t.flaky?"Potentially flaky":"No flakiness detected in available history"}</span></article>):<p className="tf-muted">Run the same test more than once to build reusable stability knowledge.</p>}</section>
      <section className="tf-product-section"><h2>Generated report preview</h2><pre className="tf-knowledge-preview">{markdown}</pre></section>
    </>}</main></AppShell>;
}
