# Architecture

```
Cloudflare Worker (cron, hourly at :10)
   │ workflow_dispatch
   ▼
GitHub Actions: pipeline.yml ◀── NOAA ERDDAP, NDBC, NASA PO.DAAC + OB.DAAC, Copernicus Marine
   │ fetch → regrid → composite → fronts → publish
   ▼
Cloudflare R2, https://data.tunatemp.com   value grids, GeoJSON, manifest
   ▲
   │ whole-file GETs
GitHub Pages, https://tunatemp.com   static MapLibre app; colours the grids in the browser
```

## Where things are
- `pipeline/src/tunatemp/`
  - `run.py` one run: every layer group, retries, limits, reuse · `layers.py` one function per group, `GROUPS` at the bottom · `publish.py` upload, manifest
  - `sources/` download code: `erddap` `goes` `viirs` `ndbc` `pace` (Copernicus and buoys are read in `layers.py`/`buoys.py`)
  - `composite.py` `fronts.py` `currents.py` `chlpass.py` `buoys.py` the numerics · `grid.py` grids, masks, regridding · `cache.py` scene cache · `valuegrid.py` file format
  - `cli.py` `serve.py` `health.py` the commands
- `pipeline/config.yaml` region, thresholds, limits. `pipeline/static/` committed inputs: land mask, `landmarks.yaml`.
- `pipeline/notebooks/` plain scripts: `build_land.py` and `build_landmarks.py` make the static map files; the rest are source and front checks, not used by runs.
- `web/src/main.ts` map, panel, readout. `web/src/lib/` tested helpers. `web/public/` static map files. `web/scripts/smoke.mjs` headless browser check.
- `.github/workflows/`: `pipeline.yml` (hourly run), `ci.yml` (all checks, on push and PR), `pages.yml` (web checks, then deploy; on changes to `web/` or `config.yaml`).

**Changing the region** means new static files: `grid.save_static_mask`, `build_land.py`, `build_landmarks.py`.

## Pipeline
A run is for an hour `T` (UTC). Layer groups: `sst`, `chl`, `chlpass`, `mur`, `currents`, `ssh`, `buoys`.

