import type { RunSummary } from "@/lib/types";

export default function ReleaseReadiness({ runs }: { runs: RunSummary[] }) {
  const completed = runs.filter((run) => ["passed", "failed", "error", "cancelled"].includes(run.status));
  const passed = completed.filter((run) => run.status === "passed").length;
  const failed = completed.filter((run) => run.status === "failed" || run.status === "error").length;
  const rate = completed.length ? Math.round((passed / completed.length) * 100) : null;

  return (
    <section className="release-card" aria-label="Recent release quality signal">
      <div className="release-heading"><div><p className="live-kicker">QUALITY SIGNAL</p><h2>Release pulse</h2></div><span className="release-sample">{completed.length} RUNS</span></div>
      {completed.length ? (
        <>
          <div className="release-score-row"><strong>{rate}%</strong><span>recent pass rate</span></div>
          <div className="release-meter" role="img" aria-label={`${rate}% of completed recent runs passed`}><span style={{ width: `${rate}%` }} /></div>
          <div className="release-stats"><span><i className="release-dot passed" />{passed} passed</span><span><i className="release-dot failed" />{failed} need attention</span><span>{completed.length - passed - failed} other</span></div>
          {failed > 0 ? <p className="release-note">Review failed or errored runs before treating this build as release-ready.</p> : <p className="release-note">No failed or errored runs in the currently loaded activity.</p>}
        </>
      ) : (
        <div className="release-empty"><p>Run a few workflows to build a quality signal.</p><span>Only actual TestFlow run results appear here.</span></div>
      )}
      <p className="release-footnote">Based on currently loaded recent runs, not a complete release certification.</p>
    </section>
  );
}
