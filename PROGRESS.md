# Progress

_Last updated: 2026-12-01_

## Done
- Data landscape surveyed; architecture chosen (Actions → R2 → GitHub Pages). See DECISIONS ADR-001…009.
- Domain registered: tunatemp.com.
- Planning docs seeded.

## In progress
- Phase 0 setup (GitHub, Cloudflare, accounts).

## Next
1. GitHub repo + Pages + custom domain (checklist below)
2. Cloudflare: move DNS, create R2 bucket `tunatemp-data`, custom domain `data.tunatemp.com`, CORS, API token
3. Earthdata + Copernicus Marine accounts → GitHub secrets
4. Scaffold `pipeline/` (uv), `web/` (Vite), `worker/` (wrangler), CI workflow
5. Phase 0 notebook: confirm every ⚠️ entry in data-sources.md for the default bbox

## Open questions
- Confirm the default region bbox (currently Monterey Bay → Point Arena, ~150 nm offshore).
- Public or private repo? (Public = unlimited free Actions minutes; Pages on a private repo needs GitHub Pro.)
- Display range for SST color scale by season?
- Is this personal-only, or a possible product? (affects ADR-003)

## Setup checklist
- [ ] GitHub repo `tunatemp` created; `main` protected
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
