---
title: TestFlow AI
sdk: docker
app_port: 7860
---

# TestFlow AI

**Self-healing browser QA agent.** Paste a staging URL, describe a test in plain English, and
watch an AI agent run it in a real browser. Every step is streamed live and stored in a database.

> Status: Week 1 backend verified. **Week 2 (backend) and Week 3 (dashboard) code is included but not yet verified.**
> See WEEK2_CHANGES.md and frontend/README.md. Coming next: Docker + deploy (Week 4).
> Design: [docs/DESIGN.md](docs/DESIGN.md)

## What works today

- `POST /api/runs` starts an agent run in the background and returns a `run_id`
- Real Chromium (Playwright) driven by an LLM (Gemini or OpenAI) one validated action at a time
- Live **SSE** stream of every observation, action and result, with reconnect and replay
- **Two-tier self-healing**: locator fallbacks first, then the LLM re-plans using the error
- Run history persisted in **PostgreSQL** (SQLite for zero-setup local dev)
- Temporary Gemini/OpenAI errors (503 overload, 429 rate limit) are retried automatically with backoff
- **Redis** (or in-memory) for LLM response caching and per-IP rate limiting
- Safety: SSRF guard, same-domain navigation, secret placeholders, step/time/retry limits
- Bundled demo shop (`demo-site/`) with test modes: `?v=2` redesign, `?v=3` regenerating ids (shows healing), `?bug=1` broken checkout

## How a run works

```
observe -> decide -> act -> (success: next step | failure: heal) -> done / report_bug / limit
```

1. **Observe**: screenshot + numbered list of buttons, inputs and links.
2. **Decide**: the LLM returns one JSON action ("click element 7"), validated by Pydantic.
   Invalid replies are retried with the exact validation error.
3. **Act**: Playwright tries each locator of the element in order (Tier 1 healing).
4. **Heal**: if the action fails, the next loop re-observes and the LLM sees the error (Tier 2).
5. **Finish**: `passed`, `failed` (bug reported, or agent gave up) or `error` (infrastructure).

## Week 1 topics mapped to code

| Roadmap day | Topic | Where to look |
|---|---|---|
| 1 | async/await, Pydantic for LLM I/O | `app/models/agent.py`, `app/agent/parser.py`, `app/llm/` |
| 2 | FastAPI routing, errors, `.env` | `app/main.py`, `app/api/`, `app/config.py` |
| 3 | PostgreSQL storage | `app/db/` (tables, repository, session) |
| 4 | Redis caching and rate limiting | `app/cache.py`, `app/api/deps.py`, `app/agent/parser.py` |
| 5 | SSE streaming | `app/api/routes.py` (`/events`), `app/db/repository.py` |
| 6 | Agent behind a streaming API with persistent memory | `app/agent/loop.py`, `app/runner.py` |
| 7 | Pytest and clean repo | `tests/` |

## Quick start (local)

Requires Python 3.11+.

```bash
cd backend
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
cp ../.env.example .env        # add GEMINI_API_KEY (or set LLM_PROVIDER=openai)
uvicorn app.main:create_app --factory --reload
```

In another terminal, serve the demo shop and start a run:

```bash
cd demo-site && python -m http.server 8080
```

```bash
curl -X POST http://localhost:8000/api/runs -H "Content-Type: application/json" \
  -d '{"url": "http://localhost:8080", "goal": "Sign up, add a product to the cart and check out"}'

# watch it live (replace RUN_ID)
curl -N http://localhost:8000/api/runs/RUN_ID/events
```

Interactive docs: http://localhost:8000/docs

The demo shop has three test modes:
`?v=2` (renamed ids and a cookie banner), `?v=3` (ids regenerate 1.2 s after every render, so the agent's
locators fall back to the next one: a **healed** step), and `?bug=1` (the checkout is broken).

### Dashboard (Week 3)

```bash
cd frontend
npm install
copy .env.local.example .env.local
npm run dev
```

Open http://localhost:3000 (the API and the demo shop must be running). Details: [frontend/README.md](frontend/README.md).

### Optional: Postgres and Redis locally

```bash
docker compose up -d
# in backend/.env
DATABASE_URL=postgresql://testflow:testflow@localhost:5432/testflow
REDIS_URL=redis://localhost:6379
```

## API

| Endpoint | Purpose |
|---|---|
| `POST /api/runs` | Start a run. Body: `url`, `goal`, optional `credentials`, `max_steps`. Returns `202` |
| `GET /api/runs` | Recent runs |
| `GET /api/runs/{id}` | Status, steps, bug, metrics |
| `GET /api/runs/{id}/events` | SSE stream (`Last-Event-ID` supported) |
| `GET /api/runs/{id}/steps/{n}/screenshot` | PNG of step n |
| `POST /api/runs/{id}/cancel` | Cancel an active run |
| `GET /api/runs/{id}/script` | Download a Playwright test that replays the run with no AI |
| `GET /api/runs/{id}/report` | Markdown bug report (`?format=json` for data) |
| `GET /api/runs/{id}/approval` | The risky action a paused run is waiting on |
| `POST /api/runs/{id}/approval` | Approve or reject it: `{"approved": true}` |
| `GET /api/stats` | Monitoring: status mix, latency p50/p95, tokens, cost |
| `GET /health` | Liveness |

SSE events: `run_started`, `observation`, `action`, `step_result`, `run_finished`.

