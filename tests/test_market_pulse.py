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
