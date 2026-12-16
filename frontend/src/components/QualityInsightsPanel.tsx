"use client";

import { useEffect, useState } from "react";
import { fetchQualityInsights } from "@/lib/api";
import type { QualityInsights } from "@/lib/types";

export default function QualityInsightsPanel({ enabled }: { enabled: boolean }) {
  const [data, setData] = useState<QualityInsights | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!enabled) return;
    let active = true;
    fetchQualityInsights().then((value) => { if (active) setData(value); })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : "Quality insights unavailable"); });
    return () => { active = false; };
  }, [enabled]);
  if (!enabled) return null;
  return (
    <section className="quality-insights" aria-label="Quality intelligence">
      <div className="flex items-start justify-between gap-3">
        <div><p className="live-kicker">ENGINEERING INTELLIGENCE</p><h2>Test stability</h2></div>
        <span className="qi-muted">{data ? `${data.analyzed_runs} recent runs` : "Loading"}</span>
      </div>
      {error ? <p className="qi-muted mt-3">{error}</p> : !data ? <p className="qi-muted mt-3">Analyzing run history…</p> : (
        <>
          <div className="mt-3 grid grid-cols-4 gap-2">
            <div className="qi-stat"><strong>{data.flaky_tests}</strong><span className="qi-muted">Flaky tests</span></div>
            <div className="qi-stat"><strong>{data.repeated_tests}</strong><span className="qi-muted">Repeated</span></div>
            <div className="qi-stat"><strong>{data.completed_runs}</strong><span className="qi-muted">Finished</span></div>
            <div className="qi-stat"><strong>{data.tests.reduce((total, test) => total + test.inconclusive, 0)}</strong><span className="qi-muted">Inconclusive</span></div>
          </div>
          {data.tests.length ? <div className="mt-3">
            <p className="qi-muted mb-1 uppercase tracking-wider">Most relevant test signals</p>
            {data.tests.slice(0, 5).map((test) => (
              <div className="qi-test" key={test.key}>
                <div className="flex items-center justify-between gap-2">
                  <span className="min-w-0 truncate text-xs font-semibold">{test.goal}</span>
                  <span className={test.flaky ? "qi-flaky text-[11px] font-semibold" : "qi-stable text-[11px]"}>{test.flaky ? "FLAKY" : `${test.pass_rate === null ? "—" : `${test.pass_rate}% pass`} · {test.inconclusive_rate ?? 0}% inconclusive · {test.error_rate ?? 0}% errors`}</span>
                </div>
                <p className="qi-muted mt-1 truncate">{test.url} · {test.completed_runs} completed runs · latest {test.latest_status}</p>
              </div>
            ))}
          </div> : <p className="qi-muted mt-3">Repeat saved tests to build stability history.</p>}
          {data.recent_failures.length > 0 && <div className="mt-3">
            <p className="qi-muted mb-1 uppercase tracking-wider">Recent outcomes</p>
            {data.recent_failures.slice(0, 3).map((failure) => <p key={failure.id} className="truncate py-1 text-xs text-neutral-300">{failure.status.toUpperCase()} · {failure.goal}</p>)}
          </div>}
          <p className="qi-muted mt-3">{data.note}</p>
        </>
      )}
    </section>
  );
}
