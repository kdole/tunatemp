# TunaTemp

Satellite sea-surface temperature breaks, chlorophyll, currents and sea-surface height for planning
West Coast offshore fishing trips. Live at **https://tunatemp.com**.

Status: Phases 0–2 done (live GOES-18 SST + Copernicus chlorophyll, updated hourly). Next: Phase 3,
cloud-free compositing and temperature breaks. See [`docs/PROGRESS.md`](docs/PROGRESS.md).

## How it works
A scheduled GitHub Actions job (`pipeline/`, Python) pulls NOAA/NASA/Copernicus satellite products for
one configurable region, builds a cloud-free SST composite and detects temperature fronts, and uploads
the results to Cloudflare R2 (`data.tunatemp.com`). A static MapLibre app (`web/`) on GitHub Pages
reads them. No backend.

## Docs
| File | What's in it |
|---|---|
| [docs/PLAN.md](docs/PLAN.md) | Goals, phases, milestones, risks |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | System design, repo layout, pipeline steps, R2 layout, manifest |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Decision log (ADRs) |
| [docs/data-sources.md](docs/data-sources.md) | Dataset IDs, URLs, latency, quirks |
| [docs/PROGRESS.md](docs/PROGRESS.md) | Current state, next steps, open questions, setup checklist |

## Layout
```
pipeline/   Python data pipeline (uv): tunatemp run → value grids + manifest.json on R2
web/        Vite + TypeScript + MapLibre app, deployed to GitHub Pages
worker/     Cloudflare Worker cron: starts the pipeline hourly at :10 (deployed)
docs/       plan, architecture, decisions, data sources, progress
```

## Develop
```sh
cd pipeline && uv sync                                # Python env
uv run pytest && uv run ruff check . && uv run ruff format --check .
cp .env.example .env                                  # then fill in (gitignored)
uv run --env-file .env tunatemp run --out out/local   # one run to a local folder
uv run --env-file .env tunatemp run                   # one run published to R2

cd web && npm ci
npm run dev                                           # http://localhost:5173, live data
npm test && npm run typecheck && npm run build && npm run smoke
npm run smoke -- --live --screenshot /tmp/x.png       # real base map + data
```

Data credit: NOAA CoastWatch, NOAA NESDIS/STAR (ACSPO), NASA JPL/PO.DAAC (MUR), NASA OB.DAAC (PACE),
IOOS HFRNet, E.U. Copernicus Marine Service.
