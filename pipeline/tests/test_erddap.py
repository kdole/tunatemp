import json
from pathlib import Path

import numpy as np
import pytest
import xarray as xr

from tunatemp.config import BBox
from tunatemp.sources import erddap

BBOX = BBox(lon_min=-126.55, lat_min=36.2, lon_max=-121.7, lat_max=40.35)
SERVER = "https://example.org/erddap"


def info_json(lon_range="-179.99, 180.0", extra_dim=False):
    rows = [
        ["attribute", "NC_GLOBAL", "title", "String", "Test"],
        ["dimension", "time", "", "double", "nValues=2"],
        ["attribute", "time", "actual_range", "double", "1.0E9, 1.7E9"],
    ]
    dims = "time, latitude, longitude"
    if extra_dim:
        rows.append(["dimension", "altitude", "", "double", "nValues=1"])
        dims = "time, altitude, latitude, longitude"
    rows += [
        ["dimension", "latitude", "", "float", "nValues=10"],
        ["attribute", "latitude", "actual_range", "float", "-89.99, 89.99"],
        ["dimension", "longitude", "", "float", "nValues=10"],
        ["attribute", "longitude", "actual_range", "float", lon_range],
        ["variable", "sst", "", "float", dims],
    ]
    return {
        "table": {
            "columnNames": ["Row Type", "Variable Name", "Attribute Name", "Data Type", "Value"],
            "rows": rows,
        }
    }


def test_parse_info_dimensions_and_variables():
    info = erddap.parse_info(SERVER, "ds", info_json(extra_dim=True))
    assert [d.name for d in info.dimensions] == ["time", "altitude", "latitude", "longitude"]
    assert info.variables["sst"] == ["time", "altitude", "latitude", "longitude"]
    assert info.attributes["title"] == "Test"
    assert not info.lon360
    assert info.time_coverage_end.year == 2023


def test_lon180_grid_overshooting_180_is_not_lon360():
    info = erddap.parse_info(SERVER, "ds", info_json(lon_range="-180.01875, 180.01875"))
    assert not info.lon360


def test_subset_query_ascending_lat_lon180():
    info = erddap.parse_info(SERVER, "ds", info_json())
    q = erddap.subset_query(info, ["sst"], BBOX)
    assert q == "sst[(last)][(36.2):(40.35)][(-126.55):(-121.7)]"


def test_subset_query_descending_lat_lon360_extra_dim_time_range():
    info = erddap.parse_info(SERVER, "ds", info_json(lon_range="0.0, 359.99", extra_dim=True))
    info.dim(erddap.LAT_NAMES).descending = True
    assert info.lon360
    q = erddap.subset_query(info, ["sst"], BBOX, time=("2023-11-01", "2023-11-02"))
    assert q == "sst[(2023-11-01):(2023-11-02)][0][(40.35):(36.2)][(233.45):(238.3)]"


def test_time_range_past_newest_becomes_last():
    # info_json's time actual_range ends at 1.7e9 s = 2023-11-14T22:13:20Z
    info = erddap.parse_info(SERVER, "ds", info_json())
    q = erddap.subset_query(info, ["sst"], BBOX, time=("2023-11-14T00:00Z", "2023-11-15T00:00Z"))
    assert q.startswith("sst[(2023-11-14T00:00Z):(last)]")
    q = erddap.subset_query(info, ["sst"], BBOX, time=("2023-11-13T00:00", "2023-11-14T00:00"))
    assert q.startswith("sst[(2023-11-13T00:00):(2023-11-14T00:00)]")


def test_griddap_url_percent_encodes_brackets():
    info = erddap.parse_info(SERVER, "ds", info_json())
    url = erddap.griddap_url(info, "sst[(last)][(36.2):(40.35)]")
    assert url == f"{SERVER}/griddap/ds.nc?sst%5B(last)%5D%5B(36.2):(40.35)%5D"


def test_to_lon180_converts_and_sorts():
    ds = xr.Dataset(
        {"v": ("longitude", np.arange(4.0))}, coords={"longitude": [233.0, 234.0, 235.0, 236.0]}
    )
    out = erddap.to_lon180(ds)
    np.testing.assert_allclose(out.longitude, [-127.0, -126.0, -125.0, -124.0])
    np.testing.assert_allclose(out.v, np.arange(4.0))


@pytest.mark.network
def test_live_mur_info():
    info = erddap.fetch_info("https://coastwatch.pfeg.noaa.gov/erddap", "jplMURSST41")
    assert "analysed_sst" in info.variables
    assert not info.dim(erddap.LAT_NAMES).descending


def test_info_fixture_roundtrip(tmp_path: Path):
    # parse_info only needs plain JSON; make sure it survives serialization.
    p = tmp_path / "info.json"
    p.write_text(json.dumps(info_json()))
    info = erddap.parse_info(SERVER, "ds", json.loads(p.read_text()))
    assert info.dim(erddap.LON_NAMES).actual_range == (-179.99, 180.0)
