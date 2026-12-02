# Progress

_Last updated: 2026-12-01_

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
- Phase 0 setup (Pages, R2, accounts).

## Next
1. Scaffold `pipeline/` (uv), `web/` (Vite), `worker/` (wrangler), `ci.yml`
2. GitHub Pages + custom domain (checklist below)
3. Cloudflare: create R2 bucket `tunatemp-data`, custom domain `data.tunatemp.com`, CORS, API token
4. Earthdata + Copernicus Marine accounts → GitHub secrets
5. Phase 0 notebook: confirm every ⚠️ entry in data-sources.md for the region; pick reference days

## Open questions
- Display range for SST color scale by season?
- Is this personal-only, or a possible product? (affects ADR-003)
- ~~Public or private repo?~~ → Public (unlimited free Actions minutes; Pages works without Pro). Everything committed, including docs, is visible.

## Setup checklist
- [x] GitHub repo `tunatemp` created
- [ ] `main` protected (optional for a single developer; at least block force-push)
- [ ] Settings → Pages → Source: GitHub Actions
- [ ] Domain verified in GitHub (account Settings → Pages → Verified domains)
- [ ] Custom domain `tunatemp.com` set on repo; Enforce HTTPS on
- [x] Zone on Cloudflare (registered via Cloudflare Registrar)
- [ ] Pages DNS records added as DNS-only (grey cloud)
- [ ] R2 bucket + `data.tunatemp.com` + CORS + lifecycle (30 d on `runs/`)
- [ ] Repo secrets added (see ARCHITECTURE §Secrets)

## Credentials expiry log
| Credential | Expires |
|---|---|
| (fill in when created) | |
