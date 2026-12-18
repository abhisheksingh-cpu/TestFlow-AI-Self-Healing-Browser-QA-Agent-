# Cross-browser execution and visual regression

## Browser engine selection
Set `BROWSER_ENGINE` to `chromium`, `firefox`, or `webkit`. This selects the Playwright engine for all runs on that backend process; Chromium remains the default. `BROWSER_CHANNEL` applies to Chromium only. Local install:

```powershell
python -m playwright install chromium firefox webkit
```

The Docker image installs all three engines. This release uses one engine per backend process; it does not yet schedule a parallel browser matrix or select an engine per test.

## Visual baselines
All endpoints require the configured API key outside demo mode. Save a PNG baseline with `PUT /api/visual/baselines/{key}` (raw PNG body, maximum 8 MB), list with `GET /api/visual/baselines`, and compare a completed run screenshot with `POST /api/visual/compare/{run_id}/{step_index}?baseline={key}`. Baselines live under `DATA_DIR/visual-baselines` and inherit that storage's durability limits. The comparator uses a fixed 0.5% changed-pixel threshold and per-pixel tolerance; dynamic content, fonts, viewport and animation can cause false positives. Use controlled screenshots.

Example PowerShell upload:

```powershell
Invoke-RestMethod -Method Put -Uri "$Api/api/visual/baselines/home" -Headers @{ "X-API-Key" = $ApiKey; "Content-Type" = "image/png" } -InFile .\baseline.png
Invoke-RestMethod -Method Post -Uri "$Api/api/visual/compare/$RunId/0?baseline=home" -Headers @{ "X-API-Key" = $ApiKey }
```

## Remaining platform work
These primitives do not provide multi-user accounts, tenant isolation, invitations, shared comments, team roles, or outbound integration delivery. The current single API-key workspace must not be exposed as a multi-tenant service until those are implemented.
