# %% [markdown]
# # NESDIS GOES-18 SST (AWS `ABI-L2-SSTF`) as an extra / low-latency source, on the reference days
#   uv run --env-file .env python notebooks/nesdis_goes_compare.py [--days reference_days.yaml]
#
# For each reference day (UTC day D, window D 00Z–23Z, run at D 23:10Z):
#   - downloads the NESDIS hourly full-disk files from the public AWS bucket, keeps DQF == 0,
#     regrids to the analysis grid by nearest neighbour (cached in out/nesdis_cache/);
#   - takes the ACSPO GOES-18 + VIIRS scenes from the Phase 3 cache (fetched if missing);
#   - builds the 24 h composite the pipeline would publish now, and with NESDIS added
#     (ACSPO preferred over NESDIS within 1 h);
#   - freshness at the 23:10Z run with each source's real latency: ACSPO GOES ≤ 20Z
#     (2.95 h), VIIRS granules ending ≤ 21:50Z (≈1.3 h), NESDIS ≤ the 22Z file (written 23:03);
#   - fog/cloud leakage: NESDIS pixels no other source saw that day, compared with MUR;
#   - NDBC buoys (2025 historical stdmet) for both GOES products;
#   - plots out/nesdis_<day>.png for QC.
# Exploratory (not used by the pipeline). See docs/archive/data-source-checks.md §SST.

# %%
from __future__ import annotations

import argparse
import gzip
import io
import pickle
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import xarray as xr  # noqa: E402
import yaml  # noqa: E402
from scipy.spatial import cKDTree  # noqa: E402

from tunatemp import composite as cp  # noqa: E402
from tunatemp import fronts as fr  # noqa: E402
from tunatemp.config import load_config  # noqa: E402
from tunatemp.grid import analysis_grid, open_sea_mask, to_lonlat_grid  # noqa: E402
from tunatemp.sources import erddap, goes, viirs  # noqa: E402

# Experimental source code for this notebook only (published grids never see it).
cp.SOURCES[9] = "nesdis"
cp.SOURCE_CODE["nesdis"] = 9

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
P3 = OUT / "phase3_cache"
NC = OUT / "nesdis_cache"
TMP = OUT / "nesdis_tmp"
UA = {"User-Agent": "tunatemp-research"}
BUCKET = "https://noaa-goes18.s3.amazonaws.com"
cfg = load_config()
AG = analysis_grid(cfg)
GEO = fr.GeoGrid(lon=AG.lon, lat=AG.lat)
P = fr.FrontParams.from_config(cfg.raw)
SEA = open_sea_mask(cfg, AG.lon, AG.lat)
LON, LAT = np.meshgrid(AG.lon, AG.lat)
PREF = {**{k: float(v) for k, v in cfg["composite"]["polar_preference_h"].items()}, "nesdis": -1.0}
BUOYS = {
    "46013": (38.235, -123.317), "46014": (39.225, -123.98), "46026": (37.75, -122.838),
    "46213": (40.291, -124.748), "46214": (37.944, -123.466), "46236": (36.759, -121.95),
    "46237": (37.788, -122.634), "46239": (36.342, -122.11), "46092": (36.751, -122.029),
}  # fmt: skip


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
        return r.read()


# %% NESDIS reader (ABI fixed grid → analysis grid)
_WIN: dict = {}


