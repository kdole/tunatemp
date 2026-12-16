# TunaTemp — Architecture

## Overview

```
 Cloudflare Worker (cron, hourly :10)      ┌──────────── data sources ────────────┐
        │ POST workflow_dispatch           │ CoastWatch ERDDAP (GOES SST, MUR, HFR)│
        ▼                                  │ PO.DAAC (VIIRS L3U, N20/N21)          │
 GitHub Actions: pipeline.yml  ───fetch───▶│ NASA OB.DAAC / earthaccess (PACE)     │
   (ubuntu runner, uv, Python)             │ Copernicus Marine (chl L4, altimetry) │
        │                                  └───────────────────────────────────────┘
        │ fetch → regrid → composite → fronts → render → upload
        ▼
 Cloudflare R2 bucket  (public via https://data.tunatemp.com, CORS for tunatemp.com)
        ▲  whole-file GETs: value grids (gzip) + GeoJSON + JSON
        │
 GitHub Pages: https://tunatemp.com  (static Vite build: MapLibre, client-side coloring, PWA)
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
│   │   ├── grid.py            analysis grid, Web-Mercator display grid, land mask, regridding
│   │   ├── layers.py          one function per layer group (sst, chl, …) → display-grid layers
│   │   ├── composite.py       best-recent-clear compositing + pixel age
│   │   ├── fronts.py          gradient / edge detection, contours
│   │   ├── buoys.py           NDBC 5-day files → newest water temp / wind / waves per buoy (ADR-029)
│   │   ├── landmarks.py       depth contours, peak snapping, NDBC station list (ADR-028, build-time)
│   │   ├── valuegrid.py       value grids (int16 + header) encode/decode
│   │   ├── render.py          vectors → GeoJSON (Phase 3)
│   │   ├── publish.py         R2 upload (boto3 S3 API), manifest write
│   │   ├── run.py             one run: layer groups with retries → publish
│   │   ├── serve.py           `tunatemp serve <dir>`: a `run --out` folder for the local app (CORS + gzip)
│   │   └── cli.py             `tunatemp run --at <ts> [--layers ...]`
│   ├── static/                small static inputs committed to git: the region's MUR land mask (ADR-019)
│   ├── notebooks/             Phase 0 exploration (outputs stripped); one-off tools (build_land.py, ADR-027; build_landmarks.py, ADR-028)
│   └── tests/
├── web/                       Vite + TS app
│   ├── src/main.ts            map, panel, tap readout
│   ├── src/lib/               valuegrid (decode, Mercator lookup), colormap, manifest, format (+ vitest tests)
│   ├── public/land.geojson    OSM land for the region, drawn over the data layers (ADR-027)
│   ├── public/landmarks.geojson, depth.geojson   named banks/seamounts/canyons, NDBC buoys; depth contours in fathoms (ADR-028)
│   └── scripts/smoke.mjs      headless-Chrome check with synthetic data (CI) or --live
├── worker/                    wrangler.toml + cron dispatch Worker
└── .github/workflows/
    ├── pipeline.yml           workflow_dispatch (from the Worker)
    ├── pages.yml              build web/ → GitHub Pages
    └── ci.yml                 ruff, pytest, tsc on PRs
```

## Pipeline

Each run has a **run timestamp** `T` (UTC, rounded to the hour). Steps:

