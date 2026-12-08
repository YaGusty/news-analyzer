from scripts import market_pulse


def test_yield_spread_true_2y_vs_fallback_proxy(monkeypatch):
    # Case 1: True 2YY=F available -> yield_spread_2s10s populated, no fallback
    true_quotes = {
        "DX-Y.NYB": {"symbol": "DX-Y.NYB", "price": 105.0, "change": 0.1, "change_pct": 0.1, "change_bps": 10.0, "success": True},
        "^TNX": {"symbol": "^TNX", "price": 4.40, "change": 0.02, "change_pct": 0.45, "change_bps": 2.0, "success": True},
        "2YY=F": {"symbol": "2YY=F", "price": 4.15, "change": 0.01, "change_pct": 0.24, "change_bps": 1.0, "success": True},
        "^VIX": {"symbol": "^VIX", "price": 16.0, "change": -0.2, "change_pct": -1.2, "change_bps": -20.0, "success": True},
        "CL=F": {"symbol": "CL=F", "price": 72.0, "change": 0.5, "change_pct": 0.7, "change_bps": 50.0, "success": True},
        "GC=F": {"symbol": "GC=F", "price": 2650.0, "change": 5.0, "change_pct": 0.19, "change_bps": 500.0, "success": True},
        "NQ=F": {"symbol": "NQ=F", "price": 21000.0, "change": 40.0, "change_pct": 0.19, "change_bps": 4000.0, "success": True},
        "ES=F": {"symbol": "ES=F", "price": 6000.0, "change": 10.0, "change_pct": 0.17, "change_bps": 1000.0, "success": True},
        "YM=F": {"symbol": "YM=F", "price": 44000.0, "change": 50.0, "change_pct": 0.11, "change_bps": 5000.0, "success": True},
    }

    monkeypatch.setattr(
        market_pulse,
        "fetch_single_quote",
        lambda sym, session=None: true_quotes.get(sym, {"symbol": sym, "success": False}),
    )
    pulse_true = market_pulse.get_market_pulse()
    assert pulse_true["yield_spread_2s10s"] == 0.25
    assert pulse_true["yield_spread_fallback"] is None
    assert "2s10s: +0.25%" in market_pulse.format_pulse_text(pulse_true)
    assert "**2s10s:** `+0.25%`" in market_pulse.format_pulse_for_discord(pulse_true)

    # Case 2: 2YY=F fails, falls back to ^IRX (3M) -> yield_spread_2s10s is None, labeled 3M10s
    fb_quotes = dict(true_quotes)
    fb_quotes["2YY=F"] = {"symbol": "2YY=F", "success": False}
    fb_quotes["^IRX"] = {"symbol": "^IRX", "price": 4.50, "change": 0.08, "change_pct": 1.8, "change_bps": 8.0, "success": True}

    monkeypatch.setattr(
        market_pulse,
        "fetch_single_quote",
        lambda sym, session=None: fb_quotes.get(sym, {"symbol": sym, "success": False}),
    )
    pulse_fb = market_pulse.get_market_pulse()
    assert pulse_fb["yield_spread_2s10s"] is None
    assert pulse_fb["yield_spread_fallback"] == {"label": "3M10s", "value": -0.1}
    assert pulse_fb["US2Y"]["is_fallback"] is True
    assert pulse_fb["US2Y"]["tenor"] == "3M"

    txt = market_pulse.format_pulse_text(pulse_fb)
    dc = market_pulse.format_pulse_for_discord(pulse_fb)
    assert "3M10s: -0.10%" in txt
    assert "2s10s" not in txt
    assert "US2Y (3M proxy)" in txt
    assert "**3M10s:** `-0.10%`" in dc
    assert "2s10s" not in dc


def test_fetch_all_tickers_uses_per_worker_sessions(monkeypatch):
    seen_session_ids = []
    counter = {"n": 0}

    class _FakeSession:
        def __init__(self):
            counter["n"] += 1
            self.seq_id = counter["n"]
            self.headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(market_pulse.requests, "Session", _FakeSession)

    def fake_single(sym, session=None):
        seen_session_ids.append(session.seq_id)
        return {"symbol": sym, "price": 100.0, "change": 0.0, "change_pct": 0.0, "change_bps": 0.0, "success": True}

    monkeypatch.setattr(market_pulse, "fetch_single_quote", fake_single)
    market_pulse._fetch_all_tickers(["DXY", "NQ", "ES", "YM"])
    assert len(seen_session_ids) == 4
    assert len(set(seen_session_ids)) == 4


