# Progress

_Last updated: 2026-12-01_

## Done
- Data landscape surveyed; architecture chosen (Actions → R2 → GitHub Pages). See DECISIONS ADR-001…009.
- Domain registered: tunatemp.com.
- Planning docs seeded.
- GitHub repo `kdole/tunatemp` created (**public**) and connected.
- Repo organized: docs moved to `docs/`, README and `.gitignore` added.
- Plan review (2026-12-01). Corrections made:
  - GOES SST: the AWS `ABI-L2-SSTF` product is NESDIS (DQF flags), not ACSPO. Prefer ACSPO GOES-18 L3C (ADR-011, proposed).
  - Fronts are computed at the sources' native 0.02°, with σ in km. Gradients across composite seams (source/time changes) are suppressed. New seam test case.
  - Scalar layers ship as Web-Mercator-row value grids colored in the browser instead of raster PMTiles (ADR-010, proposed). This makes the adjustable color scale and offline caching simple.
  - Earthdata auth uses username/password (tokens expire after 60 days). Manifest `runs[]` is pruned to match the R2 lifecycle. Land mask added. CORS notes.
  - Phase 3 acceptance uses archived summer-2025 reference days, picked in Phase 0. Target: Phases 0–3 by ≈ July 2027.
  - Region note: −126° is ~165 nm off Pillar Point but ~105 nm off Point Arena.

## In progress
- Phase 0 setup (Cloudflare, accounts).

## Next
1. Accept/reject ADR-010 and ADR-011 (see Open questions)
2. Local tools: install `uv` (`brew install uv`); optionally `gh`
3. GitHub Pages + custom domain (checklist below)
4. Cloudflare: move DNS, create R2 bucket `tunatemp-data`, custom domain `data.tunatemp.com`, CORS, API token
5. Earthdata + Copernicus Marine accounts → GitHub secrets
6. Scaffold `pipeline/` (uv), `web/` (Vite), `worker/` (wrangler), `ci.yml`
7. Phase 0 notebook: confirm every ⚠️ entry in data-sources.md for the default bbox; pick reference days

## Open questions
- Accept ADR-010 (client-colored value grids instead of raster PMTiles)?
- Accept ADR-011 (ACSPO GOES-18 L3C instead of AWS ABI-L2-SSTF)?
- Confirm the default region bbox (currently Monterey Bay → Point Arena, out to 126° W).
- Display range for SST color scale by season?
- Is this personal-only, or a possible product? (affects ADR-003)
- ~~Public or private repo?~~ → Public (unlimited free Actions minutes; Pages works without Pro). Everything committed, including docs, is visible.

## Setup checklist
- [x] GitHub repo `tunatemp` created
- [ ] `main` protected (optional for a single developer; at least block force-push)
- [ ] Settings → Pages → Source: GitHub Actions
- [ ] Domain verified in GitHub (account Settings → Pages → Verified domains)
- [ ] Custom domain `tunatemp.com` set on repo; Enforce HTTPS on
- [ ] Nameservers moved to Cloudflare; Pages records DNS-only
- [ ] R2 bucket + `data.tunatemp.com` + CORS + lifecycle (30 d on `runs/`)
- [ ] Repo secrets added (see ARCHITECTURE §Secrets)

## Credentials expiry log
| Credential | Expires |
|---|---|
| (fill in when created) | |
