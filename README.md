---
title: TestFlow AI
sdk: docker
app_port: 7860
---

# TestFlow AI

**Self-healing browser QA for real web applications.** Describe a browser test in plain English,
watch the agent execute it in Chromium, inspect the evidence, and reuse passing tests in server-run
suites or your GitHub Actions pipeline.

TestFlow is a self-hostable QA workspace built with FastAPI, Playwright, a multi-provider LLM layer,
SQLAlchemy, and a Next.js dashboard.

## Product workflow

1. **Observe your routine** — use the optional Chrome Workflow Observer to explicitly capture navigation and meaningful interactions on one site origin, then review and save the workflow. See [the extension guide](browser-extension/README.md).
2. **Ask the QA teammate** — discuss test strategy, ask questions about recent runs, and get explanations grounded in saved tests and execution history.
3. **Plan before execution** — generate a structured test plan with browser steps, acceptance criteria, and risks; review it before using it in a test goal.
4. **Create a test** — enter a website URL and describe the expected user journey in plain English.
5. **Watch execution** — follow live observations, browser actions, screenshots, and step results.
6. **Recover** — locator fallbacks and agent replanning attempt to recover from changed pages and failed actions.
7. **Verify** — a run is not marked passed merely because the agent says it is done; the backend checks final-page evidence.
8. **Save and organize** — save reusable test definitions and group them into named suites.
9. **Run suites on the server** — tests execute sequentially; progress and each underlying run are persisted, so closing the dashboard does not stop the suite.
10. **Automate CI** — start a suite from GitHub Actions on pushes, on a schedule, or manually. GitHub receives a normal pass/fail job result.

## Capabilities

- Context-grounded QA chat using recent runs, saved tests, and a selected run's step evidence.
- User-controlled Chrome workflow observation with explicit start/stop, URL query/fragment stripping, bounded event capture, and no form-value capture.
- SQLite-backed learned workflow library; saved traces can be launched as QA verification runs with an explicit stop-before-side-effects instruction.
- Structured test planning with reviewable steps, acceptance criteria, and risk notes.
- Plain-English browser automation using Playwright and Chromium.
- Gemini and OpenAI provider support, with timeout, retry, and fallback handling.
- Live Server-Sent Events (SSE) with event replay after reconnect.
- Two-tier self-healing: locator fallbacks followed by LLM replanning.
- Evidence-based completion verification to reduce false-positive passes.
- Human approval gates for configured high-risk actions.
- Saved tests, reusable suites, server-managed sequential suite executions, and execution history.
- Step screenshots, Markdown reports, structured JSON, ZIP evidence bundles, and generated Playwright scripts.
- Run metrics including duration, LLM calls, token usage, and estimated cost.
- Workspace accounts, isolated workspaces, invitations, roles, audit history, API-key authentication, rate limiting, URL validation/SSRF protection, and credential placeholders.
- SQLite storage by default; PostgreSQL and Redis remain optional for local/single-instance setups.

## Architecture

```text
Next.js dashboard
  ├─ Conversational QA teammate + test-plan review
  ├─ Learned workflow library
  ├─ Saved tests / suites / execution history
  ├─ Live run timeline and approval controls
  └─ Reports, screenshots, evidence exports
          |
          | authenticated REST + SSE
          v
FastAPI API
  ├─ Assistant — bounded, read-only QA chat and structured planning
  ├─ Workflow API — store/review user-approved browser traces
  ├─ RunManager — bounded browser execution
  ├─ SuiteRunManager — sequential server-side orchestration
  ├─ Agent — observe -> decide -> act -> heal -> verify
  ├─ Playwright browser runtime + LLM provider
  └─ SQLAlchemy repository — runs, events, tests, suites, executions
          |
          v
SQLite by default + local screenshot files
```

## Run locally

Requirements: Python 3.11+, Node.js 20+, and a Gemini or OpenAI API key.

### Backend (Windows PowerShell)

```powershell
cd backend
py -3.11 -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
playwright install chromium
```

Create `backend/.env` with at least:

```dotenv
GEMINI_API_KEY=your-provider-key
API_KEY=choose-a-long-random-api-key
DATABASE_URL=sqlite+aiosqlite:///./data/testflow.db
```

Start the API:

```powershell
uvicorn app.main:create_app --factory --reload
```

### Frontend

In a second terminal:

```powershell
cd frontend
npm install
Copy-Item .env.local.example .env.local
npm run dev
```

Open `http://localhost:3000`. Set `NEXT_PUBLIC_API_URL=http://localhost:8000` in
`frontend/.env.local` if it is not already set. Enter the API key configured as `API_KEY` on
the backend when prompted.

## Workflow observation

The optional Chrome extension is installed manually from `browser-extension/`. It records only after the user starts observation, limits capture to the starting origin, stores up to 100 navigation/click/submit events, and never reads input values. It is not a general-purpose autonomous computer-use agent. Learned traces currently launch as QA runs and must stop before public posting, messaging, ordering, payment, deletion, or other irreversible actions. See [browser-extension/README.md](browser-extension/README.md).

