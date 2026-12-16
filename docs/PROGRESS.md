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
- **Pipeline hardening (ADR-043).** Merged 2026-12-16 21:35Z: hourly runs from 22Z should install uv 0.13.12 and
  still finish in a few minutes without the package cache.

## Next
From the 2026-12-15 audit:
1. Something to show when the base map (OpenFreeMap) fails to load.
2. Split `web/src/main.ts` (~1,500 lines).
3. Smaller `manifest.json` (2.8 MB, 115 KB compressed, re-fetched by open pages).
4. Settings (Krishna): move the pipeline secrets to a GitHub environment limited to `main`; in
   Cloudflare, Always Use HTTPS for `data.tunatemp.com`, DNSSEC, and SPF/DMARC records that refuse all mail.
5. Settings to check (Krishna): GitHub secret scanning and push protection on, fork PRs need approval to
   run workflows; the R2 bucket's `r2.dev` address off and its token limited to `tunatemp-data`; 2FA on
   GitHub and Cloudflare. Once a year, replace the R2, Earthdata and Copernicus credentials.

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
- Personal only, or a possible product? A paid product can't stay on GitHub Pages (ADR-003).

## Credentials
| Credential | Expires |
|---|---|
| GitHub PAT `tunatemp-dispatch` (Worker secret `GITHUB_DISPATCH_TOKEN`; Actions read/write). **Hourly runs stop when it expires** | 2027-12-03 |
| GitHub PAT `tunatemp-cli` (local `gh`; Actions, Secrets and PRs read/write, Contents read, so it can't merge) | 2027-12-02 |
| Cloudflare R2 token `tunatemp-pipeline` (read/write, `tunatemp-data` only) | never |
| NASA Earthdata and Copernicus Marine logins | never |
| Wrangler login (local) | log in to deploy the Worker, log out after |
