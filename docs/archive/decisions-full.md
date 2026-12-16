# Decisions (ADR log)

> Archived 2026-12-15, not updated. The full text of ADR-001…042: context, measurements, alternatives. Current rules: `docs/DECISIONS.md`.

Format: number, date, status (Proposed / Accepted / Superseded by N), context, decision, consequences.
Append new entries; don't rewrite old ones — supersede them.

---

## ADR-001 — Use GitHub Actions to run the pipeline
**2026-12-01 · Accepted**
**Context:** We need a scheduled Python job, a few minutes long, several times a day, using the scientific stack (xarray, GDAL, scipy). Cost should be ~$0.
**Decision:** Run it as a GitHub Actions workflow on standard Ubuntu runners.
**Consequences:** Free on a public repo; private repos use the monthly free minutes. A full VM means no packaging pain and no 15-min limit (vs. Lambda). Drawbacks: GitHub's cron can start late or skip runs, and scheduled workflows on a public repo are auto-disabled after 60 days without activity → handled by ADR-006 (Worker dispatch). If we outgrow it: the same container runs on Cloud Run Jobs or AWS Batch.

## ADR-002 — Store processed data on Cloudflare R2, served at data.tunatemp.com
**2026-12-01 · Accepted**
**Context:** Outputs change every few hours. GitHub Pages has a 1 GB site limit and a 100 GB/month soft bandwidth limit, and committing rasters would bloat the git history.
**Decision:** Cloudflare R2 bucket, public through a custom domain (not r2.dev), CORS allowing tunatemp.com and localhost dev origins.
**Consequences:** No egress fees; the free tier covers expected usage. Requires DNS on Cloudflare (ADR-004). Uploads use the S3-compatible API (boto3).

## ADR-003 — Host the frontend as static files on GitHub Pages
**2026-12-01 · Accepted**
**Context:** Already familiar; static Vite build; no server needed.
**Decision:** GitHub Pages with Actions-based deploy (`pages.yml`) and custom apex domain tunatemp.com.
**Consequences:** Simple and free. **Caveat:** GitHub's terms don't allow Pages to be used primarily for a commercial SaaS. If TunaTemp ever charges users, move the same build output to Cloudflare Pages (DNS is already there).

## ADR-004 — Move tunatemp.com DNS to Cloudflare
**2026-12-01 · Accepted**
**Context:** An R2 custom domain needs the zone on Cloudflare. A Worker and caching rules are also there.
**Decision:** Point the registrar's nameservers to Cloudflare (registrar can stay where it is). GitHub Pages records are set to **DNS only** (grey cloud) so GitHub can issue its HTTPS certificate.
**Consequences:** One DNS control plane. Proxying the apex through Cloudflare could be revisited later.
**Note 2026-12-01:** tunatemp.com was registered through Cloudflare Registrar, so the zone is already on Cloudflare; no nameserver move needed.

## ADR-005 — Serve map layers as PMTiles from object storage
**2026-12-01 · Superseded by ADR-010 for scalar layers** (vectors use GeoJSON; PMTiles stays an option for large vector layers or a base map)
**Context:** We want map tiles without running a tile server.
**Decision:** One PMTiles archive per layer per run; MapLibre reads it with HTTP range requests through the `pmtiles` JS protocol. Small vector layers can be plain GeoJSON.
**Consequences:** No backend; an immutable run folder can be cached forever. Raster tiles are pre-colored, so reading values needs ADR-007.