def _lonlat(ds: xr.Dataset) -> tuple[np.ndarray, np.ndarray]:
    p = ds.goes_imager_projection.attrs
    r_eq, r_pol = p["semi_major_axis"], p["semi_minor_axis"]
    H = p["perspective_point_height"] + r_eq
    l0 = np.deg2rad(p["longitude_of_projection_origin"])
    x, y = np.meshgrid(ds.x.values * 1.0, ds.y.values * 1.0)
    a = np.sin(x) ** 2 + np.cos(x) ** 2 * (np.cos(y) ** 2 + r_eq**2 / r_pol**2 * np.sin(y) ** 2)
    b = -2 * H * np.cos(x) * np.cos(y)
    with np.errstate(invalid="ignore"):
        rs = (-b - np.sqrt(b * b - 4 * a * (H**2 - r_eq**2))) / (2 * a)
    sx, sy, sz = rs * np.cos(x) * np.cos(y), -rs * np.sin(x), rs * np.cos(x) * np.sin(y)
    lon = np.rad2deg(l0 - np.arctan(sy / (H - sx)))
    lat = np.rad2deg(np.arctan(r_eq**2 / r_pol**2 * sz / np.sqrt((H - sx) ** 2 + sy**2)))
    return lon, lat


def _window(ds: xr.Dataset):
    p = ds.goes_imager_projection.attrs
    k = (float(p["longitude_of_projection_origin"]), float(ds.x.values[0]), float(ds.y.values[0]))
    if k not in _WIN:
        lon, lat = _lonlat(ds)
        sel = (lon > AG.lon.min() - 0.1) & (lon < AG.lon.max() + 0.1)
        sel &= (lat > AG.lat.min() - 0.1) & (lat < AG.lat.max() + 0.1)
        iy, ix = np.where(sel)
        y0, y1, x0, x1 = iy.min(), iy.max() + 1, ix.min(), ix.max() + 1
        lo, la = lon[y0:y1, x0:x1].ravel(), lat[y0:y1, x0:x1].ravel()
        dist, idx = cKDTree(np.c_[lo, la]).query(np.c_[LON.ravel(), LAT.ravel()])
        _WIN[k] = (y0, y1, x0, x1, idx, dist.reshape(AG.shape) > 0.03)
    return _WIN[k]


def nesdis_hour(t: datetime) -> tuple[datetime, np.ndarray | None]:
    doy = t.timetuple().tm_yday
    x = get(f"{BUCKET}/?list-type=2&prefix=ABI-L2-SSTF/{t:%Y}/{doy:03d}/{t:%H}/").decode()
    keys = re.findall(r"<Key>([^<]+)</Key>", x)
    if not keys:
        return t, None
    TMP.mkdir(parents=True, exist_ok=True)
    f = TMP / f"{t:%Y%m%dT%H}.nc"
    f.write_bytes(get(f"{BUCKET}/{keys[0]}"))
    with xr.open_dataset(f) as ds:
        y0, y1, x0, x1, idx, far = _window(ds)
        sst = ds.SST.values[y0:y1, x0:x1].ravel() - 273.15
        dqf = ds.DQF.values[y0:y1, x0:x1].ravel()
    f.unlink()
    v = np.where(dqf == 0, sst, np.nan)[idx].reshape(AG.shape)
    v[far | ~SEA] = np.nan
    return t, v


def nesdis_day(day: datetime) -> list[cp.Scene]:
    NC.mkdir(parents=True, exist_ok=True)
    path = NC / f"{day:%Y%m%d}.pkl"
    if path.exists():
        return pickle.loads(path.read_bytes())
    hours = [day + timedelta(hours=h) for h in range(24)]
    nesdis_hour(hours[0])  # build the regrid window once
    with ThreadPoolExecutor(8) as ex:
        got = dict(ex.map(nesdis_hour, hours))
    # file h covers h:00–h:59 → stamp it h:30
    scenes = [
        cp.Scene("nesdis", np.datetime64((t + timedelta(minutes=30)).replace(tzinfo=None), "s"), v)
        for t, v in sorted(got.items())
        if v is not None
    ]
    path.write_bytes(pickle.dumps(scenes))
    return scenes


def acspo_viirs(day: datetime) -> list[cp.Scene]:
    at = day + timedelta(hours=23)
    path = P3 / f"{at:%Y%m%dT%H}_24h.pkl"
    if path.exists():
        return pickle.loads(path.read_bytes())
    start = at - timedelta(hours=24)
    s = goes.fetch_scenes(cfg, start, at, AG)
    v, _ = viirs.fetch_scenes(cfg, start, at, AG)
    P3.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pickle.dumps(s + v))
    return s + v


