# Data sources

**Status key:** ✅ verified (ID confirmed, bbox subset downloaded) · 🔎 listed in a catalogue, download not yet tested (needs credentials) · ⚠️ to verify · ❌ rejected / ended
**"Behind"** = how far the newest timestep lagged real time when checked (2026-12-02 ~05:30 UTC, one sample).
**Measured latency** (NASA-catalogued sources, granules over our bbox, 7 days to 2026-12-03; `notebooks/phase0_latency.py`; latency = catalogue insert time − observation end):

| Source | Median | p90 | Observation hours (UTC) over the bbox |
|---|---|---|---|
| VIIRS N20 L3U | 1.3 h | 2.3 h | 08–13 (night pass), 18–23 (day pass) |
| VIIRS N21 L3U | 1.3 h | 2.1 h | same, ~50 min apart from N20 |
| GOES-18 L3C (PO.DAAC) | 3.0 h | 3.0 h | every hour; ERDDAP `goes_west` matched (~3–3.5 h) |
| PACE L3M daily | 13.9 h after the day ends | 16.4 h | day D available ~14–17 UTC on D+1 |

ERDDAP and Copernicus Marine don't publish arrival times. Phase 1 runs log each source's newest timestamp, which gives those latencies over time.
Re-run the checks: `cd pipeline && uv run python notebooks/phase0_sources.py [dataset_id ...]` (ERDDAP) and `uv run --env-file .env python notebooks/phase0_auth_sources.py [nasa] [cmems]` (needs accounts; checked 2026-12-03 ~05 UTC).

General notes
- **ERDDAP snaps a time range's ends to the nearest timestep** (verified 2026-12-03): asking MUR for `…/2025-08-17T23:00Z` returned the 2025-08-18T09Z day. Always filter the returned times to the window you wanted (`sources/goes.py`, `layers.mur_background` do).
- Prefer ERDDAP **griddap** subset requests. `tunatemp.sources.erddap` reads each dataset's `/info/` metadata, so latitude direction and 0–360 longitude are handled automatically. Some −180..180 grids report a lon max slightly over 180 (e.g. 180.019), and the client allows for that.
- Two CoastWatch ERDDAPs:
  - Central: `https://coastwatch.noaa.gov/erddap/`. Gave intermittent **503s** on 2026-12-02 and is behind Drupal, so a bad request comes back as an HTML 404 page, not an ERDDAP error.
  - West Coast Node (SWFSC ERD): `https://coastwatch.pfeg.noaa.gov/erddap/`. Some of its `nesdis…`/`noaacw…` datasets are just **302 redirects** to the central server, so they fail the same way.
    - **Returned 403 Forbidden to GitHub Actions runners** for every request (`/info/goes_west`, `/info/jplMURSST41`) on 2026-12-04 05:01 and 05:10 UTC, while the same URL and User-Agent worked from a home connection. So the block is by IP (Azure ranges?) and not by User-Agent. Runs on 2026-12-03 14:26 and 20:57 were fine. `erddap.check` now logs the 403 body and `Server` header to show who blocked and why. `jplMURSST41` is also on `https://upwell.pfeg.noaa.gov/erddap/` (same office); `goes_west` is on no other ERDDAP found (checked coastwatch.noaa.gov, polarwatch, PacIOOS). Blacklisted again 2026-12-04 17Z, 19Z, 20Z.
    - **upwell.pfeg.noaa.gov/erddap** (fallback for MUR and HF radar since ADR-024): same dataset IDs `jplMURSST41` and `ucsdHfrW6`, same newest times as CoastWatch on 2026-12-04 21Z (MUR 2026-12-03T09Z, HF radar metadata 20Z). No `goes_west` (404). Quirk: upwell's `ucsdHfrW6` metadata said `time_coverage_end` 20Z while its axis held data only to ~17Z, so an explicit range end of 20Z was rejected ("greater than the axis maximum"); we send `(last)` when the end is at or after the advertised newest time. Verified live: MUR and HF radar (2,497 vectors at 17Z) via upwell with CoastWatch unreachable.
    - **The 403 is ERDDAP's IP blacklist** (17:10 UTC body: "Your IP address is on this ERDDAP's request blacklist. Did you often submit more than one request at a time? … identical requests … invalid requests?"). Our traffic is ~6 sequential requests per run, so it's most likely other users on shared GitHub runner IPs. Intermittent: ~3 of 15 runs on 2026-12-04. Also 2 runs (06:10, 08:10) couldn't connect at all.
    - CoastWatch has an AAAA record (2610:20:90a3:3bcc::15); GitHub runners have no IPv6, so httpx reported failed IPv4 connects as `[Errno 101] Network is unreachable`. ERDDAP requests are IPv4-only now (ADR-023).
    - **Dataset reloads:** `ucsdHfrW6` sometimes vanishes for minutes (500, then 404 "Currently unknown datasetID"; 2026-12-04 10Z and ~19Z). `ucsdHfrW6_Lon0360` is a view of it and vanishes too, so it's no fallback. Again 2026-12-04 21Z. We now fall back to upwell (above) and don't retry this 404 on the same host. Upstream: `sourceUrl` = `https://dods.ndbc.noaa.gov/thredds/dodsC/hfradar_uswc_6km` (OPeNDAP; answered 200 on 2026-12-04) — not used; `hfrnet-tds.ucsd.edu` timed out.
