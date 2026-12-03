# Progress

_Last updated: 2026-12-03 (Phase 2)_

## Done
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
- **Phase 2 built (2026-12-03)** — tunatemp.com shows live data:
  - Loads `manifest.json` from data.tunatemp.com (`?data=<url>` overrides, e.g. a local `tunatemp run --out` folder served over HTTP).
  - Layers: water temp (`sst_24h`, turbo, °F) / chlorophyll (`chl_gapfilled`, viridis, log) / off. Run picker (◀ select ▶). Colour range inputs + Fit (this run's 2–98 %) + Reset; saved in localStorage.
  - Tap → position (deg + decimal minutes), °F (°C), when the pixel was seen, chlorophyll (+ "gap-filled").
  - Banner if the manifest is > 12 h old. Panel collapses on phones. Geolocate button.
  - Tests: vitest unit tests (decode, Mercator cell lookup, colours, formatting); smoke test now serves a synthetic manifest + grids, taps the map and checks the readout. `npm run smoke -- --live --screenshot x.png` checks against real data.
  - Base map decision: ADR-015 (OpenFreeMap positron).
- **Phase 1 built (2026-12-03)**: `tunatemp run` publishes `sst_24h`, `sst_24h_age`, `chl_gapfilled`, `chl_interp` + `manifest.json` to R2; `pipeline.yml` hourly at :10. Manual Actions run OK (25 s). **First scheduled run not yet seen** (new GitHub schedules can take a while to start).
- Phase 0 complete: sources verified (data-sources.md), latency → ADR-014 hourly, reference days in `pipeline/reference_days.yaml`.

## Next
1. Confirm scheduled pipeline runs fire hourly (Actions tab). If GitHub's cron stays unreliable, pull the Worker trigger (ADR-006) forward from Phase 6.
2. Krishna: try it on a phone at sea-level use: is the panel too big? are °F ranges/age wording right?
3. Phase 3 — compositing + temperature breaks: add VIIRS N20/N21 passes into `sst_24h`, 72 h window, seam-aware fronts (GeoJSON), isotherms; acceptance on `reference_days.yaml`.

### Hand-off notes for Phase 3 (written at the end of the 2026-12-01…03 session)
- Starting points: `layers.sst_goes` + `layers.latest_clear` (Phase 1 GOES-only composite, keep the layer names so the web app needs no change); VIIRS download/subset code in `notebooks/phase0_plots.py::viirs_best_pass` (earthaccess, kelvin, lat descending); seam/age ideas and the gradient helper in `notebooks/phase0_reference_days.py`; front parameters in `config.yaml` (`fronts:`, `composite.seam_max_age_jump_h`).
- `grid.analysis_grid` (0.02°, ACSPO-aligned) exists but Phase 1 regrids GOES straight to the display grid; compositing and fronts should run on the analysis grid, then go to display.
- `reference_days.yaml` days are in the `goes_west` archive; VIIRS for those dates needs earthaccess temporal search (check L3U archive coverage for summer 2025).
- Vectors (fronts, isotherms) → GeoJSON in the run folder + a manifest entry; the web app will need a line layer for them.
- Accepted UI nits for later: on short screens the panel can cover a tap popup near the top of the map.

## Open questions
- Display range for SST color scale by season? (Evidence: summer 2025 offshore SST exceeded 19 °C / 66 °F, so 52–66 °F saturates in late summer.)
- Is NOAA-20 VIIRS chlorophyll on CoastWatch permanently stalled or a temporary outage? (Check again in a week.)
- Is this personal-only, or a possible product? (affects ADR-003)
- ~~Public or private repo?~~ → Public (unlimited free Actions minutes; Pages works without Pro). Everything committed, including docs, is visible.

## Setup checklist
- [x] GitHub repo `tunatemp` created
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
| GitHub fine-grained PAT `tunatemp-cli` (local `gh` only; kdole/tunatemp: Actions RW, Secrets RW, Contents R, PRs RW) | ~2027-12-03 (1 year from 2026-12-03) |
