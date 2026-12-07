# TunaTemp

Satellite sea-surface temperature breaks, chlorophyll, currents and sea-surface height for planning
West Coast offshore fishing trips. Live at **https://tunatemp.com**.

## What it shows
- **Temp**: cloud-free SST composite (GOES-18, VIIRS, MUR) over a chosen window, with temperature
  breaks, isotherms and an adjustable colour range.
- **Chlorophyll** and **Altimetry** (sea-surface height) layers.
- **Currents**: HF radar and altimetry-derived arrows.
- Depth contours, named banks/canyons/spots, live NDBC buoy readings, and a range-and-bearing
  measure tool. Tap anywhere for the reading, its age and its source.

Data updates hourly. Region and thresholds are set in `pipeline/config.yaml`.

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
| [docs/plan-california.md](docs/plan-california.md) | Deferred plan: expand to all of California |

## Layout
```
pipeline/   Python data pipeline (uv): tunatemp run → value grids + manifest.json on R2
web/        Vite + TypeScript + MapLibre app, deployed to GitHub Pages
worker/     Cloudflare Worker cron: starts the pipeline hourly at :10
docs/       plan, architecture, decisions, data sources, progress
```

## Develop
```sh
cd pipeline && uv sync                                # Python env
uv run pytest && uv run ruff check . && uv run ruff format --check .
cp .env.example .env                                  # then fill in (gitignored)
uv run --env-file .env tunatemp run --out out/local   # one run to a local folder
uv run --env-file .env tunatemp run                   # one run published to R2
uv run tunatemp serve out/local                       # serve it to the dev app (see below)
uv run tunatemp health --days 7                       # recent run health from the public manifest

cd web && npm ci
npm run dev                                           # http://localhost:5173, live data
#   local pipeline output: http://localhost:5173/?data=http://127.0.0.1:8765/
npm test && npm run typecheck && npm run build && npm run smoke
npm run smoke -- --live --screenshot /tmp/x.png       # real base map + data
```

Data credit: NOAA CoastWatch, NOAA NESDIS/STAR (ACSPO), NASA JPL/PO.DAAC (MUR), NASA OB.DAAC (PACE),
IOOS HFRNet, E.U. Copernicus Marine Service.
