# TunaTemp

Satellite sea-surface temperature breaks, chlorophyll, currents and sea-surface height for planning
West Coast offshore fishing trips. Live at **https://tunatemp.com**.

Status: planning / Phase 0. See [`docs/PROGRESS.md`](docs/PROGRESS.md).

## How it works
A scheduled GitHub Actions job (`pipeline/`, Python) pulls NOAA/NASA/Copernicus satellite products for
one configurable region, builds a cloud-free SST composite and detects temperature fronts, and uploads
the results to Cloudflare R2 (`data.tunatemp.com`). A static MapLibre app (`web/`) on GitHub Pages
reads them. No backend.

## Docs
| File | What's in it |
|---|---|
| [docs/PLAN.md](docs/PLAN.md) | Goals, phases, milestones, risks |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | System design, repo layout, pipeline steps, R2 layout, manifest |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Decision log (ADRs) |
| [docs/data-sources.md](docs/data-sources.md) | Dataset IDs, URLs, latency, quirks |
| [docs/PROGRESS.md](docs/PROGRESS.md) | Current state, next steps, open questions, setup checklist |

## Layout
```
pipeline/   Python data pipeline (uv)        — not yet created
web/        Vite + TypeScript + MapLibre app — not yet created
worker/     Cloudflare Worker cron dispatch  — not yet created
docs/       planning docs
```

Data credit: NOAA CoastWatch, NOAA NESDIS/STAR (ACSPO), NASA JPL/PO.DAAC (MUR), NASA OB.DAAC (PACE),
IOOS HFRNet, E.U. Copernicus Marine Service.
