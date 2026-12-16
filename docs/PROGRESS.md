# Progress

_Last updated: 2026-12-16. Keep this short: delete finished items, and put lasting facts in the other docs._

## State
The map planned for the 2027 central-California albacore season (≈ July 2027) is live: temperature
composite and breaks, chlorophyll, altimetry, currents, depths and landmarks, buoys, measure tool.
Runs are hourly; `tunatemp health` shows how they went. An uptime monitor alerts when runs stop.

## Watch
- **Daily-product reuse (ADR-042, pushed 2026-12-15).** In `tunatemp health`, `mur`, `chl` and `ssh`
  should be mostly `reused`, with far fewer MUR failures, and each new day should still appear on time
  (MUR ~12–15Z, chlorophyll ~14–16Z, altimetry ~01–04Z).

## Next
From the 2026-12-15 audit:
1. Something to show when the base map (OpenFreeMap) fails to load.
2. Split `web/src/main.ts` (~1,500 lines).
3. Smaller `manifest.json` (2.8 MB, 115 KB compressed, re-fetched by open pages).

Tuning, best done on the summer reference days (`pipeline/reference_days.yaml`):
- Cold speckle at cloud edges still makes a few short fronts (SW corner on 2025-08-17).
- `polar_preference_h` is 0: should a VIIRS pass beat a GOES hour ≤ 2 h newer?
- Compare our breaks with NOAA's own `sst_front_position` in the GOES file.

Ideas, if wanted:
- On the water: offline use, GPS distance and bearing from port, waypoints with GPX export, a bright-sun mode.
- Measure tool: magnetic course, several legs, run time at cruising speed.
- Chlorophyll fronts; VIIRS chlorophyll passes; sea-height contours; SWOT altimetry; 2 km nearshore currents.
- All of California: [plan](archive/plan-california.md). Its first step, fitting colours to the visible map, would help today's region too.

## Open questions (Krishna)
- "The Football" is at 38°26.4'N 123°34.1'W, from your "21 NM west of Jenner" and a low hump in ETOPO: confirm against a chartplotter. Other own spots go in `pipeline/static/landmarks.yaml`.
- Personal only, or a possible product? A paid product can't stay on GitHub Pages (ADR-003).

## Credentials
| Credential | Expires |
|---|---|
| GitHub PAT `tunatemp-dispatch` (Worker secret `GITHUB_DISPATCH_TOKEN`; Actions read/write). **Hourly runs stop when it expires** | ~2027-12-04 (check the exact date in GitHub settings) |
| GitHub PAT `tunatemp-cli` (local `gh`; Actions, Secrets and PRs read/write, Contents read, so it can't merge) | ~2027-12-03 |
| Cloudflare R2 token `tunatemp-pipeline` (read/write, `tunatemp-data` only) | never |
| NASA Earthdata and Copernicus Marine logins | never |
| Wrangler login (local) | log in to deploy the Worker, log out after |
