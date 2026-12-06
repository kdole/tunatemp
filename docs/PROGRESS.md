# Progress

_Last updated: 2026-12-05 (depth contours restyled, ADR-032)_

## Done
- Hourly scheduling (2026-12-04): GitHub's `schedule:` never fired in 14 h, so the Phase 6 Cloudflare Worker `tunatemp-dispatch` (cron `10 * * * *`) is deployed and starts `pipeline.yml` via `workflow_dispatch`; the GitHub schedule is removed (ADR-006).
- Data landscape surveyed; architecture chosen (Actions → R2 → GitHub Pages). See DECISIONS ADR-001…009.
- Domain registered: tunatemp.com.
- Planning docs seeded.
- GitHub repo `kdole/tunatemp` created (**public**) and connected.
- Repo organized: docs moved to `docs/`, README and `.gitignore` added.
- Plan review (2026-12-01). Corrections made:
  - GOES SST: the AWS `ABI-L2-SSTF` product is NESDIS (DQF flags), not ACSPO. Prefer ACSPO GOES-18 L3C (ADR-011).
  - Fronts are computed at the sources' native 0.02°, with σ in km. Gradients across composite seams (source/time changes) are suppressed. New seam test case.
  - Scalar layers ship as Web-Mercator-row value grids colored in the browser instead of raster PMTiles (ADR-010). This makes the adjustable color scale and offline caching simple.
  - Earthdata auth uses username/password (tokens expire after 60 days). Manifest `runs[]` is pruned to match the R2 lifecycle. Land mask added. CORS notes.
  - Phase 3 acceptance uses archived summer-2025 reference days, picked in Phase 0. Target: Phases 0–3 by ≈ July 2027.
- Decisions: ADR-010, ADR-011 accepted (and ADR-007 with them); ADR-005 superseded for scalar layers.
- Region confirmed: Point Sur → Punta Gorda, 100 nm offshore at the north end → `lat 36.2–40.35, lon -126.55 to -121.7`.
- `uv` installed locally (0.13.11).
- tunatemp.com registered with Cloudflare Registrar, so DNS is already on Cloudflare.