def mur_day(day: datetime) -> np.ndarray:
    path = NC / f"mur_{day:%Y%m%d}.npy"
    if path.exists():
        return np.load(path)
    t = f"{day:%Y-%m-%d}T09:00:00Z"

    def fetch(info):
        return erddap.fetch_subset(info, ["analysed_sst"], cfg.bbox, time=(t, t))

    ds = erddap.from_servers(erddap.PFEG, "jplMURSST41", fetch)
    v = to_lonlat_grid(ds.analysed_sst.isel(time=0), AG)
    np.save(path, v)
    return v


_BUOY: dict[str, tuple[np.ndarray, np.ndarray]] = {}


def buoy(b: str) -> tuple[np.ndarray, np.ndarray]:
    if b not in _BUOY:
        path = NC / f"buoy_{b}_2025.pkl"
        if path.exists():
            _BUOY[b] = pickle.loads(path.read_bytes())
        else:
            raw = gzip.decompress(
                get(f"https://www.ndbc.noaa.gov/data/historical/stdmet/{b}h2025.txt.gz")
            )
            t, v = [], []
            for line in io.StringIO(raw.decode()):
                p = line.split()
                if not p or p[0].startswith("#") or float(p[14]) >= 99:
                    continue
                t.append(np.datetime64(f"{p[0]}-{p[1]}-{p[2]}T{p[3]}:{p[4]}:00", "s"))
                v.append(float(p[14]))
            _BUOY[b] = (np.array(t), np.array(v))
            path.write_bytes(pickle.dumps(_BUOY[b]))
    return _BUOY[b]


def buoy_diffs(scenes: list[cp.Scene]) -> list[float]:
    out = []
    for b, (la, lo) in BUOYS.items():
        bt, bv = buoy(b)
        i, j = np.abs(AG.lat - la).argmin(), np.abs(AG.lon - lo).argmin()
        for s in scenes:
            px = s.sst[max(i - 1, 0) : i + 2, max(j - 1, 0) : j + 2]
            if np.isfinite(px).sum() < 3:
                continue
            m = np.abs(bt - s.time) <= np.timedelta64(30, "m")
            if m.any():
                out.append(float(np.nanmedian(px) - bv[m].mean()))
    return out


# %% per-day analysis
def frac(mask: np.ndarray) -> float:
    return float(mask[SEA].mean())


def fresh(c: cp.Composite, at: np.datetime64, h: float) -> float:
    return frac(np.isfinite(c.sst) & (c.age_h(at) <= h))