## Assistant API

All assistant endpoints require the same authenticated workspace session or configured API key as the rest of the live API.

| Endpoint | Purpose |
|---|---|
| `POST /api/assistant/chat` | Read-only QA conversation grounded in recent runs, saved tests, and an optional selected run |
| `POST /api/assistant/plan` | Generate a structured, reviewable test plan with steps, acceptance criteria, and risks |

Chat cannot execute browser actions or mutate saved tests. Starting a run remains an explicit user action.
The assistant uses the configured LLM provider and bounded request timeouts; it is unavailable in replay-only demo mode.

## GitHub Actions integration

A ready-to-copy workflow is provided at
[`integrations/github-actions/testflow-suite.yml`](integrations/github-actions/testflow-suite.yml).
Follow [the integration guide](docs/GITHUB_ACTIONS.md) to configure the API URL, API key secret,
and suite ID. It supports push, scheduled, and manual execution.

## Other API endpoints

| Endpoint | Purpose |
|---|---|
| `POST /api/runs` | Start a browser run |
| `GET /api/runs` | Recent runs |
| `GET /api/runs/{id}` | Run details, steps, metrics, and result |
| `GET /api/runs/{id}/events` | Live/replayable SSE event stream |
| `POST /api/runs/{id}/cancel` | Cancel an active run |
| `GET /api/runs/{id}/steps/{n}/screenshot` | Screenshot evidence |
| `GET /api/runs/{id}/script` | Download a Playwright replay script |
| `GET /api/runs/{id}/report` | Markdown report (`?format=json` for structured data) |
| `GET /api/runs/{id}/evidence` | Download ZIP evidence bundle |
| `GET /api/stats` | Aggregate run metrics |
| `GET /health` | Liveness probe |

## Configuration

Settings are loaded from environment variables or a `.env` file. Common options:

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY`, `OPENAI_API_KEY` | Provider credentials |
| `LLM_PROVIDER` | `gemini` or `openai` |
| `GEMINI_MODEL`, `GEMINI_FALLBACK_MODEL`, `OPENAI_MODEL` | Model selection |
| `DATABASE_URL` | SQLite by default; use durable PostgreSQL for hosted multi-user deployments |
| `REDIS_URL` | Optional shared cache and rate-limit store |
| `API_KEY` | Shared API key for this deployment |
| `AGENT_ENGINE` | `loop` or `graph` |
| `REQUIRE_APPROVAL` | Pause before configured risky actions |
| `ALLOW_PRIVATE_URLS` | Keep false for internet-facing deployments |
| `MAX_STEPS_DEFAULT`, `RUN_TIMEOUT_SECONDS` | Execution bounds |
| `MAX_CONCURRENT_RUNS` | Browser concurrency limit |

## Tests

Backend tests:

```powershell
cd backend
pytest -q
```

Frontend tests and production build:

```powershell
cd frontend
npm test
npm run build
```

## Operational boundaries

- Workspace accounts and roles are persisted in the configured database. If the database file is lost, user accounts, sessions, runs, and workspace data stored there are lost too.
- Render's local filesystem is ephemeral unless a persistent disk is mounted. For a hosted multi-user deployment, configure `DATABASE_URL` to a durable PostgreSQL database. A mounted persistent disk can be used for SQLite only when the service is configured to mount it and the database URL points inside that mount.
- A process restart interrupts in-flight browser work; interrupted runs are marked failed during the next startup and are not automatically resumed.
- SQLite works without paid infrastructure for local development and single-instance deployments with durable storage. Screenshots and other local artifacts also require persistent storage if they must survive instance replacement.
- CAPTCHA, real 2FA, bot-protected pages, drag-and-drop, and canvas-heavy applications are outside the supported automation boundary.
- AI-driven browser automation is not deterministic. Inspect run evidence before treating a result as a release sign-off.

## License

MIT

## Workspace invitations and audit history

TestFlow can deliver workspace invitations through [Resend](https://resend.com). Configure these environment variables on the backend service:

- `RESEND_API_KEY`: Resend API key.
- `EMAIL_FROM`: a sender address verified in Resend, for example `TestFlow <invites@yourdomain.com>`.
- `APP_BASE_URL`: the public dashboard URL used to construct invitation links.

When email delivery is configured, invitations are sent directly to the invited address. The link requires the recipient to sign in with that same email address and then accepts the invitation into the target workspace. The token is stored only as a SHA-256 hash. If email is not configured or delivery fails, the owner/admin receives a one-time token fallback.

Workspace audit history is append-only and workspace-scoped. It records account and membership events, invitations and delivery, test and suite mutations, run lifecycle and approval actions, comments, workflows, and visual baseline changes. Sensitive metadata keys (passwords, tokens, API keys, cookies and credentials) are redacted. Older entries can be loaded through cursor pagination.

Email delivery is optional; SQLite and the existing API-key workflow remain supported.
