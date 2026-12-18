# GitHub Actions integration

TestFlow can run an existing saved test suite from GitHub Actions and make its result a CI check. The integration uses GitHub Actions (included with GitHub usage limits) and the existing TestFlow API; no paid webhook service is required.

## Setup

1. Merge this repository's `.github/workflows/testflow-regression.yml` workflow into the branch that should run it.
2. In the GitHub repository, open **Settings → Secrets and variables → Actions** and add:
   - `TESTFLOW_BASE_URL`: your backend origin, e.g. `https://your-testflow-service.example` (no trailing slash).
   - `TESTFLOW_API_KEY`: the TestFlow API key. Store it as a GitHub secret; never commit it.
3. Create saved tests and a suite in TestFlow. Copy the suite ID from the suite API/UI.
4. Open **Actions → TestFlow regression suite → Run workflow**, enter the 32-character suite ID, and run it.

The job starts `POST /api/suites/{suite_id}/executions`, polls the resulting execution, and fails the GitHub job unless the suite finishes as `passed`. It times out after 40 minutes. The API key is sent only as the `X-API-Key` header and is masked by GitHub's secret handling.

## Reuse from another workflow

Call this workflow from a workflow in the same repository:

```yaml
jobs:
  browser-regression:
    uses: ./.github/workflows/testflow-regression.yml
    with:
      suite_id: YOUR_32_CHARACTER_SUITE_ID
    secrets:
      TESTFLOW_BASE_URL: ${{ secrets.TESTFLOW_BASE_URL }}
      TESTFLOW_API_KEY: ${{ secrets.TESTFLOW_API_KEY }}
```

## Visual regression UI

The TestFlow workspace includes a Visual Regression panel. After a run produces a screenshot, save it as a named baseline. On a later run, select the same baseline and compare the latest screenshot step. The API uses a 0.5% changed-pixel threshold and a small per-pixel tolerance. Keep viewport, browser engine, fonts, test data and animation state stable to reduce false positives.

Baselines are local files under `DATA_DIR/visual-baselines`; on Render Free they can be lost when the instance is replaced. This integration does not provide cross-tenant sharing or durable external storage.
