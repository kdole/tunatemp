from datetime import UTC, datetime

import pytest

from tunatemp.buoys import latest, newest_time, parse_5day

HEAD = (
    "#YY  MM DD hh mm WDIR WSPD GST  WVHT   DPD   APD MWD   PRES  ATMP  WTMP  DEWP  VIS PTDY TIDE\n"
    "#yr  mo dy hr mn degT m/s  m/s     m   sec   sec degT   hPa  degC  degC  degC  nmi  hPa  ft\n"
)


def row(t, wdir="MM", wspd="MM", gst="MM", wvht="MM", dpd="MM", mwd="MM", atmp="MM", wtmp="MM"):
    y, mo, d, h, mi = t.split()
    return (
        f"{y} {mo} {d} {h} {mi} {wdir} {wspd} {gst} {wvht} {dpd} MM {mwd} 1021.7 {atmp} {wtmp}"
        " MM MM MM MM\n"
    )


AT = datetime(2026, 12, 6, 1, tzinfo=UTC)
TEXT = HEAD + (
    row("2026 12 06 01 20", wspd="9.0", wdir="300", wtmp="18.4")  # after the run: ignored
    + row("2026 12 06 00 20", wdir="330", wspd="6.0", gst="7.0", wvht="2.8", dpd="15", mwd="304")
    + row("2026 12 06 00 10", wdir="330", wspd="6.0", gst="7.0", wtmp="18.0")
    + row("2026 12 05 23 50", wdir="320", wspd="5.0", wvht="2.5", mwd="285", atmp="15.1")
    + row("2026 12 05 00 20", wtmp="17.2")  # ~24 h before the newest water temp
    + row("2026 12 04 22 00", wtmp="16.0")
)


def test_parse_5day():
    rows = parse_5day(TEXT)
    assert len(rows) == 6
    assert rows[0]["t"] == datetime(2026, 12, 6, 1, 20, tzinfo=UTC)
    assert rows[1]["WVHT"] == 2.8 and rows[1]["WTMP"] is None
    with pytest.raises(ValueError):
        parse_5day("<html>404</html>")


def test_latest_takes_each_reading_from_its_newest_valid_row():
    p = latest(parse_5day(TEXT), AT)
    assert p["wtmp_c"] == 18.0 and p["wtmp_t"] == "2026-12-06T00:10Z"
    assert p["wtmp_change_24h_c"] == pytest.approx(0.8)
    assert (p["wspd_m_s"], p["wdir_deg"], p["gst_m_s"]) == (6.0, 330.0, 7.0)
    assert p["wind_t"] == "2026-12-06T00:20Z"
    assert (p["wvht_m"], p["dpd_s"], p["mwd_deg"]) == (2.8, 15.0, 304.0)
    assert p["atmp_c"] == 15.1
    assert newest_time(p) == "2026-12-06T00:20Z"


def test_latest_drops_old_readings_and_missing_parts():
    # The air temp (23:50) is 1 h 10 min old: outside a 1 h window.
    p = latest(parse_5day(TEXT), AT, max_age_h=1.0)
    assert "atmp_c" not in p and "wtmp_c" in p
    # A row with wind speed but no gust: no gst key rather than null.
    text = HEAD + row("2026 12 06 00 00", wspd="4.0")
    q = latest(parse_5day(text), AT)
    assert q == {"wspd_m_s": 4.0, "wind_t": "2026-12-06T00:00Z"}
    assert latest(parse_5day(TEXT), datetime(2026, 12, 7, 12, tzinfo=UTC)) == {}


def test_no_24h_change_without_a_reading_near_24h_earlier():
    text = HEAD + row("2026 12 06 00 10", wtmp="18.0") + row("2026 12 05 20 00", wtmp="17.0")
    assert "wtmp_change_24h_c" not in latest(parse_5day(text), AT)


def test_wave_period_and_direction_fill_from_a_recent_row():
    # 46026 pattern: the newest wave row lacks DPD; the one 30 min earlier has it.
    text = (
        HEAD
        + row("2026 12 06 00 50", wvht="2.5", mwd="285")
        + row("2026 12 06 00 20", wvht="2.8", dpd="15", mwd="304")
    )
    p = latest(parse_5day(text), AT)
    assert (p["wvht_m"], p["dpd_s"], p["mwd_deg"]) == (2.5, 15.0, 285.0)
    assert p["wave_t"] == "2026-12-06T00:50Z"
    # More than an hour older: not used.
    old = row("2026 12 05 23 40", wvht="2.8", dpd="15")
    text = HEAD + row("2026 12 06 00 50", wvht="2.5") + old
    assert "dpd_s" not in latest(parse_5day(text), AT)
