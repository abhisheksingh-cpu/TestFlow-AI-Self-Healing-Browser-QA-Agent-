# TestFlow dashboard

The web interface for TestFlow AI: start a run, watch the agent work step by step with live
screenshots, answer approval prompts, and download the generated test and report.

Built with Next.js (App Router), TypeScript and Tailwind CSS. It only talks to the TestFlow API.

## Run it

You need Node.js 20 or newer (22 LTS is a good choice) and the backend running.

```bash
cd frontend
npm install
copy .env.local.example .env.local      # Mac/Linux: cp .env.local.example .env.local
npm run dev
```

Open http://localhost:3000. Keep these running too: the API (port 8000) and the demo shop (port 8080).

If the page says it cannot reach the API, check `NEXT_PUBLIC_API_URL` in `.env.local`. If the browser
blocks requests (a CORS error in the console), the backend's `CORS_ORIGINS` must include the address
you opened (the default `http://localhost:3000` is fine).

## What works with which backend

| Feature | Week 1 backend | Week 2 backend |
|---|---|---|
| Start a run, live steps, screenshots, cancel, history | yes | yes |
| Heal badges, failed steps, step details | yes | yes |
| Approval prompt (Approve / Reject) | no | yes (`AGENT_ENGINE=graph`, `REQUIRE_APPROVAL=true`) |
| Download test, show report | shows "needs the Week 2 backend" | yes |
| AI calls, tokens, cost tiles | not shown | shown when the backend reports them |

## Tests

```bash
npm test        # needs Node 22.6 or newer
```

These cover the pure logic: how server events become the screen state (including replay after a
reconnect), and the text helpers.

## How it works

```
page.tsx
 ├─ useRuns()         polls GET /api/runs for the history list
 ├─ useRunStream(id)  opens an EventSource on /api/runs/{id}/events
 │                     -> events -> runReducer (lib/runState.ts) -> one state object
 ├─ RunForm           POST /api/runs
 ├─ RunView           timeline of StepCard + the step being worked on + approval banner
 └─ ResultPanel       verdict, bug, metrics, download test, Markdown report
```

- The server replays every event from the beginning when you connect, so opening a finished run works
  exactly like watching a live one, and a dropped connection recovers by itself.
- All API calls and error handling are in `src/lib/api.ts`.
- Secrets are only ever shown as `{{placeholders}}`; the real values are sent once, when you start the run.

## Not built yet

Login (each user seeing only their own runs), and a dark theme.
