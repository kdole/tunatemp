# TunaTemp

Satellite SST temp-break + chlorophyll charts for planning West Coast offshore fishing trips.
Served at https://tunatemp.com. Single developer (Krishna), personal use first.

## Start / end of every session
- Read `docs/PROGRESS.md` first. Update it before ending (done / in progress / next / open).
- Any non-trivial choice (library, format, data product, infra) → add an entry to `docs/DECISIONS.md`.
- Data product details (dataset IDs, URLs, latency, quirks) live in `docs/data-sources.md` — update it when you verify or change something.

## Layout
- `pipeline/` — Python data pipeline (fetch → regrid → composite → fronts → value grids/GeoJSON → upload to R2)
- `web/` — static frontend (Vite + TypeScript + MapLibre GL; scalar layers colored client-side, ADR-010), deployed to GitHub Pages
- `worker/` — Cloudflare Worker: cron that dispatches the pipeline workflow
- `.github/workflows/` — `pipeline.yml` (processing; started hourly by the Worker), `pages.yml` (frontend deploy)
- `docs/` — PLAN, ARCHITECTURE, DECISIONS, data-sources, PROGRESS

## Commands
- Pipeline (`cd pipeline`): `uv run pytest` · `uv run ruff check . && uv run ruff format --check .` · `uv run --env-file .env tunatemp run [--at 2025-08-17T20] [--layers sst chl] [--out out/x]` (no `--out` = publish to R2) · `uv run tunatemp health [--days 7]` (run summary from the public manifest: per-group ok/carried/missing, outage streaks, servers, errors).
- See local changes before pushing: `cd web && npm run dev` → http://localhost:5173 (local code, live data). To view pipeline output too: `uv run --env-file .env tunatemp run --out out/x`, then `uv run tunatemp serve out/x` and open http://localhost:5173/?data=http://127.0.0.1:8765/.
- Web (`cd web`): `npm test` (vitest) · `npm run typecheck` · `npm run build && npm run smoke` (hermetic headless check; `-- --live --screenshot f.png` for real data).
- Worker (`cd worker`): `npm run typecheck` · `npm run deploy` (run `npx wrangler login` first and `npx wrangler logout` after; normally logged out) · `npx wrangler tail` for live logs. Token rotation: `pbpaste | npx wrangler secret put GITHUB_DISPATCH_TOKEN`.
- GitHub: `gh` is authenticated with a fine-grained PAT. `gh workflow run pipeline.yml -R kdole/tunatemp [-f at=… -f layers=…]`.

## Gotchas
- The Bash tool's working directory persists between calls: use absolute paths or `cd /Users/krishna/Documents/code/tunatemp/...` explicitly.
- CoastWatch ERDDAP (`coastwatch.pfeg.noaa.gov`) returns intermittent 503s: retry; `run.py` retries each layer group 3×.
- `data.tunatemp.com` blocks default Python/urllib user agents (Cloudflare 1010): send a User-Agent. Bucket CORS allows only tunatemp.com and localhost:5173/4173.
- Never print secret values; only check whether they're set. Secrets live in `pipeline/.env` (gitignored) and GitHub repo secrets.
- matplotlib/ipykernel are dev-only: `src/tunatemp` must not import them (Actions runs `uv sync --no-dev`).

## Conventions
- Python 3.12, `uv` for env/deps, `ruff` (lint+format), `pytest`. xarray/rioxarray/numpy/scipy.
- TypeScript strict, `npm`, no UI framework unless a decision says otherwise.
- Internal units: °C, mg/m³, m/s, WGS84 lon/lat (-180..180). Convert to °F / knots only in the UI.
- Region and thresholds come from `pipeline/config.yaml` — never hard-code bboxes.
- Never commit data products, rasters, or credentials. Secrets come from env vars (see ARCHITECTURE.md §Secrets).
- Pipeline steps must be idempotent and re-runnable for a given timestamp.
- Prefer small, testable functions; test numerical code (compositing, front detection) against synthetic fields.