Credentials example: send `"credentials": {"password": "s3cret"}` and write the goal as
"Sign up with password {{password}}". The LLM, database, logs and stream only ever see
`{{password}}`; the real value is substituted inside the browser layer.

## Configuration

See [.env.example](.env.example). Key variables:

| Variable | Default | Purpose |
|---|---|---|
| `LLM_PROVIDER` | `gemini` | `gemini` or `openai` |
| `GEMINI_API_KEY` / `OPENAI_API_KEY` | | Provider key |
| `DATABASE_URL` | SQLite file | Use your Supabase/Neon URL for Postgres |
| `REDIS_URL` | empty | Empty = in-memory cache |
| `BROWSER_CHANNEL` | empty | `msedge` or `chrome` to use an installed browser instead of bundled Chromium |
| `MAX_ACTIONS_PER_CALL` | `1` | Actions the AI may return per request (4 = fewer requests per run) |
| `LLM_CALL_TIMEOUT_SECONDS` | `40` | Longest one AI call may take before the fallback model is tried |
| `AGENT_ENGINE` | `loop` | `loop` (Week 1) or `graph` (LangGraph) |
| `REQUIRE_APPROVAL` | `false` | Human approval before risky clicks (graph engine) |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` | empty | Enables Langfuse tracing |
| `LLM_COST_PER_1M_INPUT` / `_OUTPUT` | `0` | Prices used to estimate cost per run |
| `ALLOW_PRIVATE_URLS` | `false` | Must be `true` to test `localhost` (dev only) |
| `MAX_STEPS_DEFAULT` / `RUN_TIMEOUT_SECONDS` | `15` / `180` | Hard limits per run |
| `MAX_CONCURRENT_RUNS` | `2` | Browsers running at once |
| `RATE_LIMIT_PER_MINUTE` | `10` | Run starts per IP |

## Testing

```bash
cd backend
pytest -q                       # unit + API tests, no API key and no browser needed
pytest -q -m integration        # real Chromium against the demo shop
```

## Project structure

```
backend/app/
├── agent/      prompts, validate-and-retry parser, agent loop
├── api/        routes (REST + SSE), dependencies, rate limit
├── browser/    Playwright session, DOM extraction, locator fallback
├── db/         SQLAlchemy tables, repository, engine
├── llm/        Gemini, OpenAI, scripted fake
├── models/     Pydantic models (agent + API)
├── codegen/    Playwright script and Markdown report generators
├── cache.py    memory and Redis cache
├── observability.py  run metrics and optional Langfuse tracing
├── runner.py   run lifecycle and concurrency
├── security.py SSRF guard, placeholders, redaction
└── main.py     app factory
backend/eval/   evaluation suite (cases, scoring, LLM judge, runner)
backend/tests/  unit, API and integration tests
frontend/       Next.js dashboard (live timeline, approval, results)
demo-site/      static shop used for demos and tests
docs/DESIGN.md  architecture and decisions
```

## Week 2 additions

- **Fewer AI requests**: with `MAX_ACTIONS_PER_CALL=4` one reply can carry several actions
  (type, type, click). The agent runs them in order and looks at the page again afterwards, or at
  once if one fails. A model that hangs is cut off after `LLM_CALL_TIMEOUT_SECONDS` so a backup model can take over.
- **LangGraph engine** (`AGENT_ENGINE=graph`): the same agent as a state machine with the nodes
  observe, decide, act, heal, approve and finish, plus state checkpointing.
- **Human approval**: with `REQUIRE_APPROVAL=true` the run pauses (status `needs_approval`) before a
  risky click such as "Place order" and waits for `POST /api/runs/{id}/approval`.
- **Observability**: optional Langfuse traces (one trace per run, one span per node, LLM calls with
  token counts), plus built-in per-run metrics: LLM calls, tokens, LLM wait time, estimated cost.
- **Deliverables**: a replayable Playwright script and a Markdown bug report for every run. When the agent
  says "done" it names the page text that proves the goal; the backend checks that the text is really on the
  page (and was not there at the start), and only then the exported test ends with an `expect(...)` assertion.
- **Evaluation suite** (`backend/eval/`): a fixed set of goals run against the demo shop, scored for
  pass rate, false successes, false bug reports, missed bugs, latency and cost.
  The demo shop has a broken-checkout mode: `http://localhost:8080/?bug=1`.

```bash
cd backend
python -m eval.run --only signup_only                       # one case, a few LLM requests
python -m eval.run --cassette eval/cassettes/demo.json      # record replies; re-runs replay them free
python -m eval.run --engine loop,graph --judge              # compare engines, add the LLM judge
```

## Benchmarks

Not measured yet. After running the evaluation, paste `backend/eval/results/latest.md` here.

## Limitations

- No CAPTCHA, real 2FA, bot-protected sites, drag-and-drop or canvas apps.
- It is an agent: some runs fail. The result says whether a bug was reported or the agent gave up.
- The generated script replays the steps but does not add assertions; add your own `expect(...)` lines.
- Human approval needs the live browser, so a paused run cannot resume after a server restart.
- SQLite is for local use; use Postgres when several runs write at once.

## Roadmap

| Stage | Deliverable | Status |
|---|---|---|
| Week 1 | API, Postgres, Redis, SSE, agent loop, tests | done |
| Week 2 | LangGraph agent, approval, Langfuse tracing, eval suite, script + bug report export | code written, to verify |
| Week 3 | Next.js dashboard: live timeline, approval, results | code written, to verify |
| Week 4 | Dockerfile, deploy, CI, demo video | planned |

## License

MIT
