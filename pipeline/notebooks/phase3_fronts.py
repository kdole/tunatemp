# %% [markdown]
# # Phase 3 — composites and fronts on the reference days (acceptance check)
#   uv run --env-file .env python notebooks/phase3_fronts.py [--days reference_days.yaml]
#       [--at 2025-08-17T23 ...] [--window 24] [--hour 23]
#
# For each day: fetch GOES-18 + VIIRS N20/N21 scenes for the window (cached in
# pipeline/out/phase3_cache/), build the composite and fronts with the pipeline code and
# config.yaml, and plot four panels to pipeline/out/phase3_<at>.png:
#   1. composite SST + detected fronts (black) + 1 °F isotherms (grey)
#   2. source / age of each pixel, with suppressed seam pixels in red
#   3. the clearest single VIIRS pass, with fronts detected on that pass alone
#   4. the clearest single GOES-18 hour, with fronts detected on that hour alone
# Acceptance (PLAN Phase 3): breaks in panel 1 should match breaks visible in panels 3–4, and no
# front should follow a seam (straight edges between colours in panel 2).

# %%
from __future__ import annotations

import argparse
import pickle
from datetime import UTC, datetime, timedelta
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import yaml  # noqa: E402
from matplotlib.colors import ListedColormap  # noqa: E402

from tunatemp import composite as cp  # noqa: E402
from tunatemp import fronts as fr  # noqa: E402
from tunatemp.config import load_config  # noqa: E402
from tunatemp.grid import analysis_grid, open_sea_mask  # noqa: E402
from tunatemp.sources import goes, viirs  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "out"
CACHE = OUT / "phase3_cache"
cfg = load_config()
AG = analysis_grid(cfg)
GEO = fr.GeoGrid(lon=AG.lon, lat=AG.lat)
P = fr.FrontParams.from_config(cfg.raw)
SEA = open_sea_mask(cfg, AG.lon, AG.lat)
LO, HI = 10.0, 20.0  # replaced per day by the composite's 1st–99th percentile


def scenes_for(at: datetime, hours: int) -> list[cp.Scene]:
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{at:%Y%m%dT%H}_{hours}h.pkl"
    if path.exists():
        return pickle.loads(path.read_bytes())
    start = at - timedelta(hours=hours)
    s = goes.fetch_scenes(cfg, start, at, AG)
    v, _ = viirs.fetch_scenes(cfg, start, at, AG)
    path.write_bytes(pickle.dumps(s + v))
    return s + v


def single(scene: cp.Scene) -> fr.FrontResult:
    h = np.zeros(scene.sst.shape)
    src = np.full(scene.sst.shape, cp.SOURCE_CODE[scene.source], np.int8)
    return fr.detect_fronts(scene.sst, h, src, SEA, GEO, P)


def draw_lines(ax, feats, color, lw):
    for f in feats:
        g = f["geometry"]
        parts = [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]
        for c in parts:
            xy = np.array(c)
            ax.plot(xy[:, 0], xy[:, 1], color=color, lw=lw)


def panel_sst(ax, sst, title, feats=(), iso=()):
    m = ax.pcolormesh(
        AG.lon,
        AG.lat,
        np.where(SEA, sst, np.nan),
        cmap="turbo",
        vmin=LO,
        vmax=HI,
        shading="nearest",
    )
    draw_lines(ax, iso, "0.35", 0.4)
    draw_lines(ax, feats, "k", 1.0)
    ax.set_title(title, fontsize=9)
    return m


def clear_frac(s: cp.Scene) -> float:
    return float((np.isfinite(s.sst) & SEA).sum() / SEA.sum())


