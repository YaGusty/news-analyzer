from scripts import reaction_logger


def test_record_reaction_event_no_crash_with_partial_checkpoints(tmp_path, monkeypatch):
    temp_live = tmp_path / "live_reactions.json"
    monkeypatch.setattr(reaction_logger, "REACTIONS_FILE", temp_live)

    base = {"NQ": 20000.0, "ES": 6000.0, "YM": 43000.0, "US10Y": 4.40, "US2Y": 4.20, "DXY": 105.0}

    # Regression test: only shock_t5 provided (no absorption_t15 or settled_t60)
    entry1 = reaction_logger.record_reaction_event(
        event_name="US CPI YoY",
        actual="2.8%",
        consensus="2.6%",
        previous="2.6%",
        verdict="HAWKISH",
        baseline=base,
        shock_t5={"NQ": 19900.0, "ES": 5980.0, "YM": 42900.0, "US10Y": 4.48, "US2Y": 4.28, "DXY": 105.5},
    )
    assert entry1["macro_model_aligned"] is True
    assert entry1["whipsaw_detected"] is False

    # Regression test: shock_t5 + absorption_t15 with 0.0 NQ change at t15 (no settled_t60)
    entry2 = reaction_logger.record_reaction_event(
        event_name="US CPI YoY",
        actual="2.6%",
        consensus="2.6%",
        previous="2.6%",
        verdict="IN-LINE",
        baseline=base,
        shock_t5={"NQ": 20050.0},
        absorption_t15={"NQ": 20000.0},
    )
    assert entry2["absorption_t15"]["nq_pts"] == 0.0
    assert entry2["macro_model_aligned"] is True


def test_record_reaction_event_whipsaw_and_growth_scare(tmp_path, monkeypatch):
    temp_live = tmp_path / "live_reactions.json"
    monkeypatch.setattr(reaction_logger, "REACTIONS_FILE", temp_live)

    base = {"NQ": 20000.0, "ES": 6000.0, "YM": 43000.0, "US10Y": 4.40, "DXY": 105.0}
    entry = reaction_logger.record_reaction_event(
        event_name="US Non-Farm Payrolls",
        actual="60k",
        consensus="180k",
        previous="190k",
        verdict="GROWTH_SCARE",
        baseline=base,
        shock_t5={"NQ": 20060.0},
        absorption_t15={"NQ": 19940.0},
        settled_t60={"NQ": 19820.0},
    )
    assert entry["whipsaw_detected"] is True
    assert entry["macro_model_aligned"] is True


def test_get_event_historical_benchmark_from_datasets():
    cpi_bench = reaction_logger.get_event_historical_benchmark("CPI")
    assert cpi_bench["sample_count"] > 0
    assert cpi_bench["matched_key"] == "cpi"

    nfp_bench = reaction_logger.get_event_historical_benchmark("Non-Farm Payrolls")
    assert nfp_bench["sample_count"] > 0
    assert nfp_bench["matched_key"] == "nonfarm"

    text = reaction_logger.format_benchmark_summary(cpi_bench)
    assert "Whipsaw Rate" in text


def test_simultaneous_cluster_reactions_have_unique_ids(tmp_path, monkeypatch):
    temp_live = tmp_path / "live_reactions.json"
    monkeypatch.setattr(reaction_logger, "REACTIONS_FILE", temp_live)

    base = {"NQ": 20000.0, "ES": 6000.0, "YM": 43000.0, "US10Y": 4.40, "DXY": 105.0}
    r1 = reaction_logger.record_reaction_event(
        event_name="CPI YoY",
        actual="2.8%",
        consensus="2.6%",
        previous="2.5%",
        verdict="HAWKISH",
        baseline=base,
        shock_t5={"NQ": 19900.0},
        event_id="ev_cpi",
    )
    r2 = reaction_logger.record_reaction_event(
        event_name="Core CPI MoM",
        actual="0.4%",
        consensus="0.3%",
        previous="0.2%",
        verdict="HAWKISH",
        baseline=base,
        shock_t5={"NQ": 19900.0},
        event_id="ev_core_cpi",
    )
    assert r1["id"] != r2["id"]

    bench = reaction_logger.get_event_historical_benchmark("CPI", years=[], include_live=True)
    assert bench["sample_count"] == 2


def test_benchmark_percentage_iqr_multi_asset_and_dynamic_years(tmp_path, monkeypatch):
    # Verify real 2015-2025 benchmark computes % median/IQR and multi-asset T+60m medians
    cpi_bench = reaction_logger.get_event_historical_benchmark("CPI")
    assert cpi_bench["hot_nq_t5_dist"] is not None
    assert "median" in cpi_bench["hot_nq_t5_dist"]
    assert "p25" in cpi_bench["hot_nq_t5_dist"]
    assert "p75" in cpi_bench["hot_nq_t5_dist"]
    assert cpi_bench["hot_multi_t60"].get("ym_pct") is not None
    assert cpi_bench["hot_multi_t60"].get("es_pct") is not None
    assert cpi_bench["hot_multi_t60"].get("us10y_bps") is not None
    assert cpi_bench["hot_multi_t60"].get("dxy_pct") is not None

    summary = reaction_logger.format_benchmark_summary(cpi_bench)
    assert "Median" in summary
    assert "IQR" in summary
    assert "YM" in summary
    assert "Whipsaw Rate" in summary

    # Verify dynamic year discovery picks up reactions_2026.json automatically
    import json
    cal_dir = tmp_path / "calendar"
    cal_dir.mkdir(parents=True)
    (cal_dir / "reactions_2025.json").write_text("[]", encoding="utf-8")
    (cal_dir / "reactions_2026.json").write_text(json.dumps([{
        "id": "REACT_20261210_CPI",
        "event": "US CPI YoY",
        "recorded_at": "2026-12-10T13:30:00Z",
        "consensus": "3.7%",
        "actual": "3.9%",
        "previous": "3.6%",
        "verdict": "HAWKISH",
        "baseline": {"NQ": 26000.0, "ES": 7200.0, "YM": 50000.0, "US10Y": 5.00, "DXY": 104.8},
        "shock_t5": {"NQ": 25740.0, "ES": 7140.0, "YM": 49750.0, "US10Y": 5.10, "DXY": 105.4},
        "settled_t60": {"NQ": 25610.0, "ES": 7110.0, "YM": 49600.0, "US10Y": 5.12, "DXY": 105.6},
        "whipsaw_detected": False,
        "macro_model_aligned": True,
    }]), encoding="utf-8")

    monkeypatch.setattr(reaction_logger, "DATA_CALENDAR_DIR", cal_dir)
    monkeypatch.setattr(reaction_logger, "REACTIONS_FILE", cal_dir / "live_reactions.json")

    years = reaction_logger.get_available_reaction_years()
    assert years == ["2025", "2026"]
    bench_2026 = reaction_logger.get_event_historical_benchmark("CPI", include_live=False)
    assert bench_2026["sample_count"] == 1
    assert bench_2026["year_span"] == "2025-2026"
    assert bench_2026["hot_nq_t5_dist"]["median"] == -1.0
    assert bench_2026["hot_multi_t60"]["ym_pct"] == -0.8
    assert bench_2026["hot_multi_t60"]["us10y_bps"] == 12.0
