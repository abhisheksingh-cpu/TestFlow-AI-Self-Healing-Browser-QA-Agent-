"use client";

import { useEffect, useRef, useState } from "react";
import type { RunState } from "@/lib/runState";

const STORAGE_KEY = "testflow.browserAlerts.enabled";

export default function BrowserAlerts({ state }: { state: RunState }) {
  const [enabled, setEnabled] = useState(false);
  const [permission, setPermission] = useState<NotificationPermission | "unsupported">("default");
  const lastAlert = useRef("");

  useEffect(() => {
    if (typeof window === "undefined" || !("Notification" in window)) {
      setPermission("unsupported");
      return;
    }
    setPermission(Notification.permission);
    setEnabled(window.localStorage.getItem(STORAGE_KEY) === "true");
  }, []);

  useEffect(() => {
    if (!enabled || permission !== "granted" || !state.runId || !state.status) return;

    let title = "";
    let body = "";
    if (state.status === "needs_approval" && state.approval) {
      title = "TestFlow is waiting for your approval";
      body = `Review: ${state.approval.action} “${state.approval.element_label}”.`;
    } else if (state.status === "needs_credentials" && state.accessRequest) {
      title = "TestFlow needs website access";
      body = `Sign-in is required at ${state.accessRequest.url}.`;
    } else if (state.outcome?.bug || state.status === "inconclusive") {
      title = "TestFlow needs human validation";
      body = state.outcome?.bug?.title
        ? `Possible issue: ${state.outcome.bug.title}. Review the captured evidence.`
        : `The result is inconclusive. ${state.outcome?.reason_code ?? "Review the evidence before accepting the result."}`;
    }
    if (!title) return;

    const alertKey = `${state.runId}:${title}:${state.outcome?.reason_code ?? state.status}`;
    if (lastAlert.current === alertKey) return;
    lastAlert.current = alertKey;
    try {
      new Notification(title, {
        body,
        tag: alertKey,
        requireInteraction: true,
      });
    } catch {
      // Notifications are best-effort; the in-page alert remains available.
    }
  }, [enabled, permission, state.runId, state.status, state.approval, state.accessRequest, state.outcome]);

  async function enableAlerts() {
    if (permission === "unsupported") return;
    try {
      const next = await Notification.requestPermission();
      setPermission(next);
      if (next === "granted") {
        window.localStorage.setItem(STORAGE_KEY, "true");
        setEnabled(true);
        new Notification("TestFlow browser alerts enabled", {
          body: "You will be notified when a run needs approval, sign-in, or human validation.",
          tag: "testflow-alerts-enabled",
        });
      } else {
        setEnabled(false);
        window.localStorage.removeItem(STORAGE_KEY);
      }
    } catch {
      setPermission("denied");
      setEnabled(false);
    }
  }

  function disableAlerts() {
    window.localStorage.removeItem(STORAGE_KEY);
    setEnabled(false);
  }

  if (permission === "unsupported") {
    return <p className="text-xs text-gray-600">Browser notifications are not supported here; in-page validation alerts remain active.</p>;
  }

  return (
    <div className="flex flex-wrap items-center gap-2 text-xs">
      {enabled && permission === "granted" ? (
        <>
          <span className="text-green-800" role="status">Browser alerts enabled</span>
          <button type="button" onClick={disableAlerts} className="underline text-gray-700">Turn off</button>
        </>
      ) : (
        <button type="button" onClick={enableAlerts} className="rounded-lg border border-gray-400 bg-white px-3 py-1.5 font-semibold text-gray-900 hover:bg-gray-50">
          {permission === "denied" ? "Allow alerts in browser settings" : "Enable browser alerts"}
        </button>
      )}
    </div>
  );
}
