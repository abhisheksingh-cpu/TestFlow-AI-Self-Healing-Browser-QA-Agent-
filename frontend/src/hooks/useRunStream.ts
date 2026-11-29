"use client";

import { useEffect, useReducer, useRef } from "react";
import { eventsUrl } from "@/lib/api";
import { initialRunState, runReducer } from "@/lib/runState";
import { EVENT_NAMES } from "@/lib/types";

/** Follows one run live over Server-Sent Events and keeps the state up to date.
 *
 * The server replays every event from the start, so opening a finished run works the same way
 * as watching a live one. The browser reconnects by itself if the connection drops.
 */
export function useRunStream(runId: string | null, onFinished?: () => void) {
  const [state, dispatch] = useReducer(runReducer, initialRunState);
  const finishedRef = useRef(onFinished);
  finishedRef.current = onFinished; // always call the latest callback without reopening the stream

  useEffect(() => {
    dispatch({ type: "reset", runId });
    if (!runId) return;

    const source = new EventSource(eventsUrl(runId));
    source.onopen = () => dispatch({ type: "connection", value: "live" });
    source.onerror = () =>
      dispatch({ type: "connection", value: source.readyState === EventSource.CLOSED ? "closed" : "reconnecting" });

    for (const name of EVENT_NAMES) {
      source.addEventListener(name, (event) => {
        const data = JSON.parse((event as MessageEvent<string>).data) as Record<string, unknown>;
        dispatch({ type: "event", name, data });
        if (name === "run_finished") {
          source.close(); // the server ends the stream; closing stops the browser from reconnecting
          dispatch({ type: "connection", value: "closed" });
          finishedRef.current?.();
        }
      });
    }
    return () => source.close();
  }, [runId]);

  return state;
}
