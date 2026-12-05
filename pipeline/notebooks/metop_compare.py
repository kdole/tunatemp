# %% [markdown]
# # Metop-B/C AVHRR ACSPO L3U as extra polar passes, on the reference days
#   uv run --env-file .env python notebooks/metop_compare.py [--days reference_days.yaml]
#       [--alternates]
#
# Same set-up as nesdis_goes_compare.py (window D 00Z–23Z, ACSPO GOES + VIIRS from the Phase 3
# cache). Metop granules (`AVHRRF_MB/MC-STAR-L3U-v2.80`, PO.DAAC) are read with the VIIRS L3U
# reader (same 0.02° GDS2 layout) and cached in out/metop_cache/.
#   - 24 h coverage now vs with Metop;
#   - freshness at each hourly run 06:10Z–23:10Z with median latencies (GOES 3.0 h, VIIRS 1.3 h,
#     Metop-B 1.8 h, Metop-C 2.8 h after granule end): share of sea with a reading ≤ 3 h / 6 h old;
#   - cloud leakage: Metop pixels no other source saw that day, vs MUR;
#   - agreement with ACSPO GOES in the same hour; NDBC buoys per source;
#   - plots out/metop_<day>.png for QC.
# Exploratory (not used by the pipeline).

# %%
from __future__ import annotations

import argparse
import pickle
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import yaml  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nesdis_goes_compare as nc  # noqa: E402

from tunatemp import composite as cp  # noqa: E402
from tunatemp import fronts as fr  # noqa: E402
from tunatemp.sources import viirs  # noqa: E402

cp.SOURCES.update({7: "mb", 8: "mc"})
cp.SOURCE_CODE.update({"mb": 7, "mc": 8})
viirs.SHORT_NAMES.update({"mb": "AVHRRF_MB-STAR-L3U-v2.80", "mc": "AVHRRF_MC-STAR-L3U-v2.80"})

OUT, AG, SEA, P, GEO, cfg = nc.OUT, nc.AG, nc.SEA, nc.P, nc.GEO, nc.cfg
MC = OUT / "metop_cache"
PREF = {**{k: float(v) for k, v in cfg["composite"]["polar_preference_h"].items()}, "mb": 0.0,
        "mc": 0.0}  # fmt: skip
# median latency after the scene time (granule start; +10 min for polar granules)
LAT_H = {"goes18": 3.0, "n20": 1.3 + 1 / 6, "n21": 1.3 + 1 / 6, "mb": 1.8 + 1 / 6,
         "mc": 2.8 + 1 / 6}  # fmt: skip
RUN_HOURS = range(6, 24)


def metop_day(day: datetime) -> list[cp.Scene]:
    MC.mkdir(parents=True, exist_ok=True)
    path = MC / f"{day:%Y%m%d}.pkl"
    if path.exists():
        return pickle.loads(path.read_bytes())
    start, end = day, day + timedelta(hours=23, minutes=59)
    got, found = viirs.fetch_granules(cfg, start, end, AG, platforms=("mb", "mc"))
    print(f"  metop granules {found}", flush=True)
    t0, t1 = (np.datetime64(t.replace(tzinfo=None), "s") for t in (start, end))
    scenes = [
        cp.Scene(g.source, g.time, g.sst) for g in got if g.sst is not None and t0 <= g.time <= t1
    ]
    path.write_bytes(pickle.dumps(scenes))
    return scenes


def available(scenes: list[cp.Scene], run: np.datetime64) -> list[cp.Scene]:
    return [s for s in scenes if s.time + np.timedelta64(int(LAT_H[s.source] * 3600), "s") <= run]


def freshness(scenes, start, end, d64) -> dict[str, np.ndarray]:
    out = {"3": [], "6": []}
    for h in RUN_HOURS:
        run = d64 + np.timedelta64(h * 3600 + 600, "s")
        av = available(scenes, run)
        if not av:
            out["3"].append(0.0)
            out["6"].append(0.0)
            continue
        c = cp.composite(av, start, end, PREF)
        for k in out:
            out[k].append(nc.fresh(c, run, float(k)))
    return {k: np.array(v) for k, v in out.items()}


