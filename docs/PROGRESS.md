# Progress

_Last updated: 2026-12-03_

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
- **Phase 1 built (2026-12-03)**; waiting for the first *scheduled* run to call it done.
  - `tunatemp run [--at HOUR] [--layers sst chl] [--out DIR]` builds `sst_24h`, `sst_24h_age` (GOES-18 newest clear q5 pixel, minus SSES bias), `chl_gapfilled`, `chl_interp` (CMEMS gap-free) as value grids and publishes them to R2 with `manifest.json` last. See ARCHITECTURE §Value grid format / §Manifest.
  - `pipeline.yml`: hourly at :10 + manual dispatch. First manual run in Actions: success, 25 s of processing, ~1 min total job (https://github.com/kdole/tunatemp/actions/runs/47126774609).
  - Live: https://data.tunatemp.com/manifest.json
  - Seen so far: GOES newest scene is ~3 h old at run time; CMEMS gap-free chl is D-2 at 14Z.
- Phase 0 complete (2026-12-03): sources verified (data-sources.md), latency measured (ADR-014 accepted: hourly), reference days in `pipeline/reference_days.yaml`, Pages + R2 + secrets live, CI with headless-browser smoke test. Exploration scripts in `pipeline/notebooks/`.

## Next
1. Confirm the scheduled runs fire (check the Actions tab after a few hours; GitHub cron can be late).
2. Phase 2 — frontend: load `manifest.json`, colour `sst_24h` / `chl_gapfilled` client-side as MapLibre image layers, tap-to-read °F + age, colour-range control.
3. Later in Phase 3: add VIIRS N20/N21 passes into `sst_24h` (same layer name), 72 h window, fronts.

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
