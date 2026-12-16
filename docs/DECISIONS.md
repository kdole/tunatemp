# Decisions

What was decided and why, in short. Code comments refer to these numbers, so never renumber.
New decisions go at the end: a few sentences with the reason and anything tried and rejected. If a
decision changes, edit or mark the old entry. The full texts of 001–042, with measurements and
alternatives, are in [archive/decisions-full.md](archive/decisions-full.md).

## Hosting and scheduling
- **ADR-001 · Pipeline on GitHub Actions.** Free for a public repo, a full VM, no packaging.
- **ADR-002 · Data on Cloudflare R2** at data.tunatemp.com. No egress fees; rasters stay out of git.
- **ADR-003 · App on GitHub Pages.** Its terms don't allow a commercial service: if TunaTemp ever charges, move the same build to Cloudflare Pages.
- **ADR-004 · DNS on Cloudflare**, needed for the R2 domain.
- **ADR-006 · A Cloudflare Worker starts the runs.** GitHub's own schedule never fired, and it stops after 60 days without commits.
- **ADR-014 · Hourly, at :10.** GOES hours arrive every hour, VIIRS passes ~1.3 h after the overpass.
- **ADR-043 · Less trust in the job that holds the secrets.** It uses the uv version bundled with the pinned setup-uv action, checksum required, and no package cache, because CI jobs can write to it. Dependabot waits 7 days, except for security fixes. The ERDDAP, NDBC and buoy requests only go to `https://*.noaa.gov`, redirects included. Published errors lose their URL queries (a download redirect can be a signed URL), except NOAA's. `--at` refuses future hours, which would hide the real runs.
- **ADR-040 · Hardening.** Content security policy on the built page, only the deploy job can publish Pages, and a heartbeat after each run, because nothing else noticed when runs stopped. The policy isn't applied by `npm run dev`.
- **ADR-039 · Trust boundaries.** `?data=` works on localhost only and data is shown as text, never HTML: a crafted link could run script on the site. Deploys run the web tests first. Actions are pinned to commits; Dependabot updates them.

## Data sources
- **ADR-008 · Use processed products**, not raw swaths. No MODIS-Aqua (degraded, ending).
- **ADR-011 · GOES-18 SST from ACSPO L3C**: same family and quality flags as VIIRS, so smaller joins.
- **ADR-025 · Not NESDIS `ABI-L2-SSTF`**, though it's 3 h fresher: on summer days it reports marine stratus as water. Fresh but false is worse than older and true. Metop AVHRR was tested too and not adopted: clear days would be fresher, but it also leaks stratus edges.
- **ADR-012 · Daily chlorophyll from Copernicus** (gap-free, 4 km). CoastWatch's version ended with S-NPP.
- **ADR-022 · Mark filled chlorophyll from Copernicus's own flags; don't merge PACE**, which adds ≤ 3 % more cells and reads 5–50 % higher, so merging draws false edges.
- **ADR-033 · "Latest pass" chlorophyll is one PACE overpass alone**, observed pixels only. It shows the same afternoon what the daily map shows 1–2 days later. Not a multi-day composite: patches drift, and the joins would look like colour edges.
- **ADR-041 · Use the newest Copernicus day that has data.** Days are listed before they are filled in, and an empty map was published as ok.
- **ADR-020 · HF radar currents as arrows**, 6 km: newest hour and 25 h mean (removes most of the tide). Bad vectors are filtered; gaps aren't filled.
- **ADR-026 · HF radar from NDBC first**, then the ERDDAPs, which both lose the dataset while reloading it. NDBC publishes hours before all sites report, so "latest" is the newest nearly full hour.
- **ADR-038 · HF radar older than 12 h counts as failed**, so the app says why instead of showing old or no arrows. 38 h are fetched so the 25 h mean is always complete.
- **ADR-021 · Altimetry as height minus the area's average**, because the whole region can sit ~20 cm high (December 2026) and would be one colour. Arrows use the absolute geostrophic current.
- **ADR-029 · Buoy readings from NDBC's 5-day files.** The all-stations file holds one row per buoy, often without water temperature.

## Pipeline
- **ADR-009 · Metric inside, °F, knots and feet only in the app.**
- **ADR-010 · Publish values, colour them in the browser** (int16 grids, Web Mercator rows). Adjustable colours and tap-to-read from one small file, no tiling. Replaced **ADR-005** (PMTiles) and took in **ADR-007** (value grids beside tiles). Rethink past ~2000×2000 cells.
- **ADR-013 · "Notebooks" are plain `# %%` scripts.** No `.ipynb` in git.
- **ADR-016 · Find fronts per scene, then combine the gradients.** Detecting on the composite with joins suppressed lost 18–29 % of clear pixels and some real fronts, because cloud masks often end along a front.
- **ADR-017 · Download whole VIIRS granules**; remote subsetting was slower. Each is now downloaded once (ADR-024).
- **ADR-019 · The land mask is committed** (a small exception to "no rasters"), so runs don't need ERDDAP for it. Each layer of a failed group is marked missing, so the app can say so.
- **ADR-023 · Time limits, and give up early on a dead server.** A hung Copernicus call once used up the whole job and nothing was published.
- **ADR-024 · Fallback servers, scene cache, carry-forward.** SST scenes are cached in R2 on the analysis grid, so an outage costs only its own hours. Bump `cache.SCENE_VERSION` when a reader's output changes (a test checks). Failed non-SST groups use the previous layers within `carry_forward_h`.
- **ADR-036 · ERDDAP redirects go through the dead-server check.** upwell forwards data requests to CoastWatch, so its "fallback" cost ~90 s when CoastWatch was down.
- **ADR-042 · Don't download a daily product again until its next day is due.** MUR, chlorophyll and altimetry were fetched hourly, and NOAA's servers refused many of those requests. Runs keep the previous layers until `run.daily.next_day_h` after the day held, with a refresh every 6 h, after any new commit, and for groups named with `--layers`. Replayed on 12 days: a third of the downloads, never an older day than was available.

## App
- **ADR-015 · Base map: OpenFreeMap positron.** Free, no key, pale. If it fails for good, host a Protomaps extract on R2.
- **ADR-018, ADR-034 · Colours fit each run by default** (1st–99th percentile, rounded outward). Reset gives a fixed 48–70 °F, where a colour always means the same temperature. Seasonal ranges were tried and dropped.
- **ADR-027 · Clean coast.** Data is extended ~3 cells onto land and OpenStreetMap land is drawn over it, because the 1 km mask and the base map's coast disagree. Bays behind narrow mouths show plain water; add wider ones to `exclude_water`.
- **ADR-028, ADR-032 · Depths and landmarks are static files**, rebuilt by hand with `build_landmarks.py`. Contours every 100 fm in solid dark lines, like a fishing chart. Depths and isotherms can't be on together.
- **ADR-030 · Measure tool: rhumb line, true course, always read from the eastern end**, because port is east of the fishing. A straight line on this map is a rhumb line.
- **ADR-031 · Only the credits that licences require**, folded after 5 s or the first touch, as OpenStreetMap's guidelines allow. Check the licence of any new source.
- **ADR-035 · Open pages follow new runs** in place. Someone looking at an older run is never moved off it.
- **ADR-037 · Fast first view.** `latest.json` is requested before the app's code loads, MUR comes after SST, and layers don't wait for the base map. SST appears in half the time on a slow phone link.
