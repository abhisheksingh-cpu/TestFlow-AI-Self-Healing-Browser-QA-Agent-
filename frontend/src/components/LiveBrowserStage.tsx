"use client";

import type { RunState } from "@/lib/runState";
import { isActive } from "@/lib/format";
import Screenshot from "./Screenshot";
import CompanionMascot from "./CompanionMascot";
import FlowCursor from "./FlowCursor";

export default function LiveBrowserStage({ state }: { state: RunState }) {
  const active = isActive(state.status);
  const screenshot = state.live?.screenshotUrl || [...state.steps].reverse().find((step) => step.screenshot_url)?.screenshot_url || "";
  const pageTitle = state.live?.title || state.steps[state.steps.length - 1]?.url || state.url;
  const action = state.live?.action;
  const status = state.status === "running" ? "Agent working" : state.status === "queued" ? "Queued" : state.status === "needs_approval" ? "Needs your approval" : state.status || "Standby";

  return (
    <section id="live-browser-stage" className="live-stage" aria-label="Live browser stage">
      <div className="live-stage-heading">
        <div><p className="live-kicker">LIVE BROWSER</p><h2>Watch Flow work</h2></div>
        <span className={`live-state ${active ? "is-active" : ""}`}><i />{status}</span>
      </div>
      <div className="browser-chrome">
        <div className="browser-dots"><i/><i/><i/></div>
        <div className="browser-address"><span>↗</span><span className="truncate">{pageTitle || "Your browser session will appear here"}</span></div>
        <span className="browser-live-label">{state.connection === "live" ? "LIVE" : "SESSION"}</span>
      </div>
      <div className="browser-viewport">
        {screenshot ? (
          <div className="browser-screenshot-frame">
            <Screenshot url={screenshot} alt="Latest browser page captured during this test" className="browser-viewport-image" link={false} />
            {state.status === "running" && state.live?.cursor && (
              <FlowCursor x={state.live.cursor.x} y={state.live.cursor.y} viewportWidth={state.live.cursor.viewport_width} viewportHeight={state.live.cursor.viewport_height} kind={state.live.cursor.kind} target={state.live.action?.element_label ?? ""} />
            )}
          </div>
        ) : (
          <div className="browser-stage-empty">
            <CompanionMascot size="lg" mood={active ? "working" : "idle"} />
            <strong>{state.runId ? (active ? "Flow is getting the page ready" : "Browser session captured") : "Your app, in real time"}</strong>
            <p>{state.runId ? (active ? "The latest browser screenshot will appear as soon as the runner sends an observation." : "This run has no screenshot available yet.") : "Start a test and watch the browser evidence appear here, alongside every decision Flow makes."}</p>
            {state.url && <span className="browser-stage-url">{state.url}</span>}
          </div>
        )}
      </div>
      <div className="live-stage-caption">
        <div className="min-w-0"><span className="live-kicker">{action ? "CURRENT ACTION" : "SESSION CONTEXT"}</span><p>{action ? action.reasoning || action.action : state.goal || "No active test selected"}</p></div>
        {state.live?.index ? <span className="live-step-count">STEP {state.live.index}</span> : null}
      </div>
    </section>
  );
}
