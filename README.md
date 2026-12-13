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

1. **Create a test** — enter a website URL and describe the expected user journey in plain English.
2. **Watch execution** — follow live observations, browser actions, screenshots, and step results.
3. **Recover** — locator fallbacks and agent replanning attempt to recover from changed pages and failed actions.
4. **Verify** — a run is not marked passed merely because the agent says it is done; the backend checks final-page evidence.
5. **Save and organize** — save reusable test definitions and group them into named suites.
6. **Run suites on the server** — tests execute sequentially; progress and each underlying run are persisted, so closing the dashboard does not stop the suite.
7. **Automate CI** — start a suite from GitHub Actions on pushes, on a schedule, or manually. GitHub receives a normal pass/fail job result.

## Capabilities

- Plain-English browser automation using Playwright and Chromium.
- Gemini and OpenAI provider support, with timeout, retry, and fallback handling.
- Live Server-Sent Events (SSE) with event replay after reconnect.
- Two-tier self-healing: locator fallbacks followed by LLM replanning.
- Evidence-based completion verification to reduce false-positive passes.
- Human approval gates for configured high-risk actions.
- Saved tests, reusable suites, server-managed sequential suite executions, and execution history.
- Step screenshots, Markdown reports, structured JSON, ZIP evidence bundles, and generated Playwright scripts.
- Run metrics including duration, LLM calls, token usage, and estimated cost.
- API-key authentication, rate limiting, URL validation/SSRF protection, and credential placeholders.
- SQLite storage by default; PostgreSQL and Redis are optional.

## Architecture

```text
Next.js dashboard
  ├─ New test / saved tests / suites
  ├─ Live run timeline and approval controls
  └─ History, reports, screenshots, evidence exports
          |
          | authenticated REST + SSE
          v
FastAPI API
  ├─ RunManager — bounded browser execution
  ├─ SuiteRunManager — sequential server-side orchestration
  ├─ Agent — observe -> decide -> act -> heal -> verify
  ├─ Playwright browser runtime
  ├─ LLM provider, retry/fallback and cache layers
  └─ SQLAlchemy repository — runs, events, tests, suites, suite executions
          |
          v
SQLite by default (PostgreSQL optional) + local screenshot files
```

## Run locally

Requirements: Python 3.11+, Node.js 20+, and a Gemini or OpenAI API key.

### Backend (Windows PowerShell)

```powershell
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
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

The API is available at `http://localhost:8000`; interactive API documentation is at
`http://localhost:8000/docs`.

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

## GitHub Actions integration

A ready-to-copy workflow is provided at
[`integrations/github-actions/testflow-suite.yml`](integrations/github-actions/testflow-suite.yml).
Follow [the integration guide](docs/GITHUB_ACTIONS.md) to configure the API URL, API key secret,
and suite ID. It supports push, scheduled, and manual execution.

The CI workflow uses the server-managed suite API:

| Endpoint | Purpose |
|---|---|
| `POST /api/suites/{suite_id}/executions` | Start a sequential suite execution |
| `GET /api/suite-executions/{execution_id}` | Poll durable execution status and per-test results |
| `GET /api/suites/{suite_id}/executions` | List recent executions for a suite |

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

All `/api` routes except `/api/config` require the configured `X-API-Key` header.

## Configuration

Settings are loaded from environment variables or `.env`. Common options:

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY`, `OPENAI_API_KEY` | Provider credentials |
| `LLM_PROVIDER` | `gemini` or `openai` |
| `GEMINI_MODEL`, `GEMINI_FALLBACK_MODEL`, `OPENAI_MODEL` | Model selection |
| `DATABASE_URL` | SQLite by default; PostgreSQL optional |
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

- This version is a **single-workspace deployment** protected by one shared API key; it does not provide per-user accounts or tenant isolation.
- Saved tests deliberately do not store credential values. Automated suites therefore cannot silently reuse login passwords.
- Suite execution is server-managed, but an instance restart interrupts in-flight work; the execution is marked as interrupted on the next startup rather than automatically resumed.
- SQLite works without paid infrastructure. On ephemeral hosts, local database and screenshot files can be lost when the instance is replaced. Use persistent storage if history must survive host replacement.
- CAPTCHA, real 2FA, bot-protected pages, drag-and-drop, and canvas-heavy applications are outside the supported automation boundary.
- AI-driven browser automation is not deterministic. Inspect run evidence before treating a result as a release sign-off.

## License

MIT
