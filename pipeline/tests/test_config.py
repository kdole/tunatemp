import pytest

from tunatemp.config import BBox, load_config


def test_default_config_loads_and_bbox_is_valid():
    cfg = load_config()
    w, s, e, n = cfg.bbox.as_list()
    assert -180 <= w < e <= 180 and s < n
    # Region must include the home port.
    port = cfg["region"]["home_port"]
    assert w < port["lon"] < e and s < port["lat"] < n


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(lon_min=-121.7, lat_min=36.2, lon_max=-126.55, lat_max=40.35),  # west > east
        dict(lon_min=233.45, lat_min=36.2, lon_max=238.3, lat_max=40.35),  # 0..360 longitudes
        dict(lon_min=-126.55, lat_min=40.35, lon_max=-121.7, lat_max=36.2),  # south > north
    ],
)
def test_bbox_rejects_bad_ranges(kwargs):
    with pytest.raises(ValueError):
        BBox(**kwargs)


def test_parse_at_truncates_to_the_hour_in_utc():
    from datetime import UTC, datetime

    from tunatemp.cli import parse_at

    assert parse_at("2025-08-17T20") == datetime(2025, 8, 17, 20, tzinfo=UTC)
    assert parse_at("2025-08-17T20:45:10Z") == datetime(2025, 8, 17, 20, tzinfo=UTC)
    assert parse_at("2025-08-17T13:30-07:00") == datetime(2025, 8, 17, 20, tzinfo=UTC)
    assert parse_at(None).minute == 0


def test_parse_at_refuses_a_future_hour():
    from datetime import UTC, datetime, timedelta

    from tunatemp.cli import parse_at

    now = datetime.now(UTC)
    with pytest.raises(ValueError, match="in the future"):
        parse_at((now + timedelta(hours=1)).isoformat())
    assert parse_at(now.isoformat()) == now.replace(minute=0, second=0, microsecond=0)
