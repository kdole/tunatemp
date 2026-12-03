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
- **Phase 0.** Scaffold done (2026-12-02): `pipeline/` (uv, config.yaml with the region, ERDDAP client, CLI stub, 12 tests), `web/` (MapLibre map of the region, placeholder base map), `worker/` (dispatch stub, cron off), `ci.yml`, `pages.yml`.
- Cloudflare (2026-12-03): R2 and `data.tunatemp.com` set up via Wrangler, then logged out. Log in again (`npx wrangler login` in `worker/`) only when deploying the Worker in Phase 6.
- Data-source checks (`pipeline/notebooks/phase0_sources.py`; results in data-sources.md):
  - ✅ ERDDAP: GOES-18 ACSPO L3C (`goes_west`, 3.5 h behind), MUR (44 h), Geo-Polar Blended, OLCI S-3A/B chl (65 h), HF radar 6 km / 2 km.
  - ✅ With accounts (2026-12-03, `phase0_auth_sources.py`): VIIRS L3U N20/N21 (PO.DAAC), PACE L3M BGC NRT (OB.DAAC), CMEMS gap-free chl + sea level. Every source in the plan now has a working download path.
  - ❌ **S-NPP ended 2026-11-02.** The DINEOF gap-filled chlorophyll stopped with it → CMEMS gap-free chl instead (ADR-012). NOAA-20 chl stalled since 2026-11-17. L3S-LEO broken on ERDDAP.

## Next
1. Add plots to `phase0_sources.py`; sample latency at several times of day → choose cron times
2. Pick 4–6 reference days (summer–fall 2025) from the `goes_west` archive (back to 2022-06)
3. Then Phase 1 (fetch → grids → R2 → manifest)

## Open questions
- Display range for SST color scale by season?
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
