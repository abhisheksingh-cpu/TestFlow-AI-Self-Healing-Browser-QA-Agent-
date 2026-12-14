
"use client";

import { useEffect, useReducer, useRef } from "react";
import { eventsUrl, getApiKey } from "@/lib/api";
import { initialRunState, runReducer } from "@/lib/runState";
import { EVENT_NAMES } from "@/lib/types";

function wait(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) {
      resolve();
      return;
    }

    const timer = setTimeout(resolve, ms);
    signal.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        resolve();
      },
      { once: true },
    );
  });
}

export function useRunStream(runId: string | null, onFinished?: () => void) {
  const [state, dispatch] = useReducer(runReducer, initialRunState);
  const finishedRef = useRef(onFinished);
  finishedRef.current = onFinished;

  useEffect(() => {
    dispatch({ type: "reset", runId });
    if (!runId) return;

    let stopped = false;
    let lastEventId = "";
    let controller: AbortController | null = null;

    async function connect() {
      while (!stopped) {
        controller = new AbortController();

        try {
          const headers = new Headers();
          const key = getApiKey();

          if (key) headers.set("X-API-Key", key);
          if (lastEventId) headers.set("Last-Event-ID", lastEventId);

          const response = await fetch(eventsUrl(runId!), {
            headers,
            signal: controller.signal,
            cache: "no-store",
            credentials: "include",
          });

          if (!response.ok) {
            if ([401, 403, 404, 503].includes(response.status)) {
              dispatch({ type: "connection", value: "closed" });
              return;
            }
            throw new Error(`Event stream failed (${response.status})`);
          }

          if (!response.body) {
            throw new Error("Event stream has no response body");
          }

          dispatch({ type: "connection", value: "live" });

          const reader = response.body.getReader();
          const decoder = new TextDecoder();
          let buffer = "";

          while (!stopped) {
            const { value, done } = await reader.read();
            if (done) break;

            buffer += decoder.decode(value, { stream: true });
            buffer = buffer.replace(/\r\n/g, "\n");

            let boundary = buffer.indexOf("\n\n");

            while (boundary !== -1) {
              const frame = buffer.slice(0, boundary);
              buffer = buffer.slice(boundary + 2);

              let eventName = "message";
              let data = "";
              let eventId = "";

              for (const line of frame.split("\n")) {
                if (line.startsWith(":")) continue;

                const colon = line.indexOf(":");
                const field = colon === -1 ? line : line.slice(0, colon);
                const fieldValue = colon === -1 ? "" : line.slice(colon + 1).replace(/^ /, "");

                if (field === "event") eventName = fieldValue;
                if (field === "data") data += (data ? "\n" : "") + fieldValue;
                if (field === "id") eventId = fieldValue;
              }

              if (eventId) lastEventId = eventId;

              if (data && EVENT_NAMES.includes(eventName as (typeof EVENT_NAMES)[number])) {
                const name = eventName as (typeof EVENT_NAMES)[number];
                const parsed = JSON.parse(data) as Record<string, unknown>;

                dispatch({ type: "event", name, data: parsed });

                if (name === "run_finished") {
                  stopped = true;
                  dispatch({ type: "connection", value: "closed" });
                  finishedRef.current?.();
                  break;
                }
              }

              boundary = buffer.indexOf("\n\n");
            }
          }

          if (!stopped) {
            dispatch({ type: "connection", value: "reconnecting" });
          }
        } catch {
          if (stopped) break;
          dispatch({ type: "connection", value: "reconnecting" });
        }

        if (!stopped) {
          await wait(1000, controller!.signal);
        }
      }
    }

    void connect();

    return () => {
      stopped = true;
      controller?.abort();
    };
  }, [runId]);

  return state;
}
