from datetime import datetime, timezone
import logging
from scripts import alert_scheduler, discord_notifier, reaction_logger, ai_synthesizer, storage_utils


class _FakeResp:
    def __init__(self, status_code, json_data=None, text="", headers=None):
        self.status_code = status_code
        self._json = json_data or {}
        self.text = text
        self.headers = headers or {}

    def json(self):
        return self._json


def test_discord_retry_on_429(monkeypatch):
    calls = {"n": 0}

    def fake_post(url, json=None, headers=None, timeout=10):
        calls["n"] += 1
        if calls["n"] == 1:
            return _FakeResp(429, {"retry_after": 0.01}, text="rate limited")
        return _FakeResp(204)

    monkeypatch.setattr(discord_notifier.requests, "post", fake_post)
    monkeypatch.setattr(discord_notifier.time, "sleep", lambda _: None)

    ok, msg = discord_notifier.send_discord_payload(
        {"embeds": [{"title": "Test"}]},
        webhook_url="https://discord.com/api/webhooks/123/abc",
    )
    assert ok is True
    assert calls["n"] == 2


def test_embed_limits_enforced_on_large_cluster():
    huge_text = "X" * 1500
    cluster_fc = {
        "cluster_title": "CPI Bundle " + ("Y" * 300),
        "time_bkk": "2026-12-01 20:30 น. (ไทย)",
        "time_ny": "2026-12-01 08:30 AM EST",
        "events": [{"title": f"Event {i}", "consensus": "1.0%", "previous": "0.9%"} for i in range(15)],
        "lead_analysis": {
            "tldr": huge_text,
            "scenario_hot": huge_text,
            "scenario_cool": huge_text,
            "scenario_inline": huge_text,
            "subcomponents": [huge_text] * 5,
            "benchmark_text": huge_text,
        },
        "ai_synthesis": huge_text,
    }
    payload = discord_notifier.format_cluster_forecast_embed(cluster_fc)
    embed = payload["embeds"][0]
    total_chars = (
        len(embed.get("title", ""))
        + len(embed.get("description", ""))
        + len(embed.get("footer", {}).get("text", ""))
        + sum(len(f["name"]) + len(f["value"]) for f in embed["fields"])
    )
    assert len(embed["title"]) <= 256
    assert len(embed["fields"]) <= 25
    assert total_chars <= 6000