def one_day(at: datetime, window: int, label: str = "") -> dict:
    scenes = scenes_for(at, window)
    at64 = np.datetime64(at.replace(tzinfo=None), "s")
    w0 = at64 - np.timedelta64(window, "h")
    pref = {k: float(v) for k, v in (cfg["composite"].get("polar_preference_h") or {}).items()}
    c = cp.composite(scenes, w0, at64, pref)
    global LO, HI  # colour range per day (the 52–66 °F default saturates in late summer)
    if np.isfinite(c.sst[SEA]).any():
        LO, HI = np.nanpercentile(c.sst[SEA], [1, 99])
    res = fr.detect_fronts(c.sst, c.hours_since(w0), c.source, SEA, GEO, P)
    gres = fr.detect_fronts_scenes(scenes, w0, at64, SEA, GEO, P, pref)
    gkm = sum(f["properties"]["length_km"] for f in gres.lines)
    iso = [f for f in fr.isotherms(res.smooth, GEO, 1.0)]
    sea_clear = float((np.isfinite(c.sst) & SEA).sum() / SEA.sum())
    seam_frac = float(res.seam[SEA].sum() / max((np.isfinite(c.sst) & SEA).sum(), 1))
    km = sum(f["properties"]["length_km"] for f in res.lines)

    vi = [s for s in scenes if s.source != "goes18"]
    go = [s for s in scenes if s.source == "goes18"]
    best_v = max(vi, key=clear_frac) if vi else None
    best_g = max(go, key=clear_frac) if go else None

    fig, axs = plt.subplots(1, 5, figsize=(27, 6.5), constrained_layout=True)
    m = panel_sst(
        axs[0],
        c.sst,
        f"{label} composite {window} h to {at:%Y-%m-%d %H}Z: clear {sea_clear:.0%}\n"
        f"{c.scenes}; seam-suppressed fronts {len(res.lines)} lines {km:.0f} km",
        res.lines,
        iso,
    )
    panel_sst(
        axs[1],
        c.sst,
        f"gradient-composite fronts: {len(gres.lines)} lines {gkm:.0f} km",
        gres.lines,
    )
    axs = axs[1:]
    age = c.age_h(at64)
    src = np.where(SEA & (c.source > 0), c.source, np.nan)
    axs[1].pcolormesh(
        AG.lon,
        AG.lat,
        src,
        cmap=ListedColormap(["#9ecae1", "#fdae6b", "#a1d99b"]),
        vmin=0.5,
        vmax=3.5,
        shading="nearest",
    )
    cs = axs[1].contour(
        AG.lon,
        AG.lat,
        np.where(SEA, age, np.nan),
        levels=[3, 6, 12, 24, 48],
        colors="0.3",
        linewidths=0.5,
    )
    axs[1].clabel(cs, fontsize=6, fmt="%d h")
    seam = np.where(res.seam & SEA, 1.0, np.nan)
    axs[1].pcolormesh(
        AG.lon, AG.lat, seam, cmap=ListedColormap(["red"]), shading="nearest", alpha=0.6
    )
    draw_lines(axs[1], res.lines, "k", 0.8)
    axs[1].set_title(
        f"source (blue GOES, orange N20, green N21), age contours;\n"
        f"red = seam-suppressed ({seam_frac:.0%} of clear)",
        fontsize=9,
    )
    for ax, s, name in ((axs[2], best_v, "VIIRS"), (axs[3], best_g, "GOES-18")):
        if s is None:
            ax.set_title(f"no {name} scene")
            continue
        r = single(s)
        t = str(np.datetime_as_string(s.time, unit="m"))
        panel_sst(
            ax,
            s.sst,
            f"clearest {name} ({s.source}) {t}Z, clear {clear_frac(s):.0%}\n"
            f"its own fronts: {len(r.lines)} lines",
            r.lines,
        )
    for ax in fig.axes[:5]:
        ax.set_aspect(1 / np.cos(np.deg2rad(38.3)))
        ax.set_facecolor("#d9d4c7")
        ax.set_xlim(AG.lon[0], AG.lon[-1])
        ax.set_ylim(AG.lat[0], AG.lat[-1])
    fig.colorbar(m, ax=fig.axes[:5], shrink=0.6, label="°C")
    path = OUT / f"phase3_{at:%Y%m%dT%H}_{window}h.png"
    fig.savefig(path, dpi=80)
    plt.close(fig)
    print(
        f"{at:%Y-%m-%dT%H} {label:18s} clear {sea_clear:.0%} scenes {c.scenes} "
        f"fronts {len(res.lines)} ({km:.0f} km) seam {seam_frac:.0%}; gradient-composite "
        f"{len(gres.lines)} ({gkm:.0f} km) → {path.name}"
    )
    return {"at": at, "clear": sea_clear, "lines": len(res.lines), "km": km, "seam": seam_frac}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--days", help="reference_days.yaml")
    p.add_argument("--at", nargs="*", default=[])
    p.add_argument("--window", type=int, default=24)
    p.add_argument("--hour", type=int, default=23, help="UTC hour for --days entries")
    a = p.parse_args()
    todo: list[tuple[datetime, str]] = []
    if a.days:
        with open(a.days) as f:
            for d in yaml.safe_load(f)["days"]:
                day = datetime.fromisoformat(str(d["date"])).replace(hour=a.hour, tzinfo=UTC)
                todo.append((day, d["kind"]))
    for s in a.at:
        todo.append((datetime.fromisoformat(s).replace(tzinfo=UTC), ""))
    for at, label in todo:
        one_day(at, a.window, label)


if __name__ == "__main__":
    main()