def analyse(day: datetime, kind: str) -> dict:
    base = nc.acspo_viirs(day)
    met = metop_day(day)
    mur = nc.mur_day(day)
    d64 = np.datetime64(day.replace(tzinfo=None), "s")
    start, end = d64 - np.timedelta64(1, "s"), d64 + np.timedelta64(23 * 3600 + 59 * 60, "s")
    ac_goes = [s for s in base if s.source == "goes18"]
    vi = [s for s in base if s.source != "goes18"]

    now = cp.composite(base, start, end, PREF)
    plus = cp.composite(base + met, start, end, PREF)
    r: dict = {"day": f"{day:%Y-%m-%d}", "kind": kind}
    r["metop passes (clear)"] = (
        f"mb {sum(s.source == 'mb' for s in met)}, mc {sum(s.source == 'mc' for s in met)}"
    )
    r["24h Metop only"] = nc.frac(np.any([np.isfinite(s.sst) for s in met], axis=0)) if met else 0.0
    r["24h VIIRS only"] = nc.frac(np.any([np.isfinite(s.sst) for s in vi], axis=0)) if vi else 0.0
    r["24h now (GOES+VIIRS)"] = nc.frac(np.isfinite(now.sst))
    r["24h +Metop"] = nc.frac(np.isfinite(plus.sst))
    f_now, f_plus = freshness(base, start, end, d64), freshness(base + met, start, end, d64)
    for k in ("3", "6"):
        r[f"≤{k}h old now (mean of runs)"] = float(f_now[k].mean())
        r[f"≤{k}h old +Metop (mean of runs)"] = float(f_plus[k].mean())
        r[f"≤{k}h old best run gain"] = float((f_plus[k] - f_now[k]).max())
    r["_fresh"] = (f_now, f_plus)

    # agreement with ACSPO GOES in the same hour (GOES stamp = hour; Metop within ±30 min)
    d = []
    for s in met:
        hour = s.time.astype("datetime64[h]").astype("datetime64[s]")
        for cand in (hour, hour + np.timedelta64(3600, "s")):
            a = next((g.sst for g in ac_goes if g.time == cand), None)
            if a is not None and abs((s.time - cand) / np.timedelta64(1, "m")) <= 30:
                both = np.isfinite(a) & np.isfinite(s.sst)
                d.append((s.sst - a)[both])
    d = np.concatenate(d) if d else np.array([])
    r["Metop−ACSPO GOES mean"] = float(d.mean()) if d.size else np.nan
    r["Metop−ACSPO GOES sd"] = float(d.std()) if d.size else np.nan
    r["Metop−ACSPO GOES |d|>1 °C"] = float(np.mean(np.abs(d) > 1)) if d.size else np.nan

    seen_other = np.any([np.isfinite(s.sst) for s in base], axis=0)
    only, shared = [], []
    for s in met:
        v = s.sst - mur
        only.append(v[np.isfinite(v) & ~seen_other])
        shared.append(v[np.isfinite(v) & seen_other])
    only = np.concatenate(only) if only else np.array([])
    shared = np.concatenate(shared) if shared else np.array([])
    r["Metop-only px (scene·px)"] = int(only.size)
    r["Metop-only vs MUR <−2 °C"] = float(np.mean(only < -2)) if only.size else np.nan
    r["Metop shared vs MUR <−2 °C"] = float(np.mean(shared < -2)) if shared.size else np.nan

    r["buoy ACSPO GOES"] = nc.buoy_diffs(ac_goes)
    r["buoy VIIRS"] = nc.buoy_diffs(vi)
    r["buoy Metop"] = nc.buoy_diffs(met)

    fr_now = fr.detect_fronts_scenes(base, start, end, SEA, GEO, P, PREF)
    fr_plus = fr.detect_fronts_scenes(base + met, start, end, SEA, GEO, P, PREF)
    r["fronts km now"] = sum(f["properties"].get("length_km", 0) for f in fr_now.lines)
    r["fronts km +Metop"] = sum(f["properties"].get("length_km", 0) for f in fr_plus.lines)
    plot(day, kind, now, plus, fr_now, fr_plus, met, mur, r)
    return r