def test_intraday_2h_drift_rotation_and_extended_anchors(monkeypatch):
    # 1. Pure _compute_intraday_drift handles 5m bars cleanly
    base_ts = 1_700_000_000
    ts_list = [base_ts + i * 300 for i in range(30)]  # 2.5h of 5m bars
    closes = [20000.0] * 30
    # Bar 2h ago (index 5 = base_ts + 25*60.. wait: ts_now = base_ts + 29*300 = +8700; target = +8700 - 7200 = +1500 = index 5)
    closes[5] = 20000.0
    closes[-1] = 20120.0  # +0.60% over last 2h
    drift = market_pulse._compute_intraday_drift(ts_list, closes, window_minutes=120)
    assert drift is not None
    assert drift["drift_pct"] == 0.60
    assert drift["window_mins"] == 120

    # Short session (< 15m) returns None safely
    assert market_pulse._compute_intraday_drift([1000, 1300], [100.0, 101.0]) is None

    # 2. get_market_pulse uses 2h NQ drift for positioning_risk, computes NQ-YM rotation, and shows US30Y/HYG
    quotes = {
        "DX-Y.NYB": {"symbol": "DX-Y.NYB", "price": 104.8, "change": 0.1, "change_pct": 0.1, "change_bps": 10.0, "drift_2h_pct": 0.15, "drift_2h_bps": 15.0, "success": True},
        "^TNX": {"symbol": "^TNX", "price": 5.02, "change": 0.04, "change_pct": 0.8, "change_bps": 4.0, "drift_2h_pct": 0.6, "drift_2h_bps": 3.0, "success": True},
        "2YY=F": {"symbol": "2YY=F", "price": 4.40, "change": 0.02, "change_pct": 0.45, "change_bps": 2.0, "drift_2h_pct": 0.4, "drift_2h_bps": 2.0, "success": True},
        "^TYX": {"symbol": "^TYX", "price": 5.18, "change": 0.07, "change_pct": 1.37, "change_bps": 7.0, "drift_2h_pct": 0.8, "drift_2h_bps": 4.0, "success": True},
        "^VIX": {"symbol": "^VIX", "price": 22.4, "change": 0.5, "change_pct": 2.3, "change_bps": 50.0, "drift_2h_pct": 1.0, "drift_2h_bps": 20.0, "success": True},
        "HYG": {"symbol": "HYG", "price": 78.2, "change": -0.55, "change_pct": -0.7, "change_bps": -55.0, "drift_2h_pct": -0.4, "drift_2h_bps": -30.0, "success": True},
        "CL=F": {"symbol": "CL=F", "price": 70.0, "change": 0.3, "change_pct": 0.4, "change_bps": 30.0, "drift_2h_pct": 0.2, "drift_2h_bps": 20.0, "success": True},
        "GC=F": {"symbol": "GC=F", "price": 2680.0, "change": 10.0, "change_pct": 0.37, "change_bps": 1000.0, "drift_2h_pct": 0.25, "drift_2h_bps": 650.0, "success": True},
        "NQ=F": {"symbol": "NQ=F", "price": 26580.0, "change": 50.0, "change_pct": 0.19, "change_bps": 5000.0, "drift_2h_pct": 0.55, "drift_2h_bps": 14500.0, "success": True},
        "ES=F": {"symbol": "ES=F", "price": 7225.0, "change": 10.0, "change_pct": 0.14, "change_bps": 1000.0, "drift_2h_pct": 0.30, "drift_2h_bps": 2100.0, "success": True},
        "YM=F": {"symbol": "YM=F", "price": 50420.0, "change": 40.0, "change_pct": 0.08, "change_bps": 4000.0, "drift_2h_pct": 0.10, "drift_2h_bps": 5000.0, "success": True},
    }
    monkeypatch.setattr(
        market_pulse,
        "fetch_single_quote",
        lambda sym, session=None: quotes.get(sym, {"symbol": sym, "success": False}),
    )

    pulse = market_pulse.get_market_pulse()
    assert "2h Drift +0.55%" in pulse["positioning_risk"]
    assert pulse["rotation"]["basis"] == "2h"
    assert pulse["rotation"]["spread_pct"] == 0.45
    assert "Tech-Led Outperformance" in pulse["rotation"]["summary"]
    assert "US30Y พุ่ง +7.0 bps" in pulse["sentiment_summary"]
    assert "High-Yield Credit (HYG)" in pulse["sentiment_summary"]

    txt = market_pulse.format_pulse_text(pulse)
    dc = market_pulse.format_pulse_for_discord(pulse)
    assert "US30Y" in txt and "HYG" in txt and "2h Intraday Drift" in txt and "Rotation" in txt
    assert "**US30Y:**" in dc and "**HYG:**" in dc and "**2h Drift:**" in dc and "**Rotation:**" in dc