- PO.DAAC / OB.DAAC via `earthaccess` (Earthdata username/password; user tokens expire after 60 days). Catalogue lookups (CMR) need no login.
- Copernicus Marine via the `copernicusmarine` toolbox (`describe` works without an account; downloads need one). The toolbox first fetches metadata from `s3.waw3-1.cloudferro.com`; on 2026-12-04 ~18:10 UTC that host stopped accepting connections and, with the toolbox's default 60 s × 5 retries, each call hung ~7 min. We now set `COPERNICUSMARINE_HTTPS_TIMEOUT=20`, `_RETRIES=2` (ADR-023).
- PO.DAAC: a single VIIRS granule can answer 403 repeatedly (2026-12-04 13:10, `20261201182000-…VIIRS_N20…`) while the others download; such granules are skipped.
- **S-NPP end of mission: 2026-11-02.** Every S-NPP-based product (VIIRS NPP SST, NPP chlorophyll, NPP+N20 DINEOF) has stopped.

---

## SST

| Layer | Product | Access | Res | Behind | Status |
|---|---|---|---|---|---|
| Hourly geostationary (**primary**, ADR-011) | ACSPO GOES-18 ABI L3C v2.90 (`ABI_G18-STAR-L3C-v2.90`). Variables: `sea_surface_temperature`, `quality_level`, `sses_bias`, `sst_dtime`, `sst_gradient_magnitude`, `sst_front_position`. Archive from 2022-06-07 | West Coast ERDDAP `goes_west` (lat descending, lon −180..180). **Fallback** (ADR-024): PO.DAAC `G18-ABI-L3C-ACSPO-v2.90` via earthaccess — global 9000 × 18000 hourly files, ~46 MB each, lat descending, same variables; for 16–18Z on 2026-12-04 identical clear pixels to `goes_west` (max diff 2e-5 °C after `sses_bias`), same newest hour (18Z at 21:28Z). 3 files took 7 s from a home connection. On CoastWatch `goes_west`, `time_coverage_end` matched the time axis on 2026-12-04 23Z, but metadata can run ahead (upwell), so the pipeline never treats a missing hour as final. The axis has occasional gaps: 8 gaps, 13 missing hours, in the 90 days to 2026-12-04 (longest 6 h on 2026-10-20), none filled later | 0.02° | 3.5 h | ✅ |
| Hourly geostationary (fallback) | NESDIS GOES-R `ABI-L2-SSTF` (full disk, **not ACSPO**; `DQF` flags, 0 = good) | `s3://noaa-goes18/ABI-L2-SSTF/YYYY/DDD/HH/` (anonymous, us-east-1) | ~2 km at nadir | ? | ⚠️ |
| Polar, sharpest: NOAA-20 | ACSPO VIIRS L3U per-pass, 10-min granules: `VIIRS_N20-STAR-L3U-v2.80`. SST in **kelvin**; dims `lat` (descending), `lon`; same 0.02° grid as `goes_west` (208×243 over the bbox). Global 9000 × 18000 file, ~3 MB, chunks 1800 × 3600 (lazy remote read ~5 s/granule, so download whole: ADR-017). Archive covers summer 2025 (14–16 granules over the bbox per 72 h) | PO.DAAC (`earthaccess`, download whole granule then subset) | 0.02° | ~1.2 h globally; 7 granules over the bbox in 36 h | ✅ |
| Polar, sharpest: NOAA-21 | ACSPO VIIRS L3U per-pass: `N21-VIIRS-L3U-ACSPO-v2.80` (**different naming** from N20; same file layout) | PO.DAAC (`earthaccess`) | 0.02° | ~2 h globally; 8 granules over the bbox in 36 h | ✅ |
| Polar: S-NPP | `VIIRS_NPP-STAR-L3U-v2.80`: last granule 2026-11-02 | — | — | ended | ❌ |
| Polar, combined | ACSPO L3S-LEO daily NRT (`noaacwLEOACSPOSSTL3SnrtCDaily`) | West Coast ERDDAP → redirects to central, which returns 404 | 0.02° | ~4 days (newest 2026-11-28) | ❌ (broken + slow) |
| Gap-free background | MUR SST v4.1 (L4), `jplMURSST41` (lat ascending, lon −180..180; `analysed_sst` in **degree_C** on this ERDDAP; daily steps stamped 09:00Z). Pipeline layer `mur_bg` (Phase 3) | West Coast ERDDAP | 0.01° nominal (heavily smoothed in gaps) | 44 h | ✅ |
| Alt. background | NOAA Geo-Polar Blended Day+Night 5 km, `noaacwBLENDEDsstDNDaily` | Central ERDDAP (WC `nesdisBLENDEDsstDNDaily` redirects there) | 0.05° | 42 h | ✅ |

