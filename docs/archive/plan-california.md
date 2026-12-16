# Plan: expand coverage to all of California (deferred)

_Written 2026-12-05. Status: idea, not scheduled. Nothing here is decided yet: each choice below
becomes an ADR when the work starts._

## Goal
Cover the California coast from the Oregon border to the Mexican border (and possibly the
near-Mexico banks that San Diego boats fish), at least 100 nm offshore. Charts should be as
useful to someone looking at Pillar Point or San Diego as today's charts are for the current
region.

## Short answer from the cost check
The pipeline doesn't need speeding up first (checked 2026-12-05; details in `progress-2026-12.md`, Open questions):
- An all-California rectangle (about lon −127…−117, lat 32…42) has ~250k analysis cells, 5× today's 50k.
- Front and isotherm compute stays under 1 s (synthetic benchmark).
- Hourly runs stay at ~30 s, mostly waiting on the network.

The real problems are about relevance, not speed:
1. **Colour scale.** Fit mode uses one 1st–99th percentile range per run over the whole region
   (`layers.stats` → manifest `range` → `fittedRange` in `web/src/main.ts`). Over 10° of latitude
   that range covers both SoCal (often 62–70 °F in autumn) and NorCal (50s). Someone looking at
   the Farallones gets a range set mostly by water they can't see, so a 1 °F break barely
   changes colour. **This is the main thing to fix.**
2. **Empty ocean.** About half of the rectangle's sea cells are more than 100 nm from shore,
   mostly the open Pacific west of the Bight and off Baja (rough estimate: 70k of 134k within
   100 nm, 81k within 120 nm). They add download size, fronts and isotherms nobody uses, and
   they skew the run-wide statistics.
3. **Data that assumes one region**: one home port, landmarks, `exclude_water` polygons, static
   mask/land/depth files, and a fixed colour range tuned to NorCal.

## Work items

### 1. Colour scale fitted to the visible map (do this first, maybe before expanding)
- Web: in Fit mode, compute the 1st–99th percentile from the decoded value grid (`lib/valuegrid.ts`)
  over the cells **inside the current map view** (sea cells only, inside the area of interest),
  then round it with the layer's `fit`.
  - Recompute on `moveend` and when the run or window changes.
  - Subsample to ≤ ~50k cells so it takes milliseconds on a phone.
  - New pure function in `lib/scale.ts`, unit-tested on a synthetic grid.
- Keep the colour scale from jumping on every small pan:
  - Only change the range when it moves by more than ~0.5 °F, and/or round to whole °F (the
    existing `fit` rounding may already be enough).
  - The legend shows the range, so a change is visible.
  - Below some minimum number of clear cells in view (e.g. < 500, a cloudy view), fall back to
    the run-wide range.
- Keep "Reset" = fixed range (ADR-018), so a colour can still always mean the same temperature.
  Maybe add a **Lock** button that freezes the current fitted range while panning (e.g. to
  compare two areas).
- Manifest `range` stays, as the fallback and for the first paint before the grid is decoded.
- Worth doing even for today's region: the box already reaches ~200 nm off Point Sur.
- Alternative considered: per-port or per-subregion ranges in the manifest. Simpler for the app,
  but fitting to the view covers every case and needs no pipeline change.

### 2. Area of interest (AOI) mask: trim far-offshore cells
- Config: `region.aoi_nm: 120` = keep sea cells within this distance of the mainland coast
  (islands count as land for distance, so cells around the Channel Islands and banks stay in).
  Optionally `region.aoi_extra` polygons to keep specific far banks.
  - Check the distance against landmarks (Tanner/Cortes Banks, San Juan Seamount, Hidden Bank,
    the 371) before choosing it.
- Pipeline:
  - Build the mask once per bbox, like the MUR static mask (`grid.save_static_mask`): distance
    transform on the land mask, committed under `pipeline/static/`.
  - Apply it where `exclude_water` is applied today: stats, fronts, isotherms and published
    grids. Outside the AOI = empty.
  - Fronts and smoothing run on an AOI widened by a few cells (≥ 2.5σ), so fronts don't stop
    short of the edge; drop lines outside the AOI afterwards.
  - Grids stay rectangular; ERDDAP requests stay rectangular.
