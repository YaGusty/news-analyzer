from scripts import analyzer, ai_synthesizer


def _mock_pulse():
    return {
        "DXY": {"price": 105.2, "change": 0.1, "change_pct": 0.1},
        "US10Y": {"price": 4.40, "change": 0.02, "change_pct": 0.45, "change_bps": 2.0},
        "US2Y": {"price": 4.25, "change": 0.01, "change_pct": 0.24, "change_bps": 1.0},
        "VIX": {"price": 16.5, "change": -0.2, "change_pct": -1.2},
        "WTI": {"price": 75.0, "change": 0.5, "change_pct": 0.67},
        "GOLD": {"price": 2650.0, "change": 5.0, "change_pct": 0.19},
        "NQ": {"price": 21000.0, "change": 40.0, "change_pct": 0.19},
        "ES": {"price": 6000.0, "change": 10.0, "change_pct": 0.17},
        "YM": {"price": 44000.0, "change": 50.0, "change_pct": 0.11},
        "yield_spread_2s10s": 0.15,
        "sentiment_summary": "Normal",
        "positioning_risk": "Neutral",
        "macro_regime": "Equilibrium",
    }


def test_knowledge_coverage_and_specificity():
    assert "Producer Price Index" in analyzer.match_knowledge_entry("PPI MoM")["full_name"]
    assert "JOLTS" in analyzer.match_knowledge_entry("JOLTS Job Openings")["full_name"]
    assert "ADP" in analyzer.match_knowledge_entry("ADP Employment Change")["full_name"]
    assert "FOMC Meeting Minutes" in analyzer.match_knowledge_entry("FOMC Minutes")["full_name"]
    assert "Core Consumer Price Index" in analyzer.match_knowledge_entry("Core CPI MoM")["full_name"]