## ADR-006 — Trigger runs from a Cloudflare Worker cron (Phase 6)
**2026-12-01 · Accepted 2026-12-04** (brought forward: GitHub's `schedule:` never fired in the 14 h after `pipeline.yml` was added, so the Worker is now the only scheduler; hourly at :10, ADR-014)
**Context:** GitHub `schedule:` can be late, can skip runs, and auto-disables after 60 days without repo activity (off-season).
**Decision:** A Worker with a cron trigger calls `POST /repos/{owner}/tunatemp/actions/workflows/pipeline.yml/dispatches` with a fine-grained PAT.
**Consequences:** Runs start on time; the inactivity shutoff only applies to scheduled workflows, so it no longer affects us. The PAT must be renewed when it expires — record the expiry date in PROGRESS.md.

## ADR-007 — Ship value grids alongside the colored tiles so the app can read values
**2026-12-01 · Accepted** (as part of ADR-010; with the final region the grid is ~485×415 cells ≈ 400 KB raw)
**Context:** Users want to tap and read °F / chlorophyll. Colored tiles don't keep the values.
**Decision:** For each scalar layer, also write a compact int16 grid (scale/offset in a JSON header) for the whole bbox at grid resolution (~430×400 cells ≈ 350 KB raw, smaller gzipped).
**Consequences:** Simple point lookup in the client; also makes client-side re-coloring possible later. Revisit if the region grows a lot.

## ADR-008 — Use processed L3/L4 products; avoid MODIS-Aqua
**2026-12-01 · Accepted**
**Context:** Reprocessing raw passes ourselves (L1/L2) is a research project. MODIS-Aqua ocean color has degraded since 2023 and the mission is ending.
**Decision:** Use ACSPO VIIRS/GOES SST, CoastWatch chlorophyll (incl. DINEOF gap-filled), PACE OCI L3, MUR as background only. No MODIS.
**Consequences:** Limited by NOAA's cloud masking (may flag some real fronts as cloud). Revisit only if this becomes a visible problem.

## ADR-009 — Store values in metric internally, show °F / knots in the UI
**2026-12-01 · Accepted**
**Decision:** Pipeline and data files use °C, mg/m³, m/s. The UI converts. Front thresholds are configured in °C/km.

## ADR-010 — Send scalar layers as value grids colored in the browser, not raster PMTiles
**2026-12-01 · Accepted** (supersedes ADR-005 for scalar layers; vectors stay GeoJSON)
**Context:** The region is ~430×400 cells at 0.01° (~485×415 with the final region) (~1 km), which is about zoom 7. Raster PMTiles at z5–z11 would mostly be upsampled copies. They would also need a tiling toolchain (GDAL MBTiles → `pmtiles convert`, or rio-pmtiles), and colors baked into tiles can't follow a user-adjustable color scale. Service workers can't easily cache range requests for offline use. ADR-007 already ships a value grid for every scalar layer.
**Decision:** For each scalar layer, publish only the value grid (int16 + JSON header, gzip). Its rows are evenly spaced in Web Mercator y, so it lines up with the map. The client colors it into a canvas and shows it as a MapLibre image/canvas source. Tap-to-read uses the same file.
**Consequences:** No raster tiling step; color scales can change in the client; offline means caching a few ~100–300 KB files. Pixels look blocky at high zoom (use linear resampling, or accept it: it's the real resolution). Revisit (PMTiles or COG) if the region grows past ~2000×2000 cells or several regions are added.

## ADR-011 — GOES-18 SST from ACSPO L3C (GHRSST), not the NESDIS ABI-L2-SSTF product on AWS
**2026-12-01 · Accepted** (confirm the dataset and its latency in Phase 0)
**Context:** Two different GOES SST products exist. `ABI-L2-SSTF` on `s3://noaa-goes18` is the GOES-R ground-system product. It is a full-disk swath with `DQF` quality flags, so we'd have to subset and regrid it ourselves. NOAA STAR's ACSPO GOES-18 L3C is hourly, gridded at 0.02°, and uses GHRSST `quality_level`, the same convention as the VIIRS ACSPO L3U we composite with it.
**Decision:** Use ACSPO GOES-18 L3C (PO.DAAC via `earthaccess`, or CoastWatch ERDDAP if it serves it with good latency). Keep AWS `ABI-L2-SSTF` as a fallback.
**Consequences:** One quality convention and one family of algorithms across GOES and VIIRS, which means smaller bias seams in the composite. Needs Earthdata credentials (already needed for PACE). Check that GOES-18 is still GOES-West when we build this.
**Note 2026-12-02:** Verified. The West Coast ERDDAP serves this exact product as `goes_west` (`ABI_G18-STAR-L3C-v2.90`, hourly, archive from 2022-06), with no login and bbox subsetting, so it's the primary access path. PO.DAAC (`G18-ABI-L3C-ACSPO-v2.90`) is the fallback.

## ADR-012 — Gap-filled chlorophyll from Copernicus Marine, not CoastWatch DINEOF
**2026-12-02 · Accepted** (replaces the DINEOF part of ADR-008)
**Context:** S-NPP reached end of mission on 2026-11-02. CoastWatch's NRT gap-filled DINEOF chlorophyll was built from S-NPP + NOAA-20 and stopped on 2026-11-03. There's no successor on either CoastWatch ERDDAP. NOAA-20 VIIRS L3 chlorophyll there had also stalled (newest 2026-11-17 when checked).
**Decision:** Use CMEMS `cmems_obs-oc_glo_bgc-plankton_nrt_l4-gapfree-multi-4km_P1D` (multi-sensor, gap-free, daily, 4 km) as the gap-filled layer. Observed chlorophyll comes from PACE OCI (`PACE_OCI_L3M_BGC_NRT`, later L2) and Sentinel-3A/B OLCI on CoastWatch. NOAA-20 VIIRS is used when it's current.
**Consequences:** The Copernicus Marine account (already needed for altimetry) becomes a Phase 1 dependency. 4 km instead of 9 km, which is better. ~1.5 days behind. Revisit if CoastWatch publishes a NOAA-20/21 DINEOF product.

## ADR-013 — Phase 0 "notebook" is a percent-format Python script
**2026-12-02 · Accepted**
**Context:** Notebooks with outputs bloat diffs and need output stripping. The checks also need to be re-runnable from the command line.
**Decision:** `pipeline/notebooks/*.py` in `# %%` percent format. They run as plain scripts (`uv run python …`) or cell by cell in VS Code/Jupyter. Results are recorded in `docs/data-sources.md`, not in the file.
**Consequences:** No `.ipynb` in git for now; nbstripout stays a dev dependency in case we add real notebooks.

## ADR-014 — Run the pipeline hourly
**2026-12-03 · Accepted** (confirmed by Krishna 2026-12-03; a full Phase 1 run takes ~30 s locally)
**Context:** Measured latency (data-sources.md): GOES-18 hour H arrives at ~H+3 h, every hour. VIIRS passes over the region at 08–13 and 18–23 UTC and arrive ~1.3 h later (p90 2.3 h). PACE and CMEMS products are daily. A fixed 3-hourly run would leave each VIIRS pass waiting up to 3 h more. The repo is public, so Actions minutes are free. R2 writes would be ~20 objects × 24 runs × 30 days ≈ 15k/month (free tier: 1M).
**Decision:** Run hourly at about :10 past the hour (GitHub cron in Phase 1, Worker cron in Phase 6). Phase 1 simply re-fetches the 24 h GOES window and the newest daily chlorophyll each run (small and fast). Fetch only what's new and re-use cached daily products once runs get slow (VIIRS downloads in Phase 3).
**Consequences:** New passes show up within ~1–2.5 h of the satellite overpass, and GOES within ~3–4 h. Runs must be quick (target < 5 min) and idempotent. The concurrency group stops overlaps. Revisit if runs get slow or R2 operations approach the free tier.

## ADR-015 — Base map: OpenFreeMap "positron" vector style
**2026-12-03 · Accepted**
**Context:** Phase 2 needs a free base map that works on a phone with no API key. Options: ESRI World Ocean Base (raster; its terms need an ArcGIS account for most uses), Protomaps (self-host a PMTiles extract on R2, more setup), NOAA ENC charts (detailed but busy, slow WMS), OpenFreeMap (free hosted vector tiles, no key, no usage limits stated).
**Decision:** OpenFreeMap `positron`. Its light grey palette doesn't compete with the SST/chlorophyll colours. Data layers go under the place labels.
**Consequences:** Depends on a free community service. If it goes down or gets slow, self-host a Protomaps extract of the region on R2 (small: one region, z0–12). Nautical detail (depth contours, canyons) isn't shown; add bathymetry contours later as their own layer (Phase 4+).


## ADR-016 — Detect fronts on a gradient composite, not on the SST composite
**2026-12-03 · Accepted** (Phase 3; checked on the six reference days, `notebooks/phase3_fronts.py`)
**Context:** The plan was to detect fronts on the "newest clear pixel" SST composite and suppress gradients across seams (a change of sensor, or observation times > `seam_max_age_jump_h` apart). On the reference days that suppressed 18–29 % of clear pixels even on clear days, because cloud-mask flicker leaves neighbouring pixels last seen hours apart. Worse, ACSPO's cloud mask is conservative near sharp fronts, so the GOES/VIIRS boundary often runs *along* a real front. On 2025-08-14, seam suppression removed the strong break near 38° N that the NOAA-21 pass shows clearly.
**Decision:** Compute the gradient on each scene alone (one GOES hour or one VIIRS granule: one sensor, one time, so it contains no seam), after the same masked Gaussian smoothing (σ in km). Then give each pixel the gradient of the newest scene in which it was usable, with the same per-source head start as the SST composite. Non-max suppression, hysteresis threshold, skeleton, tracing and the length filter run on that field (`fronts.detect_fronts_scenes`). The seam-suppressed single-field detector stays (`fronts.detect_fronts`) for single scenes, tests and comparison plots. Adds `scikit-image` (skeletonize, hysteresis, marching-squares isotherms).
**Consequences:** A seam can break a line but can't create one; the synthetic seam tests cover sensor bias, day/night time steps and fronts seen only in an older pass. On the reference days it finds the breaks visible in single clear passes, including nearshore upwelling edges the seam method lost. Residual cloud contamination (cold speckle at cloud edges, e.g. the SW corner on 2025-08-17) can still make short fronts; the 10 km minimum length removes most of them. Cost: one smoothing pass per scene (~120 scenes per run), well under a second each.

## ADR-017 — VIIRS: download whole L3U granules every run (no cache yet)
**2026-12-03 · Accepted**
**Context:** VIIRS N20/N21 L3U granules are global 10-minute files of ~3 MB (only the bbox is non-empty), ~31 per 72 h window for both satellites. Lazy remote reads (`earthaccess.open` + h5netcdf) took ~5 s per granule because of the file's chunking (1800 × 3600 chunks). ADR-014 left caching for when runs get slow.
**Decision:** Each run searches CMR for the 72 h window and downloads every granule in parallel (`earthaccess.download`, 8 threads), keeps the bbox (with a 0.05° pad), applies `quality_level ≥ 5`, kelvin → °C, subtracts `sses_bias`, and puts it on the analysis grid. No cache between runs.
**Consequences:** ~100 MB from PO.DAAC per hourly run (~2.4 GB/day) and ~15–30 s. A whole run takes ~35–110 s, most of it the 72 h GOES request to ERDDAP. If PO.DAAC traffic or run time becomes a problem, store each granule's bbox subset (~200 KB) in R2 and only download new granules.

## ADR-018 — SST colour range: fit each run by default, Reset to a fixed 48–70 °F
**2026-12-03 · Accepted** (Krishna chose this after trying seasonal defaults the same day)
**Context:** One fixed range (52–66 °F) saturated late-summer offshore water on the reference days. A first fix, seasonal ranges by month (from MUR 2019–2025), saturated on its first live day: December 2026 is ~5 °F warmer offshore than 2019–2025 (MUR p98 66 °F on 2026-12-02 vs 61 °F in 2024/2025). It also meant the same colour stood for different temperatures in different months. Krishna wants to be able to read a temperature from its colour, but also wants full contrast for a single day. On a typical day the region spans only ~6.6 °F (2nd–98th percentile; 4–10 °F on most days).
**Decision:** Two modes, remembered per layer in localStorage:
- **Fit** (the SST default): each run is coloured over its own 2nd–98th percentile (1st–99th since ADR-034) (from the manifest, rounded to 0.5 °F), and refitted when the run or window changes.
- **Fixed**: Reset switches to `config.yaml display.sst_range_f` = 48–70 °F year-round. Typing a min/max also fixes the range.

The fixed range comes from MUR daily data 2019–2025 (every 5th day) over the region. The minimum was 46.6 °F, 0.04 % of sea pixel-days were below 48 and 0.06 % above 70 (warm September days). 45–68 was also considered: it wastes ~3 °F at the bottom, and in September 3.5 % of the water is above 68. Chlorophyll keeps a fixed default (0.05–10 mg/m³, log scale), and Fit works the same way for it.
**Consequences:** The default view shows each run with full contrast, but colours aren't comparable between runs. The legend shows the numbers, and Reset gives a fixed scale where colours are comparable. With the fixed range, a 1 °F break moves ~4.5 % along the colour bar: clear in the green–yellow middle, subtler in the deep blue and red ends. The temperature-break lines carry the breaks either way.

## ADR-019 — Commit the region's land mask; record each layer of a failed group as missing
**2026-12-04 · Accepted**
**Context:** On 2026-12-04 CoastWatch ERDDAP returned 403 to GitHub Actions. The open-sea mask was downloaded from MUR on ERDDAP and cached with `actions/cache`, keyed on `config.yaml`. A config edit the day before invalidated the cache, so the mask couldn't be rebuilt. Without it the run had no clear-fraction or colour-range stats and no sea masking (inland water showed, fronts used all pixels). Separately, a failed group (here `mur`) left only a group entry (`"mur": missing`) in the manifest. The app looks layers up by name (`mur_bg`), so "Fill gaps" silently drew nothing.
**Decision:**
- Commit the mask for the configured bbox as `pipeline/static/mur_mask_<bbox>.npz` (int8 MUR mask flags plus lat/lon, 4.9 KB). `grid.mur_mask` loads it first and falls back to the cache, then to ERDDAP, for a new bbox. `grid.save_static_mask(cfg)` regenerates it. This is a deliberate, small exception to "never commit rasters": the mask is a static input like the config, not a data product.
- Each group declares its layer names (`fn.layer_names(cfg)`). When a group fails, every one of its layers gets `{"status": "missing", "group", "error"}` alongside the group entry.
- The app says when an overlay that's switched on is missing from the run ("Gap fill (MUR) not available in this run") and strikes its checkbox through.
- ERDDAP HTTP errors keep the start of the response body and the `Server` header (`erddap.check`), so a block says who blocked and why.
**Consequences:** The sea mask, stats and Fit colours no longer depend on ERDDAP. Changing the bbox means running `save_static_mask` and committing the new file; the old file can be deleted. GOES-18 and MUR still come from ERDDAP. If the block persists, see data-sources.md for the alternatives.

## ADR-020 — HF radar currents: HFRNet 6 km totals as QC'd arrow points, latest hour + 25 h mean
**2026-12-04 · Accepted**
**Context:** Phase 4 starts with surface currents because HF radar sees through the summer marine layer and current edges often line up with temperature breaks. IOOS HFRNet publishes hourly total vectors for the West Coast on CoastWatch ERDDAP at 6 km (`ucsdHfrW6`, ~41 % of the bbox, out to ~150 km) and 2 km (`ucsdHfrW2`, ~4 %, nearshore only). Raw hourly totals carry tides and the occasional bad vector at the edge of a radar's coverage.
**Decision:**
- New layer group `currents` (not an SST group): `ucsdHfrW6` only, for the 31 h up to the run. 2 km adds little offshore and can be added later.
- QC per hour (`currents.qc`, thresholds in `config.yaml` `currents:`): drop vectors > 1.5 m/s, cells with fewer than 2 of 8 valid neighbours, and vectors more than 0.4 m/s (vector difference) from their neighbours' median. Cells outside the open-sea mask (SF Bay) are dropped. On 2026-12-04 this removed ~0.3 % of vectors per hour, all at coverage edges; real shear lines pass.
- Two GeoJSON point layers on the native HFR grid: `currents_hfr_1h` (newest hour at or before the run) and `currents_hfr_25h` (mean over the 25 h ending at that hour, only where a cell has ≥ 18 of the 25 hours). Each point has `speed_m_s`, `dir_deg` (toward, clockwise from N), `z` (thinning level: every 4th / 2nd / all cells) and, for the mean, `hours`. ~20 KB gzipped each. No regridding to the display grid and no extrapolation into gaps.
- App: "Currents" selector (Off / 25 h mean / Latest hour, remembered; default Off). White arrows rotated to the flow direction and sized by speed, thinned by zoom (`z ≥ 2` below zoom 7, `≥ 1` to 8, all above) so arrows stay ~20–45 px apart. Tap reads "Current 0.6 kn toward SSE (HF radar, 25 h mean)".
**Consequences:** Arrows, not animated particles: simple, readable in sunlight and offline-friendly. Particles can come later from the same points. The 25 h mean with gaps is only approximately tide-free (hence the 18 h minimum); a proper tidal fit is out of scope. The currents still come from CoastWatch ERDDAP, so the same 403 risk applies; HFRNet's own THREDDS server (hfrnet-tds.ucsd.edu) is a possible fallback, not yet checked.

## ADR-021 — Altimetry: sea-level anomaly minus the regional mean, plus geostrophic arrows
**2026-12-04 · Accepted**
**Context:** Second Phase 4 layer. Sea height shows eddies and meanders through cloud, over the whole region (HF radar reaches ~150 km offshore at most). CMEMS DUACS L4 NRT (`cmems_obs-sl_glo_phy-ssh_nrt_allsat-l4-duacs-0.125deg_P1D`) is daily at 0.125° (33 × 38 cells here), archived from 2024-07-01, and has `sla`, `adt`, `ugos`/`vgos`. SLA is +0.2 m over the whole region in early December (seasonal steric height), so raw SLA or ADT on a colour scale is one flat colour.
**Decision:**
- New layer group `ssh` (Copernicus login already used for chlorophyll). Newest day at or before the run, from a 7-day request.
- `ssh_anom`: SLA minus its mean over the region's open-sea cells (the mean is stored as `sla_regional_mean_m`), bilinear to the display grid, 1 mm int16 encoding (`SSH_M`, ~37 KB). The app shows it in cm on a diverging blue–white–red ramp (ColorBrewer RdBu); Fit is symmetric about 0 so white always means "at the area's average"; Reset is ±15 cm (`display.ssh_range_cm`).
- `ssh_currents`: absolute geostrophic currents (`ugos`/`vgos`, not the anomaly `ugosa`/`vgosa`) as arrow points through the same code and app layers as HF radar (ADR-020). The grid is 2× coarser, so the thinning levels shift up one step (`thin_level(coarser=1)`). Shown via the Currents selector ("Altimetry (daily)").
- Tap readout: "Sea height +5 cm vs. area average".
**Consequences:** No data within roughly one cell (10–20 km) of the coast; the bilinear regrid falls back to nearest there, so the coastal edge is blocky at 12 km. That's honest about the resolution but looks crude; contours (e.g. every 5 cm) could replace or outline the fill later. Geostrophic currents miss wind-driven (Ekman) and tidal flow, so they can disagree with HF radar nearshore. The DUACS NRT "today" field is revised over the following days. SWOT-enhanced products are still to evaluate.

## ADR-022 — Chlorophyll observed vs. filled: use CMEMS's own flags; don't merge PACE
**2026-12-04 · Accepted**
**Context:** Last Phase 4 item: "combine observed PACE/OLCI/VIIRS with the CMEMS gap-free product; mark where the data is filled vs. observed". Checked 2026-11-24…12-03 over the region (`docs/data-sources.md`):
- The CMEMS gap-free L4 is already multi-sensor (OLCI-A/B, VIIRS NOAA-20/S-NPP, MODIS-Aqua; not PACE) and flags each cell per day as observed or interpolated (`flags` bit 2). Observed share: 50–84 % on clear days, 0–3 % on cloudy ones.
- PACE OCI L3M daily saw 0–25 % of the region. Cells PACE saw that CMEMS filled: 0–283 a day (≤ 3 %).
- Where both observed, PACE was higher than CMEMS by a median 0.02–0.18 in log10 (5–50 %), varying by day. Merging would draw false edges where the sources meet.
- CMEMS now has day D by ~D+1 afternoon (2026-12-04 17 UTC had 12-03), the same as PACE NRT (~D+1 14–17 UTC). PACE isn't fresher.
**Decision:**
- Keep CMEMS gap-free as the only chlorophyll field, masked to open sea like MUR (no lakes, reservoirs or SF Bay). Don't merge PACE (or OLCI/VIIRS L3 from CoastWatch, already inside CMEMS).
- Replace the 0/1 `chl_interp` grid with `chl_obs_age_d`: per cell, days before the data day it was last observed (0 = observed that day), from the CMEMS flags of the previous `chlorophyll.obs_lookback_days` (7) days. Cells not observed in the lookback get `lookback + 1`. Meta: `filled_frac`, `unseen_frac`, `lookback_days`.
- App, Chlorophyll layer: "Fill gaps" on (default) hatches filled cells the same way as the MUR fill under SST; off shows observed cells only. Tap: "Chl 0.22 mg/m³ (observed Dec 3)" / "(gap-filled; last observed Dec 1 (2 days before))". Runs published before this have only `chl_interp`; the app reads it as filled/observed until those runs age out of the manifest.
**Consequences:** One source, so no seams between sources, and the "observed" share is much larger than any single sensor gives. Lose PACE's few extra cells and its hyperspectral products. Revisit if PACE gets ahead of CMEMS on latency, if CMEMS adds PACE, or for a sharper (300 m OLCI / 1 km L2) observed layer (Phase 4 optional).

## ADR-023 — Run time limits, per-host fail-fast and run diagnostics
**2026-12-04 · Accepted**
**Context:** Review of the 22 runs since 2026-12-03 (`docs/PROGRESS.md`). The 18:10 UTC run was cancelled at the 20 min job timeout: the Copernicus metadata host stopped accepting connections and the toolbox's defaults (60 s timeout × 5 retries) made each of our 3 attempts take ~7 min, so the finished SST was never published. CoastWatch ERDDAP refused runner IPs ("Your IP address is on this ERDDAP's request blacklist", 05:01, 05:10, 17:10) or was unreachable (06:10, 08:10); each of the three CoastWatch groups then spent its own retries (up to 7 min per run). The unreachable case was logged as `[Errno 101] Network is unreachable` with no URL: CoastWatch has an AAAA record, runners have no IPv6, and Python reports the IPv6 error instead of the IPv4 timeout. One VIIRS granule answering 403 (13:10) dropped all ~35 granules.
**Decision:**
- `config.yaml` `run:`: `budget_s` 840, `sst_timeout_s` 420, `group_timeout_s` 240. Groups run in a daemon thread; one still running at its limit is abandoned and marked missing; once less than 15 s of budget is left no group starts. The CLI exits with `os._exit` if a thread is still running.
- Copernicus toolbox: `COPERNICUSMARINE_HTTPS_TIMEOUT=20`, `COPERNICUSMARINE_HTTPS_RETRIES=2` unless already set.
- ERDDAP: IPv4-only transport, 15 s connect timeout. A 403 raises `NoRetry` and marks the host down for the run; 3 connection failures in a row do the same. Later groups on that host fail at once with "skipped … (reason)".
- VIIRS: download with pqdm `exception_behaviour="ignore"`; failed granules are skipped and counted (`granules_found.<plat>_failed`); the source fails only if every download failed.
- Diagnostics: `describe_error` (URL + cause) everywhere errors are logged or stored; per-group summary table in the log and the Actions job summary; manifest run `info` with timings and the Actions run link.
**Consequences:** The worst case is ~12 min, and a run always publishes whatever succeeded. An abandoned thread may still print a few lines after its group is marked missing. The blacklist itself isn't fixed (shared GitHub runner IPs; our traffic is ~6 sequential requests per run). Fallback hosts for CoastWatch data are the next step: MUR on upwell, GOES-18 L3C on PO.DAAC, HF radar from NDBC THREDDS.

## ADR-024 — Fallback hosts, an SST scene cache, and reusing failed layers
**2026-12-04 · Accepted**
**Context:** After ADR-023, runs failed fast but still lost data: CoastWatch blacklisted the runner at 20Z (no GOES, MUR or HF radar) and `ucsdHfrW6` was "Currently unknown" during a reload at 21Z (no currents), as at 10Z. Each run also re-downloaded everything (72 GOES hours, ~35 VIIRS granules), so any source outage threw away data earlier runs had already fetched, and a worse re-run of an hour replaced a better one.
**Decision:**
- **ERDDAP hosts:** MUR and HF radar use `erddap.from_servers(PFEG, …)`: CoastWatch, then upwell.pfeg.noaa.gov (same dataset IDs, same newest times on 2026-12-04; a separate server with its own blacklist). The caller retries only if some server might recover. A 404 "Currently unknown datasetID" is NoRetry. A range end at or after the advertised newest time is sent as `(last)` (upwell's metadata ran ahead of its axis).
- **GOES-18 fallback:** PO.DAAC `G18-ABI-L3C-ACSPO-v2.90` via earthaccess (same ACSPO L3C as `goes_west`: identical clear pixels, max difference 2e-5 °C, same newest hour). Files are global, ~46 MB each, so at most `sources.goes_podaac_max_files` (24) are downloaded, newest first.
- **Scene cache** (`cache.py`): every GOES hour and VIIRS granule read is stored in R2 `cache/scenes/v1/<tag>/<source>/<time>.npz`, on the analysis grid, int16 with the published SST encoding (0.001 °C), cloudy scenes as empty markers. Runs load the window from the cache and fetch only what's missing (GOES: hours not settled; VIIRS: granules by catalogue start time). Pruned by the pipeline at window + 24 h. ~1 MB for a 72 h window. A cache failure is logged and treated as an empty cache.
- **Carry-forward:** a non-SST group that fails reuses its layers from the newest run at or before this hour (an earlier publish of the same hour included) within `run.carry_forward_h` (mur, chl, ssh 72 h; currents 6 h). Entries get `carried_from`; the group entry `status: carried`.
**Alternatives:** NDBC THREDDS for HF radar (another stack, different grid; upwell covers it); emailing erd.data@noaa.gov (runner IPs change every run); caching raw files in the Actions cache (10 GB limit, eviction, keyed per branch; R2 is already there); carrying SST layers forward (cached scenes make a fresh composite better than an old one).
**Consequences:** A run fetches only what's new (SST from cache: 4 s instead of 30–45 s), so a CoastWatch outage costs only its own hours, and a re-run can't come out worse than the first try. Results from cache equal fresh ones (grids and fronts byte-identical; isotherm vertices can differ at 1e-4 °C). upwell is run by the same NOAA group, so a network-wide NOAA outage still needs PO.DAAC (GOES only). The cache is in the public bucket (public data, no secrets).
**Addendum (2026-12-04, invalidation):** a cache review found two gaps. (1) The key covered the grid and `quality_level_min` but not the reader code (bias correction, quality filter, units, regridding, encoding), so a reader change would have mixed old and new scenes for up to ~4 days. `<tag>` now also hashes `cache.SCENE_VERSION`, and `test_scene_readers_are_pinned_to_scene_version` pins a checksum of both readers' output on a synthetic granule to it, so a reader change fails CI until the version is bumped. Steps after reading (compositing, fronts, filters) need no bump. (2) A GOES hour missing from the response was cached as "no data" for good if it was before the metadata's `time_coverage_end`, which can run ahead of the axis (as on upwell), so a late-published hour would have been lost. Now the cache holds only what was received (clear or cloudy scenes); an hour not received is asked again every run. To keep that cheap, `goes.fetch_erddap` requests each run of consecutive missing hours separately, so a permanent gap (`goes_west` had 8 gaps, 13 hours, in the 90 days to 2026-12-04) costs ~1 s per run while in the window instead of re-downloading everything after it. Rejected: settling a missing hour once it was N hours behind the newest returned hour (more rules and a setting, for ~1 s a run). Not handled: upstream reprocessing of an already-cached scene (near-real-time ACSPO files aren't normally revised).

## ADR-025 — Don't use the NESDIS GOES-18 SST (`ABI-L2-SSTF`, AWS), even as a low-latency bridge
**2026-12-05 · Accepted** (confirms ADR-011's choice of ACSPO)
**Context:** ACSPO GOES-18 arrives a flat ~2.95 h after each hour (NOAA processing; L3C and L2P alike); `ABI-L2-SSTF` on `s3://noaa-goes18` arrives ~3–5 min after the hour. In December 2026 (72 h) it matched ACSPO within ±0.05 °C and added coverage. On the summer reference days (`notebooks/nesdis_goes_compare.py`) its `DQF == 0` pixels include marine stratus: 92 % "clear" on 2025-07-14 when ACSPO saw none; 100 % on 2025-07-21 with cloud bands as cold streaks and 30× the front length; buoy RMSE 1.11 °C with 41 % of matchups off by > 1 °C (ACSPO 0.84 °C, 18 %).
**Decision:** Don't use it, neither for extra coverage nor for the newest ~3 hours before ACSPO lands. Newest-hour freshness on the summer days would have improved a lot (≤ 3 h old: e.g. 47 → 73 %, 0 → 99 %), but a fresh false SST field is worse than an older true one.
**Alternatives:** Accepting a NESDIS pixel only when it agrees with that pixel's ACSPO/VIIRS value from the last ~12 h: it would rule out stratus but only "refresh" water already seen and unchanged, which adds little. Our own cloud test on ABI L1b/L2 radiances: research project (ADR-008).
**Consequences:** GOES stays ~3–4 h behind at each run. Freshness and coverage now come from more polar passes (Metop-B/C AVHRR ACSPO L3U, same cloud mask family as VIIRS) if anything.

## ADR-026 — HF radar from NDBC's THREDDS first, ERDDAP as fallback
**2026-12-05 · Accepted**
**Context:** After ADR-024 the only data still lost to source problems was HF radar: `ucsdHfrW6` vanishes from CoastWatch and upwell together while ERDDAP reloads it (2026-12-04 10Z, 21Z; 12-05 01–02Z carried). Its `sourceUrl` is NDBC's THREDDS aggregation `hfradar_uswc_6km`: another server and stack, no ERDDAP blacklist. On 2026-12-05 its data matched ERDDAP exactly over 25 hours and its newest hour was 1–4 h newer (02Z vs 22Z at ~04Z; on the day's runs after that, ~1 h newer).
**Decision:**
- `sources/ndbc.py` speaks DAP2 directly with httpx (`.dods` = DDS header + XDR arrays; ~60 lines of parser): one request for the axes, one for `u`, `v` by index over the bbox and the 31 h window ± 6 h. The result is shaped like the ERDDAP subset so the rest of `hf_radar_currents` is unchanged. Same client as ERDDAP (IPv4, User-Agent, timeouts, per-host fail-fast).
- Backends disagree on the axis by a few hours, so the data's own time map decides which hours we keep, and a 400 "stop >= size: …:N" is retried within N.
- Order: NDBC → CoastWatch → upwell. Group retries happen only if some source might recover (NoRetry only when NDBC and both ERDDAPs said so).
- "Latest hour" = the newest hour with ≥ `currents.newest_min_frac` (0.6) × the window's median vector count, because NDBC publishes hours while radar sites are still reporting (02Z: 750 vectors vs ~2,500). The 25 h mean ends at that hour.
**Alternatives:** netCDF4's built-in OPeNDAP client (no control over timeouts or User-Agent, hard to test, opaque failures); `pydap` (another dependency for two requests); `hfrnet-tds.ucsd.edu` (timed out on 2026-12-04); a proxy for ERDDAP (doesn't help with reloads).
**Consequences:** Currents no longer depend on ERDDAP and are ~1 h fresher (NDBC was 4–5 h behind on the first day of runs; one 04Z sample had been 2 h). The manifest's `server` is NDBC on most runs; `tunatemp health` shows it as `ndbc`. If NDBC changes its aggregation (name, variables, scale), the reader fails and ERDDAP takes over. The newest-hour rule can hold the latest hour back an hour or two while it fills in.

## ADR-027 — Clean coastline: extend data onto land, draw OSM land over it
**2026-12-05 · Accepted**
**Context:** Where the colour layers met the shore they showed ~1 km steps, gaps and spill-over. The data is masked by MUR's 0.01° land mask, but the base map's coast is OSM (~10 m), so they disagree by up to a cell or two. Positron draws land as its `background` with `water` polygons on top, so there was no land shape to raise above our layers, and MapLibre can't clip one layer by another.
**Decision:**
- Pipeline: when encoding a value grid, `grid.extend_to_coast` copies the nearest clear open-sea value (≤ `grid.coast.fill_cells` = 3 cells, ~3 km away) into empty `coast_fill_cells`: land (MUR mask ≠ 1) and open-sea cells within `grid.coast.sea_band_cells` (2) of land, both minus `exclude_water`. The sea band is there because the sources drop the coastal pixel: on 2026-12-05 the sea cells next to land were empty 29 % (SST) / 36 % (chl) of the time vs. 0 % / 10 % one cell further out. Statistics, fronts and isotherms still use the unfilled fields; offshore cloud stays empty; SF Bay is never painted.
- Web: `web/public/land.geojson`, OSM land for the bbox + 0.05°, built once from Overpass `natural=coastline` ways by `pipeline/notebooks/build_land.py` (shapely, dev-only): polygonize with the frame, keep faces on the coastline's left, simplify to ~10 m, RFC 7946 winding (MapLibre treats mixed windings as holes). ~650 land polygons incl. the Farallones; 788 KB with inland water (~200 KB gzipped).
- Inland water: the same file has an `inland_water` feature: each piece of sea that a 0.4 km morphological opening cuts off from the open ocean (behind a mouth < ~0.8 km), kept whole if any of it lies > 0.5 km from the ocean (`INLAND_DEPTH_KM`; shallower pieces are coves and stay sea). Whole pieces, not "sea further than 0.4 km from the ocean": that straight-line distance crosses sandspits and left a strip of data along the spit side of Bolinas Lagoon and Bodega Harbor. Result: Tomales Bay, Drakes Estero, Bolinas Lagoon, Bodega and Pillar Point harbours, Elkhorn Slough and parts of the Delta (~70 polygons). Painted with positron's water paint over the data, like SF Bay without data. (Folding bays into the land feature instead would paint them land-coloured.)
- Layer order: positron `water` → our rasters, isotherms, fronts, current arrows → `inland-water` → `land` (the style's background colour) → `lakes-over-land` (a copy of `water` without `class=ocean`) → positron land cover, roads, labels. The base map's `park` layer is **not** copied: it contains the marine sanctuaries, which positron hides under its water.
- Taps on land read "Land", on inland water "Bay or lagoon: not covered" (no values: those under them are filled-in copies).
**Alternatives:** A finer mask alone (still ~1 km steps); NOAA/GSHHG shorelines (wouldn't match OSM: slivers); Natural Earth (coarser than MUR); the full OSM land-polygons download (~1 GB for one region); clipping rasters in a canvas (complex, per-frame).
**Consequences:** Clean shoreline at every zoom, with roads and towns over the data again. Bays and lagoons show plain water. A tap within 2 cells of the coast can read a value copied from a clear cell ≤ 3 km away (with that cell's time and sensor). An inlet with a mouth wider than ~0.8 km would show data; add it to `exclude_water` (pipeline) or lower `MOUTH_RADIUS_KM`. Richardson Bay was one: the SF Bay `exclude_water` polygon now starts at the Golden Gate Bridge. A new bbox needs `build_land.py` re-run and the file committed, like the static MUR mask (ADR-019). The coast is a snapshot of OSM as of 2026-12-05.

## ADR-028 — Offshore landmarks and depth contours: static files built once, not by the hourly run
**2026-12-05 · Accepted**
**Context:** Krishna wanted offshore landmarks on the map (seamounts, banks, canyons, buoys). The base map (ADR-015) has no nautical detail. These things don't change between runs.
**Decision:**
- Two static files in `web/public/`, built by `pipeline/notebooks/build_landmarks.py` (numerics in `tunatemp.landmarks`, tested) and committed, like `land.geojson` (ADR-027):
  - `landmarks.geojson`: named seafloor features from the hand-kept `pipeline/static/landmarks.yaml`, plus NDBC buoy positions. Peaks (banks, seamounts, shoals, knolls) move to the shallowest ETOPO cell within `landmarks.snap_km` (5 km) and carry that depth; gazetteer positions are rounded to the arc-minute and moved 0.7–3 km. Buoys: `activestations.xml` types buoy/usv/dart in the bbox + margin, de-duplicated by position (NDBC lists 46012 twice), with ETOPO depth and the NDBC station-page link.
  - `depth.geojson`: depth contours at `landmarks.depth_fm` (50, 100, 200, 500, 1000, 1500, 2000 fm; major 100/500/1000/2000) from **ETOPO 2022 15″** (CoastWatch ERDDAP `ETOPO_2022_v1_15s`), Gaussian σ = 1 cell, pieces < 3 km dropped. 89 KB (25 KB gzipped). *(Levels, smoothing and style changed by ADR-032.)*
- Names: the GEBCO gazetteer's own service (`services2.arcgis.com/.../Undersea_Features`) holds only 13 features here and misses Cordell/Rittenburg Banks and Gumdrop Seamount. **Marine Regions** (`getGazetteerRecordsByName`) has them all (GEBCO + US ACUNS names), so the YAML lists 26 features with their MRGID, looked up by name; Fanny Shoal from USGS GNIS. Its by-type or by-area queries are too slow or too coarse for a build step. Own spots go in the same YAML (`kind: spot`).
- Fathoms: charts and plotters on this coast use them. Stored as `depth_fm` (contours) and `depth_m` (points); the UI shows fm.
- Web: dashed navy contours just above the colour layers, under isotherms/fronts (`vectorFloor` = `depth-minor`); labels "100 fm" from zoom 8; minor levels from zoom 8. Landmarks on top of everything: ▲ for peaks, ◆ for own spots, italic text only for canyons/ridges, yellow dots for buoys (ID labels from zoom 8); labels declutter by `rank` (`symbol-sort-key`). Toggles "Depths" and "Landmarks" (on by default, remembered). A tap near one adds "Cordell Bank, top ~34 fm" or "Buoy 46026 San Francisco", linked to the NDBC station page (shortened 2026-12-05 at Krishna's request; depth and owner dropped) to the readout.
**Alternatives:** Points only (contours show a bank or canyon edge better than a pin); GEBCO 2024 grid (similar; ETOPO is on our ERDDAP hosts); NOAA CRM/CUDEM (finer near shore, more work; not needed at 15″ for offshore planning); fetching names/buoys every hourly run (they don't change); live buoy readings now (next step, see Consequences).
**Consequences:** ETOPO's ~450 m cells smooth pinnacles: Cordell Bank reads ~34 fm, its real top is shallower, hence "~" in the popup, and the tooltip says not for navigation. Canyon labels sit at the gazetteer point, which can be off the axis by a km or two. A new bbox or edited YAML needs the script re-run and both files committed; delete `pipeline/cache/ndbc_activestations.xml` to refresh buoys. **Next:** live buoy readings (water temp, wind, waves from NDBC `realtime2`) as a small pipeline group publishing `buoys.geojson` per run, keeping these positions as the fallback.

## ADR-029 — Live buoy readings: a `buoys` group reading NDBC's per-station 5-day files
**2026-12-05 · Accepted**
**Context:** ADR-028 put the region's 11 moored buoys on the map as static positions. Their readings (water temperature especially) are the ground truth beside the satellite SST, and wind and waves matter for planning.
**Decision:**
- New pipeline group `buoys` (`layers.buoy_obs`, parsing in `tunatemp.buoys`, +4 tests): each run reads NDBC `activestations.xml` (same filter as ADR-028: moored types, bbox + `landmarks.margin_deg`), then `data/5day2/<id>_5day.txt` for each station (6 in parallel, ~70 KB each), and publishes a `buoys` GeoJSON (~1 KB) with, per station, the newest **valid** water temp (+ change vs. ~24 h earlier), wind (speed, direction, gust from one row), waves (height from the newest row that has one; dominant period and direction from that row, or from the newest row ≤ 1 h older that has them, since 46026 leaves DPD out of every other row) and air temp, each with its own time, at or before the run hour and no older than `buoys.max_age_h` (6). A 404 (station not reporting: 46213, 46239 on 2026-12-05) or no recent reading = the station is listed without readings. The group fails only if the station list or every station fails; `carry_forward_h.buoys: 3`.
- Not `latest_obs.txt` (one 97 KB file for all stations): it holds only each station's newest row, and that row often lacks water temp (46026 at 00:20Z had none; 00:10Z did).
- Units stay internal (°C, m/s, m); the app converts to °F, knots, feet. Directions are *from*, as NDBC reports.
- Web: when Landmarks is on, the selected run's `buoys` layer loads with the other vectors; buoy labels read "46026 64.4°" (from zoom 7); a tap on a buoy adds "Water 64.4 °F, +0.7 °F in 24 h", "Wind 12 kn from NNW, gusts 14", "Waves 8.2 ft, 15 s from WNW", "Air …", "Readings 4:00 PM, 58 min ago" (a reading ≥ 1 h older than the newest gets its own time). The static positions (ADR-028) stay the map's source of buoy points, so a missing `buoys` layer just drops the readings.
**Alternatives:** `realtime2/<id>.txt` (45 days, ~650 KB each: 10× the download for the same newest values); NDBC's `latest_obs.txt` (above); fetching in the browser (NDBC sends no CORS headers, and the run's readings belong with the run).
**Consequences:** 12 small requests to ndbc.noaa.gov per run (~0.5 s). Older runs show their own readings, like every other layer. `--at` archive runs older than 5 days get no readings (the files cover 5 days). Readings are as NDBC publishes them (no QC of our own).


## ADR-030 — Measure tool: rhumb-line distance (NM) and true course, port end → western end
**2026-12-05 · Accepted**
**Context:** Krishna wanted to measure from port to a prospective break or other destination: distance in NM and the heading to steer.
**Decision:**
- A ruler button under the map controls (top right) switches taps from reading values to measuring. Two taps set the ends; a third starts over; the ends are draggable markers; the button again (or Esc) turns it off. A dashed magenta line with a white casing is drawn over everything.
- The result card (bottom centre) reads "23.4 NM · 251° T", "Pillar Point → Cordell Bank", "Back 071° T". The course always runs from the **eastern end to the western end**, whichever was tapped first: on this coast the port is east of the fishing.
- **Rhumb line** (constant course), not great circle: it's the heading you hold, and a straight line on the Web-Mercator map *is* a rhumb line, so the drawn line and the numbers agree. Over < 250 NM here it's < 0.1 % longer than the great circle. Earth mean radius 6,371,008.8 m; 1 NM = 1852 m (`web/src/lib/measure.ts`, tested).
- **True** course (°T). No magnetic: variation here is ~13° E and changes over the years; a correct figure needs the WMM model.
- Taps within 8 px (`MEASURE_SNAP_PX`; tap-to-read uses 14) of the home port or a visible landmark/buoy snap to it and use its name (also after a drag ends). The port's popup is detached while measuring so a tap on it measures instead.
**Alternatives:** Great-circle distance/initial bearing (the drawn straight line wouldn't match); course from first tap to second (easy to get backwards; the west-end rule makes the order irrelevant); a multi-leg route (later, if wanted).
**Consequences:** Measuring hides the tap readout until turned off. No magnetic course yet; adding it means bundling a WMM declination (or a fixed per-region variation from config). Possible next steps: multi-leg routes, run time at a cruising speed.

## ADR-031 — Map credits: only the required ones, folded behind (i) after 5 s or the first interaction
**2026-12-05 · Accepted**
**Context:** On a phone the open credits covered the bottom of the map: MapLibre's compact attribution starts open and folds only on a drag. Krishna asked whether they could start hidden and whether all of them are required.
**Decision:**
- Credits start open and fold into the (i) button after 5 s or at the first tap, pan or zoom (once; (i) toggles them after that). The OSM attribution guidelines (osmfoundation.org Licence/Attribution_Guidelines §1.5.2, read 2026-12-05) allow exactly these triggers; they don't clearly allow starting folded ("should not require individuals to interact with the map … to see the attribution").
- Kept: base map "OpenFreeMap © OpenMapTiles Data from OpenStreetMap" (ODbL; OpenMapTiles CC BY; OpenFreeMap asks for it); "Names: Marine Regions / GEBCO" (Marine Regions is CC BY 4.0; was mislabelled "GEBCO gazetteer").
- Added: "Chlorophyll, sea height: generated using E.U. Copernicus Marine Service Information", the credit the Copernicus Marine licence asks for, shown only while chlorophyll, sea height or altimetry currents are on (an empty source whose layer's visibility follows them; MapLibre lists only sources used by visible layers).
- Dropped: "Depths: NOAA ETOPO 2022", "buoys: NOAA NDBC". US government data is public domain; citation is a courtesy. MUR/GOES/VIIRS SST likewise need no credit.
**Alternatives:** Starting folded (not clearly allowed); a separate About page (more UI for the same text).
**Consequences:** The credits show for ≤ 5 s at load. A new data source needs its licence checked and, if it requires credit, an `attribution` on a source that is visible exactly when its data is. Not legal advice; my reading of the licences.

## ADR-032 — Depth contours like a fishing chart: every 100 fm, solid dark lines; exclusive with isotherms
**2026-12-05 · Accepted**
**Context:** Krishna found the ADR-028 contours too sparse and faint (7 levels, dashed navy at 40–55 % opacity: they vanished on dark SST/chlorophyll colours) and wanted them to look like a commercial fishing app's (a screenshot: dense, solid, near-black lines that show the canyon walls and shelf break). He doesn't expect depths and isotherms to be used together.
**Decision:**
- Levels: 50, then every 100 fm to 1000, then every 250 to 2000 (15 levels; majors stay 100/500/1000/2000). Smoothing σ = 0.5 cell (was 1), so canyon walls keep their shape. `depth.geojson` 255 KB (69 KB gzipped; was 89/25).
- Style: solid `#121c24`, opacity 0.85 major / 0.65 minor, width by zoom (0.8→1.4 px major, 0.5→1 px minor, zoom 6→10); minor levels from zoom 7 (was 8). Labels "300 fm" unchanged (from zoom 8), now in the same ink.
- Depths and Isotherms toggles are exclusive: switching one on switches the other off. A saved state with both on (from before) keeps isotherms, the non-default choice. Smoke checks the exclusivity.
**Alternatives:** Keep the dashes and only darken (dashes break up the canyon detail at this density); a white casing for contrast on dark blues (heavier; the screenshot's lines have none); finer levels (every 50 fm crowds the slope at zoom 7–8).
**Consequences:** On the darkest chlorophyll blues the lines are lower contrast, as in the reference app. The 3× larger file loads once and is cached.

## ADR-033 — "Latest pass" chlorophyll: the newest PACE OCI L2 overpass alone, not a composite
**2026-12-07 · Accepted**
**Context:** A user stepping through the hourly runs saw chlorophyll change only once a day. The CMEMS gap-free L4 (ADR-012) is daily and reached our runs 1.3–1.6 days after the day it covers (Dec 5 → Dec 7 14Z, Dec 6 → Dec 7 21Z). Measured catalogue latency over the bbox (data-sources.md, 7 days to 2026-12-07): PACE OCI L2 BGC NRT swaths 3.1 h median (p90 3.7), overpasses 19–21 UTC (11 AM–1 PM PST); NOAA-20/21 VIIRS L2 OC NRT 7.8–8.3 h; OLCI L2 via OB.DAAC ~25 h; PACE L3M daily ~14 h after the day ends. So a PACE swath shows the same afternoon what CMEMS shows 1–2 days later, at ~1.2 km instead of 4 km. Ocean colour needs daylight and every sensor passes around midday, so ~1 day is the most any product can gain. ADR-022 already found PACE reads 5–50 % higher than CMEMS and sees at most ~25 % of the region on a given winter day.
**Decision:**
- New layer group `chlpass` → value grid `chl_pass` (same log10 encoding as `chl_gapfilled`): the newest PACE overpass over the region, **observed pixels only**. Granules (5-min swath files, 7–19 MB) within `pass_gap_h` (3 h) of each other form one overpass: one orbit or two consecutive ones ~95 min apart. Overlapping granules of one overpass are averaged in log10.
- Pixels are rejected by OB.DAAC's standard L3 chlorophyll mask (`l2_flags`: ATMFAIL, LAND, HILT, HISATZEN, STRAYLIGHT, CLDICE, COCCOLITH, LOWLW, CHLWARN, CHLFAIL, NAVWARN, MAXAERITER, ATMWARN, HISOLZEN, NAVFAIL, FILTER, HIGLINT; `chlorophyll.pass.l2_mask` overrides). STRAYLIGHT (next to cloud) removes about half the finite pixels on a broken-cloud day; kept for consistency with L3.
- Gridding: each display cell takes the nearest good swath pixel if it lies within 0.75 × that pixel's spacing (`chlpass.swath_to_grid`; spacing from the geolocation, so it grows toward the swath edge). No holes inside clear areas, at most ¾ pixel of reach into cloud or past the swath edge.
- A newer overpass with < 2 % of the open sea clear is skipped for the next older one. Manifest `newer_skipped` lists it with `viewed_frac`: the share of the sea the pass viewed with usable geometry (not HISATZEN/HISOLZEN/NAVFAIL), clear or cloudy. The app says "The newer pass at … was clouded over", or "only clipped the edge of the area (N % of the sea in view)" below 20 % viewed. (First deployed as `newer_cloudy`, which called the 2026-12-07 19:38Z pass "clouded over": it was the outermost 37 of 1272 swath columns, 0 % of the sea viewed.) Look back 72 h; nothing usable → group missing (NoRetry), carry-forward 24 h.
- Each granule read is cached in R2 on the display grid (`cache/chlpass/v1/<tag>/<start>.npz`, cloudy markers included; tag hashes grid, flag list, reach and `PASS_VERSION`), pruned at lookback + 24 h, so each granule is downloaded once (~3 a day).
- App: on Chlorophyll, a "Daily | Latest pass" switch (remembered; default Daily). Latest pass shows no hatching (Fill gaps greyed), no Copernicus credit, and a status line with the pass time, its age and clear share. The tap readout gives one chlorophyll reading, from the product on screen: "Chl 0.68 mg/m³ (PACE pass Dec 6, 12:41 PM)" or "Chl: cloud here in the Dec 6, 12:41 PM pass" on Latest pass; "Chl 0.77 mg/m³ (daily map, observed Dec 6)" on Daily and the other layers. (Both at once, first deployed, read as a contradiction: two values, same date.)
**Why not newest-pixel-wins like SST (ADR-016's composite):** For SST, composite seams can't create fronts because breaks are found per scene. Chlorophyll edges are read by eye from the coloured field, so any seam in it looks like a green/blue edge. (1) Across days: chlorophyll patches drift several km a day and blooms grow and fade, so pixels from different days butt against each other as false edges. Gap-free multi-day merging is what CMEMS L4 already does, with interpolation and cross-sensor calibration, and the Daily layer covers it. (2) Across sensors: PACE reads 5–50 % higher than the CMEMS/VIIRS/OLCI family (ADR-022), so a mixed field gets bias seams along every swath edge. (3) The point of the layer is "what the water looked like this afternoon"; one overpass, one time, one sensor answers that without hidden age. Merging the granules of a single overpass (same sensor, ≤ ~2 h) is the exception: there's no time to drift and no bias.
**Alternatives:** Adding NOAA-20/21 VIIRS L2 swaths (two more passes a day, arriving in the evening; separate passes, not merged with PACE, if added later). OLCI direct from EUMETSAT (~3 h quoted, not measured; separate account). A per-pixel newest-observation composite of PACE alone over 2–3 days (rejected for the drift seams above). PACE L3M daily (~14 h; same morning-after timing as the 4 km daily, coarser, and mostly the same pixels).
**Consequences:** Same-afternoon chlorophyll on clear days, ~1 km. Often mostly blank (winter cloud, summer marine layer); the status line and tap make that explicit. Colours aren't directly comparable with the Daily map (PACE reads higher); both share one colour range so a fixed range still means the same mg/m³. One more NASA dependency (OB.DAAC via the existing Earthdata login). ~10–40 MB downloaded per new overpass, nothing on other runs.

## ADR-034 — Fit spans the 1st–99th percentile and rounds outward
**2026-12-13 · Accepted** (Krishna)
**Context:** Krishna saw Fit cut off values, most on chlorophyll. Two causes: chlorophyll's fitted ends were rounded to 2 significant digits to the *nearest* value (so the top could round down), and the 2nd–98th percentile (ADR-018) leaves up to 2 % of the water at each end beyond the colour bar.
**Decision:** The manifest `range` is the 1st–99th percentile over open sea (`layers.stats`). Every layer's Fit rounds outward: chlorophyll to 2 significant digits (`fitSignificant`: low end down, high end up); SST (0.5 °F floor/ceil) and sea height (symmetric ceil) already did.
**Consequences:** Up to 1 % at each end is beyond the colour bar, a little less contrast for the middle. Runs published before the change keep their 2nd–98th ranges in the manifest until pruned.

## ADR-035 — Live refresh: an open page follows new runs, keeping the view and a run picked on purpose
**2026-12-13 · Accepted** (Krishna)
**Context:** A page left open (a phone tab, a desktop window over a day of planning) kept showing the run it loaded: buoy readings, SST and passes went stale with no sign. A full reload would fix that but lose the zoom, an open readout and the run being examined.
**Decision:** The app re-fetches `manifest.json` (no-cache, ~a few KB) when the tab comes back into view and every 5 min while it's visible; hidden tabs don't poll. If `generated` changed: on the latest run, show the new latest; on an older run the user picked, stay on that run (found by its data hour `t`, since new runs push it down the list) and the status says "(newest: …)"; if that run was pruned, go to the latest. A run is identified by its `prefix` (includes the publish time), so a same-hour re-run counts as new data (`lib/refresh.ts` `followRun`). Redrawing reuses `show()`, which never moves the map and keeps the old picture until the new one is ready. Settings (layer, window, overlays, currents, colour range) are untouched; an open tap readout is redone in place at the same point; the status line flashes briefly. The stale-data banner is re-evaluated on each check (clears when data flows again). A failed check is logged and retried at the next one.
**Alternatives:** Reload the page (loses view/readout). A "New data — refresh" button the user must press (the reason for the feature is people who don't notice). Server push (no server; R2 + Pages are static).
**Consequences:** Colours may shift slightly at a refresh when a layer is on Fit (the new run's percentiles), as on a fresh load. A user reading an older run on purpose is never moved off it. Cost: one small manifest request per 5 min per visible tab.

## ADR-036 — ERDDAP redirects go through the host check; a host marked down stops retries
**2026-12-14 · Accepted**
**Context:** MUR was carried in 12 of 47 runs (2026-12-12 06Z – 12-14 06Z), each time after ~86–90 s. upwell's metadata (`/info/…`) answers itself, but its `griddap` requests (MUR, `ucsdHfrW6`, `erdMWchla1day`) answer 302 to the same URL on CoastWatch (checked 2026-12-14 06Z). httpx followed the redirect without our per-host check (ADR-023), so with CoastWatch already marked down by the SST group, the upwell "fallback" waited out a CoastWatch connect timeout on each of 3 attempts, plus 10 + 30 s of backoff.
**Decision:**
- `erddap._get` follows redirects itself (up to 5), and each hop goes through the host check: a redirect to a host that is down fails at once with `NoRetry`, and connection failures and 403s count against the host actually contacted.
- The failure that marks a host down raises `NoRetry`, because a retry would only be skipped.
**Alternatives:** Dropping upwell as a fallback (it still served MUR directly in 2 of those runs); shorter connect timeouts (CoastWatch is sometimes just slow).
**Consequences:** With CoastWatch down, MUR now gives up in 0.2 s when SST has already found CoastWatch down (the usual case in CI), and in ~56 s instead of ~86 s when MUR is the first group to try it (both measured locally 2026-12-14 06Z while CoastWatch was down). Currents' ERDDAP fallback gives up sooner the same way. upwell is an independent fallback only when it serves the data itself.

## ADR-037 — Faster first view: `latest.json` started early, grids in one round trip, MUR after SST, layers on `style.load`
**2026-12-14 · Accepted**
**Context:** On a slow phone link (1.6 Mbit/s, 150 ms, headless Chrome at 420×820) SST appeared ~7.6 s after navigation (1.3 s on a fast link). Requests waited on each other in a chain: bundle (310 KB) → `manifest.json` (2.27 MB raw / 84 KB brotli, 243 runs × ~11 KB) → `.grid.json` → `.grid.bin`. Then MUR (108 KB) shared the link with SST, and drawing waited for MapLibre's `load` event, which waits for the base map's tiles, sprite and label fonts (fonts arrived ~3 s after the SST grid).
**Decision:**
- Pipeline also writes `latest.json` = the manifest with only `runs[0]` (same `generated`; ~2 KB compressed), after `manifest.json`.
- An inline script in `index.html` starts `fetch(latest.json)` while the bundle downloads; `fetchFirstManifest` uses that response if its URL matches the data base (`?data=` included), else fetches it itself, and falls back to `manifest.json` if it fails or is missing. After the first layer is drawn, the app fetches `manifest.json` through the live-refresh path (ADR-035), which now also accepts a manifest with the same `generated` but more runs. Until then the run picker lists only the newest run.
- `fetchGrid` requests the header and the grid at the same time.
- MUR is fetched after SST is drawn and drawn in when it arrives, unless it's already cached (switching window or run: no flash).
- Our sources and layers are added on `style.load`, not `load`.
**Alternatives:** `<link rel="preload">` for the manifest (whether it's used depends on the fetch's cache mode matching; a script is explicit); trimming per-layer fields from the manifest (the app and `tunatemp health` read many of them); putting the grid header in the manifest (a pipeline/manifest change for one round trip that is now parallel anyway).
**Consequences:** Measured old vs new builds from the same local server with the live data behind a proxy (median of 5 runs each): SST drawn 7.57 → 3.56 s on the slow link, 1.30 → 0.46 s on a fast one; the full run list arrives at ~7 s on the slow link (was ~8 s). Same requests as before plus `latest.json`. On a slow link, SST now shows ~1–3 s before the base map's land, labels and depth lines, so for that moment the colours end at the data's own ragged coastline. The JS bundle (~1.8 s on the slow link, mostly MapLibre) is now the largest single wait; `land.geojson` (207 KB gzip, fetched by a MapLibre worker) is next.

## ADR-038 — HF radar: fetch a full mean window behind a late feed; fail when the feed is > 12 h stale
**2026-12-14 · Accepted**
**Context:** HFRNet stopped updating after 2026-12-13 06Z: NDBC THREDDS's newest hour stayed 06Z (`time_coverage_end` 05Z), CoastWatch/upwell and UCSD's `hfrnet-tds.ucsd.edu` didn't answer (checked 2026-12-14 06:40Z). The currents group fetched the 31 h before the run and kept reporting `ok`: the 1 h layer showed the 05Z hour as "the latest hour" for 25 h, and the 25 h mean, cut to the hours still inside the fetch, thinned (`hours_in_window` 25 → 18) until no cell had the 18 hours it needs (`features: 0` from the 19Z run on). The app drew no arrows and said nothing. The same thinning happened, briefly, every time the feed fell more than ~6 h behind (`features: 0` single runs on 12-05, 12-06, 12-07, 12-09).
**Decision:**
- Fetch `mean_hours + ceil(currents.max_age_h) + 1` hours (38), so the 25 h mean always gets its full window behind any newest hour the run accepts.
- `currents.max_age_h: 12` (normal lag 4–6 h): a newest full hour older than that raises `NoRetry("HF radar feed stalled: …")`. The group is then carried (≤ 6 h, `carry_forward_h.currents`) or missing, and the app's status shows the reason. `tunatemp health` labels it "feed stalled (newest N h old)".
**Alternatives:** Publishing stale arrows with an age warning in the app (the "latest hour" label would still mislead, and a day-old tidal mean is of little use for the day's planning); anchoring the fetch on the source's newest hour (one more request; the wider fixed window is simpler and only ~20 % more data).
**Consequences:** During an outage, currents show "not available" with the reason after 12 h (up to ~18 h with carry-forward), instead of empty or day-old arrows. Carry-forward judges by run age, not data age, so the first runs after a stall can still reuse a layer whose data was already up to 12 h old.

## ADR-039 — Trust boundaries: `?data=` on localhost only, data shown as text, tested deploys, pinned actions
**2026-12-15 · Accepted**
**Context:** An audit found that the public site accepted `?data=<any URL>` and put strings from that data into the tap readout as HTML, so a crafted link could run script on tunatemp.com. Also: `pages.yml` deployed web changes even when CI failed, and workflows used actions by tag, which can be moved, in a job that holds the R2, Earthdata and Copernicus credentials.
**Decision:**
- `?data=` works only when the page is on localhost (`web/src/lib/dataBase.ts`, repeated in `index.html`'s early request).
- The readout is built from text nodes; strings from data files never go through `innerHTML`.
- `pages.yml` runs typecheck, unit tests and the smoke test before uploading the site.
- Actions are pinned to commit hashes with the version in a comment; Dependabot opens weekly grouped PRs for actions, npm (`web`, `worker`) and uv.
**Alternatives:** An allow-list of data hosts (nothing on the public site needs one); deploying on `workflow_run` after CI (a pipeline failure would hold back web fixes, and the deploy would rebuild untested files).
**Consequences:** Viewing local pipeline output works as before. Web checks run twice on a web push (CI and deploy), and a flaky smoke test now blocks a deploy; re-run the job. Dependabot PRs need merging.

## ADR-040 — Content-Security-Policy, least-privilege deploy job, heartbeat for hourly runs
**2026-12-15 · Accepted**
**Context:** Follow-up hardening after ADR-039. An injection bug could still load any script or contact any host; the Pages build job, which runs npm packages, could also publish the site; nothing outside the app's 12 h banner noticed when hourly runs stopped.
**Decision:**
- The built page carries a `Content-Security-Policy` `<meta>` tag (`csp()` in `web/vite.config.ts`): scripts from our own files plus the inline script's hash, connections only to our site, `data.tunatemp.com` and `tiles.openfreemap.org`. The smoke test checks that injected script and other hosts are blocked.
- In `pages.yml`, only the `deploy` job has `pages: write` and `id-token: write`; the build job reads the repo. `configure-pages` is dropped: its outputs weren't used.
- `pipeline.yml` ends with a ping to `HEARTBEAT_URL` (repo secret, optional), sent only when the run published. The monitor alerts when pings stop.
**Alternatives:** Response headers through a Cloudflare proxy in front of Pages (also allows `frame-ancestors`, which a `<meta>` policy can't set; another moving part); having the Worker check `latest.json` (the Worker is one of the things that can stop).
**Consequences:** A new external host (base map, fonts, data) must be added to the policy or the browser blocks it. The policy isn't applied by `npm run dev`; the built app (`npm run preview`) can't load `?data=` from another host, so use the dev server for local pipeline output.

## ADR-041 — Copernicus daily layers: use the newest day that has data, not the newest day listed
**2026-12-15 · Accepted**
**Context:** CMEMS adds a new day to its daily datasets before filling it in. The pipeline took the last day listed, so chlorophyll was published all-empty with `status: ok`: for one run on 12-13 and 12-14, and from the 2026-12-15 16Z run on until this fix (the 12-14 day still had 0 of 8,466 cells at 2026-12-16 05Z). Altimetry failed on the same thing ("no valid cell over the region") and was carried, so the app blamed a failed download.
**Decision:** `layers.newest_filled_day`: the newest day with at least half the median count of valid cells, the rule HF radar hours already use (`currents.newest_full_hour`). A half-written day is skipped too. If no day has data the group fails and is carried as before. Days since observed count back from the day used.
**Consequences:** The app shows the previous day, with its date, until the new one is complete.

## ADR-042 — Don't download a daily product again until its next day is due
**2026-12-15 · Accepted**
**Context:** MUR, gap-free chlorophyll and altimetry change once a day but were downloaded every hour. CoastWatch and upwell were refusing or timing out (MUR carried in 32 of 72 runs), and each needless request was another chance to fail or be blacklisted.
**Decision:** A scheduled run keeps the previous run's layers (group status `reused`) until the next day's map is due: `run.daily.next_day_h` hours after 00Z of the day held, set just before the earliest arrival seen. It still downloads every `refresh_every_h` (6) hours for revisions, after a code change (`info.code`, the commit), when the previous run lacks the layer, and for groups named with `--layers`. `newest_filled_day` (ADR-041) now wants 90 % of the usual cells, since a half-written day would be kept for hours. The manifest marks layers missing once the files they reuse have expired.
**Consequences:** Replayed on 2026-12-04…16: about a third of the downloads, and never an older day than was available. A failed refresh no longer shows "this hour's download failed" when the day held is still the newest. Once a day is due, runs try every hour until it arrives.