- Web: optional faint AOI outline so empty water reads as "not covered", not "cloudy". Taps
  there say "Outside the charted area".
- Expected: about half the sea cells, about half the per-run download (~1 MB instead of ~2 MB).

### 3. Region extent and fixed ranges
- Choose the bbox:
  - North: 42.0 (Oregon border) or a little past it.
  - South: 32.5 (border) or ~31.5 to include the Coronados, the 371 and Hidden Bank (Mexican
    waters, and a Mexican fishing permit needed). Open question.
  - West: covered by the AOI distance, so the rectangle can be generous.
- Re-derive the fixed SST range (`display.sst_range_f`, ADR-018) from MUR daily 2019–2025 over
  the new AOI. SoCal summer reaches the mid/upper 70s °F, so 48–70 will clip. The same check
  applies to `chl_range_mg_m3` and `ssh_range_cm`.
- Check the front threshold (`fronts.gradient_threshold_c_per_km`) on a few SoCal reference
  days; the Bight's breaks are often weaker than upwelling fronts up north.

### 4. Ports and default view
- `region.home_port` → `region.ports: [...]` (Crescent City, Eureka, Fort Bragg, Bodega Bay,
  Pillar Point, Monterey, Morro Bay, Santa Barbara, Ventura/Oxnard, Marina del Rey, Long Beach,
  Dana Point, Oceanside, San Diego).
  - Measure tool snaps to any port.
  - "My port" choice in localStorage.
- Start-up view: the last view (localStorage), else the chosen port's area at ~zoom 8, not the
  whole state. Combined with item 1, the first screen is fitted to local water.

### 5. Static map layers per bbox
- `grid.save_static_mask` for the new bbox; commit.
- Rebuild `web/public/land.geojson`:
  - `notebooks/build_land.py`, Overpass over a bigger area (may need to be split into tiles).
  - Check the inland-water rule on SoCal harbours: San Diego Bay, Mission Bay, Newport,
    LA/Long Beach behind the breakwater, Morro Bay, Humboldt Bay.
  - Add `exclude_water` polygons where the rule misses them (Humboldt Bay, San Diego Bay are
    likely).
- Rebuild `depth.geojson` (ETOPO 15″ over ~10°×10°; expect ~1 MB, ~250 KB gz) and check it
  draws smoothly on a phone. If not, thin the minor levels at low zoom.
- `landmarks.yaml`: SoCal banks, ridges, canyons and anglers' spots. Buoys are found from NDBC
  active stations inside the bbox, so they should appear on their own; check the label clutter.

### 6. Pipeline rollout
- **Warm the scene cache before switching over.** A new bbox changes the cache tag, so the first
  run fetches 72 h of GOES uncompressed from ERDDAP (≈ 5× today's ~78 s). That's close to
  `sst_timeout_s` (420 s), and big requests are where CoastWatch fails.
  - Option A: run `tunatemp run` locally with the new config once (fills `cache/scenes/` in R2).
  - Option B: raise `sst_timeout_s` for the first run.
- Do a local run first (`--out`, `tunatemp serve`) and check:
  - Run time per group.
  - Published sizes (target ≲ 1.5 MB per run with the AOI).
  - The phone at zoom 6–10 in NorCal and SoCal.
- Old runs in the manifest have the old bbox. The app must use each run's own grid header bbox
  (it should already; verify) or the history slider will draw old runs in the wrong place.
- R2: ~1–1.5 MB × 24 × 30 days ≈ 1 GB, inside the free tier.

## Order
1. Viewport-fitted colour scale (useful now; removes the main objection).
2. AOI mask (on today's region first: it already trims the far-offshore SW corner).
3. Bbox, fixed ranges, static layers, ports, rollout, all at once in one push.

## Open questions
- Southern edge: include the Mexican-water banks?
- AOI distance: 100, 120 or 150 nm?
- Should the fitted range follow the view by default, or only when the user turns on
  "Fit to view"? (Proposed: by default, with Lock.)
