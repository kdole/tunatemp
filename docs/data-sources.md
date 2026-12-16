# Data sources

What the pipeline uses, how late it is, and the quirks that bite. The tests behind these facts are in
[archive/data-source-checks.md](archive/data-source-checks.md). Region: 36.2–40.35° N, 126.55–121.7° W.

## In use
| Group | Product | Servers, in order | Resolution | Delay |
|---|---|---|---|---|
| `sst` | GOES-18 ACSPO L3C v2.90, hourly | CoastWatch ERDDAP `goes_west` → PO.DAAC `G18-ABI-L3C-ACSPO-v2.90` | 0.02° | 3 h |
| `sst` | VIIRS ACSPO L3U, NOAA-20 `VIIRS_N20-STAR-L3U-v2.80`, NOAA-21 `N21-VIIRS-L3U-ACSPO-v2.80` | PO.DAAC | 0.02° | 1.3 h; passes at 08–13 and 18–23 UTC |
| `mur` | MUR v4.1 `jplMURSST41`, daily, gap-free | CoastWatch ERDDAP → upwell ERDDAP | 0.01°, heavily smoothed | day D at ~12–15Z on D+1 |
| `chl` | Copernicus `cmems_obs-oc_glo_bgc-plankton_nrt_l4-gapfree-multi-4km_P1D` (`CHL`, `flags`) | Copernicus Marine | 4 km | day D at ~14–16Z on D+1 |
| `chlpass` | PACE OCI L2 `PACE_OCI_L2_BGC_NRT` | OB.DAAC | ~1.2 km | 3 h; passes at 19–21 UTC |
| `currents` | HFRNet West Coast 6 km, hourly | NDBC THREDDS `hfradar_uswc_6km` → CoastWatch → upwell `ucsdHfrW6` | 6 km | 4–6 h |
| `ssh` | Copernicus `cmems_obs-sl_glo_phy-ssh_nrt_allsat-l4-duacs-0.125deg_P1D` (`sla`, `ugos`, `vgos`) | Copernicus Marine | 0.125° | day D at ~01–04Z the same day |
| `buoys` | NDBC `activestations.xml`, `data/5day2/<id>_5day.txt` | ndbc.noaa.gov | 11 buoys | 20–90 min |

Static, built once (ADR-027, ADR-028):
- **Depths:** ETOPO 2022 15″, ERDDAP `ETOPO_2022_v1_15s`. Smooths small pinnacles: Cordell Bank reads ~34 fm, its real top is shallower.
- **Names:** Marine Regions, looked up by name; Fanny Shoal from USGS. GEBCO's own service lacks several local banks.
- **Land:** OpenStreetMap coastline through Overpass.
- **Base map:** OpenFreeMap `positron`.

## Servers
**ERDDAP** (CoastWatch `coastwatch.pfeg.noaa.gov`, upwell `upwell.pfeg.noaa.gov`)
- Often refuses GitHub's runners: 403 "IP blacklist" (shared runner addresses, not our traffic), timeouts or 503. It works from home at the same moment.
- upwell redirects most data requests to CoastWatch, so it's rarely a real second source. It doesn't have `goes_west`.
- A dataset can vanish for minutes while it reloads (404 "Currently unknown datasetID"), on both servers at once.
- A time range snaps to the nearest steps, so always filter the returned times. The advertised newest time can be ahead of the data.
- Requests are IPv4 only: runners have no IPv6, and its errors hide the real one.

**NASA (PO.DAAC, OB.DAAC)** through `earthaccess`
- Use the username and password; tokens expire after 60 days. Catalogue searches need no login.
- Single granules can answer 403 while the rest download; those are skipped.

**Copernicus Marine**
- A new day is listed before it has data, sometimes for hours (ADR-041). Recent days are revised.
- Its metadata host can hang, so our timeouts are much shorter than the toolbox's.
- Daily chlorophyll goes back only ~3 weeks: `--at` runs for older dates need `--layers sst mur`.

**NDBC THREDDS**
- Its servers disagree by a few hours on the newest hour, and hours appear before all radar sites have reported (~750 vectors instead of ~2,500).
- HFRNet can stall everywhere at once, as on 2026-12-13.

**NDBC buoys**: wind and water every 10 min, waves every 30–60, so many rows are partial. A 404 means the station isn't reporting.

## SST notes
- Keep `quality_level` 5 and subtract `sses_bias`. The GOES file holds nothing below 5. VIIRS files are in kelvin.
- **GOES hides cold water.** Its mask rejects water colder than expected, which is the cold side of upwelling breaks; buoys agreed with VIIRS there. So the cold side often comes from a single VIIRS pass, and with GOES alone some breaks are missed. A break with GOES on one side and VIIRS on the other is normal and not an artefact.
- Summer marine layer: in July 2025 only 16 % of the sea was clear on a median day (August 53 %, September 81 %).
- Infrared reads the skin of the water: calm sunny afternoons read warm.
- MUR codes SF Bay as open sea; `region.exclude_water` removes it.

## Chlorophyll notes
- Values within ~5 km of shore are unreliable (murky water).
- PACE: `chlor_a` still has values under several bad-data flags, so apply the flag mask. Some passes only clip the region.

## Looked at and not used
| Product | Why not |
|---|---|
| NESDIS GOES `ABI-L2-SSTF` (AWS) | ~3 min delay, but takes summer stratus for water (ADR-025) |
| Metop-B/C AVHRR `AVHRRF_MB-STAR-L3U-v2.80`, `AVHRRF_MC-STAR-L3U-v2.80` | Leaks stratus edges. Filtered, it makes clear days fresher but adds no coverage |
| GOES-18 ACSPO L2P | Same 3 h delay as L3C |
| S-NPP products | Mission ended 2026-11-02 |
| MODIS-Aqua | Degraded, ending |
| Microwave SST | ~25 km, useless within ~50 km of shore |
| CoastWatch L3S-LEO, NOAA-20 and Sentinel-3 chlorophyll | Days to weeks late or broken; the chlorophyll sensors are already in the Copernicus map |
| VIIRS L2 chlorophyll (`VIIRSJ1_L2_OC_NRT`, `VIIRSJ2_L2_OC_NRT`) | Works, 8 h delay: a candidate for more "latest pass" sources |
| HF radar 2 km `ucsdHfrW2` | Covers 4 % of the region, nearshore only |
| SWOT altimetry | Not evaluated yet |

To re-check sources: `notebooks/phase0_sources.py` (ERDDAP), `phase0_auth_sources.py` (NASA, Copernicus), `phase0_latency.py`.
