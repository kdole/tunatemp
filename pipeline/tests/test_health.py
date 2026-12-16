from datetime import UTC, datetime

from tunatemp.health import format_health, group_status, short_reason, summarize

ERR_HFR = (
    "NoRetry: coastwatch.pfeg.noaa.gov: NoRetry: ERDDAP 404 for ucsdHfrW6 info (server: Apache): "
    'Error { code=404; message="Not Found: Currently unknown datasetID=ucsdHfrW6"; } | '
    "upwell.pfeg.noaa.gov: NoRetry: ERDDAP 404 for ucsdHfrW6 latitude: Currently unknown datasetID"
)


def run(t, groups, layers=None, published=None, duration=30.0):
    return {
        "t": t,
        "published": published or t.replace("Z", ":12:00Z"),
        "layers": layers or {},
        "info": {
            "duration_s": duration,
            "groups": {g: {"status": s, "s": 5.0} for g, s in groups.items()},
        },
    }


def test_short_reason():
    assert short_reason(ERR_HFR) == (
        "coastwatch: dataset unknown (reloading) | upwell: dataset unknown (reloading)"
    )
    assert short_reason("ERDDAP 403 ... blacklist ...") == "IP blacklisted"
    assert short_reason("HTTP 503 from x") == "HTTP 503"
    assert short_reason(None) == "?"
    stalled = (
        "NoRetry: HF radar feed stalled: newest hour 2026-12-13T05:00:00Z is 25 h before the run "
        "(limit currents.max_age_h = 12)"
    )
    assert short_reason(stalled) == "feed stalled (newest 25 h old)"


def test_group_status_without_info_uses_layer_entries():
    r = {
        "t": "2026-12-04T05Z",
        "layers": {
            "sst_24h": {"status": "ok", "group": "sst"},
            "mur": {"status": "missing", "error": "x"},
            "mur_bg": {"status": "missing", "group": "mur", "error": "x"},
            "currents_hfr_1h": {
                "status": "ok",
                "group": "currents",
                "carried_from": "2026-12-04T04Z",
            },
        },
    }
    assert {g: v["status"] for g, v in group_status(r).items()} == {
        "sst": "ok",
        "mur": "missing",
        "currents": "carried",
    }


def test_summarize_streaks_gaps_and_problems():
    hfr = {"currents": {"status": "carried", "error": ERR_HFR}}
    srv = {
        "mur_bg": {"status": "ok", "group": "mur", "server": "https://upwell.pfeg.noaa.gov/erddap"}
    }
    m = {
        "runs": [
            run("2026-12-05T00Z", {"currents": "ok", "mur": "ok"}, srv),
            run("2026-12-05T01Z", {"currents": "carried", "mur": "ok"}, hfr),
            run("2026-12-05T02Z", {"currents": "carried", "mur": "ok"}, hfr),
            # 03Z: no run
            run("2026-12-05T04Z", {"currents": "carried", "mur": "ok"}, hfr, duration=90),
            run("2026-12-05T05Z", {"currents": "ok", "mur": "ok"}),
            run("2026-11-20T05Z", {"currents": "missing"}),  # outside the window
        ]
    }
    h = summarize(m, datetime(2026, 12, 5, 6, 30, tzinfo=UTC), days=1)
    assert h.runs == 5
    assert h.no_run_hours == [datetime(2026, 12, 5, 3, tzinfo=UTC)]
    cur = h.groups["currents"]
    assert cur.counts == {"ok": 2, "carried": 3}
    assert cur.longest_bad_h == 2  # the missing 03Z run breaks the streak
    assert h.groups["mur"].servers == {"upwell": 1}
    assert h.problems == [
        (
            "currents",
            "carried: " + short_reason(ERR_HFR),
            3,
            "2026-12-05T01Z",
            "2026-12-05T04Z",
        )
    ]
    assert h.delays_min == [12.0] * 5
    text = format_health(h)
    assert "Hours with no published run (1): 12-05 03Z" in text
    assert "max 90 s" in text


def test_server_name():
    from tunatemp.health import server_name

    assert server_name("https://coastwatch.pfeg.noaa.gov/erddap") == "coastwatch"
    assert server_name("https://dods.ndbc.noaa.gov/thredds") == "ndbc"


def test_reused_daily_layers_are_not_problems():
    m = {
        "runs": [
            run("2026-12-05T00Z", {"mur": "ok"}),
            run("2026-12-05T01Z", {"mur": "reused"}),
            run("2026-12-05T02Z", {"mur": "reused"}),
        ]
    }
    h = summarize(m, datetime(2026, 12, 5, 2, 30, tzinfo=UTC), 1)
    assert h.groups["mur"].counts == {"ok": 1, "reused": 2}
    assert h.groups["mur"].longest_bad_h == 0 and not h.problems
