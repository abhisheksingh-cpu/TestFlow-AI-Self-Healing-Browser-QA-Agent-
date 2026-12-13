# Run TestFlow suites from GitHub Actions

TestFlow can run a saved suite from your repository's CI pipeline. The workflow starts a
server-managed execution, polls its durable status, and fails the GitHub job unless every test
passes. The same workflow supports pushes to `main`, manual runs, and a daily scheduled run.

## 1. Prepare TestFlow

1. Open your TestFlow dashboard and create the saved tests you want to run.
2. Add those saved tests to a named suite.
3. Copy the suite ID from the suite record (it is also returned by `GET /api/suites`).
4. Make sure the TestFlow API is reachable by GitHub-hosted runners.

A suite execution runs tests sequentially on the TestFlow server. Its execution record and each
underlying browser run are stored in the configured database. Closing the dashboard does not stop
the suite. If the TestFlow server restarts during execution, the execution is marked as interrupted
rather than left permanently running.

Saved test definitions intentionally do not store credential values. Tests that require login
secrets need a separate credential-injection design before they can run unattended in CI; do not
put passwords into saved test goals.

## 2. Add GitHub repository configuration

In your application repository, open **Settings → Secrets and variables → Actions**.

Create these values:

| Name | Type | Value |
|---|---|---|
| `TESTFLOW_API_URL` | Repository variable | Base URL of your TestFlow API, e.g. `https://testflow-ai-live.onrender.com` |
| `TESTFLOW_SUITE_ID` | Repository variable | The suite ID from TestFlow |
| `TESTFLOW_API_KEY` | Repository secret | The API key configured on your TestFlow server |

Do not commit the API key into the workflow or repository.

## 3. Install the workflow

Copy [`integrations/github-actions/testflow-suite.yml`](../integrations/github-actions/testflow-suite.yml)
into your application repository at:

```text
.github/workflows/testflow.yml
```

Commit the file. The workflow will then:

- run after pushes to `main`;
- run every day at 03:00 UTC;
- allow a manual run from the Actions tab, with an optional suite ID override;
- wait for the suite to finish and fail the GitHub job for failed, errored, or cancelled suites.

Change the branch filter or cron expression to match your release process. GitHub scheduled workflows
use UTC and may start later than the exact scheduled minute during periods of high load.

## 4. API contract

Start a suite:

```http
POST /api/suites/{suite_id}/executions
X-API-Key: <your-api-key>
```

Poll its execution:

```http
GET /api/suite-executions/{execution_id}
X-API-Key: <your-api-key>
```

The response includes the suite status, a result per saved test, the underlying run ID, and a
summary. Terminal suite statuses are `passed`, `failed`, `error`, and `cancelled`.

List recent executions for a suite:

```http
GET /api/suites/{suite_id}/executions
X-API-Key: <your-api-key>
```

## Hosting note

This workflow does not require PostgreSQL, Redis, or another paid service. SQLite remains supported.
On ephemeral hosting such as Render's free tier, local database and screenshot files can be lost when
the instance is replaced; use a persistent disk or managed database if execution history must survive
instance replacement.
