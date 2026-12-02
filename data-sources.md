# Data sources

**Status key:** ✅ verified (ID/URL confirmed working for our bbox) · ⚠️ to verify in Phase 0 · ❌ rejected
Record measured latency (overpass → available) and quirks once observed.

General notes
- Prefer ERDDAP **griddap** subset requests: `https://<server>/erddap/griddap/<datasetID>.nc?<var>[(t0):(t1)][(lat0):(lat1)][(lon0):(lon1)]`.
  Check each dataset's latitude ordering and whether it uses 0–360 or −180–180 longitude (some have `_Lon0360` variants).
- Two CoastWatch ERDDAPs:
  - Central: `https://coastwatch.noaa.gov/erddap/`
  - West Coast Node (SWFSC ERD): `https://coastwatch.pfeg.noaa.gov/erddap/` — also mirrors IOOS HF radar and MUR.
- Python: `xarray` + `netCDF4`/`h5netcdf`; `erddapy` is optional.

---

## SST

| Layer | Product | Access | Res | Latency | Status |
|---|---|---|---|---|---|
| Hourly geostationary | GOES-18 ABI L2 SST (ACSPO), full disk hourly — product `ABI-L2-SSTF` | `s3://noaa-goes18/ABI-L2-SSTF/YYYY/DDD/HH/` (anonymous, us-east-1). Also on CoastWatch ERDDAP | ~2 km | ~1 h? | ⚠️ |
| Polar, sharpest | VIIRS ACSPO L3U per-pass, NPP / N20 / N21 | CoastWatch ERDDAP (search "ACSPO VIIRS L3U") or PO.DAAC | 0.02° (L3U), 750 m (L2P) | hours | ⚠️ |
| Polar, combined | ACSPO L3S-LEO (several satellites combined, separate day/night) | CoastWatch ERDDAP / PO.DAAC | 0.02° | ~0.5–1 day | ⚠️ |
| Gap-free background | MUR SST v4.1 (L4), dataset `jplMURSST41` | West Coast ERDDAP | 0.01° nominal (heavily smoothed in gaps) | ~1 day | ⚠️ |
| Alt. background | NOAA Geo-Polar Blended 5 km | CoastWatch ERDDAP | 0.05° | ~1 day | ⚠️ |

Notes
- Quality: keep `quality_level == 5` (ACSPO). The cloud mask is conservative near sharp fronts.
- Infrared measures the skin temperature: calm sunny afternoons read warm. Consider a day/night toggle, or favouring night-time passes for front detection.
- Microwave SST (AMSR2/GMI) ❌ — ~25 km, contaminated by land within ~50–75 km of shore.

## Chlorophyll

| Layer | Product / dataset ID | Server | Res | Latency | Status |
|---|---|---|---|---|---|
| Gap-filled NRT | `noaacwNPPN20VIIRSDINEOFDaily`-family NRT variant "Chlorophyll (Gap-filled DINEOF), NOAA S-NPP NOAA-20, VIIRS, Near Real-Time, Global 9km" (confirm exact ID) | coastwatch.noaa.gov | 9 km | ~1 day | ⚠️ |
| Gap-filled 2 km, multi-sensor | `noaacwNPPN20S3ASCIDINEOF2kmDaily` (VIIRS + Sentinel-3A OLCI, Science Quality) | coastwatch.noaa.gov | 2 km | **lags — "2018-recent"**; measure | ⚠️ |
| Gap-filled 9 km, multi-sensor | `noaacwNPPN20S3ASCIDINEOFDaily` | coastwatch.noaa.gov | 9 km | measure | ⚠️ |
| Observed, daily | `noaacwN20VIIRSchlaDaily` (NOAA-20 VIIRS NRT L3, 4 km) | coastwatch.noaa.gov | 4 km | ~1 day | ⚠️ |
| Observed, regional high-res | VIIRS NRT 750 m sector products (`noaacwNPPVIIRSchlaSector??Daily`; find the sector covering CA) | coastwatch.noaa.gov / pfeg | 750 m | ~1 day | ⚠️ |
| PACE OCI | `PACE_OCI_L3M_CHL_NRT` (L3 mapped, NRT) via `earthaccess` | NASA OB.DAAC (Earthdata login) | ~4 km L3m; L2 ~1 km | hours–1 day; calibration on fast (NRT) products is rough | ⚠️ |
| Sentinel-3 OLCI | 300 m | EUMETSAT / Copernicus Marine | 300 m | ~1 day | ⚠️ later |

Notes
- MODIS-Aqua ❌ (degraded since 2023, mission ending) — ADR-008.
- Display on a log scale (e.g. 0.05–10 mg/m³). Values within ~5 km of shore are unreliable (murky coastal water).
- Mark observed vs. gap-filled pixels clearly in the UI.

## Surface currents — HF radar

| Product | Access | Res | Cadence | Status |
|---|---|---|---|---|
| IOOS HFRNet US West Coast, 6 km / 2 km hourly totals (u, v) | West Coast ERDDAP (search "HFRadar US West Coast") or HFRNet THREDDS at hfrnet-tds.ucsd.edu | 6 km, 2 km | hourly | ⚠️ |

Notes: coverage gaps vary hour to hour; offer a 25-h average to remove the tides. Don't extrapolate outside the coverage.

## Altimetry (sea-surface height, eddies)

| Product | Access | Res | Latency | Status |
|---|---|---|---|---|
| CMEMS `SEALEVEL_GLO_PHY_L4_NRT_008_046` — sea-level anomaly (SLA), absolute dynamic topography (ADT), geostrophic currents | `copernicusmarine` Python toolbox (account) | 0.125° | ~1 day | ⚠️ |
| SWOT KaRIn L2/L3 swaths | PO.DAAC / AVISO | ~2 km in swath, sparse revisit | days | ⚠️ later, evaluate |

## Base map
Options to evaluate in Phase 2: ESRI World Ocean Base (raster, check terms), OpenFreeMap / Protomaps (vector), NOAA ENC charts. Record choice in DECISIONS.