Notes
- Quality: keep `quality_level == 5` (ACSPO). The cloud mask is conservative near sharp fronts.
- **`sses_bias`**: ACSPO's per-pixel bias estimate. Subtracting it before compositing should shrink GOES↔VIIRS seams. Test this on the reference days.
- **`sst_front_position` / `sst_gradient_magnitude`** (GOES L3C): NOAA's own front detection. Use it as a baseline to compare our detector with in Phase 3.
- GOES-18 sample on 2026-12-02T02Z: 7% of the bbox clear (one hour, at night). That's typical for a single hour; it's why we composite. A 24 h latest-clear composite on 2026-12-03 reached 51%.
- `goes_west` stores SST **only** where `quality_level == 5`, so the quality variable needn't be downloaded from it.
- **Summer 2025 cloud** (GOES-18, share of open sea with ≥1 clear sample per UTC day, median by month): Jun 50%, **Jul 16%**, Aug 53%, Sep 81%, Oct 93%.
- **Late-summer offshore SST exceeds 19 °C (66 °F)**, so a single 52–66 °F display range saturates. MUR daily 2019–2025 over the region: min 46.6 °F, 0.04 % below 48 °F, 0.06 % above 70 °F; December 2026 runs ~5 °F warm offshore. See ADR-018.
- **Inland water:** MUR's `mask` codes lakes as 5 (open_sea + open_lake bits) but codes **SF Bay as 1 (open sea)** because it's connected to the ocean. `config.yaml` `region.exclude_water` removes SF Bay and the Delta from statistics and front detection (`tunatemp.geo.excluded_water`).
- Overpasses (check against data): VIIRS N20/N21 ascending ~13:30 local, descending ~01:30 local, ~50 min apart. Cron times should follow the measured arrival times, not a fixed 3 h step.
- Inter-sensor bias and day/night skin effects make **seams** in a per-pixel composite. Front detection must not treat them as breaks (ARCHITECTURE §Pipeline step 5).
- Infrared measures the skin temperature: calm sunny afternoons read warm. Consider a day/night toggle, or favouring night-time passes for front detection.
- Microwave SST (AMSR2/GMI) ❌ — ~25 km, contaminated by land within ~50–75 km of shore.

