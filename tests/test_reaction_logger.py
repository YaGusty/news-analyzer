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