1. **Fetch** — for each source, request only the bbox and a time window (e.g. `T-72h → T`). Each source fails independently. SST scenes (one GOES-18 hour, one VIIRS granule) are kept in the **scene cache** (`cache.py`, ADR-024): R2 `cache/scenes/`, already on the analysis grid, so a run downloads only the hours/granules not seen before, and a source outage costs only the newest hours. GOES-18 comes from CoastWatch, else PO.DAAC; MUR from CoastWatch, else upwell; HF radar from NDBC's THREDDS, else CoastWatch, else upwell (ADR-026).
2. **Regrid** — two grids, both from `config.yaml`:
   - *Analysis grid* (lon/lat) at the SST sources' native resolution (0.02° for ACSPO L3U/L3C). Compositing and front detection run here. Don't upsample before computing gradients: nearest-neighbour blocks create fake edges.
   - *Display grid*: same bbox, ~0.01° columns, **rows evenly spaced in Web Mercator y** (ADR-010), so the client can draw it as a MapLibre image without misplacing anything. Over 36.2–40.35° N, a plain lon/lat image would be off by up to ~3 km in the middle rows.
   - Nearest-neighbour for SST passes; bilinear for coarse fields (altimetry, 9 km chlorophyll). A land mask (from MUR's mask or GSHHG) goes with the grid.
3. **Quality filter** — use the provider's quality flags: ACSPO `quality_level == 5` for VIIRS/GOES GHRSST products, and subtract `sses_bias` to reduce inter-sensor seams; `DQF == 0` if the NESDIS AWS `ABI-L2-SSTF` product is ever used; ocean-color L2 flags if raw passes are used.
4. **Composite** — per pixel: most recent passing value within window W (24h, 72h). Outputs `sst_c`, `sst_age_h`, `sst_source` (which sensor/pass). Day vs. night passes stay labelled (skin warming on calm afternoons).
5. **Fronts** (`fronts.py`, ADR-016) — on the analysis grid, never on MUR. For **each scene**: drop `edge_erode_px` along cloud/coast edges → Gaussian smoothing with σ in km (normalized/masked convolution; no gradient where < `min_weight` of the kernel has data) → central-difference gradient in °C/km. Then a **gradient composite**: each pixel takes the gradient of the newest scene where it was usable (same head start as step 4), so composite seams can't create breaks. → non-max suppression → hysteresis threshold (`gradient_threshold`, continued down to `hysteresis_low_frac` × it) → skeleton → trace polylines → drop pieces < `min_length_km`. Each line carries `length_km`, mean/max `grad_c_km` and `dt_c` (warm minus cold side, ±max(3σ, 4 km) along the normal). Isotherms: marching squares on the smoothed SST composite every `isotherms.step_f` °F (whole degrees `major`). Both → GeoJSON per window.
6. **Render**
   - **Value grids** for every scalar layer, on the display grid: int16 scaled binary + JSON header (scale, offset, nodata, bbox, mercator row edges), stored gzip-encoded (ADR-007, ADR-010). The client colors them and reads tapped values from the same file.
   - Vector layers (fronts, isotherms, currents) → GeoJSON (small for one region). Vector PMTiles/tippecanoe only if a layer gets too big.
7. **Publish** — upload to `runs/<T>/...`, then overwrite `manifest.json` (last, atomically) so clients never see a half-finished run, then `latest.json` (the same manifest with only the newest run, ADR-037).

### R2 key layout
```
manifest.json                         # every run (~2 MB raw, ~85 KB brotli), short cache TTL (60s)
latest.json                           # manifest.json with only runs[0] (~10 KB, ~2 KB brotli), 60s; the app opens on it (ADR-037)
runs/2026-12-02T15Z/20261202T151034Z/  # <data hour>/<upload time>: a re-run gets a new folder
  sst_24h.grid.bin  sst_24h.grid.json      # .bin uploaded with Content-Encoding: gzip
  sst_24h_age.grid.*  sst_24h_source.grid.*  sst_72h.grid.* ...  mur_bg.grid.*
  fronts_24h.geojson  isotherms_24h.geojson  fronts_72h.geojson ...  # gzip, Content-Encoding: gzip
  chl_gapfilled.grid.*  chl_obs_age_d.grid.*   # chl + days since each cell was observed (ADR-022)
  chl_pass.grid.*                              # newest PACE overpass, observed pixels only (ADR-033)
  currents_hfr_1h.geojson  currents_hfr_25h.geojson  # HF radar arrow points (ADR-020), gzip
  ssh_anom.grid.*  ssh_currents.geojson  # altimetry: SLA − regional mean; geostrophic arrows (ADR-021)
cache/scenes/v1/<tag>/<source>/<YYYYMMDDTHHMMSS>.npz  # SST scene cache (ADR-024); tag = grid + quality + SCENE_VERSION
```
Run folders are immutable → long cache TTL (1 year); re-running an hour writes a new upload-time folder and replaces that hour's manifest entry, so nothing cached ever goes stale. A layer reused from an earlier run (carry-forward, below) keeps pointing at that run's folder. Lifecycle rule deletes `runs/` objects after 30 days, and the pipeline prunes `manifest.runs[]` to the same window so the manifest never points at deleted files.

### Value grid format (`valuegrid.py`)
- `<layer>.grid.bin`: little-endian int16, row-major, row 0 = north, gzip (served with `Content-Encoding: gzip`). Columns are linear in longitude; rows are linear in Web Mercator y between the bbox edges, so drawing it as an image with corners on the bbox lines it up exactly. 485 × 415 for the current region.
- `<layer>.grid.json`: `{format, version, width, height, dtype, byte_order, row_order, rows, bbox, nodata: -32768, scale, offset, transform, units, layer, …layer metadata}`. Value = `raw * scale + offset`, then `10 ** v` if `transform == "log10"`.
- Encodings: SST °C at 0.001 (offset 15), age hours at 0.01, chlorophyll log10 at 0.001 (0.23 %), flags and whole days (`chl_obs_age_d`) at 1. Typical sizes: SST ~40 KB, age ~10 KB, chl ~120 KB gzipped.

### Manifest (as built in Phase 1)
```json
{
  "schema": 1,
  "generated": "2026-12-03T14:25:50Z",
  "region": {"name": "central-north-ca", "bbox": [-126.55, 36.2, -121.7, 40.35],
             "home_port": {"name": "Pillar Point", "lon": -122.4836, "lat": 37.5012}},
  "latest": "2026-12-03T14Z",
  "runs": [
    {
      "t": "2026-12-03T14Z", "published": "2026-12-03T14:25:50Z",
      "prefix": "runs/2026-12-03T14Z/20261203T142550Z/",
      "layers": {
        "sst_24h": {"status": "ok", "group": "sst", "grid": "runs/…/sst_24h.grid.bin",
                    "header": "runs/…/sst_24h.grid.json", "units": "degC",
                    "sources": ["goes18"], "window_h": 24, "scenes": 21,
                    "data_time": "2026-12-03T11:00:00Z", "clear_frac": 0.684,
                    "range": [13.8, 18.9]},
        "sst_24h_age": {"…": "same shape, units h"},
        "chl_gapfilled": {"status": "ok", "data_date": "2026-12-01", "…": "…"},
        "chl_obs_age_d": {"status": "ok", "filled_frac": 0.18, "unseen_frac": 0.001, "lookback_days": 7, "…": "…"},
        "chl_pass": {"status": "ok", "data_time": "2026-12-06T20:41:48Z", "pass_start": "…", "granules": 2, "clear_frac": 0.13, "viewed_frac": 0.93, "newer_skipped": [{"time": "…", "clear_frac": 0.0, "viewed_frac": 0.0}], "…": "…"},
        "chl": {"status": "missing", "error": "TimeoutError: …"}
      }
    }
  ]
}
```
Vector layers (Phase 3) have `"geojson": "runs/…/fronts_24h.geojson"` instead of `grid`/`header`, plus `features`, `window_h`, `data_time` (fronts also `total_km`, `method`, `params`). SST entries also carry `scenes` (per source, scenes with any clear pixel), `newest` (per source), `newest_source` + `newest_clear_frac` (the newest scene alone; `clear_frac` is the whole composite's coverage), `granules_found`, and `source_errors` when a source failed but others delivered. A failed layer group appears under its group name (`sst`, `chl`, `mur`) with `status: missing`, or `status: carried` plus `carried_from: "<t>"` when its layers were reused from run `<t>` (those layer entries keep `status: ok` and get `carried_from`). SST entries also have `fetch` (per source: scenes from the cache, new, and `via` coastwatch/podaac) and `source_notes` for a source that failed but was covered (fallback or cached scenes); `source_errors` only lists sources that delivered nothing. MUR and HF radar entries record the `server` used (an ERDDAP, or `https://dods.ndbc.noaa.gov/thredds`). `range` is the 1st–99th percentile over open sea (2nd–98th before 2026-12-13, ADR-034); `clear_frac` is the share of open-sea cells (MUR mask minus `exclude_water`) with data. Runs are newest first; `published` drives pruning.

## Frontend
- MapLibre GL JS, plain TypeScript, Vite build. (`pmtiles` only if the base map uses it.)
- Loads `latest.json` (started by an inline script in `index.html` before the bundle) → draws the newest run; then loads `manifest.json` for the time picker over `runs[]` (ADR-037). Falls back to `manifest.json` if `latest.json` is missing.
- Scalar layers: fetch the value grid → color it into a canvas with the current color ramp → MapLibre `image`/`canvas` source over the bbox. Moving the min/max stops just re-colors it.
- Tap → look up the same grid → shows the °F reading, the data age and the source.
- The map is a flat, north-up chart: tilt and rotation are disabled (no compass control); pan, zoom and geolocate only.
- Installable web app: a service worker caches the app shell + the latest run's files (whole files, so the Cache API works offline without range-request handling).
- No backend. No cookies. No analytics initially.

## Scheduling
- Cloudflare Worker `tunatemp-dispatch` (cron `10 * * * *`, hourly, ADR-014) calls `workflow_dispatch` via the GitHub REST API (fine-grained PAT `tunatemp-dispatch`, Actions read & write on this repo only). Deployed 2026-12-04; GitHub's `schedule:` trigger never fired and was removed.
- Manual runs: `workflow_dispatch` with optional `at` / `layers` inputs.
- Concurrency group on the workflow so runs never overlap.

## Secrets (GitHub Actions → repo secrets)
| Name | Use |
|---|---|
| `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET` | upload via S3 API |
| `EARTHDATA_USERNAME`, `EARTHDATA_PASSWORD` | PACE / PO.DAAC via `earthaccess` (Earthdata user tokens expire after 60 days, so use username/password) |
| `COPERNICUSMARINE_SERVICE_USERNAME`, `COPERNICUSMARINE_SERVICE_PASSWORD` | altimetry |
| `HEARTBEAT_URL` (optional) | pinged after each published run; an uptime monitor alerts when pings stop (ADR-040) |

Worker secret: `GITHUB_DISPATCH_TOKEN`.

CORS on `data.tunatemp.com` (set 2026-12-03): GET/HEAD from `https://tunatemp.com`, `http://localhost:5173` (vite dev), `http://localhost:4173` (vite preview); `Range` allowed; `Content-Length`, `Content-Range`, `Content-Encoding`, `ETag` exposed. Note: Cloudflare's browser check blocks Python's default `Python-urllib` user agent on this domain (error 1010), so scripts reading public URLs must send their own User-Agent. Uploads use the S3 endpoint `https://<R2_ACCOUNT_ID>.r2.cloudflarestorage.com`, which isn't affected. If anything is ever read with range requests (PMTiles), also allow the `Range` request header and expose `Content-Range`, `Content-Length`, `ETag`.

## Failure handling
- Every source is wrapped: timeout, 3 retries with backoff, then marked `missing` in the manifest.
- Each group also has a wall-clock limit and the run a budget (`config.yaml` `run:`, ADR-023): a hung group is abandoned and marked missing, and the run still publishes what succeeded before the 20 min job timeout.
- An ERDDAP host that answers 403 (IP blacklist) or fails to connect 3 times in a row is skipped for the rest of the run (`erddap._get`), without retries. A 404 "Currently unknown datasetID" (dataset reloading) isn't retried on that host either. ERDDAP requests are IPv4-only.
- Fallbacks (ADR-024, ADR-026): MUR tries CoastWatch then upwell (`erddap.from_servers`); HF radar tries NDBC THREDDS (`sources/ndbc.py`), then the same two ERDDAPs; GOES-18 tries CoastWatch then PO.DAAC; SST scenes already in the scene cache are never downloaded again; nor are PACE granules (`cache/chlpass/`, ADR-033).
- Carry-forward (ADR-024): a non-SST group that still fails reuses its layers from the newest earlier run (including an earlier publish of the same hour) if that is at most `run.carry_forward_h[group]` hours older. The app adds "from the … run; this hour's download failed".
- Diagnostics: every failure is logged with its URL and underlying cause (`util.describe_error`); the run prints a per-group summary table, appends it to the Actions job summary (`$GITHUB_STEP_SUMMARY`), and stores `info` (`duration_s`, per-group status/seconds, `ci_run` link to the Actions log) on the manifest run entry.
- A run publishes if at least one SST layer succeeded; otherwise it exits non-zero (Actions emails on failure).
- Frontend shows a staleness banner when `generated` is older than 12 h. An open page re-checks the manifest on return to the tab and every 5 min while visible, and follows new runs without moving the map (ADR-035).