def test_flash_verdict_modes(tmp_path, monkeypatch):
    monkeypatch.setattr(analyzer, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(analyzer, "MEMORY_FILE", tmp_path / "macro_memory.json")
    monkeypatch.setattr(analyzer, "_find_matching_calendar_event", lambda _: None)
    monkeypatch.setattr(analyzer, "capture_price_snapshot", lambda: {"NQ": 21000.0, "US10Y": 4.4})

    # CPI beat -> HAWKISH
    cpi_hot = analyzer.analyze_flash("CPI YoY", "2.8%", consensus="2.5%", previous="2.5%", use_ai=False)
    assert cpi_hot["verdict"] == "HAWKISH"

    # CPI miss -> DOVISH
    cpi_cool = analyzer.analyze_flash("CPI YoY", "2.3%", consensus="2.6%", previous="2.6%", use_ai=False)
    assert cpi_cool["verdict"] == "DOVISH"

    # Jobless claims moderate beat -> DOVISH
    claims_mod = analyzer.analyze_flash("Initial Jobless Claims", "218k", consensus="210k", previous="208k", use_ai=False)
    assert claims_mod["verdict"] == "DOVISH"

    # Jobless claims severe spike -> GROWTH_SCARE
    claims_spike = analyzer.analyze_flash("Initial Jobless Claims", "265k", consensus="215k", previous="212k", use_ai=False)
    assert claims_spike["verdict"] == "GROWTH_SCARE"

    # NFP mild miss -> DOVISH (Soft Landing)
    nfp_soft = analyzer.analyze_flash("Non-Farm Payrolls", "155k", consensus="170k", previous="180k", use_ai=False)
    assert nfp_soft["verdict"] == "DOVISH"

    # NFP severe miss -> GROWTH_SCARE
    nfp_crash = analyzer.analyze_flash("Non-Farm Payrolls", "60k", consensus="180k", previous="190k", use_ai=False)
    assert nfp_crash["verdict"] == "GROWTH_SCARE"


def test_forecast_and_ai_graceful_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(analyzer, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(analyzer, "_find_matching_calendar_event", lambda _: None)
    monkeypatch.setattr(analyzer, "get_market_pulse", _mock_pulse)

    # Without GEMINI_API_KEY, ai_synthesis should safely be None without raising
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(ai_synthesizer, "ENV_PATH", tmp_path / ".env_missing")

    fc = analyzer.analyze_forecast("CPI", consensus="2.6%", previous="2.4%", use_ai=True)
    assert fc["historical_benchmark"]["sample_count"] > 0
    assert fc["benchmark_text"]
    assert fc["ai_synthesis"] is None


def test_cluster_forecast_and_flash(tmp_path, monkeypatch):
    monkeypatch.setattr(analyzer, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(analyzer, "MEMORY_FILE", tmp_path / "macro_memory.json")
    monkeypatch.setattr(analyzer, "_find_matching_calendar_event", lambda _: None)
    monkeypatch.setattr(analyzer, "get_market_pulse", _mock_pulse)
    monkeypatch.setattr(analyzer, "capture_price_snapshot", lambda: {"NQ": 21000.0, "US10Y": 4.4})

    events = [
        {"title": "CPI YoY", "forecast": "2.6", "previous": "2.4", "unit": "%", "scale": "", "date_bkk": "2026-12-01 20:30 น. (ไทย)", "date_ny": "2026-12-01 08:30 AM EST"},
        {"title": "Core CPI MoM", "forecast": "0.3", "previous": "0.3", "unit": "%", "scale": "", "date_bkk": "2026-12-01 20:30 น. (ไทย)", "date_ny": "2026-12-01 08:30 AM EST"},
    ]
    c_fc = analyzer.analyze_cluster_forecast(events, use_ai=False)
    assert len(c_fc["events"]) == 2
    assert "Core Consumer Price Index" in c_fc["lead_analysis"]["event"]

    c_fl = analyzer.analyze_cluster_flash([
        {"event_name": "CPI YoY", "actual": "2.8%", "consensus": "2.6%", "previous": "2.4%"},
        {"event_name": "Core CPI MoM", "actual": "0.2%", "consensus": "0.3%", "previous": "0.3%"},
    ], use_ai=False)
    assert c_fl["overall_verdict"] == "MIXED"
    assert len(c_fl["items"]) == 2


def test_cluster_flash_selects_high_priority_lead_and_keeps_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(analyzer, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(analyzer, "MEMORY_FILE", tmp_path / "macro_memory.json")
    monkeypatch.setattr(analyzer, "_find_matching_calendar_event", lambda _: None)
    monkeypatch.setattr(analyzer, "capture_price_snapshot", lambda: {"NQ": 21234.5, "US10Y": 4.35})

    c_fl = analyzer.analyze_cluster_flash([
        {"event_name": "Initial Jobless Claims", "actual": "205k", "consensus": "210k", "previous": "210k"},
        {"event_name": "Core PCE MoM", "actual": "0.4%", "consensus": "0.2%", "previous": "0.2%"},
    ], use_ai=False)
    assert c_fl["overall_verdict"] == "HAWKISH"
    assert "Core PCE" in c_fl["domino_forward"]
    assert c_fl["live_snapshot"] == {"NQ": 21234.5, "US10Y": 4.35}
    assert "21,234.50" in c_fl["live_snapshot_text"]


def test_central_bank_verdict_strict_calendar_match_and_warsh(tmp_path, monkeypatch):
    monkeypatch.setattr(analyzer, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(analyzer, "MEMORY_FILE", tmp_path / "macro_memory.json")
    monkeypatch.setattr(analyzer, "capture_price_snapshot", lambda: {"NQ": 21000.0, "US10Y": 4.4})

    # Verify Warsh / Fed Chair knowledge entry coverage
    warsh_kb = analyzer.match_knowledge_entry("Fed Chair Warsh Speaks")
    assert warsh_kb["verdict_mode"] == "central_bank"
    assert "Warsh" in warsh_kb["full_name"]

    # Verify _find_matching_calendar_event rejects Core CPI when looking up CPI YoY and prefers UPCOMING
    monkeypatch.setattr(analyzer, "get_calendar_events", lambda high_only=False: [
        {"id": "core1", "title": "Core CPI YoY", "is_red_folder": True, "status": "UPCOMING", "forecast": "3.2", "previous": "3.1"},
        {"id": "cpi_old", "title": "CPI YoY", "is_red_folder": True, "status": "PASSED", "forecast": "2.6", "previous": "2.5"},
        {"id": "cpi_next", "title": "CPI YoY", "is_red_folder": True, "status": "UPCOMING", "forecast": "3.7", "previous": "3.6"},
    ])
    matched = analyzer._find_matching_calendar_event("CPI YoY")
    assert matched is not None
    assert matched["id"] == "cpi_next"

    # Verify FOMC flash verdicts use central-bank badges (not HOT GROWTH / SOFT LANDING)
    monkeypatch.setattr(analyzer, "_find_matching_calendar_event", lambda _: None)
    fomc_hike = analyzer.analyze_flash("FOMC Rate Decision", "4.25%", consensus="4.00%", previous="4.00%", use_ai=False)
    assert fomc_hike["verdict"] == "HAWKISH"
    assert "HAWKISH SURPRISE" in fomc_hike["deviation_badge"]

    fomc_cut = analyzer.analyze_flash("FOMC Rate Decision", "3.75%", consensus="4.00%", previous="4.00%", use_ai=False)
    assert fomc_cut["verdict"] == "DOVISH"
    assert "DOVISH SURPRISE" in fomc_cut["deviation_badge"]


def test_flash_previous_revision_surfaced_in_report_and_embed(tmp_path, monkeypatch):
    from scripts import discord_notifier
    monkeypatch.setattr(analyzer, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(analyzer, "MEMORY_FILE", tmp_path / "macro_memory.json")
    monkeypatch.setattr(analyzer, "_find_matching_calendar_event", lambda _: None)
    monkeypatch.setattr(analyzer, "capture_price_snapshot", lambda: {"NQ": 21000.0, "US10Y": 4.4})

    flash = analyzer.analyze_flash(
        "Non-Farm Payrolls",
        actual="180K",
        consensus="180K",
        previous="142K",
        prior_previous="190K",
        use_ai=False,
    )
    assert flash["previous_revision"] is not None
    assert flash["previous_revision"]["direction"] == "DOWN"
    assert "190K -> 142K" in flash["revision_note"]

    embed = discord_notifier.format_flash_embed(flash)["embeds"][0]
    prev_field = [f for f in embed["fields"] if "Previous" in f["name"]][0]
    assert "190K" in prev_field["value"]
    assert "-48K" in prev_field["value"]


def test_externalized_knowledge_base_loaded_from_json():
    assert analyzer.EVENTS_KB_FILE.exists()
    assert analyzer.MACRO_CHAIN_FILE.exists()
    events_kb, chain_map = analyzer.load_knowledge_base()
    for required_key in ("core cpi", "cpi", "core pce", "nonfarm", "fomc", "fomc minutes", "warsh", "fed chair"):
        assert required_key in events_kb
        assert required_key in chain_map
    assert analyzer.EVENT_KNOWLEDGE == events_kb
    assert analyzer.MACRO_CHAIN_MAP == chain_map