def plot(day, kind, now, plus, fr_now, fr_plus, met, mur, r):
    ext = [AG.lon[0], AG.lon[-1], AG.lat[0], AG.lat[-1]]
    v = plus.sst[SEA & np.isfinite(plus.sst)]
    lo, hi = (np.percentile(v, 1), np.percentile(v, 99)) if v.size else (10, 20)
    fig, ax = plt.subplots(2, 3, figsize=(18, 12))

    def sst(a, field, fres, title):
        a.imshow(field, origin="lower", extent=ext, cmap="turbo", vmin=lo, vmax=hi)
        if fres is not None:
            yy, xx = np.where(fres.mask)
            a.plot(AG.lon[xx], AG.lat[yy], "k.", ms=1.5)
        a.set_title(title)

    sst(
        ax[0, 0],
        now.sst,
        fr_now,
        f"Now: ACSPO GOES + VIIRS, 24 h ({r['24h now (GOES+VIIRS)']:.0%})",
    )
    sst(ax[0, 1], plus.sst, fr_plus, f"+ Metop-B/C, 24 h ({r['24h +Metop']:.0%})")
    gained = np.isfinite(plus.sst) & ~np.isfinite(now.sst)
    im = ax[0, 2].imshow(np.where(gained, plus.sst - mur, np.nan), origin="lower", extent=ext,
                         cmap="RdBu_r", vmin=-3, vmax=3)  # fmt: skip
    ax[0, 2].imshow(np.where(np.isfinite(now.sst), 1.0, np.nan), origin="lower", extent=ext,
                    cmap="Greys", vmin=0, vmax=3, alpha=0.5)  # fmt: skip
    ax[0, 2].set_title("Gained pixels: Metop − MUR °C (grey = already covered)")
    fig.colorbar(im, ax=ax[0, 2], shrink=0.7)
    clear = sorted(met, key=lambda s: -np.isfinite(s.sst).sum())[:2]
    for a, s in zip((ax[1, 0], ax[1, 1]), clear, strict=False):
        sst(a, s.sst, None, f"Metop pass {s.source} {str(s.time)[:16]}Z (raw)")
    f_now, f_plus = r["_fresh"]
    hrs = list(RUN_HOURS)
    for k, ls in (("3", "-"), ("6", "--")):
        ax[1, 2].plot(hrs, f_now[k] * 100, "k" + ls, label=f"now ≤{k} h")
        ax[1, 2].plot(hrs, f_plus[k] * 100, "C1" + ls, label=f"+Metop ≤{k} h")
    ax[1, 2].set_xlabel("run hour (UTC; PDT = UTC−7)")
    ax[1, 2].set_ylabel("% of sea with a reading this fresh")
    ax[1, 2].set_ylim(0, 100)
    ax[1, 2].legend()
    ax[1, 2].set_title("Freshness at each hourly run")
    for a in list(ax.flat)[:5]:
        a.set_xlim(ext[0], ext[1])
        a.set_ylim(ext[2], ext[3])
    fig.suptitle(f"{day:%Y-%m-%d} ({kind}) — °C range {lo:.1f}–{hi:.1f}", fontsize=14)
    plt.tight_layout()
    fig.savefig(OUT / f"metop_{day:%Y%m%d}.png", dpi=80)
    plt.close(fig)


# %%
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", default=str(nc.ROOT / "reference_days.yaml"))
    ap.add_argument("--alternates", action="store_true")
    a = ap.parse_args()
    y = yaml.safe_load(Path(a.days).read_text())
    days = [(d["date"], d["kind"]) for d in y["days"]]
    if a.alternates:
        days += [(d["date"], "alternate") for d in y.get("alternates", [])]
    rows = []
    for date, kind in days:
        day = datetime.fromisoformat(str(date)).replace(tzinfo=UTC)
        print(f"== {date} {kind}", flush=True)
        rows.append(analyse(day, kind))
    allb: dict[str, list] = {k: [] for k in ("buoy ACSPO GOES", "buoy VIIRS", "buoy Metop")}
    for r in rows:
        r.pop("_fresh")
        for k in allb:
            allb[k] += r.pop(k)
        print("\n" + r["day"] + " " + r["kind"])
        for k, v in r.items():
            if k in ("day", "kind"):
                continue
            pct = isinstance(v, float) and ("24h" in k or "old" in k or "<" in k or ">" in k)
            num = f"{v:.1%}" if pct else f"{v:.2f}" if isinstance(v, float) else f"{v}"
            print(f"  {k:32s} {num}")
    print("\nBuoys, all days (satellite − buoy, °C):")
    for k, d in allb.items():
        d = np.array(d)
        if d.size:
            print(f"  {k:16s} n={d.size:4d} bias {d.mean():+.2f} sd {d.std():.2f} "
                  f"RMSE {np.sqrt((d**2).mean()):.2f} |d|>1 {np.mean(abs(d) > 1):.1%} "
                  f"|d|>2 {np.mean(abs(d) > 2):.1%}")  # fmt: skip


if __name__ == "__main__":
    sys.exit(main())