def test_cluster_sniping_dispatches_single_bundle(tmp_path, monkeypatch):
    monkeypatch.setattr(alert_scheduler, "HISTORY_FILE", tmp_path / "alert_history.json")
    monkeypatch.setattr(alert_scheduler, "PENDING_REACTIONS_FILE", tmp_path / "pending_reactions.json")
    monkeypatch.setattr(alert_scheduler, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(alert_scheduler, "LOG_FILE", tmp_path / "logs" / "scheduler.log")
    monkeypatch.setattr(alert_scheduler, "load_feature_flags", lambda: {
        "enable_daily_brief": True,
        "enable_cluster_alerts": True,
        "enable_auto_reaction_tracker": True,
        "send_reality_check_discord": False,
        "enable_hybrid_ai": False,
    })

    dispatched_payloads = []
    monkeypatch.setattr(alert_scheduler, "send_discord_payload", lambda p, w=None: (dispatched_payloads.append(p) or True, "ok"))
    monkeypatch.setattr(alert_scheduler, "capture_price_snapshot", lambda: {"NQ": 21000.0, "ES": 6000.0, "YM": 43000.0, "US10Y": 4.4, "DXY": 105.0})
    monkeypatch.setattr(alert_scheduler, "fetch_actual_fast", lambda: {"id:ev1": "2.7%", "id:ev2": "0.3%"})

    from scripts import analyzer
    monkeypatch.setattr(analyzer, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(analyzer, "MEMORY_FILE", tmp_path / "macro_memory.json")
    monkeypatch.setattr(analyzer, "_find_matching_calendar_event", lambda _: None)
    monkeypatch.setattr(analyzer, "capture_price_snapshot", lambda: {"NQ": 21000.0, "US10Y": 4.4})

    now_ts = datetime.now(timezone.utc).timestamp()
    events = [
        {"id": "ev1", "title": "CPI YoY", "is_red_folder": True, "timestamp_utc": now_ts - 5, "date_utc": "2026-12-01T13:30:00+00:00", "forecast": "2.6", "previous": "2.4", "unit": "%", "scale": ""},
        {"id": "ev2", "title": "Core CPI MoM", "is_red_folder": True, "timestamp_utc": now_ts - 5, "date_utc": "2026-12-01T13:30:00+00:00", "forecast": "0.2", "previous": "0.2", "unit": "%", "scale": ""},
    ]
    history = alert_scheduler.load_alert_history()
    sent = alert_scheduler.check_and_send_post_news_flashes(events, history, webhook_url="https://discord.com/api/webhooks/1/2")

    assert sent == 2
    assert len(dispatched_payloads) == 1
    assert "CLUSTER FLASH" in dispatched_payloads[0]["embeds"][0]["title"]


def test_auto_reaction_tracker_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setattr(alert_scheduler, "HISTORY_FILE", tmp_path / "alert_history.json")
    monkeypatch.setattr(alert_scheduler, "PENDING_REACTIONS_FILE", tmp_path / "pending_reactions.json")
    monkeypatch.setattr(alert_scheduler, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(alert_scheduler, "LOG_FILE", tmp_path / "logs" / "scheduler.log")
    live_file = tmp_path / "live_reactions.json"
    monkeypatch.setattr(reaction_logger, "REACTIONS_FILE", live_file)
    monkeypatch.setattr(alert_scheduler, "load_feature_flags", lambda: {
        "enable_daily_brief": True,
        "enable_cluster_alerts": True,
        "enable_auto_reaction_tracker": True,
        "send_reality_check_discord": True,
        "enable_hybrid_ai": False,
    })

    dispatched = []
    monkeypatch.setattr(alert_scheduler, "send_discord_payload", lambda p, w=None: (dispatched.append(p) or True, "ok"))

    snap_seq = iter([
        {"NQ": 21000.0, "ES": 6000.0, "YM": 43000.0, "US10Y": 4.40, "US2Y": 4.20, "DXY": 105.0},  # T-1m baseline
        {"NQ": 21080.0, "ES": 6020.0, "YM": 43100.0, "US10Y": 4.33, "US2Y": 4.13, "DXY": 104.5},  # T+5m
        {"NQ": 20960.0, "ES": 5990.0, "YM": 42950.0, "US10Y": 4.42, "US2Y": 4.22, "DXY": 105.2},  # T+15m (whipsaw!)
        {"NQ": 20920.0, "ES": 5980.0, "YM": 42900.0, "US10Y": 4.45, "US2Y": 4.25, "DXY": 105.4},  # T+60m
    ])
    monkeypatch.setattr(alert_scheduler, "capture_price_snapshot", lambda: next(snap_seq))

    now_ts = datetime.now(timezone.utc).timestamp()
    history = alert_scheduler.load_alert_history()

    # Step 1: T-1m (event in 30s)
    ev_t0 = [{"id": "rx1", "title": "US CPI YoY", "is_red_folder": True, "timestamp_utc": now_ts + 30, "date_bkk": "2026-12-01 20:30", "date_ny": "2026-12-01 08:30 AM EST", "forecast": "2.5", "previous": "2.5", "unit": "%", "scale": ""}]
    res1 = alert_scheduler.process_pending_reactions(ev_t0, history)
    assert res1["baselines_captured"] == 1

    # Simulate flash recording actual/verdict and shift timestamp back by 3700s to test T+5m/T+15m/T+60m progression
    pending = alert_scheduler.load_pending_reactions()
    pending[0]["actual"] = "2.8%"
    pending[0]["verdict"] = "HAWKISH"

    # T+5m
    pending[0]["timestamp_utc"] = now_ts - 310
    alert_scheduler.save_pending_reactions(pending)
    alert_scheduler.process_pending_reactions([], history)

    # T+15m
    pending = alert_scheduler.load_pending_reactions()
    pending[0]["timestamp_utc"] = now_ts - 910
    alert_scheduler.save_pending_reactions(pending)
    alert_scheduler.process_pending_reactions([], history)
    assert any("REALITY CHECK T+15m" in d["embeds"][0]["title"] for d in dispatched)

    # T+60m
    pending = alert_scheduler.load_pending_reactions()
    pending[0]["timestamp_utc"] = now_ts - 3610
    alert_scheduler.save_pending_reactions(pending)
    res_final = alert_scheduler.process_pending_reactions([], history)
    assert res_final["completed"] == 1
    assert alert_scheduler.load_pending_reactions() == []

    saved = reaction_logger.load_live_reactions("live")
    assert len(saved) == 1
    assert saved[0]["whipsaw_detected"] is True
    assert saved[0]["macro_model_aligned"] is True
    assert any("REALITY CHECK T+60m" in d["embeds"][0]["title"] for d in dispatched)


def test_daily_brief_deduplication(tmp_path, monkeypatch):
    monkeypatch.setattr(alert_scheduler, "HISTORY_FILE", tmp_path / "alert_history.json")
    monkeypatch.setattr(alert_scheduler, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(alert_scheduler, "LOG_FILE", tmp_path / "logs" / "scheduler.log")
    monkeypatch.setattr(alert_scheduler, "get_market_pulse", lambda: {"DXY": {"price": 105.0, "change_pct": 0.1}, "US10Y": {"price": 4.4, "change_bps": 1.0}, "US2Y": {"price": 4.2, "change_bps": 0.5}, "VIX": {"price": 15.0, "change_pct": 0.0}, "WTI": {"price": 75.0, "change_pct": 0.0}, "GOLD": {"price": 2600.0, "change_pct": 0.0}, "NQ": {"price": 21000.0, "change_pct": 0.0}, "ES": {"price": 6000.0, "change_pct": 0.0}, "YM": {"price": 44000.0, "change_pct": 0.0}, "sentiment_summary": "OK", "positioning_risk": "Neutral"})

    sent_list = []
    monkeypatch.setattr(alert_scheduler, "send_discord_payload", lambda p, w=None: (sent_list.append(p) or True, "ok"))

    history = alert_scheduler.load_alert_history()
    now_ts = datetime.now(timezone.utc).timestamp()
    events = [{"id": "d1", "title": "CPI YoY", "is_red_folder": True, "timestamp_utc": now_ts + 3600, "date_bkk": "2026-12-01 20:30 น. (ไทย)", "date_ny": "2026-12-01 08:30 AM EST", "forecast": "2.6", "previous": "2.5", "unit": "%", "scale": ""}]

    # Force first send, then verify subsequent forced=False deduplicates if in morning window
    ok1 = alert_scheduler.check_and_send_daily_brief(events, history, force=True)
    assert ok1 is True
    assert len(sent_list) == 1
    assert len(history["daily_sent"]) == 1

    ok2 = alert_scheduler.check_and_send_daily_brief(events, history, force=False)
    assert ok2 is False
    assert len(sent_list) == 1


def test_sniping_loop_captures_baseline_once_per_event(tmp_path, monkeypatch):
    monkeypatch.setattr(alert_scheduler, "HISTORY_FILE", tmp_path / "alert_history.json")
    monkeypatch.setattr(alert_scheduler, "PENDING_REACTIONS_FILE", tmp_path / "pending_reactions.json")
    monkeypatch.setattr(alert_scheduler, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(alert_scheduler, "LOG_FILE", tmp_path / "logs" / "scheduler.log")
    monkeypatch.setattr(alert_scheduler, "load_feature_flags", lambda: {
        "enable_daily_brief": False,
        "enable_cluster_alerts": True,
        "enable_auto_reaction_tracker": True,
        "send_reality_check_discord": False,
        "enable_hybrid_ai": False,
    })
    monkeypatch.setattr(alert_scheduler.time, "sleep", lambda _: None)
    monkeypatch.setattr(alert_scheduler, "send_discord_payload", lambda p, w=None: (True, "ok"))

    from scripts import analyzer
    monkeypatch.setattr(analyzer, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(analyzer, "MEMORY_FILE", tmp_path / "macro_memory.json")
    monkeypatch.setattr(analyzer, "_find_matching_calendar_event", lambda _: None)
    monkeypatch.setattr(analyzer, "capture_price_snapshot", lambda: {"NQ": 21000.0, "US10Y": 4.4})

    snap_calls = {"n": 0}

    def fake_snap():
        snap_calls["n"] += 1
        return {"NQ": 21000.0, "ES": 6000.0, "YM": 43000.0, "US10Y": 4.4, "DXY": 105.0}

    monkeypatch.setattr(alert_scheduler, "capture_price_snapshot", fake_snap)

    poll_calls = {"n": 0}

    def fake_fetch(target_events=None):
        poll_calls["n"] += 1
        if poll_calls["n"] < 3:
            return {}
        return {"id:ev_snipe": "2.8%"}

    monkeypatch.setattr(alert_scheduler, "fetch_actual_fast", fake_fetch)

    now_ts = datetime.now(timezone.utc).timestamp()
    events = [
        {"id": "ev_snipe", "title": "CPI YoY", "is_red_folder": True, "timestamp_utc": now_ts - 2, "date_utc": "2026-12-07T13:30:00+00:00", "forecast": "2.6", "previous": "2.5", "unit": "%", "scale": ""},
    ]
    history = alert_scheduler.load_alert_history()
    sent = alert_scheduler.check_and_send_post_news_flashes(events, history, webhook_url="https://discord.com/api/webhooks/1/2")

    assert sent == 1
    assert poll_calls["n"] == 3
    assert snap_calls["n"] == 1


def test_manual_alert_dedup_strict_and_duplicate_daemon_guard(tmp_path, monkeypatch):
    monkeypatch.setattr(alert_scheduler, "HISTORY_FILE", tmp_path / "alert_history.json")
    monkeypatch.setattr(alert_scheduler, "PID_FILE", tmp_path / "scheduler.pid")
    monkeypatch.setattr(alert_scheduler, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(alert_scheduler, "LOG_FILE", tmp_path / "logs" / "scheduler.log")

    monkeypatch.setattr(alert_scheduler, "get_calendar_events", lambda high_only=True: [
        {"id": "id_cpi", "title": "CPI YoY", "date_bkk": "2026-12-07 20:30 น."},
        {"id": "id_core_cpi", "title": "Core CPI YoY", "date_bkk": "2026-12-07 20:30 น."},
    ])
    alert_scheduler.record_manual_alert_sent("forecast", "CPI YoY")
    hist = alert_scheduler.load_alert_history()
    assert "id_cpi" in hist["forecast_sent"]
    assert "id_core_cpi" not in hist["forecast_sent"]

    # Simulate another running daemon PID and verify run_daemon_loop aborts cleanly without removing PID_FILE
    alert_scheduler.write_pid_file(999999)
    monkeypatch.setattr(alert_scheduler, "is_pid_running", lambda pid: pid == 999999)
    alert_scheduler.run_daemon_loop()
    assert alert_scheduler.read_pid_file() == 999999


def test_ai_synthesizer_logs_error_and_atomic_write_json(tmp_path, monkeypatch, caplog):
    target_json = tmp_path / "state.json"
    storage_utils.atomic_write_json(target_json, {"ok": True, "thai": "ทดสอบ"})
    assert target_json.exists()
    assert list(tmp_path.glob("*.tmp")) == []

    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
    monkeypatch.setattr(ai_synthesizer, "_is_feature_enabled", lambda: True)

    class _BrokenClient:
        def __init__(self, api_key=None):
            pass

        class interactions:
            @staticmethod
            def create(**kwargs):
                raise RuntimeError("boom quota")

    from google import genai
    monkeypatch.setattr(genai, "Client", _BrokenClient)

    with caplog.at_level(logging.WARNING, logger="NewsScheduler"):
        out = ai_synthesizer._call_gemini("hello")

    assert out is None
    assert "RuntimeError: boom quota" in (ai_synthesizer.get_last_ai_error() or "")
    assert "boom quota" in caplog.text


def test_non_numeric_speech_skipped_and_adaptive_exits_after_flash(tmp_path, monkeypatch):
    monkeypatch.setattr(alert_scheduler, "HISTORY_FILE", tmp_path / "alert_history.json")
    monkeypatch.setattr(alert_scheduler, "PENDING_REACTIONS_FILE", tmp_path / "pending_reactions.json")
    monkeypatch.setattr(alert_scheduler, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(alert_scheduler, "LOG_FILE", tmp_path / "logs" / "scheduler.log")
    monkeypatch.setattr(alert_scheduler, "load_feature_flags", lambda: {
        "enable_daily_brief": False,
        "enable_cluster_alerts": True,
        "enable_auto_reaction_tracker": True,
        "send_reality_check_discord": True,
        "enable_hybrid_ai": False,
    })

    fetch_calls = {"n": 0}
    monkeypatch.setattr(alert_scheduler, "fetch_actual_fast", lambda target_events=None: fetch_calls.__setitem__("n", fetch_calls["n"] + 1) or {})
    monkeypatch.setattr(alert_scheduler, "capture_price_snapshot", lambda: {"NQ": 21000.0, "US10Y": 4.4})

    now_ts = datetime.now(timezone.utc).timestamp()
    speech_ev = [
        {"id": "sp_warsh", "title": "FOMC Press Conference", "is_red_folder": True, "timestamp_utc": now_ts - 5, "forecast": None, "previous": None, "actual": None},
    ]
    history = alert_scheduler.load_alert_history()

    # Speech events must not trigger sniping polls, baseline capture, or 5s SNIPING interval
    assert alert_scheduler.check_and_send_post_news_flashes(speech_ev, history) == 0
    assert fetch_calls["n"] == 0
    assert alert_scheduler._capture_upcoming_baselines(speech_ev, now_ts=now_ts) == 0
    secs, mode = alert_scheduler.get_adaptive_interval(speech_ev, flash_sent={})
    assert secs == 900
    assert "SNIPING" not in mode

    # Numeric event already in flash_sent must also exit SNIPING immediately
    cpi_ev = [
        {"id": "cpi_done", "title": "CPI YoY", "is_red_folder": True, "timestamp_utc": now_ts - 5, "forecast": "3.7", "previous": "3.6", "actual": None},
    ]
    secs_done, mode_done = alert_scheduler.get_adaptive_interval(cpi_ev, flash_sent={"cpi_done": {"actual": "3.8%"}})
    assert secs_done == 900
    assert "SNIPING" not in mode_done


def test_reaction_tracker_skips_empty_snapshots_and_missing_actuals(tmp_path, monkeypatch):
    monkeypatch.setattr(alert_scheduler, "HISTORY_FILE", tmp_path / "alert_history.json")
    monkeypatch.setattr(alert_scheduler, "PENDING_REACTIONS_FILE", tmp_path / "pending_reactions.json")
    monkeypatch.setattr(alert_scheduler, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(alert_scheduler, "LOG_FILE", tmp_path / "logs" / "scheduler.log")
    live_file = tmp_path / "live_reactions.json"
    monkeypatch.setattr(reaction_logger, "REACTIONS_FILE", live_file)
    monkeypatch.setattr(alert_scheduler, "load_feature_flags", lambda: {
        "enable_daily_brief": False,
        "enable_cluster_alerts": True,
        "enable_auto_reaction_tracker": True,
        "send_reality_check_discord": True,
        "enable_hybrid_ai": False,
    })

    dispatched = []
    monkeypatch.setattr(alert_scheduler, "send_discord_payload", lambda p, w=None: (dispatched.append(p) or True, "ok"))

    # Failed market snapshot (all None prices) must not be saved as valid baseline
    monkeypatch.setattr(alert_scheduler, "capture_price_snapshot", lambda: {"captured_at": "2026-12-08T00:00:00Z", "NQ": None, "ES": None, "YM": None, "US10Y": None, "DXY": None})
    now_ts = datetime.now(timezone.utc).timestamp()
    ev = [{"id": "ev_null", "title": "CPI YoY", "is_red_folder": True, "timestamp_utc": now_ts + 20, "forecast": "3.7", "previous": "3.6"}]
    assert alert_scheduler._capture_upcoming_baselines(ev, now_ts=now_ts) == 0

    # Valid baseline but missing actual/verdict at T+60m must be dropped cleanly (not saved as fake IN-LINE)
    alert_scheduler.save_pending_reactions([{
        "event_id": "ev_no_actual",
        "event": "FOMC Press Conference",
        "timestamp_utc": now_ts - 3700,
        "consensus": "N/A",
        "previous": "N/A",
        "actual": None,
        "verdict": None,
        "baseline": {"NQ": 21000.0, "US10Y": 4.4},
        "shock_t5": {"NQ": 21010.0},
        "absorption_t15": {"NQ": 21020.0},
        "settled_t60": None,
        "sent_t15": False,
    }])
    monkeypatch.setattr(alert_scheduler, "capture_price_snapshot", lambda: {"NQ": 21030.0, "US10Y": 4.42})
    res = alert_scheduler.process_pending_reactions([], alert_scheduler.load_alert_history())

    assert res["completed"] == 0
    assert alert_scheduler.load_pending_reactions() == []
    assert reaction_logger.load_live_reactions("live") == []
    assert dispatched == []


def test_sniping_detects_revised_previous_in_flash_embed(tmp_path, monkeypatch):
    monkeypatch.setattr(alert_scheduler, "HISTORY_FILE", tmp_path / "alert_history.json")
    monkeypatch.setattr(alert_scheduler, "PENDING_REACTIONS_FILE", tmp_path / "pending_reactions.json")
    monkeypatch.setattr(alert_scheduler, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(alert_scheduler, "LOG_FILE", tmp_path / "logs" / "scheduler.log")
    monkeypatch.setattr(alert_scheduler, "load_feature_flags", lambda: {
        "enable_daily_brief": False,
        "enable_cluster_alerts": True,
        "enable_auto_reaction_tracker": False,
        "send_reality_check_discord": False,
        "enable_hybrid_ai": False,
    })

    from scripts import analyzer
    monkeypatch.setattr(analyzer, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(analyzer, "MEMORY_FILE", tmp_path / "macro_memory.json")
    monkeypatch.setattr(analyzer, "_find_matching_calendar_event", lambda _: None)
    monkeypatch.setattr(analyzer, "capture_price_snapshot", lambda: {"NQ": 21000.0, "US10Y": 4.4})

    dispatched = []
    monkeypatch.setattr(alert_scheduler, "send_discord_payload", lambda p, w=None: (dispatched.append(p) or True, "ok"))
    monkeypatch.setattr(
        alert_scheduler,
        "fetch_actual_fast",
        lambda target_events=None: {"id:nfp1": "180K", "prev_id:nfp1": "142K"},
    )

    now_ts = datetime.now(timezone.utc).timestamp()
    events = [{
        "id": "nfp1",
        "title": "Non-Farm Payrolls",
        "is_red_folder": True,
        "timestamp_utc": now_ts - 10,
        "date_utc": "2026-12-04T13:30:00+00:00",
        "forecast": "180K",
        "previous": "190K",
        "actual": None,
        "unit": "",
        "scale": "",
    }]
    history = alert_scheduler.load_alert_history()
    sent = alert_scheduler.check_and_send_post_news_flashes(events, history, webhook_url="https://discord.com/api/webhooks/1/2")

    assert sent == 1
    assert len(dispatched) == 1
    prev_field = [f for f in dispatched[0]["embeds"][0]["fields"] if "Previous" in f["name"]][0]
    assert "142K" in prev_field["value"]
    assert "190K" in prev_field["value"]


def test_multichannel_webhooks_rss_monitor_and_health_alerts(tmp_path, monkeypatch):
    # 1. Multi-channel webhook routing + fallback
    monkeypatch.setattr(discord_notifier, "ENV_PATH", tmp_path / ".env_missing")
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.com/api/webhooks/default/0")
    monkeypatch.setenv("DISCORD_WEBHOOK_URGENT", "https://discord.com/api/webhooks/urgent/1")
    monkeypatch.delenv("DISCORD_WEBHOOK_DIGEST", raising=False)
    monkeypatch.delenv("DISCORD_WEBHOOK_HEALTH", raising=False)

    assert discord_notifier.load_webhook_url("urgent") == "https://discord.com/api/webhooks/urgent/1"
    assert discord_notifier.load_webhook_url("digest") == "https://discord.com/api/webhooks/default/0"
    assert discord_notifier.load_webhook_url("health") == "https://discord.com/api/webhooks/default/0"

    monkeypatch.setenv("DISCORD_WEBHOOK_DIGEST", "https://discord.com/api/webhooks/digest/2")
    assert discord_notifier.load_webhook_url("digest") == "https://discord.com/api/webhooks/digest/2"
    assert discord_notifier.load_webhook_url("health") == "https://discord.com/api/webhooks/digest/2"

    # 2. Official RSS monitor dispatches fresh items once, deduplicates, and skips stale (>6h) items
    monkeypatch.setattr(alert_scheduler, "HISTORY_FILE", tmp_path / "alert_history.json")
    monkeypatch.setattr(alert_scheduler, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(alert_scheduler, "LOG_FILE", tmp_path / "logs" / "scheduler.log")
    monkeypatch.setattr(alert_scheduler, "load_feature_flags", lambda: {
        "enable_daily_brief": False,
        "enable_cluster_alerts": True,
        "enable_auto_reaction_tracker": False,
        "send_reality_check_discord": False,
        "enable_hybrid_ai": False,
        "enable_fed_rss_monitor": True,
        "enable_health_alerts": True,
    })

    now_ts = datetime.now(timezone.utc).timestamp()
    monkeypatch.setattr(alert_scheduler, "fetch_official_feeds", lambda source_group="all": [
        {
            "id": "rss_fresh_fomc",
            "source_key": "fed_monetary",
            "source_label": "Federal Reserve (Monetary Policy)",
            "title": "Federal Reserve issues FOMC statement",
            "summary": "The Committee decided to increase the target range as inflation remains elevated.",
            "link": "https://www.federalreserve.gov/fomc.htm",
            "date_bkk": "2026-12-10 02:00 น. (ไทย)",
            "date_ny": "2026-12-09 02:00 PM EST",
            "timestamp_utc": now_ts - 60,
        },
        {
            "id": "rss_stale_speech",
            "source_key": "fed_speeches",
            "source_label": "Federal Reserve (Speeches)",
            "title": "Fed Chair Warsh Speech",
            "summary": "Older speech from last week.",
            "link": "https://www.federalreserve.gov/old.htm",
            "date_bkk": "2026-12-01 02:00 น. (ไทย)",
            "date_ny": "2026-11-30 02:00 PM EST",
            "timestamp_utc": now_ts - 86400,
        },
    ])

    sent_calls = []
    monkeypatch.setattr(
        alert_scheduler,
        "send_discord_payload",
        lambda p, w=None: (sent_calls.append((p, w)) or True, "ok"),
    )

    history = alert_scheduler.load_alert_history()
    count1 = alert_scheduler.check_and_send_official_releases(history)
    assert count1 == 1
    assert len(sent_calls) == 1
    assert "[OFFICIAL TONE]" in sent_calls[0][0]["embeds"][0]["title"]
    assert sent_calls[0][1] == "https://discord.com/api/webhooks/urgent/1"

    # Second pass must deduplicate
    count2 = alert_scheduler.check_and_send_official_releases(history)
    assert count2 == 0
    assert len(sent_calls) == 1

    # 3. Daemon Health Alert fires at >= 3 failures and enforces cooldown
    assert alert_scheduler.report_daemon_health_issue("cal_err", "Feed Down", "Detail", 2, history) is False
    assert alert_scheduler.report_daemon_health_issue("cal_err", "Feed Down", "Detail", 3, history) is True
    assert len(sent_calls) == 2
    assert "[DAEMON HEALTH ALERT]" in sent_calls[1][0]["embeds"][0]["title"]
    assert sent_calls[1][1] == "https://discord.com/api/webhooks/digest/2"
    # Cooldown suppresses immediate repeat
    assert alert_scheduler.report_daemon_health_issue("cal_err", "Feed Down", "Detail", 4, history) is False
