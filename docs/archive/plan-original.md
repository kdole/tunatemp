# TunaTemp — Plan

> Archived 2026-12-15, not updated. The original phase plan; phases 0–4 are done. What's left is in `docs/PROGRESS.md`.

## Goal
A fast, phone-friendly map that shows, for a chosen stretch of the West Coast:
- the sharpest available sea-surface temperature (SST) picture, built from several satellite passes with the clouds removed, plus how old each pixel is
- temperature breaks (fronts) drawn as lines
- chlorophyll (where the green water meets the blue water)
- surface currents (HF radar) and sea-surface height / eddies (altimetry)

Updated several times a day for ~$0/month. Usable on the boat, including offline once it has loaded.

**Target:** Phases 0–3 usable before the 2027 central-California albacore season (≈ July 2027). Phases 4–5 are nice-to-haves for that season.

## Non-goals (for now)
- Coverage of every coast. Start with one region and make the region configurable. (All of California: deferred plan in `plan-california.md`.)
- User accounts, payments, sharing. (If this becomes a product, see ADR-003's caveat about GitHub Pages terms.)
- Reprocessing raw swath data (L1/L2) ourselves. Use NOAA/NASA processed products.

## Default region (confirmed 2026-12-01)
Point Sur (36.31° N) to Punta Gorda (40.25° N), reaching 100 nm offshore at the north end:
`lat 36.2 → 40.35, lon -126.55 → -121.7`. Lives in `pipeline/config.yaml`.
- West edge: 100 nm west of Punta Gorda (-124.35°) at 40.25° N is 2.18° of longitude → -126.53, rounded out to -126.55.
- Because the box is a rectangle, it reaches farther offshore in the south (~193 nm off Pillar Point, ~225 nm off Point Sur). That costs almost nothing.
- Grid size: ~485 × 415 cells at 0.01°.

## Phases & milestones

### Phase 0 — Setup and checking the data (≈1 week of evenings)
- [x] GitHub Pages, domain, Cloudflare DNS, R2 bucket, secrets (see the setup checklist in PROGRESS.md)
- [x] Accounts: NASA Earthdata, Copernicus Marine
- [x] Monorepo skeleton: `pipeline/` (uv project), `web/` (Vite), `worker/` (wrangler), `ci.yml` (+ browser smoke test)
- [x] **Confirm every dataset ID and URL in `docs/data-sources.md`** (`notebooks/phase0_sources.py`, `phase0_auth_sources.py`; ADR-013)
- [x] Plot the latest of every source for the bbox (`notebooks/phase0_plots.py`)
- [x] Measure latency for NASA-catalogued products (`notebooks/phase0_latency.py`) → run hourly (ADR-014). ERDDAP/CMEMS latency gets logged by Phase 1 runs
- [x] Pick **reference days** from the archive → `pipeline/reference_days.yaml` (6 days + 2 alternates; `notebooks/phase0_reference_days.py`). They are the test set for Phase 3, because live summer data won't exist until mid-2027.
- **Done when:** a notebook renders SST (VIIRS, GOES-18, MUR), chlorophyll, HF radar, and sea-surface height for the same day and bbox. ✅ 2026-12-03 (`phase0_plots.py`)

### Phase 1 — First working pipeline
- [x] `fetch` module: subset ERDDAP griddap requests to the bbox, netCDF → xarray
- [x] Common grids from `config.yaml`: an analysis grid in lon/lat, and a display grid with rows evenly spaced in Web Mercator (ADR-010). Include a land mask.
- [x] Single-product outputs: latest GOES-18 L3C SST (ERDDAP `goes_west`), latest gap-filled chlorophyll (CMEMS, ADR-012)
- [x] Write each scalar layer as a value grid (int16 + JSON header, gzip). The app colors it and reads tapped values from it (ADR-007, ADR-010).
- [x] Upload to R2 under versioned keys; write `manifest.json` last
- [x] `pipeline.yml` GitHub Actions workflow on cron, with a manual trigger (`workflow_dispatch`); the CLI accepts `--at <ts>` so archived dates can be re-run
- **Done when:** a scheduled run publishes grids + manifest to `data.tunatemp.com`.

### Phase 2 — First working frontend
- [x] Vite + MapLibre; base map: OpenFreeMap positron (ADR-015)
- [x] Load the manifest; color value grids in the client (canvas → MapLibre image source); layer toggles (SST, chl); time picker for available timestamps
- [x] Tap → temperature in °F and chlorophyll at that point; show the age of the data
- [x] Color scale fitted to the region (fitted to each run by default; Reset = fixed 48–70 °F, ADR-018), adjustable by the user (re-colored in the client)
- [x] `pages.yml` deploy; custom domain tunatemp.com with HTTPS
- **Done when:** the latest SST and chlorophyll can be read on a phone at tunatemp.com.

### Phase 3 — Cloud-free compositing and temperature breaks (the core value)
- [x] Composite every GOES-18 hour plus every VIIRS L3U pass from NOAA-20 and NOAA-21 (S-NPP ended 2026-11-02), with `sses_bias` subtracted
- [x] Composite: for each pixel, take the most recent clear, quality-passing reading within N hours (default 24, plus 72-h variant). Record source and observation time per pixel.
- [x] Per-pixel "last clear" age layer → UI shading/hatching where data is stale ("Fade old": lightened after 6 h)
- [x] Fill gaps with a muted MUR background layer (visually distinct, never mixed into the fronts)
- [x] Front detection **at the source's native resolution** (0.02°), smoothing σ set in km: gradient magnitude (°C/km) → threshold + minimum length. Suppress gradients across composite seams (a change of source or time) so the patchwork doesn't show up as fake breaks. Also try detecting fronts on each pass and merging the results. Cayula–Cornillon as a later improvement. → Built as a *gradient composite* (per-scene gradients, newest usable per pixel), which replaced seam suppression: ADR-016.
- [x] Isotherm contours every 0.5 °F (configurable) and the detected breaks, as GeoJSON
- [x] Unit tests: synthetic fronts, cloud masks, sensor-bias seams (must *not* produce a front), edge cases at the coastline
- **Done when:** on the Phase 0 summer reference days with ≥ 50% cloud, breaks match what's visible in individual clear passes, and composite seams don't make fake breaks.

### Phase 4 — "Worth adding" layers
- [x] HF radar surface currents: 6 km hourly totals, QC'd, latest hour + 25-h mean as arrows (ADR-020, 2026-12-04). Later: 2 km nearshore, particles if wanted
- [x] Altimetry: sea-level anomaly (minus regional mean) + geostrophic current arrows, CMEMS L4 NRT (ADR-021, 2026-12-04). Later: SWOT-enhanced product, height contours
- [x] Chlorophyll: mark where the data is filled vs. observed (CMEMS flags + days since observed; PACE not merged: little extra coverage and a 5–50 % bias, ADR-022)
- [ ] Optional: chlorophyll fronts (the gradient of log₁₀ chlorophyll)
- [x] Offshore landmarks: named banks/seamounts/canyons, NDBC buoy positions, depth contours in fathoms (ADR-028, 2026-12-05); live buoy readings: water temp, wind, waves (ADR-029)

### Phase 5 — On the water
- [ ] Installable web app (PWA): cache the app + the latest run's files (whole files, no range requests) so it works offline
- [ ] GPS position, distance/bearing from the harbor (Pillar Point default)
- [ ] Drop waypoints, export GPX for the chartplotter
- [ ] Brightness/contrast mode for direct sun

### Phase 6 — Hardening
- [x] Cloudflare Worker cron → `workflow_dispatch` (exact timing, avoids the 60-day inactivity shutoff) — done early, 2026-12-04: GitHub's cron never fired
- [ ] Notifications when runs fail or data goes stale (manifest older than X hours)
- [ ] R2 lifecycle rule (30-day retention), with manifest `runs[]` pruned to the same window; keep a small archive of daily composites if wanted
- [ ] Cost/usage check in PROGRESS.md

## Risks
| Risk | Mitigation |
|---|---|
| Summer marine layer blocks infrared/ocean-color data for days | GOES hourly + 72-h composites + pixel age + HF radar/altimetry that see through cloud |
| Composite seams and daytime skin warming look like temperature breaks | Seam-aware front detection; per-pass fronts; day/night handling; seam test cases (Phase 3) |
| Dataset IDs/endpoints change or go away (happened already: S-NPP ended 2026-11-02, taking DINEOF chlorophyll with it) | All sources in `data-sources.md` + config; a failure in one source never blocks the others |
| ERDDAP slow/unavailable | Retry with backoff, timeouts, publish what succeeded, manifest marks missing layers |
| GitHub cron delays / auto-disable | Worker-driven dispatch (Phase 6) |
| Credentials expire quietly (dispatch PAT, Earthdata) | Expiry log in PROGRESS.md; staleness alerts (Phase 6) |
| Can't test against real summer conditions until mid-2027 | Archived reference days (Phase 0); `--at` re-runs |
| Commercialization later conflicts with GitHub Pages terms | Frontend is plain static files; move to Cloudflare Pages in an hour |
