from datetime import datetime, timezone
import json
from scripts import calendar_fetcher
from scripts.calendar_fetcher import (
    calculate_deviation,
    detect_previous_revision,
    get_ny_timezone,
    BKK_TZ,
    group_simultaneous_events,
    match_actual_for_event,
    match_previous_for_event,
    titles_match_strict,
    is_numeric_release_event,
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


def test_titles_match_strict_blocks_cross_event_collisions():
    assert titles_match_strict("CPI YoY", "US CPI YoY") is True
    assert titles_match_strict("CPI YoY", "Core CPI YoY") is False
    assert titles_match_strict("CPI MoM", "CPI YoY") is False
    assert titles_match_strict("Initial Jobless Claims", "Continuing Jobless Claims") is False

    # match_actual_for_event must not match Core CPI to CPI when IDs differ
    actuals_map = {"cpi yoy": "2.6%", "cpi mom": "0.2%", "continuing jobless claims": "1850K"}
    assert match_actual_for_event({"id": "x1", "title": "Core CPI YoY"}, actuals_map) is None
    assert match_actual_for_event({"id": "x2", "title": "CPI YoY"}, actuals_map) == "2.6%"
    assert match_actual_for_event({"id": "x3", "title": "Initial Jobless Claims"}, actuals_map) is None


def test_fetch_actual_fast_falls_back_to_ff_when_target_missing(tmp_path, monkeypatch):
    cache_file = tmp_path / "cache_events.json"
    cache_file.write_text('[{"id": "tv_ism", "title": "ISM Manufacturing PMI", "actual": null}]', encoding="utf-8")
    monkeypatch.setattr(calendar_fetcher, "CACHE_FILE", cache_file)

    class _Resp:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    def fake_get(url, headers=None, params=None, timeout=4):
        if "tradingview.com" in url:
            # TradingView already has an earlier release (CPI) but NOT ISM yet
            return _Resp(200, {"result": [{"id": "tv_cpi", "title": "CPI YoY", "actual": "2.7"}]})
        if "faireconomy.media" in url:
            return _Resp(200, [{"country": "USD", "title": "ISM Manufacturing PMI", "date": "2026-12-07T15:00:00Z", "actual": "48.9"}])
        return _Resp(404, {})

    monkeypatch.setattr(calendar_fetcher.requests, "get", fake_get)

    target = [{"id": "tv_ism", "title": "ISM Manufacturing PMI"}]
    actuals = calendar_fetcher.fetch_actual_fast(target_events=target)
    assert match_actual_for_event(target[0], actuals) == "48.9"
    assert actuals.get("cpi yoy") == "2.7"


def test_calculate_deviation_macro_tolerances_and_lowercase_scales():
    # +0.10% surprises on high-base % metrics must be BEAT (not IN_LINE)
    cpi_hot = calculate_deviation("3.8%", "3.7%", event_name="CPI YoY")
    assert cpi_hot["direction"] == "BEAT"
    assert cpi_hot["delta_str"] == "+0.10%"

    unemp_up = calculate_deviation("4.2%", "4.1%", event_name="Unemployment Rate")
    assert unemp_up["direction"] == "BEAT"

    # +1.0 pt PMI surprise across 50 threshold must be BEAT
    ism_beat = calculate_deviation("51.0", "50.0", event_name="ISM Manufacturing PMI")
    assert ism_beat["direction"] == "BEAT"

    # Tiny unrounded diff stays IN_LINE
    assert calculate_deviation("2.41%", "2.40%")["direction"] == "IN_LINE"

    # Lowercase scale suffixes ('m', 'b') parse cleanly
    lower_m = calculate_deviation("1.2m", "1.0m")
    assert lower_m["direction"] == "BEAT"
    assert lower_m["scaled_delta"] == 200_000.0
    assert lower_m["delta_str"] == "+200K"

    lower_m_big = calculate_deviation("2.5m", "1.0m")
    assert lower_m_big["direction"] == "BEAT"
    assert lower_m_big["scaled_delta"] == 1_500_000.0
    assert lower_m_big["delta_str"] == "+1.5M"


def test_is_numeric_release_event_and_proactive_target_check(tmp_path, monkeypatch):
    assert is_numeric_release_event({"title": "FOMC Press Conference", "forecast": None, "previous": None}) is False
    assert is_numeric_release_event({"title": "Fed Chair Warsh Speaks", "forecast": None, "previous": None}) is False
    assert is_numeric_release_event({"title": "FOMC Rate Decision", "forecast": "4.25%", "previous": "4.00%"}) is True
    assert is_numeric_release_event({"title": "CPI YoY", "forecast": None, "previous": None}) is True

    now_iso = datetime.now(timezone.utc).isoformat()
    cache_file = tmp_path / "cache_events.json"
    cache_file.write_text(
        json.dumps([
            {"id": "sp1", "title": "FOMC Press Conference", "date": now_iso, "importance": 1, "actual": None},
            {"id": "cpi1", "title": "CPI YoY", "date": now_iso, "importance": 1, "forecast": "2.9", "actual": None},
        ]),
        encoding="utf-8",
    )
    monkeypatch.setattr(calendar_fetcher, "CACHE_FILE", cache_file)
    monkeypatch.setattr(calendar_fetcher, "CACHE_DIR", tmp_path)

    captured_targets = []

    def fake_fast(event_title=None, target_events=None):
        captured_targets.append(target_events)
        return {}

    monkeypatch.setattr(calendar_fetcher, "fetch_actual_fast", fake_fast)
    calendar_fetcher.get_calendar_events(force_refresh=False, high_only=True)

    assert len(captured_targets) == 1
    assert [t["id"] for t in captured_targets[0]] == ["cpi1"]


def test_detect_previous_revision_and_cache_capture(tmp_path, monkeypatch):
    rev_down = detect_previous_revision("190K", "142K", event_name="Non-Farm Payrolls")
    assert rev_down is not None
    assert rev_down["direction"] == "DOWN"
    assert rev_down["delta_str"] == "-48K"

    rev_up = detect_previous_revision("0.2%", "0.4%", event_name="Core CPI MoM")
    assert rev_up is not None
    assert rev_up["direction"] == "UP"

    assert detect_previous_revision("2.4%", "2.4%", event_name="CPI YoY") is None
    assert detect_previous_revision(None, "2.4%", event_name="CPI YoY") is None

    cache_file = tmp_path / "cache_events.json"
    cache_file.write_text(
        json.dumps([{"id": "tv_nfp", "title": "Non-Farm Payrolls", "previous": "190K", "actual": None}]),
        encoding="utf-8",
    )
    monkeypatch.setattr(calendar_fetcher, "CACHE_FILE", cache_file)

    class _Resp:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    monkeypatch.setattr(
        calendar_fetcher.requests,
        "get",
        lambda url, headers=None, params=None, timeout=4: _Resp(
            200,
            {"result": [{"id": "tv_nfp", "title": "Non-Farm Payrolls", "actual": "180K", "previous": "142K"}]},
        ) if "tradingview.com" in url else _Resp(404, {}),
    )

    ev = {"id": "tv_nfp", "title": "Non-Farm Payrolls"}
    actuals = calendar_fetcher.fetch_actual_fast(target_events=[ev])
    assert match_actual_for_event(ev, actuals) == "180K"
    assert match_previous_for_event(ev, actuals) == "142K"

    updated_cache = json.loads(cache_file.read_text(encoding="utf-8"))
    assert updated_cache[0]["previous"] == "142K"
    assert updated_cache[0]["original_previous"] == "190K"
