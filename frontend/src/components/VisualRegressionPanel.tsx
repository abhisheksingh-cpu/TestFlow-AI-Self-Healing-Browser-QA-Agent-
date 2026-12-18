"use client";

import { useEffect, useMemo, useState } from "react";
import { compareVisualStep, fetchScreenshot, listVisualBaselines, saveVisualBaseline, type VisualCompareResult } from "@/lib/api";
import type { StepRecord } from "@/lib/types";

export default function VisualRegressionPanel({ enabled, runId, steps }: { enabled: boolean; runId: string | null; steps: StepRecord[] }) {
  const [baselines, setBaselines] = useState<string[]>([]);
  const [key, setKey] = useState("homepage");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [result, setResult] = useState<VisualCompareResult | null>(null);
  const latest = useMemo(() => [...steps].reverse().find((step) => step.screenshot_url), [steps]);
  useEffect(() => {
    if (!enabled) return;
    let active = true;
    listVisualBaselines().then((data) => { if (active) setBaselines(data.baselines); })
      .catch(() => { if (active) setMessage("Could not load baselines. Check API access."); });
    return () => { active = false; };
  }, [enabled]);
  if (!enabled) return null;
  async function save() {
    if (!runId || !latest || !key.trim()) return;
    setBusy(true); setMessage(""); setResult(null);
    try {
      const png = await fetchScreenshot(latest.screenshot_url);
      if (!png.type.includes("png")) throw new Error("The selected run screenshot is not a PNG.");
      await saveVisualBaseline(key.trim(), png);
      setBaselines((items) => Array.from(new Set([...items, key.trim()])).sort());
      setMessage(`Baseline "${key.trim()}" saved from step ${latest.index + 1}.`);
    } catch (error) { setMessage(error instanceof Error ? error.message : "Could not save baseline."); }
    finally { setBusy(false); }
  }
  async function compare() {
    if (!runId || !latest || !key.trim()) return;
    setBusy(true); setMessage(""); setResult(null);
    try { setResult(await compareVisualStep(runId, latest.index, key.trim())); }
    catch (error) { setMessage(error instanceof Error ? error.message : "Comparison failed."); }
    finally { setBusy(false); }
  }
  return (
    <section className="visual-regression" aria-label="Visual regression">
      <div className="flex items-start justify-between gap-2">
        <div><p className="live-kicker">VISUAL REGRESSION</p><h2 className="text-sm font-semibold">Screenshot baselines</h2></div>
        <span className="vr-muted">{baselines.length} saved</span>
      </div>
      <p className="vr-muted mt-2">Save a known-good screenshot, then compare later runs against it.</p>
      <label className="mt-3 block text-[11px] text-[#aab4c0]" htmlFor="visual-baseline-key">Baseline name</label>
      <input id="visual-baseline-key" className="mt-1 w-full text-xs" value={key} onChange={(event) => setKey(event.target.value)} maxLength={64} pattern="[a-zA-Z0-9][a-zA-Z0-9_-]*" />
      {baselines.length > 0 && <div className="mt-2 flex flex-wrap gap-1">{baselines.map((item) => <button type="button" key={item} onClick={() => { setKey(item); setResult(null); }}>{item}</button>)}</div>}
      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" disabled={busy || !runId || !latest || !key.trim()} onClick={save}>{busy ? "Working…" : "Save current screenshot"}</button>
        <button type="button" disabled={busy || !runId || !latest || !baselines.includes(key.trim())} onClick={compare}>Compare latest step</button>
      </div>
      {result && <div className="mt-3 rounded-md border border-[#303843] bg-[#191f28] p-3">
        <p className={result.match ? "text-xs font-semibold text-[#8ac7a0]" : "text-xs font-semibold text-[#e4a0a0]"}>{result.match ? "VISUAL MATCH" : "VISUAL DIFFERENCE DETECTED"}</p>
        <p className="vr-muted mt-1">{result.changed_percent}% changed pixels · threshold {result.threshold_percent ?? 0.5}% · {result.reason.replaceAll("_", " ")}</p>
      </div>}
      {message && <p className="vr-muted mt-3" role="status">{message}</p>}
      {!runId && <p className="vr-muted mt-3">Run a test with screenshots to create or compare a baseline.</p>}
    </section>
  );
}
