# TunaTemp

Satellite SST temp-break, chlorophyll and current charts for planning West Coast offshore fishing trips.
Live at https://tunatemp.com. Single developer (Krishna), personal use first. The repo is public, docs included.

## Every session
- Read `docs/PROGRESS.md` first; update it before ending.
- Keep docs short and current. PROGRESS holds only what's open: delete finished items. A non-trivial choice gets a few sentences in `docs/DECISIONS.md`. Data-product facts go in `docs/data-sources.md`, how things work in `docs/ARCHITECTURE.md`. `docs/archive/` is history: don't update it, and don't rely on it for current facts.

## Layout
- `pipeline/` — Python: fetch → regrid → composite → fronts → upload to R2
- `web/` — static app (Vite + TypeScript + MapLibre GL), deployed to GitHub Pages
- `worker/` — Cloudflare Worker cron that starts `pipeline.yml` hourly
- `.github/workflows/` — `pipeline.yml`, `ci.yml`, `pages.yml`

## Commands
- Pipeline (`cd pipeline`): `uv run pytest` · `uv run ruff check . && uv run ruff format --check .` · `uv run --env-file .env tunatemp run [--at 2025-08-17T20] [--layers sst chl] [--out out/x]` (**no `--out` publishes to the live site**) · `uv run tunatemp health [--days 7]` (how recent runs went).
- Web (`cd web`): `npm run dev` (http://localhost:5173, live data) · `npm test` · `npm run typecheck` · `npm run build && npm run smoke` (`-- --live --screenshot f.png` for real data, at desktop size: on a phone width the panel covers its land tap).
- Local pipeline output in the app: `tunatemp run --out out/x`, `uv run tunatemp serve out/x`, then http://localhost:5173/?data=http://127.0.0.1:8765/ (dev server only).
- Worker (`cd worker`): `npm run typecheck` · `npm run deploy` (`npx wrangler login` first, `npx wrangler logout` after) · `npx wrangler tail` for logs. New token: `pbpaste | npx wrangler secret put GITHUB_DISPATCH_TOKEN`.
- GitHub: `gh workflow run pipeline.yml -R kdole/tunatemp [-f at=… -f layers=…]`. The local `gh` token can't merge PRs: merge locally and push.

## Gotchas
- The Bash tool's working directory persists between calls: use absolute paths.
- Re-running an hour replaces that hour's whole manifest entry, so `--layers mur` alone drops its SST. Publish all groups.
- If an SST reader's output changes, bump `cache.SCENE_VERSION` (a test fails until you do).
- NOAA's ERDDAP servers fail often; see data-sources.md before debugging one.
- `data.tunatemp.com` blocks default Python user agents (Cloudflare 1010): send a User-Agent. Its CORS allows only tunatemp.com and localhost:5173/4173.
- A new external host in the app must be added to the security policy in `web/vite.config.ts`.
- Never print secret values; only check whether they're set. They live in `pipeline/.env` (gitignored) and GitHub repo secrets.
- matplotlib/ipykernel are dev-only: `src/tunatemp` must not import them (Actions runs `uv sync --no-dev`).

## Conventions
- Python 3.12, `uv`, `ruff`, `pytest`; xarray/numpy/scipy. TypeScript strict, `npm`, no UI framework.
- Internal units: °C, mg/m³, m/s, WGS84 lon/lat (−180..180). Convert to °F / knots only in the UI.
- Region and thresholds come from `pipeline/config.yaml`; never hard-code bboxes.
- Never commit data products, rasters or credentials.
- Pipeline steps must be idempotent and re-runnable for a given hour.
- Prefer small, testable functions; test numerical code against synthetic fields.
