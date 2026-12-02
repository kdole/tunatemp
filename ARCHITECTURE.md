# TunaTemp — Architecture

## Overview

```
 Cloudflare Worker (cron, every 3h)        ┌──────────── data sources ────────────┐
        │ POST workflow_dispatch           │ NOAA CoastWatch ERDDAP (SST, chl, HFR)│
        ▼                                  │ AWS s3://noaa-goes18 (ABI SST, anon)  │
 GitHub Actions: pipeline.yml  ───fetch───▶│ NASA OB.DAAC / earthaccess (PACE)     │
   (ubuntu runner, uv, Python)             │ Copernicus Marine (altimetry)         │
        │                                  └───────────────────────────────────────┘
        │ fetch → regrid → composite → fronts → render → upload
        ▼
 Cloudflare R2 bucket  (public via https://data.tunatemp.com, CORS for tunatemp.com)
        ▲  HTTP range requests (PMTiles) + JSON
        │
 GitHub Pages: https://tunatemp.com  (static Vite build: MapLibre + pmtiles, PWA)
```

## Repo layout
```
tunatemp/
├── CLAUDE.md
├── README.md
├── docs/                      PLAN, ARCHITECTURE, DECISIONS, data-sources, PROGRESS
├── pipeline/
│   ├── pyproject.toml         uv-managed
│   ├── config.yaml            region bbox, grid res, composite windows, thresholds, color ramps
│   ├── src/tunatemp/
│   │   ├── sources/           one module per product: erddap.py, goes.py, pace.py, cmems.py, hfradar.py
│   │   ├── grid.py            target grid + regridding
│   │   ├── composite.py       best-recent-clear compositing + pixel age
│   │   ├── fronts.py          gradient / edge detection, contours
│   │   ├── render.py          colormaps → raster PMTiles; vectors → PMTiles/GeoJSON; value grids
│   │   ├── publish.py         R2 upload (boto3 S3 API), manifest write
│   │   └── cli.py             `tunatemp run --at <ts> [--layers ...]`
│   ├── notebooks/             Phase 0 exploration (outputs stripped)
│   └── tests/
├── web/                       Vite + TS app
├── worker/                    wrangler.toml + cron dispatch Worker
└── .github/workflows/
    ├── pipeline.yml           schedule + workflow_dispatch
    ├── pages.yml              build web/ → GitHub Pages
    └── ci.yml                 ruff, pytest, tsc on PRs
```

## Pipeline

Each run has a **run timestamp** `T` (UTC, rounded to the hour). Steps:

1. **Fetch** — for each source, request only the bbox and a time window (e.g. `T-72h → T`). Cache raw subsets on the runner for the duration of the run only. Each source fails independently.
2. **Regrid** — everything goes onto the common grid from `config.yaml` (default 0.01°). Nearest-neighbour for SST passes (keeps fronts sharp); bilinear for coarse fields (MUR, altimetry).
3. **Quality filter** — use the provider's quality flags (ACSPO `quality_level == 5` for VIIRS/GOES; ocean-color L2 flags if raw passes are used).
4. **Composite** — per pixel: most recent passing value within window W (24h, 72h). Outputs `sst_c`, `sst_age_h`, `sst_source` (which sensor).
5. **Fronts** — on the composite only (never on MUR-filled areas): Gaussian σ≈1.5 px → Sobel gradient → |∇T| in °C/km → threshold (config) → skeletonize → drop segments < min length → vectors. Isotherms via contouring at configured °F steps.
6. **Render**
   - Raster layers → color-mapped RGBA → raster PMTiles (z5–z11).
   - Vector layers (fronts, isotherms, currents) → GeoJSON → vector PMTiles (tippecanoe) or plain GeoJSON if small.
   - **Value grids** for tap-to-read: int16 scaled binary + JSON header (ADR-007).
7. **Publish** — upload to `runs/<T>/...`, then overwrite `manifest.json` (last, atomically) so clients never see a half-finished run.

### R2 key layout
```
manifest.json                         # small, short cache TTL (60s)
runs/2026-12-02T15Z/
  sst_24h.pmtiles   sst_24h_age.pmtiles   sst_72h.pmtiles
  sst_24h.grid.bin  sst_24h.grid.json
  fronts_24h.geojson   isotherms_24h.pmtiles
  chl_gapfilled.pmtiles  chl_obs.pmtiles  chl.grid.bin ...
  currents_hfr.json   ssh.pmtiles   mur_bg.pmtiles
```
Run folders are immutable → long cache TTL (1 year). Lifecycle rule deletes `runs/` objects after 30 days.

### Manifest (sketch)
```json
{
  "schema": 1,
  "generated": "2026-12-02T15:07:12Z",
  "region": {"bbox": [-126.0, 35.5, -121.7, 39.5], "grid_deg": 0.01},
  "runs": [
    {
      "t": "2026-12-02T15Z",
      "layers": {
        "sst_24h": {"url": "runs/2026-12-02T15Z/sst_24h.pmtiles", "units": "degC",
                     "range": [11.0, 18.5], "clear_frac": 0.62,
                     "sources": ["goes18", "viirs_n20", "viirs_n21"]},
        "chl_gapfilled": {"url": "...", "data_date": "2026-12-01", "status": "ok"},
        "currents_hfr": {"status": "missing", "error": "timeout"}
      }
    }
  ]
}
```

## Frontend
- MapLibre GL JS + `pmtiles` protocol, plain TypeScript, Vite build.
- Loads `manifest.json` → builds the layer list; time picker over `runs[]`.
- Tap → fetches the value grid (cached) → shows the °F reading, the data age and the source.
- Color scale fitted to the region; the user can move the min/max stops (re-colors in the client for the value-grid layers if feasible, else picks pre-rendered ranges).
- Installable web app: a service worker caches the app shell + latest run tiles within the bbox for offline use on the boat.
- No backend. No cookies. No analytics initially.

## Scheduling
- Phase 1: GitHub cron `0 */3 * * *` + `workflow_dispatch`.
- Phase 6: Cloudflare Worker cron dispatches `workflow_dispatch` via the GitHub REST API (fine-grained PAT, `actions:write` on this repo only). Remove the GitHub `schedule:` trigger then.
- Concurrency group on the workflow so runs never overlap.

## Secrets (GitHub Actions → repo secrets)
| Name | Use |
|---|---|
| `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET` | upload via S3 API |
| `EARTHDATA_TOKEN` (or `EARTHDATA_USERNAME`/`EARTHDATA_PASSWORD`) | PACE / NASA data |
| `COPERNICUSMARINE_SERVICE_USERNAME`, `COPERNICUSMARINE_SERVICE_PASSWORD` | altimetry |
Worker secret: `GITHUB_DISPATCH_TOKEN`.

## Failure handling
- Every source is wrapped: timeout, 3 retries with backoff, then marked `missing` in the manifest.
- A run publishes if at least one SST layer succeeded; otherwise it exits non-zero (Actions emails on failure).
- Frontend shows a staleness banner when `generated` is older than 12 h.
