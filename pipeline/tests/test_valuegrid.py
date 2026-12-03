import gzip
import json

import numpy as np
import pytest

from tunatemp import valuegrid as vg
from tunatemp.config import load_config
from tunatemp.grid import display_grid

GRID = display_grid(load_config())


def _random(lo, hi, nan_frac=0.2, seed=0):
    rng = np.random.default_rng(seed)
    v = rng.uniform(lo, hi, GRID.shape)
    v[rng.random(GRID.shape) < nan_frac] = np.nan
    return v


def test_sst_roundtrip_precision_and_nodata():
    v = _random(8, 22)
    data, header = vg.encode(v, vg.SST_C, GRID, {"layer": "sst"})
    out = vg.decode(data, json.loads(json.dumps(header)))
    assert np.array_equal(np.isnan(out), np.isnan(v))
    assert np.nanmax(np.abs(out - v)) <= 0.0005 + 1e-9
    assert header["width"] == 485 and header["height"] == 415 and header["layer"] == "sst"
    assert header["bbox"] == [-126.55, 36.2, -121.7, 40.35]
    assert len(gzip.decompress(data)) == 485 * 415 * 2


def test_chl_log_roundtrip_relative_precision():
    v = 10 ** _random(-1.5, 1.2)
    v[0, 0] = 0.0  # non-positive → nodata
    out = vg.decode(*vg.encode(v, vg.CHL, GRID))
    ok = np.isfinite(v) & (v > 0)
    assert np.isnan(out[0, 0])
    assert np.nanmax(np.abs(out[ok] / v[ok] - 1)) < 2.5e-3


def test_saturates_instead_of_wrapping():
    v = np.full(GRID.shape, 100.0)  # far above the SST range
    out = vg.decode(*vg.encode(v, vg.SST_C, GRID))
    assert out.max() == pytest.approx(15 + 32.767)


def test_raw_layout_is_little_endian_north_first():
    v = np.full(GRID.shape, np.nan)
    v[0, 1] = 15.001  # raw 1 at row 0 (north), column 1
    data, _ = vg.encode(v, vg.SST_C, GRID)
    raw = gzip.decompress(data)
    assert raw[2:4] == b"\x01\x00"
    assert raw[0:2] == (vg.NODATA).to_bytes(2, "little", signed=True)


def test_deterministic_bytes_and_shape_check():
    v = _random(8, 22)
    assert vg.encode(v, vg.SST_C, GRID)[0] == vg.encode(v, vg.SST_C, GRID)[0]
    with pytest.raises(ValueError):
        vg.encode(v[:-1], vg.SST_C, GRID)
