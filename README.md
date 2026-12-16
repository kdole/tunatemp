# TunaTemp

Satellite charts for planning West Coast offshore fishing trips. Live at **https://tunatemp.com**,
updated hourly.

- **Temp**: cloud-free sea-surface temperature from GOES-18 and VIIRS passes (gaps filled from MUR),
  with temperature breaks and isotherms.
- **Chlorophyll** (daily map or latest satellite pass) and **Altimetry** (sea height).
- **Currents** from HF radar or altimetry, depth contours, banks and canyons, live buoy readings, and
  a distance-and-course tool. Tap anywhere for the reading, its age and its source.

## How it works
An hourly GitHub Actions job (`pipeline/`, Python) downloads NOAA, NASA and Copernicus data for one
region, builds the layers and uploads them to Cloudflare R2. A static MapLibre app (`web/`, GitHub
Pages) draws them. A small Cloudflare Worker (`worker/`) starts the job. There is no backend.

## Develop
```sh
cd pipeline && uv sync
uv run pytest && uv run ruff check . && uv run ruff format --check .
cp .env.example .env                                  # then fill in (gitignored)
uv run --env-file .env tunatemp run --out out/local   # one run to a local folder
uv run tunatemp serve out/local                       # serve it to the dev app

cd web && npm ci
npm run dev                                           # http://localhost:5173, live data
#   local pipeline output: http://localhost:5173/?data=http://127.0.0.1:8765/
npm test && npm run typecheck && npm run build && npm run smoke
```

## Docs
| File | What's in it |
|---|---|
| [PROGRESS](docs/PROGRESS.md) | Current state, next steps, open questions, credential expiry dates |
| [ARCHITECTURE](docs/ARCHITECTURE.md) | How the pieces work: pipeline, file formats, app, failure handling, settings |
| [DECISIONS](docs/DECISIONS.md) | What was decided and why |
| [data-sources](docs/data-sources.md) | Dataset IDs, servers, delays, quirks |
| [archive/](docs/archive) | Old plans, the build log, full decision texts and source tests. Not updated |

Data credit: NOAA CoastWatch, NOAA NESDIS/STAR (ACSPO), NASA JPL/PO.DAAC (MUR), NASA OB.DAAC (PACE),
IOOS HFRNet, NDBC, E.U. Copernicus Marine Service.
