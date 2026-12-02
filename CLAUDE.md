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
- `.github/workflows/` — `pipeline.yml` (scheduled processing), `pages.yml` (frontend deploy)
- `docs/` — PLAN, ARCHITECTURE, DECISIONS, data-sources, PROGRESS

## Conventions
- Python 3.12, `uv` for env/deps, `ruff` (lint+format), `pytest`. xarray/rioxarray/numpy/scipy.
- TypeScript strict, `npm`, no UI framework unless a decision says otherwise.
- Internal units: °C, mg/m³, m/s, WGS84 lon/lat (-180..180). Convert to °F / knots only in the UI.
- Region and thresholds come from `pipeline/config.yaml` — never hard-code bboxes.
- Never commit data products, rasters, or credentials. Secrets come from env vars (see ARCHITECTURE.md §Secrets).
- Pipeline steps must be idempotent and re-runnable for a given timestamp.
- Prefer small, testable functions; test numerical code (compositing, front detection) against synthetic fields.