def analyse(day: datetime, kind: str) -> dict:
    base = acspo_viirs(day)
    nes = nesdis_day(day)
    mur = mur_day(day)
    d64 = np.datetime64(day.replace(tzinfo=None), "s")
    start, end = d64 - np.timedelta64(1, "s"), d64 + np.timedelta64(23 * 3600 + 59 * 60, "s")
    ac_goes = [s for s in base if s.source == "goes18"]
    vi = [s for s in base if s.source != "goes18"]

    now = cp.composite(base, start, end, PREF)
    plus = cp.composite(base + nes, start, end, PREF)
    r = {"day": f"{day:%Y-%m-%d}", "kind": kind}
    r["24h ACSPO GOES only"] = frac(np.any([np.isfinite(s.sst) for s in ac_goes], axis=0))
    r["24h NESDIS only"] = frac(np.any([np.isfinite(s.sst) for s in nes], axis=0)) if nes else 0
    r["24h now (GOES+VIIRS)"] = frac(np.isfinite(now.sst))
    r["24h +NESDIS"] = frac(np.isfinite(plus.sst))

    # freshness at a 23:10Z run with real latencies
    run = d64 + np.timedelta64(23 * 3600 + 10 * 60, "s")
    avail_now = [s for s in ac_goes if s.time <= d64 + np.timedelta64(20 * 3600, "s")]
    avail_now += [s for s in vi if s.time <= d64 + np.timedelta64(21 * 3600 + 40 * 60, "s")]
    avail_nes = [s for s in nes if s.time <= d64 + np.timedelta64(22 * 3600 + 30 * 60, "s")]
    run_now = cp.composite(avail_now, start, end, PREF)
    run_plus = cp.composite(avail_now + avail_nes, start, end, PREF)
    for h in (3, 6):
        r[f"≤{h}h old now"] = fresh(run_now, run, h)
        r[f"≤{h}h old +NESDIS"] = fresh(run_plus, run, h)
    newest_now = max(s.time for s in avail_now if np.isfinite(s.sst).any())
    newest_plus = max(s.time for s in avail_now + avail_nes if np.isfinite(s.sst).any())
    r["newest scene age h now"] = float((run - newest_now) / np.timedelta64(1, "h"))
    r["newest scene age h +NESDIS"] = float((run - newest_plus) / np.timedelta64(1, "h"))

    # agreement where ACSPO GOES and NESDIS see the same pixel within the hour
    ac_by = {s.time: s.sst for s in ac_goes}
    d = []
    for s in nes:
        for dt in (-30, 30):
            a = ac_by.get(s.time + np.timedelta64(dt, "m"))
            if a is not None:
                both = np.isfinite(a) & np.isfinite(s.sst)
                d.append((s.sst - a)[both])
    d = np.concatenate(d) if d else np.array([])
    r["NESDIS−ACSPO mean"] = float(d.mean()) if d.size else np.nan
    r["NESDIS−ACSPO sd"] = float(d.std()) if d.size else np.nan

    # leakage: NESDIS pixels no ACSPO/VIIRS scene saw all day, vs MUR, and vs shared pixels
    seen_other = np.any([np.isfinite(s.sst) for s in base], axis=0)
    only, shared = [], []
    for s in nes:
        v = s.sst - mur
        only.append(v[np.isfinite(v) & ~seen_other])
        shared.append(v[np.isfinite(v) & seen_other])
    only = np.concatenate(only) if only else np.array([])
    shared = np.concatenate(shared) if shared else np.array([])
    r["NESDIS-only px (scene·px)"] = int(only.size)
    r["NESDIS-only vs MUR <−2°C"] = float(np.mean(only < -2)) if only.size else np.nan
    r["shared vs MUR <−2°C"] = float(np.mean(shared < -2)) if shared.size else np.nan
    r["NESDIS-only vs MUR median"] = float(np.median(only)) if only.size else np.nan

    r["buoy ACSPO"] = buoy_diffs(ac_goes)
    r["buoy NESDIS"] = buoy_diffs(nes)
    r["buoy VIIRS"] = buoy_diffs(vi)

    fr_now = fr.detect_fronts_scenes(base, start, end, SEA, GEO, P, PREF)
    fr_plus = fr.detect_fronts_scenes(base + nes, start, end, SEA, GEO, P, PREF)
    r["fronts km now"] = sum(f["properties"].get("length_km", 0) for f in fr_now.lines)
    r["fronts km +NESDIS"] = sum(f["properties"].get("length_km", 0) for f in fr_plus.lines)
    plot(day, kind, now, plus, fr_now, fr_plus, run_now, run_plus, run, nes, mur, seen_other, r)
    return r