1. **Fetch** only the region and time window needed. SST scenes (a GOES hour or a VIIRS granule) and PACE granules are cached in R2, so each is downloaded once (ADR-024). Daily products are fetched only when a new day is due (ADR-042).
2. **Regrid.** SST scenes go on the *analysis grid* (lon/lat, 0.02°, the sources' own resolution); finer would create fake edges. Published layers use the *display grid* (0.01° columns, rows even in Web Mercator), which lines up with the map as a plain image.
3. **Quality filter.** SST: `quality_level` 5 only, minus the sensor's own bias estimate (`sses_bias`).
4. **Composite.** Each pixel takes its newest clear reading within 24 h or 72 h, and keeps its age and sensor.
5. **Fronts** (ADR-016). Smooth each scene and take its gradient; each pixel uses the gradient of the newest scene where it was usable, so joins between scenes can't create breaks. Then thin, threshold, trace into lines and drop short ones. Isotherms are contours of the smoothed composite.
6. **Coast.** Published grids copy the nearest clear sea value into empty cells along the shore; the app draws land over it (ADR-027). Statistics and fronts use the unfilled data.
7. **Publish** the run's files, then `manifest.json`, then `latest.json`, so the app never sees a half-finished run.

### R2 key layout
```
manifest.json     every run, newest first; cached 60 s
latest.json       the same with only the newest run; the app opens on it (ADR-037)
runs/<T>/<upload time>/<layer>.grid.bin, .grid.json, or .geojson
cache/scenes/…    SST scenes      cache/chlpass/…   PACE granules
```
Run files never change and are cached for a year; `.grid.bin` and `.geojson` are stored gzipped. R2 deletes
`runs/` after 30 days, and the manifest drops runs, and layers whose files come from an older run, just before that.
Re-running an hour replaces that hour's whole entry: re-run all groups, not one.

### Value grid format
- `.grid.bin`: little-endian int16, row 0 = north, columns linear in longitude, rows linear in Web Mercator y.
- `.grid.json`: width, height, bbox, units and encoding. Value = `raw × scale + offset`, then `10^v` if `transform` is `log10`; `nodata` is −32768.

### Manifest
```json
{"schema": 1, "generated": "…", "region": {"bbox": [], "home_port": {}}, "latest": "2026-12-03T14Z",
 "runs": [{"t": "2026-12-03T14Z", "published": "…", "prefix": "runs/…/",
           "info": {"duration_s": 32, "code": "<commit>", "groups": {"sst": {"status": "ok", "s": 14}}, "ci_run": "<log URL>"},
           "layers": {"sst_24h": {"status": "ok", "group": "sst", "grid": "runs/…", "header": "runs/…",
                                  "data_time": "…", "clear_frac": 0.68, "range": [13.8, 18.9]},
                      "mur": {"status": "missing", "error": "…"}}}]}
```
- Vector layers have `geojson` instead of `grid` and `header`. `range` is the 1st–99th percentile over open sea; `clear_frac` is the share of open sea with data.
- Group status in `info`: `ok` · `reused` (daily product, nothing newer due) · `carried` (failed; an earlier run's layers are used) · `missing`.
- A carried layer keeps `status: ok` and gets `carried_from`, which the app shows as a failed download. A failed group also has an entry under its own name with the error.
- Typed for the app in `web/src/lib/manifest.ts`.

## App
- Draws the newest run from `latest.json`, then loads `manifest.json` for the run list. While visible it checks for new runs every 5 min and follows them without moving the map (ADR-035).
- Colours grids on a canvas in the browser, so changing the range is instant; a tap reads the same grid.
- Layer order: base map water → data, isotherms, breaks, arrows → inland water, land, lakes → labels → landmarks.
- Flat, north-up map; tilt and rotation are off.
- Shows a banner when the newest run is over 12 h old.
- A content security policy (`web/vite.config.ts`) allows only our site, `data.tunatemp.com` and the base map. Add any new host there (ADR-040).

## Failure handling
- Each group fails on its own. It is tried up to 3 times, unless a retry can't help. Each group has a time limit and the run a total budget (`run:` in `config.yaml`), well inside the 20 min job limit.
- An ERDDAP server that answers 403, or fails to connect 3 times in a row, is skipped for the rest of the run.
- Other servers are tried where they exist: see [data-sources](data-sources.md).
- A failed group uses an earlier run's layers up to `run.carry_forward_h` old. SST isn't carried; its cached scenes make a fresh composite.
- A run publishes if SST worked. Otherwise it fails and GitHub emails.
- **Where to look:** `uv run tunatemp health`; the Actions job summary; `info.ci_run` and `error` in the manifest.

## Secrets
GitHub repo secrets, and `pipeline/.env` locally. Expiry dates are in [PROGRESS](PROGRESS.md#credentials).

| Name | Use |
|---|---|
| `R2_ACCOUNT_ID`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` | upload |
| `EARTHDATA_USERNAME`, `EARTHDATA_PASSWORD` | VIIRS, GOES fallback, PACE (tokens expire after 60 days, the login doesn't) |
| `COPERNICUSMARINE_SERVICE_USERNAME`, `COPERNICUSMARINE_SERVICE_PASSWORD` | chlorophyll, altimetry |
| `HEARTBEAT_URL` (optional) | pinged after each published run; the monitor alerts when pings stop |

Worker secret: `GITHUB_DISPATCH_TOKEN`.

## Settings outside the repo
- **R2** bucket `tunatemp-data`, public at `data.tunatemp.com`. CORS: GET/HEAD from tunatemp.com and localhost:5173/4173. Lifecycle: delete `runs/` after 30 days, unfinished uploads after 1.
- **DNS** on Cloudflare; the GitHub Pages records are "DNS only" so GitHub can issue the certificate.
- **GitHub**: Pages deploys from Actions, HTTPS enforced, domain verified; `main` can't be deleted or force-pushed; workflow token read-only; Dependabot alerts on, weekly update PRs.