## Chlorophyll

| Layer | Product / dataset ID | Access | Res | Behind | Status |
|---|---|---|---|---|---|
| Gap-filled daily (**primary**, ADR-012; NRT keeps only ~3 weeks, so archived reference-day runs can't get chlorophyll — use `--layers sst mur`) | CMEMS `OCEANCOLOUR_GLO_BGC_L4_NRT_009_102`, dataset `cmems_obs-oc_glo_bgc-plankton_nrt_l4-gapfree-multi-4km_P1D`, variable `CHL` (+ `CHL_uncertainty`, `flags`: bit 1 = LAND, bit 2 = INTERPOLATED, so observed vs. filled comes for free) | `copernicusmarine.open_dataset` (lazy, bbox subset) | 4 km (0.0417°), 99×116 over the bbox | day D by ~D+1 afternoon (2026-12-04 17 UTC had 12-03; measured ~D+2 05 UTC on 2026-12-02) | ✅ |
| Observed: PACE OCI | `PACE_OCI_L3M_BGC_NRT`, daily 4 km granule `PACE_OCI.YYYYMMDD.L3m.DAY.BGC.V3_2.4km.NRT.nc`, var `chlor_a` (chlor_a is in the BGC suite; there's no `…_L3M_CHL_NRT`). Global file, read lazily with `earthaccess.open` + h5netcdf. L2 swaths: `PACE_OCI_L2_BGC_NRT` | OB.DAAC via `earthaccess` | L3M 4 km; L2 ~1 km | day D available ~14–17 UTC on D+1 (measured) | ✅ L3M (6.5% clear on 2026-12-01); L2 🔎 |
| Observed: Sentinel-3A / 3B OLCI | `noaacwS3AOLCIchlaDaily`, `noaacwS3BOLCIchlaDaily` (lat descending; has an `altitude` dim) | Central ERDDAP | 4 km | 65 h | ✅ (0–0.4% clear on the sample day) |
| Observed: NOAA-20 VIIRS | `noaacwN20VIIRSchlaDaily` (WC mirror `nesdisVHNnoaa20chlaDaily` redirects to central) | Central ERDDAP | 4 km (0.0375°) | **15 days** (newest 2026-11-17; stalled?) | ⚠️ watch |
| Gap-filled DINEOF NRT (S-NPP + N20) | `noaacwNPPN20VIIRSDINEOFDaily` | Central ERDDAP | 9 km | ended 2026-11-03 (S-NPP) | ❌ |
| Gap-filled DINEOF, science quality | `noaacwNPPN20VIIRSSCIDINEOFDaily` | Central ERDDAP | 9 km | "2018-recent", lags | ❌ for NRT; possible archive for reference days |
| VIIRS 750 m sectors | `noaacwNPPVIIRSchlaSector??Daily`: S-NPP only | — | — | ended 2026-11-02 | ❌ |
| OLCI 300 m | CMEMS `cmems_obs-oc_glo_bgc-plankton_nrt_l4-olci-300m_P1M` is **monthly**; a daily 300 m product is still to find | Copernicus Marine / EUMETSAT | 300 m | — | ⚠️ later |

Notes
- MODIS-Aqua ❌ (degraded since 2023, mission ending) — ADR-008.
- Display on a log scale (e.g. 0.05–10 mg/m³). Values within ~5 km of shore are unreliable (murky coastal water).
- Observed vs. gap-filled (ADR-022): CMEMS `flags` bit 2 (INTERPOLATED) is reliable per day. Pipeline layer `chl_obs_age_d` = days since each cell was last observed (7-day lookback).
- CMEMS gap-free attributes (2026-12-04): `sensor_name` MODISA, VIIRSN, OLCIa, VIIRSJ1, OLCIb — **no PACE**. Observed share 2026-11-24…12-03: 3, 67, 63, 49, 37, 22, 0.3, 76, 84, 82 %.
- PACE L3M vs. CMEMS on the same days: PACE clear 0–25 % of the region; PACE-clear-but-CMEMS-filled cells 0–283/day; median log10(PACE/CMEMS) where both observed +0.02…+0.18 (MAD 0.03–0.07), varying day to day. So PACE adds little coverage and a bias seam.

## Surface currents — HF radar

| Product | Access | Res | Behind | Status |
|---|---|---|---|---|
| IOOS HFRNet US West Coast hourly totals (`water_u`, `water_v`), `ucsdHfrW6` | West Coast ERDDAP (lat ascending) | 6 km | 5.5 h | ✅ 41% of bbox covered |
| Same, `ucsdHfrW2` | West Coast ERDDAP | 2 km | 3.5 h | ✅ 4% of bbox (nearshore only) |
| Also `ucsdHfrW1`, `ucsdHfrW500` | West Coast ERDDAP | 1 km, 500 m | — | ⚠️ nearshore only, probably not useful offshore |

Notes: coverage gaps vary hour to hour; offer a 25-h average to remove the tides. Don't extrapolate outside the coverage. The 2026-12-03 sample had a few implausibly fast vectors near Pt Arena, so a QC filter is needed (speed cap / neighbour consistency).

Pipeline (Phase 4, ADR-020): group `currents` → `currents_hfr_1h`, `currents_hfr_25h` from `ucsdHfrW6`. Verified 2026-12-04 ~05 UTC: newest hour 00Z (≈5 h behind); 78 × 79 cells over the bbox (lat ascending, lon −180..180, ~0.0617° lon spacing), variables also include `DOPx`, `DOPy`, `hdop`, `number_of_sites`, `number_of_radials`. ~2,200–2,700 valid cells per hour; speed 50/90/99/99.9th pct 0.17/0.31/0.49/0.76 m/s, max 1.0. 1,745 cells had all 27 h, 3,274 never had data. QC (> 1.5 m/s, < 2 neighbours, > 0.4 m/s from neighbour median) dropped 0–0.7 % per hour. `water_u`/`water_v` in m s-1.

## Altimetry (sea-surface height, eddies)

| Product | Access | Res | Behind | Status |
|---|---|---|---|---|
| CMEMS `SEALEVEL_GLO_PHY_L4_NRT_008_046`, dataset `cmems_obs-sl_glo_phy-ssh_nrt_allsat-l4-duacs-0.125deg_P1D`: `adt`, `sla`, `ugos`/`vgos` (geostrophic currents), errors | `copernicusmarine.open_dataset` | 0.125° (33×38 over the bbox) | includes today's date (recent days get revised) | ✅ |
| _Display note_ | SLA was positive (+0.15–0.2 m) over the whole bbox on 2026-12-03 (seasonal steric height). To show eddies, display SLA minus its regional mean, or ADT with contours. | | | |
| _Pipeline (Phase 4, ADR-021)_ | Group `ssh` → `ssh_anom` (SLA − regional mean) + `ssh_currents` (`ugos`/`vgos` arrows). Verified 2026-12-04 ~05 UTC: archive 2024-07-01 → 2026-12-04 (daily, stamped 00Z; the day of the run is already there), lat ascending, ~24 % of bbox cells NaN (land + coastal strip). Regional mean SLA +22.2 cm; anomaly 2nd–98th pct −12…+16 cm; geostrophic speed up to ~0.32 m/s; 911 arrows. Also has `adt`, `err_sla`, `ugosa`/`vgosa`, `flag_ice`. | | | |
| CMEMS demo L4 with SWOT, `cmems_obs-sl_glo_phy-ssh_nrt_demo-allsat-swos-l4-duacs-0.125deg_P1D-i` | `copernicusmarine` | 0.125° | ~3 days | ⚠️ later, compare with the standard product |
| SWOT KaRIn L2/L3 swaths | PO.DAAC / AVISO | ~2 km in swath, sparse revisit | days | ⚠️ later, evaluate |

## Base map
OpenFreeMap `positron` (`https://tiles.openfreemap.org/styles/positron`), free, no key (ADR-015). Fallback: a self-hosted Protomaps extract on R2.