def plot(day, kind, now, plus, fr_now, fr_plus, run_now, run_plus, run, nes, mur, seen_other, r):
    ext = [AG.lon[0], AG.lon[-1], AG.lat[0], AG.lat[-1]]
    v = plus.sst[SEA & np.isfinite(plus.sst)]
    lo, hi = (np.percentile(v, 1), np.percentile(v, 99)) if v.size else (10, 20)
    fig, ax = plt.subplots(2, 3, figsize=(18, 12))

    def sst(a, c, fres, title):
        a.imshow(c.sst, origin="lower", extent=ext, cmap="turbo", vmin=lo, vmax=hi)
        if fres is not None:
            yy, xx = np.where(fres.mask)
            a.plot(AG.lon[xx], AG.lat[yy], "k.", ms=1.5)
        a.set_title(title)

    sst(ax[0, 0], now, fr_now, f"Now: ACSPO GOES + VIIRS, 24 h ({r['24h now (GOES+VIIRS)']:.0%})")
    sst(ax[0, 1], plus, fr_plus, f"+ NESDIS, 24 h ({r['24h +NESDIS']:.0%})")
    gained = np.isfinite(plus.sst) & ~np.isfinite(now.sst)
    an = np.where(gained, plus.sst - mur, np.nan)
    im = ax[0, 2].imshow(an, origin="lower", extent=ext, cmap="RdBu_r", vmin=-3, vmax=3)
    ax[0, 2].imshow(np.where(np.isfinite(now.sst), 1.0, np.nan), origin="lower", extent=ext,
                    cmap="Greys", vmin=0, vmax=3, alpha=0.5)  # fmt: skip
    ax[0, 2].set_title("Gained pixels: NESDIS − MUR °C (grey = already covered)")
    fig.colorbar(im, ax=ax[0, 2], shrink=0.7)
    for a, c, name in ((ax[1, 0], run_now, "now"), (ax[1, 1], run_plus, "+NESDIS")):
        age = c.age_h(run)
        im = a.imshow(np.where(SEA, age, np.nan), origin="lower", extent=ext, cmap="viridis_r",
                      vmin=0, vmax=24)  # fmt: skip
        a.set_title(f"Age (h) at 23:10Z run, {name}: ≤3 h {r[f'≤3h old {name}']:.0%}, "
                    f"≤6 h {r[f'≤6h old {name}']:.0%}")  # fmt: skip
        fig.colorbar(im, ax=a, shrink=0.7)
    best = max(nes, key=lambda s: np.isfinite(s.sst).sum()) if nes else None
    if best is not None:
        ax[1, 2].imshow(best.sst, origin="lower", extent=ext, cmap="turbo", vmin=lo, vmax=hi)
        ax[1, 2].set_title(f"Clearest NESDIS hour {str(best.time)[11:16]}Z (raw, DQF 0)")
    for a in ax.flat:
        a.set_xlim(ext[0], ext[1])
        a.set_ylim(ext[2], ext[3])
    fig.suptitle(f"{day:%Y-%m-%d} ({kind}) — °C range {lo:.1f}–{hi:.1f}", fontsize=14)
    plt.tight_layout()
    fig.savefig(OUT / f"nesdis_{day:%Y%m%d}.png", dpi=80)
    plt.close(fig)


# %%
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", default=str(ROOT / "reference_days.yaml"))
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
    allb = {k: [] for k in ("buoy ACSPO", "buoy NESDIS", "buoy VIIRS")}
    for r in rows:
        for k in allb:
            allb[k] += r.pop(k)
        print("\n" + r["day"] + " " + r["kind"])
        for k, v in r.items():
            if k in ("day", "kind"):
                continue
            pct = isinstance(v, float) and ("24h" in k or "old" in k or "<" in k)
            num = f"{v:.1%}" if pct else f"{v:.2f}" if isinstance(v, float) else f"{v}"
            print(f"  {k:30s} {num}")
    print("\nBuoys, all days (satellite − buoy, °C):")
    for k, d in allb.items():
        d = np.array(d)
        if d.size:
            print(f"  {k:12s} n={d.size:4d} bias {d.mean():+.2f} sd {d.std():.2f} "
                  f"RMSE {np.sqrt((d**2).mean()):.2f} |d|>1 {np.mean(abs(d) > 1):.1%} "
                  f"|d|>2 {np.mean(abs(d) > 2):.1%}")  # fmt: skip
    (OUT / "nesdis_rows.pkl").write_bytes(pickle.dumps(rows))


if __name__ == "__main__":
    sys.exit(main())
