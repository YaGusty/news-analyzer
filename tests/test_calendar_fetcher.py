from datetime import datetime, timezone
from scripts.calendar_fetcher import (
    calculate_deviation,
    get_ny_timezone,
    BKK_TZ,
    group_simultaneous_events,
    match_actual_for_event,
)


def test_calculate_deviation_cross_scale():
    res = calculate_deviation("1.3M", "950K")
    assert res["direction"] == "BEAT"
    assert res["scaled_delta"] == 350_000.0
    assert res["delta_str"] == "+350K"


def test_calculate_deviation_mixed_suffix_jobless_claims():
    # Common feed quirk: Actual has 'k' suffix while Forecast omits 'k'
    res = calculate_deviation("203k", "197")
    assert res["direction"] == "BEAT"
    assert res["scaled_delta"] == 6_000.0
    assert res["delta_str"] == "+6.0k"


def test_calculate_deviation_percentages_and_negative():
    beat = calculate_deviation("0.3%", "0.2%")
    assert beat["direction"] == "BEAT"
    assert beat["delta_str"] == "+0.10%"

    inline = calculate_deviation("2.41%", "2.40%")
    assert inline["direction"] == "IN_LINE"

    miss_neg = calculate_deviation("-0.4%", "0.2%")
    assert miss_neg["direction"] == "MISS"
    assert miss_neg["delta_str"] == "-0.60%"


def test_timezone_ny_dst_and_bkk():
    summer_utc = datetime(2026, 7, 15, 12, 30, tzinfo=timezone.utc)
    winter_utc = datetime(2026, 12, 15, 13, 30, tzinfo=timezone.utc)

    ny_summer = get_ny_timezone(summer_utc)
    ny_winter = get_ny_timezone(winter_utc)

    assert ny_summer.utcoffset(summer_utc).total_seconds() == -4 * 3600
    assert ny_winter.utcoffset(winter_utc).total_seconds() == -5 * 3600
    assert summer_utc.astimezone(BKK_TZ).hour == 19


def test_group_simultaneous_events():
    events = [
        {"id": "1", "title": "CPI YoY", "timestamp_utc": 1000},
        {"id": "2", "title": "Core CPI MoM", "timestamp_utc": 1030},
        {"id": "3", "title": "Initial Jobless Claims", "timestamp_utc": 5000},
    ]
    clusters = group_simultaneous_events(events, window_seconds=120)
    assert len(clusters) == 2
    assert [e["id"] for e in clusters[0]] == ["1", "2"]
    assert [e["id"] for e in clusters[1]] == ["3"]


def test_match_actual_for_event_prefers_id():
    ev = {"id": "abc123", "title": "CPI MoM"}
    actuals_map = {"cpi mom": "0.2%", "id:abc123": "0.4%"}
    assert match_actual_for_event(ev, actuals_map) == "0.4%"
