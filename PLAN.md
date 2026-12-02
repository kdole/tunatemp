# TunaTemp — Plan

## Goal
A fast, phone-friendly map that shows, for a chosen stretch of the West Coast:
- the sharpest available sea-surface temperature (SST) picture, built from several satellite passes with the clouds removed, plus how old each pixel is
- temperature breaks (fronts) drawn as lines
- chlorophyll (where the green water meets the blue water)
- surface currents (HF radar) and sea-surface height / eddies (altimetry)

Updated several times a day for ~$0/month. Usable on the boat, including offline once it has loaded.

## Non-goals (for now)
- Coverage of every coast. Start with one region and make the region configurable.
- User accounts, payments, sharing. (If this becomes a product, see ADR-003's caveat about GitHub Pages terms.)
- Reprocessing raw swath data (L1/L2) ourselves. Use NOAA/NASA processed products.

## Default region (assumption — confirm)
Central California, Monterey Bay to Point Arena, ~150 nm offshore:
`lat 35.5 → 39.5, lon -126.0 → -121.7`. Lives in `pipeline/config.yaml`.

## Phases & milestones

### Phase 0 — Setup and checking the data (≈1 week of evenings)
- [ ] GitHub repo, Pages, domain, Cloudflare DNS, R2 bucket, secrets (see README checklist / PROGRESS)
- [ ] Accounts: NASA Earthdata, Copernicus Marine
- [ ] Monorepo skeleton: `pipeline/` (uv project), `web/` (Vite), `worker/` (wrangler)
- [ ] **Confirm every dataset ID and URL in `docs/data-sources.md`** with a notebook that pulls one day for the bbox and plots it
- [ ] Measure the actual latency (satellite overpass → data available) for each product; record it in data-sources.md
- **Done when:** a notebook renders SST (VIIRS, GOES-18, MUR), chlorophyll, HF radar, and sea-surface height for the same day and bbox.

### Phase 1 — First working pipeline
- [ ] `fetch` module: subset ERDDAP griddap requests to the bbox, netCDF → xarray
- [ ] Put everything on a common grid (≈0.01°, ~1 km) for the region
- [ ] Single-product outputs: latest VIIRS L3 SST, latest gap-filled chlorophyll
- [ ] Color-map → raster PMTiles; also write a value grid so the app can show the reading at a tapped point (ADR-007)
- [ ] Upload to R2 under versioned keys; write `manifest.json` last
- [ ] `pipeline.yml` GitHub Actions workflow running on cron, with a manual trigger (`workflow_dispatch`)
- **Done when:** a scheduled run publishes tiles + manifest to `data.tunatemp.com`.

### Phase 2 — First working frontend
- [ ] Vite + MapLibre + pmtiles protocol; base map (free vector or ESRI ocean tiles; record the choice in DECISIONS)
- [ ] Loads the manifest; layer toggles (SST, chl); time picker for available timestamps
- [ ] Tap → temperature in °F and chlorophyll at that point; show the age of the data
- [ ] Color scale fitted to the region (e.g. 52–66 °F), adjustable by the user
- [ ] `pages.yml` deploy; custom domain tunatemp.com with HTTPS
- **Done when:** the latest SST and chlorophyll can be read on a phone at tunatemp.com.

### Phase 3 — Cloud-free compositing and temperature breaks (the core value)
- [ ] Add GOES-18 hourly SST (AWS `noaa-goes18`) plus every VIIRS pass (NPP, N20, N21)
- [ ] Composite: for each pixel, take the most recent clear, quality-passing reading within N hours (default 24, plus 72-h variant)
- [ ] Per-pixel "last clear" age layer → UI shading/hatching where data is stale
- [ ] Fill gaps with a muted MUR background layer (visually distinct, never mixed into the fronts)
- [ ] Front detection: Gaussian smooth → gradient magnitude (°C/km) → threshold + minimum length; Cayula–Cornillon as a later improvement
- [ ] Isotherm contours every 0.5 °F (configurable) and the detected breaks, as vector PMTiles/GeoJSON
- [ ] Unit tests: synthetic fronts, cloud masks, edge cases at the coastline
- **Done when:** breaks show consistently on real summer marine-layer days with ≥ 50% cloud.

### Phase 4 — "Worth adding" layers
- [ ] HF radar surface currents (hourly, ~6 km and 2 km): arrows/particles, with 25-h tidal-filtered option
- [ ] Altimetry: sea-level anomaly + geostrophic currents (CMEMS L4 NRT); SWOT if a usable NRT product exists
- [ ] Chlorophyll: combine raw VIIRS/OLCI/PACE passes with the gap-filled product; mark where the data is filled vs. observed
- [ ] Optional: chlorophyll fronts (the gradient of log₁₀ chlorophyll)

### Phase 5 — On the water
- [ ] Installable web app (PWA): cache the app + the latest data for the bbox, so it works offline
- [ ] GPS position, distance/bearing from the harbor (Pillar Point default)
- [ ] Drop waypoints, export GPX for the chartplotter
- [ ] Brightness/contrast mode for direct sun

### Phase 6 — Hardening
- [ ] Cloudflare Worker cron → `workflow_dispatch` (exact timing, avoids the 60-day inactivity shutoff)
- [ ] Notifications when runs fail or data goes stale (manifest older than X hours)
- [ ] R2 lifecycle rule (30-day retention); keep a small archive of daily composites if wanted
- [ ] Cost/usage check in PROGRESS.md

## Risks
| Risk | Mitigation |
|---|---|
| Summer marine layer blocks infrared/ocean-color data for days | GOES hourly + 72-h composites + pixel age + HF radar/altimetry that see through cloud |
| Dataset IDs/endpoints change or go away (e.g. MODIS-Aqua ending) | All sources in `data-sources.md` + config; a failure in one source never blocks the others |
| ERDDAP slow/unavailable | Retry with backoff, timeouts, publish what succeeded, manifest marks missing layers |
| GitHub cron delays / auto-disable | Worker-driven dispatch (Phase 6) |
| Commercialization later conflicts with GitHub Pages terms | Frontend is plain static files; move to Cloudflare Pages in an hour |