## In progress
- **Depth contours restyled (2026-12-05, ADR-032), not yet committed/deployed.** Like Krishna's reference screenshot (a fishing app): 15 levels (50, every 100 fm to 1000, every 250 to 2000), σ 0.5, solid near-black lines (minor from zoom 7); Depths and Isotherms toggles are exclusive. `depth.geojson` rebuilt (255 KB, 69 KB gz). Smoke checks the exclusivity; checked with live data at 400×860 (zoom 6, 7.9, 9.3) on SST and chlorophyll.
- **Map credits (2026-12-05, ADR-031).** Credits fold into (i) after 5 s or the first tap/pan/zoom (were covering the bottom of the map on phones); NOAA lines dropped (public domain); "Names: Marine Regions / GEBCO"; Copernicus Marine credit shown only while chlorophyll, sea height or altimetry currents are on. Smoke checks the credits on SST and chlorophyll; checked folding at 420×800.
- **Measure tool (2026-12-05, ADR-030). Deployed 2026-12-05 (4a8d2ac): CI + Pages ok, bundle on tunatemp.com has it.** Ruler button (top right) → two taps give "107 NM · 270° T", "Pillar Point → Cordell Bank", "Back 090° T"; course from the eastern end to the western end whatever the tap order; rhumb line (= the straight line drawn on the map), true course; ends draggable; snaps to the port, landmarks and buoys within 8 px; Esc or the button ends it. `web/src/lib/measure.ts` (+5 tests, web 38); smoke measures a horizontal line (270°/090°). Checked at 800×600 and 420×800 with live data (attribution collapses while measuring so it doesn't cover the card).
  - Open: magnetic course (needs WMM or a fixed variation), multi-leg routes, run time at a cruising speed — if wanted.
- **Live buoy readings (2026-12-05, ADR-029).** New group `buoys` (`layers.buoy_obs`, `tunatemp.buoys`, +5 tests, pipeline 134; wave period/direction filled from a row ≤ 1 h older when the newest wave row lacks them): NDBC 5-day file per station → `buoys` GeoJSON with the newest valid water temp (+24 h change), wind, waves, air; 0.4 s, 1 KB; carry-forward 3 h. Web: buoy labels "46026 64.4°" from zoom 7, tap lists the readings (`formatBuoyObs`, `buoyLabelTemp`, +2 tests, web 33); smoke fixture has a `buoys` layer. Checked with a local run (2026-12-06T00Z): 9/11 reporting, 7 with water temp; 46026 64.4 °F vs satellite 64.3 °F.
  - Pushed to main 2026-12-05. Confirmed: the 2026-12-06T02Z Actions run published `buoys` (status ok, 11 stations, 9 reporting, newest 01:40Z, 0.4 s).
  - Note: a stray `tunatemp serve` from an earlier session was holding port 8765 (pid 78961 on 2026-12-05); use `--port` or kill it.
- **Offshore landmarks + depth contours (2026-12-05, ADR-028). Deployed 2026-12-05 (bf9b31c): CI + Pages ok, both files served at tunatemp.com, live smoke passes.**
  - `pipeline/notebooks/build_landmarks.py` → `web/public/landmarks.geojson` (26 named features from `pipeline/static/landmarks.yaml` + 11 NDBC buoys) and `web/public/depth.geojson` (50/100/200/500/1000/1500/2000 fm from ETOPO 2022 15″, 89 KB). Numerics in `tunatemp.landmarks` (+9 tests, pipeline 129). Config `landmarks:` in config.yaml.
  - Web: "Depths" and "Landmarks" toggles (default on); dashed fathom lines above the colours, under isotherms/fronts; ▲ banks/seamounts (snapped to their shallowest point, "top ~34 fm"), italic canyon names, yellow buoy dots with IDs from zoom 8; tap adds the landmark line, buoys show "Buoy 46026 San Francisco" linked to the NDBC station page. `formatFathoms`, `formatLandmark` (+2 tests, web 31); smoke checks both files load.
  - Checked with live data at 1400×900 and 420×800 (screenshots): readable over SST, labels declutter at the region view, buoy and bank taps read right, toggles hide.
  - Next: Krishna adds own spots (`kind: spot` in landmarks.yaml, re-run the script). Live buoy readings: done (ADR-029).
  - 2026-12-05: dropped Farallon Escarpment and the separate Sur Ridge label; added anglers' "601" (36°59'N 122°51'W) and "451" (36°21'N 122°19'W, top of Sur Ridge, "Weenie Spot") from Coastside Fishing Club's waypoint list (`coastsidefishingclub.com/favorite-links/`, page gone after their reorganization; Wayback snapshot 2025-04-28). That list also has "601 South Rock 36.55.00 / 122.01.00" (off Santa Cruz, not added), the Fingers, Deep Reef, Sand Dab Hole, Soquel Hole, Three Trees, Mulligan Hill… if more are wanted. **"The Football"** (Bodega Bay tuna spot, "west of Fort Ross" per North Bay Fishing Charters reports) isn't on it and no source gives coordinates; no distinct knoll or hole there in ETOPO. Waiting for Krishna's coordinates.
- **Clean coastline (2026-12-05, ADR-027). Pushed to main 2026-12-05; check the first Actions run with filled grids.**
  - Problem: blocky ~1 km steps, gaps and spill-over where colour layers met the shore (MUR mask vs. the base map's OSM coast).
  - Pipeline: value grids fill empty land cells and sea cells ≤ 2 cells from land from the nearest clear sea cell ≤ 3 cells away (`grid.coast`, `extend_to_coast`, `coast_fill_cells`). The sea band came from Krishna's look at the first version: the sources drop the coastal pixel ~30 % of the time, which still left gaps. +3 tests.
  - Web: `web/public/land.geojson` (OSM land from Overpass via `pipeline/notebooks/build_land.py`, Overpass response cached in `pipeline/cache/`) drawn over the data and lines; lakes redrawn over it; taps on land read "Land". Smoke checks a land tap.
  - Inland water (second look: SST showed in Tomales Bay, Bolinas Lagoon): bays/lagoons behind a mouth < ~0.8 km are an `inland_water` feature painted as plain water over the data; taps there read "Bay or lagoon: not covered".
  - Checked with a local run (2026-12-05T19Z, sst + chl; MUR failed: ERDDAP unreachable) on the real base map at zooms ~8–12: no gaps, crisp shore, Farallones shown. Pitfalls found: mixed ring winding → fixed (RFC 7946); copying positron's `park` layer painted the marine sanctuaries over the sea → not copied.
  - `tunatemp serve <dir>` (`serve.py`, +2 tests, pipeline 120): serves a `run --out` folder with CORS + `Content-Encoding: gzip`, so the dev app shows local pipeline output (`?data=http://127.0.0.1:8765/`). Steps in CLAUDE.md.
  - Third look: a strip of SST along the spit side of Bolinas Lagoon and Bodega Harbor. The keep-within-0.4 km rule measured across the sandspits; now each cut-off piece is inland water as a whole if it reaches > 0.5 km from the ocean.
  - `exclude_water` (SF Bay) now starts at the Golden Gate Bridge, so Richardson Bay is excluded too (it showed data; too wide a mouth for the inland-water rule).
  - Re-checked (local run 2026-12-05T22Z, sst mur chl): coastal sea cells empty 0 % (SST) / 1 % (chl), was 29 % / 36 %; no gaps or blotches at zooms ~8–12; bays plain water.
  - Next: commit + deploy; look on a phone after the first Actions run with extended grids (older runs show the land clip with the old gaps).
- **Run health + SST status wording (2026-12-05).**
  - **Cache rebuild confirmed:** 03Z run on 3e030c8 (first with the SCENE_VERSION key): GOES 0 cached + 67 new, VIIRS 19 new; SST 60 s, run 84 s; all groups ok (currents back after 01Z–02Z carry-forward).
  - **`tunatemp health [--days N] [--manifest URL|file]`** (`health.py`, public manifest, no secrets): runs published, hours with no run, run time and publish delay, per group ok/carried/missing + median/max s + longest consecutive bad streak (how long outages last) + server that delivered, and errors grouped by short reason ("coastwatch: dataset unknown (reloading) | upwell: …"). +3 tests.
  - **SST status wording:** Krishna read "GOES-18 21 h … Newest 3:00 PM, 62% clear" as the 3 PM scene being 62% clear. It was 14.6 %; 62 % is the 24 h composite's coverage (per-scene check from the R2 cache: no scene that day > 18 % clear; GOES 4–8 AM PST 0.5–3 %). Pipeline now publishes `newest_source` + `newest_clear_frac` on SST entries; the status reads "24 h composite: 62% of the sea clear. Newest scene Fri, Dec 4, 3:00 PM (GOES-18, 15% clear). From GOES-18 21 hourly scenes, NOAA-20 4 passes, NOAA-21 3 passes." (`formatSstStatus`). Older runs show the line without the newest-scene detail. Tests: pipeline 101, web 30; smoke checks the wording.
  - **Deployed 2026-12-05 (99f8afb):** CI + Pages ok, live smoke passes. The new status detail appears from the 04Z run on (older runs show the line without it).
  - Noticed: HF radar "latest hour" was 17Z at the 23Z run (~6 h latency), the same as `carry_forward_h.currents`.
  - Open question: GOES hours near dawn are almost empty (0.5–3 % clear). Fog/stratus, or the quality filter at the day/night transition? Not checked.
- **Download reliability: fallbacks, scene cache, carry-forward (2026-12-04, ADR-024).** First two runs after ADR-023: 20Z blacklisted by CoastWatch (no GOES/MUR/currents, done in 71 s), 21Z HF radar 404 "Currently unknown datasetID" (44 s of useless retries). Across ~24 runs on 2026-12-04, CoastWatch cost data in ~10.
  - ERDDAP: MUR and HF radar try CoastWatch then **upwell.pfeg.noaa.gov** (same IDs, same freshness); unknown-dataset 404 isn't retried; range end at the advertised newest time → `(last)` (upwell quirk found while testing).
  - GOES-18: CoastWatch, else **PO.DAAC** `G18-ABI-L3C-ACSPO-v2.90` (identical values; 46 MB files, ≤ 24 per run).
  - **Scene cache** in R2 `cache/scenes/`: every GOES hour / VIIRS granule on the analysis grid; runs fetch only new ones. Local test: cold run SST 31–44 s, warm 3–4 s; 101 scenes ≈ 1 MB; grids and fronts byte-identical to a fresh run.
  - **Carry-forward**: a failed mur/chl/ssh (≤ 72 h) or currents (≤ 6 h) group reuses the newest earlier run's layers (same-hour re-runs included, which also fixes "a worse re-run replaces a better one"). App appends "from the … run; this hour's download failed".
  - Live checks: PO.DAAC fallback (3 h in 7 s, same clear pixels as CoastWatch); MUR + HF radar via upwell with CoastWatch unreachable. Tests: pipeline 92 (+16), web 28 (+1); smoke passes.
  - **Deployed (1caed08), first Actions runs:** 22Z cold: GOES 0 cached + 67 new (72 h asked, 69 settled), VIIRS 16 new, 102 scenes cached; SST group 78 s, run 102 s. 23Z warm: GOES 66 cached + 1 new (4 h asked: the newest ~3 h aren't published yet, so they're asked every run), VIIRS 16 cached + 2 new, 3 stored; SST group 14 s, run 32 s. All groups ok, no fallback or carry-forward needed yet. (The `pipeline-static` Actions cache warns "path does not exist" every run: expected, since the mask comes from `pipeline/static/` and the cache dir is only created for an uncommitted bbox.)
  - **Cache invalidation review (ADR-024 addendum):** the cache key now includes `cache.SCENE_VERSION`, which a checksum test ties to the readers' output (a reader change fails CI until it's bumped); the cache holds only scenes actually received (clear or cloudy), and GOES missing hours are asked again every run, one request per run of consecutive hours (a known gap at 2026-11-27 12Z cost ~1 s on the warm run). The key change means the next Actions run starts a fresh cache (one ~80 s SST download); the old tag ages out via pruning. Local check: cold 104 scenes, warm 0 downloads. Tests: pipeline 97.
  - **Carry-forward used live (2026-12-05 01Z, 02Z):** `ucsdHfrW6` was "Currently unknown" on CoastWatch **and** upwell at the same time (01Z also a CoastWatch 500 first, 51 s), so currents reused the 00Z layers as designed. upwell is not independent for HF radar dataset reloads: if such an outage outlasts `carry_forward_h.currents` (6 h), currents go missing.
- **Run review + reliability/diagnostics (2026-12-04, ADR-023).** Reviewed all 22 pipeline runs since 2026-12-03:
  - 18:10: **cancelled at the 20 min job timeout, nothing published** — Copernicus metadata host (`s3.waw3-1.cloudferro.com`) wouldn't accept connections; toolbox defaults made each attempt ~7 min.
  - 05:01, 05:10, 17:10: CoastWatch ERDDAP **IP blacklist** 403 → no GOES/MUR/currents (VIIRS-only SST, 28–55 % clear).
  - 06:10, 08:10: CoastWatch unreachable, logged misleadingly as `[Errno 101] Network is unreachable` (IPv6 noise) → same losses, 7 min of retries.
  - 13:10: one VIIRS granule 403 at PO.DAAC → all VIIRS dropped.
  - 10:10 (and ~19 UTC from home): `ucsdHfrW6` temporarily unknown to ERDDAP (dataset reload) → no currents.
  - The 17:10 scheduled run (blacklisted) **replaced** the good 17:00 manual run for hour 17Z: a re-run of an hour always wins, even if worse. Rare (manual runs only); not changed.
  - Fixed: group/run time limits; ERDDAP IPv4-only + fail-fast per host (403 or 3 connect failures) without retries; Copernicus timeouts 20 s × 2; VIIRS skips failed granules; every error logged with URL + cause; per-group summary table in the log and the Actions job summary; manifest run `info` (timings, status, Actions run link). +8 tests (76 total).
  - Deployed 2026-12-04 (41d6574). First run (manual, 19:23 UTC) was blacklisted by CoastWatch again: GOES skipped, MUR and currents skipped instantly, run took 40 s (was ~3 min). Its summary and `runs[].info` came through as designed. It **replaced** the better 19:10 entry for 19Z (which had GOES + MUR) — the re-run problem above, caused by me.
  - Full blacklist text ends: "If you are ready to avoid these problems, please email erd.data@noaa.gov to request to be taken off of the blacklist." Removal won't help for long because runner IPs are shared and change every run; fallbacks (Next 5) are the real fix. Blacklisted today: 4 of 17 runs.
  - **Where to look next time:** Actions run page → job summary table; or `manifest.json` → `runs[].info.ci_run` → log. `layers.<group>.error` holds the full error.
- **Phase 4 — Chlorophyll observed vs. filled (2026-12-04, ADR-022). Deployed 2026-12-04 (7460e38); first Actions run with it (19:23 UTC) published `chl_obs_age_d`.**
  - Finding: CMEMS gap-free is already multi-sensor (OLCI, VIIRS, MODIS; not PACE) and 50–84 % observed on clear days. PACE saw ≤ 25 %, added ≤ 3 % new cells, and reads 5–50 % higher, so it isn't merged. CMEMS latency is now ~D+1, like PACE.
  - Pipeline: `chl_interp` (0/1) → `chl_obs_age_d` (days since last observed, 7-day lookback, `chlorophyll.obs_lookback_days`; meta `filled_frac`, `unseen_frac`). The chl request now covers 7 + lookback days. +1 test (`test_days_since_observed`).
  - Web: on Chlorophyll, "Fill gaps" hatches filled cells (as for MUR) or, off, shows observed cells only; the status says which. Tap: "Chl 0.22 mg/m³ (observed Dec 3)" / "(gap-filled; last observed …)". Older runs' `chl_interp` still works. Tests: `markFilled`, `formatChlObs`; smoke checks the status, tap and Fill-gaps-off.
  - Real data (local run 2026-12-04T17Z, Dec 3 chl, 18 % filled): hatching readable at 420×800.
  - Consistency: chlorophyll is now masked to open sea like MUR (no lakes/SF Bay); overlay toggles that do nothing on the current layer are greyed (Fade old outside water temp, Fill gaps on sea height).
- **Phase 4 — Altimetry (2026-12-04, ADR-021), deployed 2026-12-04 (commit 4dd27ce).** First Actions run (17Z, manual) published `ssh_anom` + `ssh_currents` (911 arrows); live smoke passes (fit ±16 cm, tap "Sea height +6 cm vs. area average").
  - Pipeline: group `ssh` (`layers.altimetry`) → `ssh_anom` value grid (SLA − regional mean, 1 mm, ~37 KB) + `ssh_currents` geostrophic arrows (~900, ~7 KB). ~8 s per run. Runs by default.
  - Web: "Sea height" layer (cm, blue–white–red, Fit symmetric about 0, Reset ±15 cm); Currents selector gains "Altimetry (daily)"; tap shows "Sea height +5 cm vs. area average"; status gives the day and the area's offset vs. its long-term mean.
  - Tests: pipeline +2 (`test_altimetry.py` with a fake `copernicusmarine`: picks the day at/before the run, centres on 0, keeps the eddy, arrow direction/thinning; coarser thinning); web: `rdbu` ramp, `formatSigned`; smoke switches to Sea height (±9 fitted range, status, tap reads cm).
  - Real data (local run 2026-12-04T05Z): eddies line up with the geostrophic arrows; blocky 12 km edge along the coast (expected; see ADR-021).
- **Phase 4 — HF radar currents (2026-12-04, ADR-020), deployed 2026-12-04 (commit 6a0833b).** First Actions run (05Z, manual) published `currents_hfr_1h` (2,380 arrows) and `currents_hfr_25h` (2,279); live smoke passes (tap: "Current 0.2 kn toward SW"). Default Off confirmed by Krishna.
  - Pipeline: new group `currents` (`layers.hf_radar_currents`, numerics in `currents.py`) → `currents_hfr_1h` + `currents_hfr_25h` GeoJSON points from ERDDAP `ucsdHfrW6`. QC: speed cap, isolated cells, neighbour-median spikes (config `currents:`); ~0.3 % rejected per hour, all at coverage edges. 25 h mean needs ≥ 18 h per cell. ~2,300 arrows, ~20 KB each, ~5 s per run. Runs by default with the other groups.
  - Web: "Currents" selector in the overlay row (Off / 25 h mean / Latest hour; default Off, remembered), white arrows rotated to the flow and sized by speed, thinned by zoom; tap reads "Current 0.6 kn toward SSE (HF radar, 25 h mean)"; status line gives the newest hour or says it's missing.
  - Tests: pipeline +10 (`test_currents.py`: spike/fast/isolated/shear-line QC, tidal mean removes an M2 tide, min hours, thinning, direction); web +1 (`formatCurrent`); hermetic smoke now checks arrows load, the tap reads the current, and a missing currents layer is reported.
  - Checked against real data (local run 2026-12-04T05Z, 420×800 screenshot): readable at phone zoom over SST + MUR fill.
- **CoastWatch ERDDAP 403 to GitHub Actions (2026-12-04 05:01 and 05:10 UTC runs):** every request was refused, so those runs had no GOES-18 (the 24 h composite was VIIRS only, ~28 % clear) and no MUR (no gap fill). It worked from home at the same time, so the block was by IP. The 05:23 run got through cleanly (GOES 67 scenes, MUR ok), so it was transient or limited to some runner IPs. Hardening done (ADR-019): committed land mask, per-layer missing entries, app notes for missing overlays, 403 body + `Server` header logged. **Watch:** if 403s come back, read the logged body, then (a) Krishna emails erd.data@noaa.gov if it's a deliberate block, (b) MUR from `upwell.pfeg.noaa.gov`, (c) GOES-18 L3C from PO.DAAC (earthaccess, like VIIRS).
- **Phase 3 deployed (2026-12-03).** Commit 79e4332 + range fix. First Actions run (manual): 65 s total, GOES 31 s, VIIRS 33 granules in 12 s, 24 h composite 68 % clear, 5 fronts; live smoke passes (fronts drawn, tap names the sensor).
  - Pipeline `sst` group: every GOES-18 hour (ERDDAP) + every VIIRS N20/N21 L3U granule (PO.DAAC, whole-granule downloads, ADR-017) in 72 h → `composite.py` newest-clear per pixel for 24 h and 72 h → `sst_<W>h`, `_age`, `_source` grids (open sea only) + `fronts_<W>h` / `isotherms_<W>h` GeoJSON (gzip). Each source retries on its own; the group publishes if any source delivered (`source_errors` in the manifest otherwise).
  - Fronts: **gradient composite** (ADR-016) — per-scene gradients, newest usable per pixel, NMS + hysteresis + skeleton + tracing. Replaced the plan's seam suppression, which lost 18–29 % of clear pixels and real fronts along VIIRS cloud edges.
  - New `mur` group: `mur_bg` (MUR L4, open sea, 0.01 °C encoding, ~105 KB).
  - Web: 24 h / 72 h window, overlays (Temp breaks, Isotherms with whole-°F labels, Fill gaps = hatched muted MUR, Fade old = lighten pixels > 6 h old), tap shows sensor, MUR estimate where cloudy, and "Break here: 1.4 °F break, 0.5 °F/nm".
  - Tests: pipeline 51 (synthetic fronts, cloud holes, coastline, sensor-bias and day/night seams, older-pass fronts, moved fronts, tracing, isotherms, composite, vector publish); web 18 unit + hermetic smoke (now also checks a front is drawn and the tap names the sensor).
  - Acceptance tool: `uv run --env-file .env python notebooks/phase3_fronts.py --days reference_days.yaml` → `pipeline/out/phase3_<day>_24h.png` (composite + both front methods + seams + clearest single VIIRS/GOES scenes with their own fronts). My read of all six days: composite breaks match the single clear passes, no fronts along source/time seams or the 37.25° N granule gap, the cloudy day publishes what VIIRS saw and nothing invented. Krishna checked the plots 2026-12-03: looks good. **Phase 3 acceptance passed.**
  - SST colour range: Fit (each run's 2nd–98th percentile) by default, Reset = fixed 48–70 °F year-round, choice remembered (ADR-018). Seasonal-by-month was tried first and dropped the same day.
  - Timing: full `sst mur` run 35–110 s locally (72 h GOES from ERDDAP is most of it); VIIRS ~100 MB/run.

## Next
1. ~~Check the Worker starts a run every hour at :10~~ — confirmed 2026-12-04: every hour 10:10–16:10 UTC succeeded.
2. Krishna: look at tunatemp.com on a phone (breaks readable? isotherms useful? hatching/fade clear?).
3. Tuning backlog (Phase 3 follow-ups): cold-speckle filter for residual cloud at cloud edges (SW corner on 2025-08-17 makes short fronts); `polar_preference_h` (0 now — should VIIRS beat GOES within ~2 h?); day/night skin warming; compare against NOAA's `sst_front_position` from the GOES L3C file.
4. **Phase 4:** chlorophyll observed vs. filled is deployed (`chl_obs_age_d` published by the hourly runs, confirmed 2026-12-05). Krishna looks at Sea height (and altimetry arrows) and the chl hatching on a phone. Optional: chlorophyll fronts (log₁₀ gradient). Altimetry follow-ups: height contours instead of/around the blocky coastal fill; SWOT-enhanced product. Then altimetry (SLA minus regional mean / geostrophic currents, CMEMS), then chlorophyll observed vs. filled. Currents follow-ups: compare current edges with temp breaks on the reference days (needs `--at` archive runs; HFR on ERDDAP goes back to 2026-09 only per `actual_range`, so summer-2025 days may need another source); 2 km nearshore; particles. Phase 3 tuning (item 3) is better done later against the reference days.
5. Reliability (ADR-024 done; cache rebuild on the new key confirmed 2026-12-05 03Z). Around 2026-12-11 run `uv run tunatemp health --days 7` and check for how often each group is `missing` or `carried`, and whether upwell ever blacklists us too. If NOAA as a whole is unreachable, only GOES has a non-NOAA fallback; HF radar now comes from NDBC THREDDS first (ADR-026): confirmed on Actions 2026-12-05 05–16Z, every run `ndbc`, 2–4 s, newest hour 4–5 h behind (~1 h better than ERDDAP). **upwell now blacklists runners too** (07Z, 16Z; MUR carried, no visible loss; runs that hit timeouts take 130–210 s). Run timing: CoastWatch had GOES 02Z at 05:01:38Z (NASA 05:07); GOES and N20 reach NASA at :06–:07, N21 at :47; the :10 run catches hour T−3 every time, so keep :10. A proxy for ERDDAP (Cloudflare Worker pass-through first; or a fixed-IP VPS / home box over Tailscale; not a self-hosted runner on this public repo) only if that check shows blacklisting still losing data.
6. **SST latency/coverage options (2026-12-05):** (a) NESDIS `ABI-L2-SSTF` (AWS, ~3 min latency) **rejected** (ADR-025): fine in December, but on the summer reference days it reports marine stratus as SST (Jul 14: 92 % "clear" vs ACSPO 0 %). `notebooks/nesdis_goes_compare.py` + `out/nesdis_<day>.png`. (b) Metop-B/C AVHRR ACSPO L3U tested on the reference days (`notebooks/metop_compare.py`, data-sources.md §SST): raw, it leaks marine-layer edges (late-morning passes 1.5–3 °C colder than nearshore buoys; its "extra coverage" on cloudy days looks like cloud). With a filter (only pixels GOES/VIIRS saw in the last 24 h, not > 1 °C colder) it's clean (buoy RMSE 0.74 °C) and makes clear days fresher (≤ 3 h old share +9…+12 points on average, up to +60 at the runs after the morning passes), but adds no coverage. **Krishna 2026-12-05: not worth it for now** (neither NESDIS nor Metop); revisit only if midday freshness on clear days becomes a felt problem.
7. Housekeeping: confirm the `tunatemp-dispatch` PAT's exact expiry in GitHub settings (logged as ~2027-12-04); re-check whether NOAA-20 chlorophyll on CoastWatch is still stalled.

### Hand-off notes (2026-12-03)
- Re-running an hour **replaces that hour's whole manifest entry**, so `--layers mur` alone drops the SST layers for that hour. Re-run all groups (or `sst mur` for archive dates, since CMEMS chlorophyll NRT only keeps ~3 weeks).
- Local viewing: `tunatemp run --at … --out out/ref/x`, serve that folder with CORS (e.g. a 10-line `http.server` subclass adding `Access-Control-Allow-Origin: *`), open the app with `?data=http://127.0.0.1:<port>/`.
- Older runs in the manifest (Phase 1/2) have no `sst_72h`/fronts; the app says "not available in this run" — they age out in 30 days.
- ERDDAP snaps time-range ends to the nearest timestep: always filter returned times (data-sources.md).
- Accepted UI nits for later: on short screens the panel can cover a tap popup near the top of the map; the panel is taller now (overlay row).

## Open questions
- ~~Display range for SST color scale by season?~~ → Fit by default, Reset to a fixed 48–70 °F (ADR-018).
- Is NOAA-20 VIIRS chlorophyll on CoastWatch permanently stalled or a temporary outage? (Check again in a week.)
- Is this personal-only, or a possible product? (affects ADR-003)
- ~~Public or private repo?~~ → Public (unlimited free Actions minutes; Pages works without Pro). Everything committed, including docs, is visible.

## Setup checklist
- [x] GitHub repo `tunatemp` created
- [x] Cloudflare Worker `tunatemp-dispatch` deployed with `GITHUB_DISPATCH_TOKEN` (2026-12-04)
- [ ] `main` protected (optional for a single developer; at least block force-push)
- [x] Settings → Pages → Source: GitHub Actions
- [ ] Domain verified in GitHub (account Settings → Pages → Verified domains) — optional, guards against domain takeover
- [x] Custom domain `tunatemp.com` set on repo (site live 2026-12-03); confirm Enforce HTTPS is ticked
- [x] Zone on Cloudflare (registered via Cloudflare Registrar)
- [x] Pages DNS records (site live over HTTPS, Enforce HTTPS on)
- [x] R2 bucket `tunatemp-data` (WNAM) + `data.tunatemp.com` (min TLS 1.2) + CORS (tunatemp.com, localhost:5173/4173; GET/HEAD; Range) + lifecycle (`runs/` 30 d; multipart abort 1 d) — 2026-12-03
- [x] Earthdata + Copernicus Marine repo secrets added; local `pipeline/.env`
- [x] R2 repo secrets (`R2_ACCOUNT_ID`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`); keys tested: read/write/delete on `tunatemp-data` only

## Credentials expiry log
| Credential | Expires |
|---|---|
| NASA Earthdata login (username/password) | none |
| Copernicus Marine login | none |
| Cloudflare R2 API token `tunatemp-pipeline` (Object Read & Write, `tunatemp-data` only) | check in dashboard (created 2026-12-03) |
| GitHub fine-grained PAT `tunatemp-dispatch` (Worker secret `GITHUB_DISPATCH_TOKEN`; kdole/tunatemp: Actions RW only). If it expires, hourly runs stop | ~2027-12-04 (1 year from 2026-12-04; confirm in GitHub settings) |
| Wrangler OAuth login (local only, for `npm run deploy` / `wrangler secret put` in `worker/`) | logged out after deploy (2026-12-04); `npx wrangler login` when needed, `npx wrangler logout` after |
| GitHub fine-grained PAT `tunatemp-cli` (local `gh` only; kdole/tunatemp: Actions RW, Secrets RW, Contents R, PRs RW) | ~2027-12-03 (1 year from 2026-12-03) |
