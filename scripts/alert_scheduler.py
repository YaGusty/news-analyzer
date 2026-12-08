"""
Automated Alert Scheduler for News Analyzer
Monitors the Red Folder economic calendar and automatically dispatches:
1. Weekly Radar Kickoff (via dedicated weekly_radar workflow or Monday 07:00 AM BKK trigger)
2. T-60 Minutes Pre-News Alert (Forecast + Live Market Pulse)
3. T+5 Minutes Post-News Flash Alert (Actual Release Reaction & Active Sniping)
Prevents duplicate alerts using persistent history in data/calendar/alert_history.json.
Provides 24/7 crash-proof daemon loop, PID tracking, and file logging.
"""

import sys
import os
import json
import time
import argparse
import subprocess
import logging
from logging.handlers import RotatingFileHandler
from datetime import datetime, timezone, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.json"
HISTORY_FILE = PROJECT_ROOT / "data" / "calendar" / "alert_history.json"
PENDING_REACTIONS_FILE = PROJECT_ROOT / "data" / "calendar" / "pending_reactions.json"
PID_FILE = PROJECT_ROOT / "data" / "scheduler.pid"
LOG_DIR = PROJECT_ROOT / "data" / "logs"
LOG_FILE = LOG_DIR / "scheduler.log"

try:
    from scripts.calendar_fetcher import (
        get_calendar_events,
        BKK_TZ,
        fetch_actual_fast,
        format_event_value,
        group_simultaneous_events,
        match_actual_for_event,
        match_previous_for_event,
        titles_match_strict,
        is_numeric_release_event,
    )
    from scripts.analyzer import (
        analyze_forecast,
        analyze_flash,
        analyze_cluster_forecast,
        analyze_cluster_flash,
    )
    from scripts.market_pulse import get_market_pulse, capture_price_snapshot
    from scripts.reaction_logger import record_reaction_event
    from scripts.storage_utils import atomic_write_json, atomic_write_text
    from scripts.text_intel import (
        fetch_official_feeds,
        is_market_moving_release,
        analyze_official_release,
    )
    from scripts.discord_notifier import (
        format_forecast_embed,
        format_flash_embed,
        format_cluster_forecast_embed,
        format_cluster_flash_embed,
        format_weekly_radar_embed,
        format_daily_brief_embed,
        format_reaction_reality_embed,
        format_statement_tone_embed,
        format_health_alert_embed,
        send_discord_payload,
        load_webhook_url
    )
except ImportError:
    from calendar_fetcher import (
        get_calendar_events,
        BKK_TZ,
        fetch_actual_fast,
        format_event_value,
        group_simultaneous_events,
        match_actual_for_event,
        match_previous_for_event,
        titles_match_strict,
        is_numeric_release_event,
    )
    from analyzer import (
        analyze_forecast,
        analyze_flash,
        analyze_cluster_forecast,
        analyze_cluster_flash,
    )
    from market_pulse import get_market_pulse, capture_price_snapshot
    from reaction_logger import record_reaction_event
    from storage_utils import atomic_write_json, atomic_write_text
    from text_intel import (
        fetch_official_feeds,
        is_market_moving_release,
        analyze_official_release,
    )
    from discord_notifier import (
        format_forecast_embed,
        format_flash_embed,
        format_cluster_forecast_embed,
        format_cluster_flash_embed,
        format_weekly_radar_embed,
        format_daily_brief_embed,
        format_reaction_reality_embed,
        format_statement_tone_embed,
        format_health_alert_embed,
        send_discord_payload,
        load_webhook_url
    )


def load_feature_flags() -> dict:
    """Load V2/V3 feature flags from config.json with safe defaults."""
    defaults = {
        "enable_daily_brief": True,
        "enable_cluster_alerts": True,
        "enable_auto_reaction_tracker": True,
        "send_reality_check_discord": True,
        "enable_hybrid_ai": True,
        "enable_fed_rss_monitor": True,
        "enable_health_alerts": True,
    }
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            features = cfg.get("features", {})
            for k in defaults:
                if k in features:
                    defaults[k] = bool(features[k])
        except Exception:
            pass
    return defaults


# ---------------------------------------------------------------------------
# Logging & Process Management (24/7 Resilience)
# ---------------------------------------------------------------------------

def get_scheduler_logger():
    """Configure and return logger with rotating file and safe stream output."""
    logger = logging.getLogger("NewsScheduler")
    if not logger.handlers:
        logger.setLevel(logging.INFO)
        formatter = logging.Formatter("[%(asctime)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
        
        # Rotating File Handler (5 MB, 3 backups), resilient to locked/read-only log files
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            fh = RotatingFileHandler(LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
            fh.setFormatter(formatter)
            logger.addHandler(fh)
        except Exception:
            pass
        
        # Console output only when a real terminal is attached
        try:
            if sys.stdout and hasattr(sys.stdout, "isatty") and sys.stdout.isatty():
                ch = logging.StreamHandler(sys.stdout)
                ch.setFormatter(formatter)
                logger.addHandler(ch)
        except Exception:
            pass

        if not logger.handlers:
            logger.addHandler(logging.NullHandler())
            
    return logger


def is_pid_running(pid: int) -> bool:
    """Check if process ID is actively running."""
    if not pid or pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if handle:
                exit_code = ctypes.c_ulong()
                kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
                kernel32.CloseHandle(handle)
                return exit_code.value == 259  # STILL_ACTIVE
            return False
        except Exception:
            return False
    else:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


def kill_pid(pid: int) -> bool:
    """Terminate process cleanly."""
    if not is_pid_running(pid):
        return False
    if sys.platform == "win32":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(1, False, pid)  # PROCESS_TERMINATE
            if handle:
                kernel32.TerminateProcess(handle, 0)
                kernel32.CloseHandle(handle)
                return True
        except Exception:
            pass
        try:
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
            return True
        except Exception:
            return False
    else:
        try:
            os.kill(pid, 15)  # SIGTERM
            return True
        except Exception:
            return False


def write_pid_file(pid: int = None):
    """Write current PID to file atomically."""
    curr_pid = pid or os.getpid()
    atomic_write_text(PID_FILE, str(curr_pid))


def read_pid_file() -> int | None:
    """Read PID from file if exists and valid."""
    if PID_FILE.exists():
        try:
            with open(PID_FILE, "r", encoding="utf-8") as f:
                content = f.read().strip()
                if content.isdigit():
                    return int(content)
        except Exception:
            return None
    return None


def remove_pid_file():
    """Remove PID file safely."""
    try:
        if PID_FILE.exists():
            PID_FILE.unlink()
    except Exception:
        pass


def get_daemon_status() -> dict:
    """Retrieve full background daemon status, PID, and latest logs."""
    pid = read_pid_file()
    running = False
    if pid:
        if is_pid_running(pid):
            running = True
        else:
            remove_pid_file()
            pid = None
            
    log_tail = []
    if LOG_FILE.exists():
        try:
            with open(LOG_FILE, "r", encoding="utf-8", errors="ignore") as f:
                lines = f.readlines()
                log_tail = [line.strip() for line in lines[-12:] if line.strip()]
        except Exception:
            pass
            
    return {
        "running": running,
        "pid": pid,
        "log_file": str(LOG_FILE),
        "log_tail": log_tail
    }


def start_background_daemon() -> tuple[bool, str]:
    """Launch detached background daemon process without a window."""
    status = get_daemon_status()
    if status["running"]:
        return False, f"Daemon is already running (PID: {status['pid']})"
        
    python_exe = sys.executable
    cmd = [python_exe, str(PROJECT_ROOT / "scripts" / "main.py"), "scheduler", "--daemon"]
    
    creationflags = 0
    if sys.platform == "win32":
        creationflags = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
        
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        creationflags=creationflags,
        close_fds=(sys.platform != "win32")
    )
    write_pid_file(proc.pid)
    time.sleep(1.0)
    if is_pid_running(proc.pid):
        return True, f"Daemon successfully started in background (PID: {proc.pid})"
    else:
        return False, "Daemon process exited immediately. Check data/logs/scheduler.log for errors."


def stop_background_daemon() -> tuple[bool, str]:
    """Stop the background daemon process."""
    status = get_daemon_status()
    if not status["running"]:
        remove_pid_file()
        return False, "Daemon is not currently running."
        
    pid = status["pid"]
    success = kill_pid(pid)
    remove_pid_file()
    if success:
        return True, f"Daemon stopped successfully (PID: {pid})"
    return False, f"Failed to terminate daemon (PID: {pid})"


# ---------------------------------------------------------------------------
# Alert History & Universal De-duplication
# ---------------------------------------------------------------------------

def load_alert_history() -> dict:
    """Load sent alert history."""
    default_hist = {
        "weekly_sent": [],
        "daily_sent": [],
        "forecast_sent": {},
        "flash_sent": {},
        "rss_sent": {},
        "health_alerts": {},
        "health_state": {},
    }
    if HISTORY_FILE.exists():
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            for k, v in default_hist.items():
                if k not in data:
                    data[k] = v
            return data
        except Exception:
            return default_hist
    return default_hist


def _prune_alert_history(history: dict, keep_days: int = 90) -> dict:
    """Prune old entries from alert history to keep the state file bounded."""
    if not isinstance(history, dict):
        return {
            "weekly_sent": [],
            "daily_sent": [],
            "forecast_sent": {},
            "flash_sent": {},
            "rss_sent": {},
            "health_alerts": {},
            "health_state": {},
        }

    weekly = history.get("weekly_sent")
    if isinstance(weekly, list) and len(weekly) > 52:
        history["weekly_sent"] = weekly[-52:]

    daily = history.get("daily_sent")
    if isinstance(daily, list) and len(daily) > 90:
        history["daily_sent"] = daily[-90:]

    cutoff = datetime.now(timezone.utc) - timedelta(days=keep_days)
    for bucket_key in ("forecast_sent", "flash_sent", "rss_sent", "health_alerts"):
        bucket = history.get(bucket_key)
        if not isinstance(bucket, dict):
            continue
        pruned = {}
        for k, entry in bucket.items():
            if not isinstance(entry, dict):
                pruned[k] = entry
                continue
            trig = entry.get("triggered_at")
            if not trig:
                pruned[k] = entry
                continue
            try:
                dt = datetime.fromisoformat(str(trig).replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                if dt >= cutoff:
                    pruned[k] = entry
            except Exception:
                pruned[k] = entry
        history[bucket_key] = pruned
    return history


def save_alert_history(history: dict):
    """Prune stale records and save sent alert history atomically."""
    _prune_alert_history(history)
    atomic_write_json(HISTORY_FILE, history)


def load_pending_reactions() -> list:
    """Load persistent state for Auto Live Reaction Tracker (T-1m -> T+60m)."""
    if PENDING_REACTIONS_FILE.exists():
        try:
            with open(PENDING_REACTIONS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
        except Exception:
            return []
    return []


def save_pending_reactions(pending: list):
    """Persist pending reaction tracking records atomically."""
    atomic_write_json(PENDING_REACTIONS_FILE, pending)


def _has_valid_price_data(snapshot: dict | None) -> bool:
    """Return True if a price snapshot contains at least one non-null market quote."""
    return isinstance(snapshot, dict) and any(
        snapshot.get(k) is not None for k in ("NQ", "ES", "YM", "US10Y", "DXY")
    )


def _event_uid(event: dict) -> str:
    return str(event.get("id") or f"{event.get('title')}_{event.get('date_utc', '')}")


def _upsert_pending_reaction(event: dict, baseline: dict = None, actual: str = None, verdict: str = None):
    """Create or update a pending live reaction tracking entry."""
    pending = load_pending_reactions()
    ev_id = _event_uid(event)
    target = None
    for item in pending:
        if item.get("event_id") == ev_id:
            target = item
            break

    valid_baseline = baseline if _has_valid_price_data(baseline) else None

    if target is None:
        target = {
            "event_id": ev_id,
            "event": event.get("title", "US Macro Event"),
            "timestamp_utc": event.get("timestamp_utc", datetime.now(timezone.utc).timestamp()),
            "date_bkk": event.get("date_bkk", "-"),
            "date_ny": event.get("date_ny", "-"),
            "consensus": format_event_value(event.get("forecast"), event.get("unit"), event.get("scale")) if event.get("forecast") is not None else "N/A",
            "previous": format_event_value(event.get("previous"), event.get("unit"), event.get("scale")) if event.get("previous") is not None else "N/A",
            "actual": actual,
            "verdict": verdict,
            "baseline": valid_baseline,
            "shock_t5": None,
            "absorption_t15": None,
            "settled_t60": None,
            "sent_t15": False,
        }
        pending.append(target)
    else:
        if valid_baseline and not _has_valid_price_data(target.get("baseline")):
            target["baseline"] = valid_baseline
        if actual is not None:
            target["actual"] = actual
        if verdict is not None:
            target["verdict"] = verdict

    save_pending_reactions(pending)
    return target


def record_manual_alert_sent(alert_type: str, event_title: str, time_bkk: str = None, actual: str = None):
    """
    Record manually sent alert into history to prevent automated scheduler duplication.
    Cross-references current calendar events to bind exact event_ids.
    """
    history = load_alert_history()
    now_utc = datetime.now(timezone.utc)
    t_clean = event_title.strip().lower()
    
    events = get_calendar_events(high_only=True)
    matched_ids = []
    for e in events:
        if titles_match_strict(event_title, e.get("title", "")):
            e_id = _event_uid(e)
            matched_ids.append((e_id, e.get("title"), e.get("date_bkk")))
            
    # Generic fallback key for today
    today_key = f"manual_{t_clean}_{now_utc.strftime('%Y%m%d')}"
    
    if alert_type == "forecast":
        if "forecast_sent" not in history:
            history["forecast_sent"] = {}
        history["forecast_sent"][today_key] = {
            "event": event_title,
            "triggered_at": now_utc.isoformat(),
            "time_bkk": time_bkk or "-",
            "source": "manual"
        }
        for e_id, name, bkk in matched_ids:
            history["forecast_sent"][e_id] = {
                "event": name,
                "triggered_at": now_utc.isoformat(),
                "time_bkk": bkk or time_bkk or "-",
                "source": "manual"
            }
    elif alert_type == "flash":
        if "flash_sent" not in history:
            history["flash_sent"] = {}
        history["flash_sent"][today_key] = {
            "event": event_title,
            "actual": str(actual),
            "triggered_at": now_utc.isoformat(),
            "source": "manual"
        }
        for e_id, name, _ in matched_ids:
            history["flash_sent"][e_id] = {
                "event": name,
                "actual": str(actual),
                "triggered_at": now_utc.isoformat(),
                "source": "manual"
            }
            
    save_alert_history(history)


# ---------------------------------------------------------------------------
# Alert Dispatch Engines
# ---------------------------------------------------------------------------

def _dispatch_discord(payload: dict, webhook_url: str = None, channel: str = None) -> tuple[bool, str]:
    """Resolve optional channel-specific webhook while preserving 2-arg send_discord_payload mocks."""
    resolved_url = webhook_url if webhook_url else (load_webhook_url(channel=channel) or None)
    return send_discord_payload(payload, resolved_url)


def check_and_send_weekly_radar(history: dict, webhook_url: str = None, force: bool = False) -> bool:
    """
    Check if weekly radar should be dispatched for this week.
    Automatically fires every Monday morning (from 07:00 AM BKK time).
    """
    logger = get_scheduler_logger()
    now_bkk = datetime.now(BKK_TZ)
    week_id = now_bkk.strftime("%Y-W%W")
    
    if not force:
        if week_id in history.get("weekly_sent", []):
            return False
            
        # Automatic trigger: Monday from 07:00 BKK onwards (or Tuesday fallback)
        if now_bkk.weekday() not in (0, 1):
            return False
        if now_bkk.weekday() == 0 and now_bkk.hour < 7:
            return False
        
    logger.info(f"📡 Dispatching Automated Weekly Radar for {week_id}...")
    events = get_calendar_events(force_refresh=True, high_only=True)
    payload = format_weekly_radar_embed(events)
    
    ok, msg = _dispatch_discord(payload, webhook_url, channel="digest")
    logger.info(f"Weekly Radar Dispatch: {msg}")
    
    if ok:
        if "weekly_sent" not in history:
            history["weekly_sent"] = []
        if week_id not in history["weekly_sent"]:
            history["weekly_sent"].append(week_id)
        save_alert_history(history)
        return True
    return False


def check_and_send_daily_brief(events: list, history: dict, webhook_url: str = None, force: bool = False) -> bool:
    """
    Send Today's Red Folder Morning Brief at 08:00-09:30 AM BKK (only if today has Red Folder events, unless forced).
    """
    flags = load_feature_flags()
    if not force and not flags.get("enable_daily_brief", True):
        return False

    logger = get_scheduler_logger()
    now_bkk = datetime.now(BKK_TZ)
    today_id = now_bkk.strftime("%Y-%m-%d")

    if not force:
        if today_id in history.get("daily_sent", []):
            return False
        if not (8 <= now_bkk.hour < 10):
            return False

    today_date = now_bkk.date()
    today_events = [
        e for e in events
        if e.get("is_red_folder") and datetime.fromtimestamp(e.get("timestamp_utc", 0), tz=BKK_TZ).date() == today_date
    ]
    if not today_events and not force:
        return False

    logger.info(f"🌅 Dispatching Daily Morning Brief for {today_id} ({len(today_events)} events)...")
    pulse = get_market_pulse()
    payload = format_daily_brief_embed(today_events, pulse=pulse)
    ok, msg = _dispatch_discord(payload, webhook_url, channel="digest")
    logger.info(f"Daily Morning Brief Dispatch: {msg}")

    if ok:
        if "daily_sent" not in history:
            history["daily_sent"] = []
        if today_id not in history["daily_sent"]:
            history["daily_sent"].append(today_id)
        save_alert_history(history)
        return True
    return False


def check_and_send_pre_news_alerts(events: list, history: dict, webhook_url: str = None) -> int:
    """
    Check for events occurring within 5 to 65 minutes.
    Supports Cluster Pre-News Forecast bundling when simultaneous events share a timestamp window.
    """
    logger = get_scheduler_logger()
    flags = load_feature_flags()
    use_ai = flags.get("enable_hybrid_ai", True)
    use_cluster = flags.get("enable_cluster_alerts", True)

    now_utc = datetime.now(timezone.utc)
    now_ts = now_utc.timestamp()
    forecast_sent = history.get("forecast_sent", {})
    sent_count = 0

    candidates = []
    for event in events:
        if not event.get("is_red_folder"):
            continue
        event_id = _event_uid(event)
        if event_id in forecast_sent:
            continue
        minutes_until = (event.get("timestamp_utc", 0) - now_ts) / 60
        if 5 <= minutes_until <= 65:
            candidates.append(event)

    if not candidates:
        return 0

    clusters = group_simultaneous_events(candidates) if use_cluster else [[c] for c in candidates]

    for cluster in clusters:
        if len(cluster) >= 2:
            titles = ", ".join(e.get("title", "-") for e in cluster)
            logger.info(f"🔴 T-60 Cluster Alert Triggered ({len(cluster)} events): {titles}")
            cluster_analysis = analyze_cluster_forecast(cluster, use_ai=use_ai)
            payload = format_cluster_forecast_embed(cluster_analysis)
            ok, msg = _dispatch_discord(payload, webhook_url, channel="urgent")
            logger.info(f"Cluster Forecast Dispatch: {msg}")
            if ok:
                for ev in cluster:
                    ev_id = _event_uid(ev)
                    forecast_sent[ev_id] = {
                        "event": ev["title"],
                        "triggered_at": now_utc.isoformat(),
                        "time_bkk": ev.get("date_bkk"),
                        "cluster": True,
                    }
                    sent_count += 1
                history["forecast_sent"] = forecast_sent
                save_alert_history(history)
        else:
            event = cluster[0]
            event_id = _event_uid(event)
            minutes_until = (event.get("timestamp_utc", 0) - now_ts) / 60
            logger.info(f"🔴 T-60 Alert Triggered for: {event['title']} ({minutes_until:.1f} mins away)")

            analysis = analyze_forecast(
                event_name=event["title"],
                consensus=format_event_value(event.get("forecast"), event.get("unit"), event.get("scale")) if event.get("forecast") is not None else None,
                previous=format_event_value(event.get("previous"), event.get("unit"), event.get("scale")) if event.get("previous") is not None else None,
                period=str(event.get("period", "")),
                use_ai=use_ai,
            )

            payload = format_forecast_embed(analysis)
            ok, msg = _dispatch_discord(payload, webhook_url, channel="urgent")
            logger.info(f"Forecast Alert Dispatch: {msg}")

            if ok:
                forecast_sent[event_id] = {
                    "event": event["title"],
                    "triggered_at": now_utc.isoformat(),
                    "time_bkk": event.get("date_bkk")
                }
                history["forecast_sent"] = forecast_sent
                save_alert_history(history)
                sent_count += 1

    return sent_count


def get_adaptive_interval(
    events: list,
    default_interval: int = 60,
    pending_reactions: list = None,
    flash_sent: dict = None,
) -> tuple[int, str]:
    """
    Calculate dynamic sleep interval across sniping, pre-news watch, and pending reaction checkpoints:
    1. Active Sniping ([-3 mins, +3 mins]): Poll every 5s
    2. Delayed Sniping ([+3 mins, +10 mins]): Poll every 10s
    3. Pre-News Window ([-60 mins, -3 mins]): Wake up cleanly for T-1m baseline & T-3m snipe
    4. Pending Reaction Checkpoints (T+5m, T+15m, T+60m): Wake up on schedule
    5. Normal Idle Window (> 1h): Sleep up to 15m
    """
    now_ts = datetime.now(timezone.utc).timestamp()
    rf_events = [e for e in events if e.get("is_red_folder")]

    nearest_diff = None
    nearest_event = None

    for e in rf_events:
        e_ts = e.get("timestamp_utc", 0)
        diff = now_ts - e_ts  # negative = upcoming, positive = passed
        ev_id = _event_uid(e)
        already_flashed = bool(flash_sent and ev_id in flash_sent)

        if is_numeric_release_event(e) and not already_flashed and e.get("actual") is None:
            if -180 <= diff <= 180:
                return 5, f"🚀 SNIPING (Active News Window: {e['title']} | T{diff:+.0f}s | Poll every 5s)"

            if 180 < diff <= 600:
                return 10, f"⏳ SNIPING_DELAYED (Waiting for delayed actual: {e['title']} | T+{diff:.0f}s | Poll every 10s)"

        if diff < 0:
            if nearest_diff is None or diff > nearest_diff:
                nearest_diff = diff
                nearest_event = e

    # Check next pending reaction checkpoint (T+5m / T+15m / T+60m)
    min_checkpoint_sleep = None
    if pending_reactions:
        for pr in pending_reactions:
            base_ts = pr.get("timestamp_utc", 0)
            elapsed = now_ts - base_ts
            targets = []
            if pr.get("shock_t5") is None:
                targets.append(300 - elapsed)
            if pr.get("absorption_t15") is None:
                targets.append(900 - elapsed)
            if pr.get("settled_t60") is None:
                targets.append(3600 - elapsed)
            for rem in targets:
                wait_s = max(5, int(rem))
                if min_checkpoint_sleep is None or wait_s < min_checkpoint_sleep:
                    min_checkpoint_sleep = wait_s

    if nearest_diff is not None:
        secs_until = abs(nearest_diff)
        mins_until = secs_until / 60

        if 180 < secs_until <= 3600:
            sleep_time = min(300, max(5, int(secs_until - 180)))
            if min_checkpoint_sleep is not None:
                sleep_time = min(sleep_time, min_checkpoint_sleep)
            return sleep_time, f"👀 PRE_NEWS (Next: {nearest_event['title']} in {mins_until:.1f}m | Check every {sleep_time}s)"

        secs_until_t60 = secs_until - 3600
        sleep_time = min(900, max(60, int(secs_until_t60)))
        if min_checkpoint_sleep is not None:
            sleep_time = min(sleep_time, min_checkpoint_sleep)
        return sleep_time, f"💤 NORMAL (Next: {nearest_event['title']} in {mins_until:.1f}m | Sleep {sleep_time//60}m)"

    if min_checkpoint_sleep is not None:
        sleep_time = min(900, min_checkpoint_sleep)
        return sleep_time, f"📈 TRACKING_REACTIONS (Pending T+5m/15m/60m checkpoint | Sleep {sleep_time}s)"

    return 900, "IDLE (All today's events completed | Sleep 15m)"


def get_sniping_interval(events: list, default_interval: int = 60) -> int:
    """Compatibility wrapper returning integer sleep seconds."""
    secs, _ = get_adaptive_interval(events, default_interval)
    return secs


def _dispatch_cluster_or_single_flash(
    released_pairs: list[tuple[dict, str]],
    history: dict,
    webhook_url: str = None,
    use_ai: bool = True,
    use_cluster: bool = True,
    track_reactions: bool = True,
    revised_previous_map: dict = None,
    pre_previous_map: dict = None,
) -> int:
    """Dispatch either one Cluster Flash embed (>=2 simultaneous items) or single Flash embeds."""
    logger = get_scheduler_logger()
    flash_sent = history.get("flash_sent", {})
    sent_count = 0
    rev_map = revised_previous_map or {}
    pre_map = pre_previous_map or {}

    def _prev_pair(ev):
        ev_id = _event_uid(ev)
        unit, scale = ev.get("unit"), ev.get("scale")
        prior_raw = pre_map.get(ev_id, ev.get("original_previous"))
        new_raw = rev_map.get(ev_id, ev.get("previous"))
        prior_fmt = format_event_value(prior_raw, unit, scale) if prior_raw is not None else None
        new_fmt = format_event_value(new_raw, unit, scale) if new_raw is not None else None
        return new_fmt, prior_fmt

    if use_cluster and len(released_pairs) >= 2:
        requests_list = []
        for ev, act in released_pairs:
            prev_fmt, prior_fmt = _prev_pair(ev)
            requests_list.append({
                "event_name": ev["title"],
                "actual": format_event_value(act, ev.get("unit"), ev.get("scale")),
                "consensus": format_event_value(ev.get("forecast"), ev.get("unit"), ev.get("scale")) if ev.get("forecast") is not None else None,
                "previous": prev_fmt,
                "prior_previous": prior_fmt,
            })

        cluster_flash = analyze_cluster_flash(requests_list, use_ai=use_ai)
        payload = format_cluster_flash_embed(cluster_flash)
        ok, msg = _dispatch_discord(payload, webhook_url, channel="urgent")
        logger.info(f"⚡ [CLUSTER FLASH] Dispatch ({len(released_pairs)} events): {msg}")

        if ok:
            now_iso = datetime.now(timezone.utc).isoformat()
            snap = cluster_flash.get("live_snapshot")
            valid_snap = snap if _has_valid_price_data(snap) else None
            for (ev, act), item_flash in zip(released_pairs, cluster_flash.get("items", [])):
                ev["actual"] = act
                ev_id = _event_uid(ev)
                flash_sent[ev_id] = {
                    "event": ev["title"],
                    "actual": str(act),
                    "triggered_at": now_iso,
                    "cluster": True,
                }
                sent_count += 1
                if track_reactions:
                    _upsert_pending_reaction(
                        ev,
                        baseline=valid_snap,
                        actual=item_flash.get("actual"),
                        verdict=item_flash.get("verdict"),
                    )
            history["flash_sent"] = flash_sent
            save_alert_history(history)
        return sent_count

    for ev, act in released_pairs:
        ev_id = _event_uid(ev)
        prev_fmt, prior_fmt = _prev_pair(ev)
        logger.info(f"⚡ [INSTANT FLASH] Triggered for: {ev['title']} (Actual: {act})")
        flash = analyze_flash(
            event_name=ev["title"],
            actual=format_event_value(act, ev.get("unit"), ev.get("scale")),
            consensus=format_event_value(ev.get("forecast"), ev.get("unit"), ev.get("scale")) if ev.get("forecast") is not None else None,
            previous=prev_fmt,
            use_ai=use_ai,
            prior_previous=prior_fmt,
        )
        payload = format_flash_embed(flash)
        ok, msg = _dispatch_discord(payload, webhook_url, channel="urgent")
        logger.info(f"Flash Alert Dispatch: {msg}")
        if ok:
            ev["actual"] = act
            flash_sent[ev_id] = {
                "event": ev["title"],
                "actual": str(act),
                "triggered_at": datetime.now(timezone.utc).isoformat(),
            }
            history["flash_sent"] = flash_sent
            save_alert_history(history)
            sent_count += 1
            if track_reactions:
                snap = flash.get("live_snapshot")
                _upsert_pending_reaction(
                    ev,
                    baseline=snap if _has_valid_price_data(snap) else None,
                    actual=flash.get("actual"),
                    verdict=flash.get("verdict"),
                )

    return sent_count


def _fetch_actuals_for_targets(target_events: list[dict]) -> dict:
    """Call fetch_actual_fast with target_events while staying compatible with 0-arg mocks."""
    try:
        return fetch_actual_fast(target_events=target_events)
    except TypeError:
        return fetch_actual_fast()


def check_and_send_post_news_flashes(events: list, history: dict, webhook_url: str = None) -> int:
    """
    Unified Non-Blocking Cluster Sniping for events in release window ([-3 mins, +45 mins]).
    Polls once per 5s tick across ALL events in a simultaneous cluster and dispatches together.
    """
    logger = get_scheduler_logger()
    flags = load_feature_flags()
    use_ai = flags.get("enable_hybrid_ai", True)
    use_cluster = flags.get("enable_cluster_alerts", True)
    track_reactions = flags.get("enable_auto_reaction_tracker", True)

    now_ts = datetime.now(timezone.utc).timestamp()
    flash_sent = history.get("flash_sent", {})
    sent_count = 0

    candidates = []
    for event in events:
        if not event.get("is_red_folder") or not is_numeric_release_event(event):
            continue
        ev_id = _event_uid(event)
        if ev_id in flash_sent:
            continue
        diff_secs = now_ts - event.get("timestamp_utc", 0)
        if -180 <= diff_secs <= 2700:
            candidates.append(event)

    if not candidates:
        return 0

    baselined_ids = set()
    if track_reactions:
        baselined_ids = {p.get("event_id") for p in load_pending_reactions() if _has_valid_price_data(p.get("baseline"))}

    clusters = group_simultaneous_events(candidates) if use_cluster else [[c] for c in candidates]

    for cluster in clusters:
        actuals_found = {}
        pre_previous_map = {_event_uid(ev): ev.get("previous") for ev in cluster}
        revised_previous_map = {}
        missing = []
        any_in_active_snipe = False
        cluster_now_ts = datetime.now(timezone.utc).timestamp()

        for ev in cluster:
            ev_id = _event_uid(ev)
            act = ev.get("actual")
            diff_secs = cluster_now_ts - ev.get("timestamp_utc", 0)
            if act is not None and str(act).strip() != "":
                actuals_found[ev_id] = act
            else:
                missing.append(ev)
                if -180 <= diff_secs <= 300:
                    any_in_active_snipe = True

        # 1. Unified non-blocking sniping loop for the whole cluster
        if missing and any_in_active_snipe:
            titles = ", ".join(e["title"] for e in missing)
            logger.info(f"🎯 Cluster Sniping Window ({len(missing)} events): {titles}. Polling every 5s...")
            start_loop = time.time()
            max_loop_secs = 360
            first_capture_at = None
            sibling_grace_secs = 20

            while time.time() - start_loop < max_loop_secs and missing:
                loop_now_ts = datetime.now(timezone.utc).timestamp()

                # Capture T-1m baseline at most once per event (before polling starts at T-10s)
                if track_reactions:
                    need_baseline = [
                        ev for ev in missing
                        if _event_uid(ev) not in baselined_ids
                        and -120 <= (loop_now_ts - ev.get("timestamp_utc", 0)) <= 10
                    ]
                    if need_baseline:
                        snap = capture_price_snapshot()
                        if _has_valid_price_data(snap):
                            for ev in need_baseline:
                                _upsert_pending_reaction(ev, baseline=snap)
                                baselined_ids.add(_event_uid(ev))

                ready_to_poll = any((loop_now_ts - ev.get("timestamp_utc", 0)) >= -10 for ev in missing)

                if ready_to_poll:
                    new_acts = _fetch_actuals_for_targets(missing)
                    still_missing = []
                    for ev in missing:
                        cand = match_actual_for_event(ev, new_acts)
                        if cand is not None and str(cand).strip() != "":
                            ev_id = _event_uid(ev)
                            actuals_found[ev_id] = cand
                            new_prev = match_previous_for_event(ev, new_acts)
                            if new_prev is not None:
                                revised_previous_map[ev_id] = new_prev
                            logger.info(f"⚡ Captured actual for {ev['title']}: {cand}")
                            if first_capture_at is None:
                                first_capture_at = time.time()
                        else:
                            still_missing.append(ev)
                    missing = still_missing

                if not missing:
                    break
                if first_capture_at is not None and (time.time() - first_capture_at) >= sibling_grace_secs:
                    break
                time.sleep(5)

        # 2. General fallback check for passed events (0 to 45 mins) using fresh timestamp
        if missing:
            post_snipe_now_ts = datetime.now(timezone.utc).timestamp()
            passed_missing = [ev for ev in missing if 0 <= (post_snipe_now_ts - ev.get("timestamp_utc", 0)) <= 2700]
            if passed_missing:
                new_acts = _fetch_actuals_for_targets(passed_missing)
                for ev in passed_missing:
                    cand = match_actual_for_event(ev, new_acts)
                    if cand is not None and str(cand).strip() != "":
                        ev_id = _event_uid(ev)
                        actuals_found[ev_id] = cand
                        new_prev = match_previous_for_event(ev, new_acts)
                        if new_prev is not None:
                            revised_previous_map[ev_id] = new_prev

        # 3. Dispatch released events in this cluster
        released_pairs = [(ev, actuals_found[_event_uid(ev)]) for ev in cluster if _event_uid(ev) in actuals_found]
        if released_pairs:
            sent_count += _dispatch_cluster_or_single_flash(
                released_pairs,
                history,
                webhook_url=webhook_url,
                use_ai=use_ai,
                use_cluster=use_cluster,
                track_reactions=track_reactions,
                revised_previous_map=revised_previous_map,
                pre_previous_map=pre_previous_map,
            )

    return sent_count


def _capture_upcoming_baselines(events: list, now_ts: float = None) -> int:
    """Capture T-1m baseline once per upcoming numeric Red Folder event in [-120s, +45s]."""
    logger = get_scheduler_logger()
    now_val = now_ts if now_ts is not None else datetime.now(timezone.utc).timestamp()
    pending = load_pending_reactions()
    existing_with_baseline = {p.get("event_id") for p in pending if _has_valid_price_data(p.get("baseline"))}

    targets = []
    for ev in events:
        if not ev.get("is_red_folder") or not is_numeric_release_event(ev):
            continue
        ev_id = _event_uid(ev)
        diff_secs = now_val - ev.get("timestamp_utc", 0)
        if -120 <= diff_secs <= 45 and ev_id not in existing_with_baseline:
            targets.append(ev)

    if not targets:
        return 0

    snap = capture_price_snapshot()
    if not _has_valid_price_data(snap):
        logger.warning("⚠️ Baseline capture skipped: market quote snapshot returned no valid prices.")
        return 0

    for ev in targets:
        _upsert_pending_reaction(ev, baseline=snap)
        logger.info(f"📸 Captured T-1m Baseline for {ev['title']} (NQ={snap.get('NQ')}, US10Y={snap.get('US10Y')})")
    return len(targets)


def process_pending_reactions(events: list, history: dict, webhook_url: str = None) -> dict:
    """
    Auto Live Reaction Tracker state machine:
    T-1m (baseline) -> T+5m (shock) -> T+15m (absorption/whipsaw) -> T+60m (settled & save to live_reactions.json).
    """
    flags = load_feature_flags()
    if not flags.get("enable_auto_reaction_tracker", True):
        return {"baselines_captured": 0, "checkpoints_updated": 0, "completed": 0}

    logger = get_scheduler_logger()
    send_reality = flags.get("send_reality_check_discord", True)
    now_ts = datetime.now(timezone.utc).timestamp()

    # 1. Capture T-1m baseline for upcoming Red Folder events within [-120s, +45s]
    baselines_captured = _capture_upcoming_baselines(events, now_ts=now_ts)

    # 2. Advance pending checkpoints (T+5m, T+15m, T+60m)
    pending = load_pending_reactions()
    if not pending:
        return {"baselines_captured": baselines_captured, "checkpoints_updated": 0, "completed": 0}

    remaining = []
    checkpoints_updated = 0
    completed = 0
    snapshot_cache = None

    def get_snap():
        nonlocal snapshot_cache
        if snapshot_cache is None:
            snapshot_cache = capture_price_snapshot()
        return snapshot_cache

    for item in pending:
        ev_ts = item.get("timestamp_utc", 0)
        elapsed = now_ts - ev_ts
        has_valid_baseline = _has_valid_price_data(item.get("baseline"))
        has_actual = item.get("actual") not in (None, "", "-") and bool(item.get("verdict"))

        # Expire orphaned entries older than 3 hours without valid baseline/actual
        if elapsed > 10800 and not (has_valid_baseline and has_actual):
            continue

        if elapsed >= 300 and item.get("shock_t5") is None:
            snap = get_snap()
            if _has_valid_price_data(snap):
                item["shock_t5"] = snap
                checkpoints_updated += 1
                logger.info(f"📊 Captured T+5m Reaction for {item['event']}")

        if elapsed >= 900 and item.get("absorption_t15") is None:
            snap = get_snap()
            if _has_valid_price_data(snap):
                item["absorption_t15"] = snap
                checkpoints_updated += 1
                logger.info(f"📊 Captured T+15m Reaction for {item['event']}")

            if send_reality and not item.get("sent_t15") and has_valid_baseline and has_actual and item.get("absorption_t15"):
                # Preview whipsaw status at T+15m
                base = item["baseline"]
                t5 = item["shock_t5"] or {}
                t15 = item["absorption_t15"] or {}
                preview = dict(item)
                preview["shock_t5"] = _compute_preview_deltas(t5, base)
                preview["absorption_t15"] = _compute_preview_deltas(t15, base)
                nq5 = preview["shock_t5"].get("nq_pts")
                nq15 = preview["absorption_t15"].get("nq_pts")
                preview["whipsaw_detected"] = bool(
                    nq5 is not None and nq15 is not None and ((nq5 > 30 and nq15 < -20) or (nq5 < -30 and nq15 > 20))
                )
                payload = format_reaction_reality_embed(preview, stage="T+15m")
                ok, msg = _dispatch_discord(payload, webhook_url, channel="digest")
                logger.info(f"T+15m Reality Check Dispatch ({item['event']}): {msg}")
                if ok:
                    item["sent_t15"] = True

        if elapsed >= 3600 and item.get("settled_t60") is None:
            snap = get_snap()
            if _has_valid_price_data(snap):
                item["settled_t60"] = snap
                checkpoints_updated += 1
            if has_valid_baseline and has_actual and _has_valid_price_data(item.get("settled_t60")):
                saved_entry = record_reaction_event(
                    event_name=item.get("event", "US Macro Event"),
                    actual=str(item.get("actual")),
                    consensus=str(item.get("consensus") or "N/A"),
                    previous=str(item.get("previous") or "N/A"),
                    verdict=str(item.get("verdict")),
                    baseline=item["baseline"],
                    shock_t5=item.get("shock_t5"),
                    absorption_t15=item.get("absorption_t15"),
                    settled_t60=item.get("settled_t60"),
                    notes="Auto-tracked by News Analyzer V2 Daemon",
                    date_bkk=item.get("date_bkk"),
                    date_ny=item.get("date_ny"),
                    event_id=item.get("event_id"),
                )
                completed += 1
                logger.info(f"✅ Saved T+60m Live Reaction for {item['event']} (Whipsaw={saved_entry['whipsaw_detected']})")
                if send_reality:
                    payload = format_reaction_reality_embed(saved_entry, stage="T+60m")
                    ok, msg = _dispatch_discord(payload, webhook_url, channel="digest")
                    logger.info(f"T+60m Reality Check Dispatch ({item['event']}): {msg}")
            else:
                logger.info(
                    f"⏭️ Dropped incomplete T+60m reaction for {item['event']} "
                    f"(has_baseline={has_valid_baseline}, has_actual={has_actual})"
                )
            continue  # Done; remove from pending

        remaining.append(item)

    save_pending_reactions(remaining)
    return {
        "baselines_captured": baselines_captured,
        "checkpoints_updated": checkpoints_updated,
        "completed": completed,
    }


def _compute_preview_deltas(target_snap: dict, base_snap: dict) -> dict:
    """Compute lightweight point/pct deltas for T+15m Discord preview without persisting."""
    if not target_snap or not base_snap:
        return {}
    out = dict(target_snap)
    for ticker in ["NQ", "ES", "YM", "US10Y", "US2Y", "DXY"]:
        p_base = base_snap.get(ticker)
        p_tgt = target_snap.get(ticker)
        if p_base is not None and p_tgt is not None and p_base != 0:
            diff = round(p_tgt - p_base, 2)
            out[f"{ticker.lower()}_pts"] = diff
            out[f"{ticker.lower()}_pct"] = round((diff / p_base) * 100, 2)
    return out


def check_and_send_official_releases(
    history: dict,
    webhook_url: str = None,
    max_age_hours: int = 6,
) -> int:
    """Poll official Fed/BLS/BEA RSS feeds and dispatch fresh market-moving tone alerts."""
    flags = load_feature_flags()
    if not flags.get("enable_fed_rss_monitor", True):
        return 0

    logger = get_scheduler_logger()
    use_ai = flags.get("enable_hybrid_ai", True)
    rss_sent = history.get("rss_sent", {})
    now_ts = datetime.now(timezone.utc).timestamp()
    max_age_secs = max_age_hours * 3600

    items = fetch_official_feeds(source_group="all")
    sent_count = 0
    for item in items:
        item_id = item.get("id")
        if not item_id or item_id in rss_sent:
            continue
        if not is_market_moving_release(item):
            continue
        age_secs = now_ts - float(item.get("timestamp_utc", 0))
        if age_secs < -300 or age_secs > max_age_secs:
            continue

        analysis = analyze_official_release(item, use_ai=use_ai)
        payload = format_statement_tone_embed(analysis)
        ok, msg = _dispatch_discord(payload, webhook_url, channel="urgent")
        logger.info(f"🏛️ Official Release Tone Dispatch ({item['title']}): {msg}")
        if ok:
            rss_sent[item_id] = {
                "title": item.get("title"),
                "source_key": item.get("source_key"),
                "tone": analysis.get("tone"),
                "triggered_at": datetime.now(timezone.utc).isoformat(),
            }
            history["rss_sent"] = rss_sent
            save_alert_history(history)
            sent_count += 1

    return sent_count


def report_daemon_health_issue(
    reason_key: str,
    title: str,
    detail: str,
    consecutive_failures: int,
    history: dict,
    webhook_url: str = None,
    min_failures: int = 3,
    cooldown_seconds: int = 3600,
) -> bool:
    """Send a cooldown-protected Daemon Health Alert when repeated failures occur."""
    flags = load_feature_flags()
    if not flags.get("enable_health_alerts", True):
        return False
    if consecutive_failures < min_failures:
        return False

    logger = get_scheduler_logger()
    health_alerts = history.get("health_alerts", {})
    now_utc = datetime.now(timezone.utc)
    prev = health_alerts.get(reason_key)
    if isinstance(prev, dict) and prev.get("triggered_at"):
        try:
            prev_dt = datetime.fromisoformat(str(prev["triggered_at"]).replace("Z", "+00:00"))
            if prev_dt.tzinfo is None:
                prev_dt = prev_dt.replace(tzinfo=timezone.utc)
            if (now_utc - prev_dt).total_seconds() < cooldown_seconds:
                return False
        except Exception:
            pass

    payload = format_health_alert_embed(title=title, detail=detail, consecutive_failures=consecutive_failures)
    ok, msg = _dispatch_discord(payload, webhook_url, channel="health")
    logger.warning(f"🩺 Daemon Health Alert ({reason_key}): {msg}")
    if ok:
        health_alerts[reason_key] = {
            "title": title,
            "consecutive_failures": consecutive_failures,
            "triggered_at": now_utc.isoformat(),
        }
        history["health_alerts"] = health_alerts
        save_alert_history(history)
        return True
    return False


def run_scheduler_tick(webhook_url: str = None) -> dict:
    """Run a single check pass across weekly radar, daily brief, T-60 alerts, sniping flashes, RSS & reaction tracking."""
    now_bkk = datetime.now(BKK_TZ).strftime("%Y-%m-%d %H:%M:%S")
    logger = get_scheduler_logger()
    
    history = load_alert_history()
    events = get_calendar_events(high_only=True)

    # Track empty calendar fetch streaks for Daemon Health Alerting
    health_state = history.setdefault("health_state", {})
    if not events:
        streak = int(health_state.get("empty_calendar_streak", 0)) + 1
        health_state["empty_calendar_streak"] = streak
        save_alert_history(history)
        report_daemon_health_issue(
            reason_key="calendar_empty",
            title="Calendar Feed Returned 0 Red-Folder Events",
            detail="ดึงตารางข่าวจาก TradingView และ ForexFactory ไม่พบรายการติดต่อกันหลายรอบ กรุณาตรวจสอบเครือข่ายหรือแหล่งฟีด",
            consecutive_failures=streak,
            history=history,
            webhook_url=webhook_url,
        )
    elif health_state.get("empty_calendar_streak", 0) != 0:
        health_state["empty_calendar_streak"] = 0
        save_alert_history(history)
    
    # 1. Weekly Radar Check (Monday morning trigger)
    weekly_sent = check_and_send_weekly_radar(history, webhook_url, force=False)

    # 2. Daily Morning Brief (08:00 AM BKK trigger)
    daily_sent = check_and_send_daily_brief(events, history, webhook_url, force=False)
    
    # 3. Pre-News Forecast Alerts (T-60m Cluster/Single)
    pre_count = check_and_send_pre_news_alerts(events, history, webhook_url)

    # Capture T-1m baselines cleanly before entering any active sniping loop
    flags = load_feature_flags()
    if flags.get("enable_auto_reaction_tracker", True):
        _capture_upcoming_baselines(events)

    # 4. Post-News Flash Analysis & Unified Cluster Sniping
    flash_count = check_and_send_post_news_flashes(events, history, webhook_url)

    # 5. Official Fed / BLS / BEA RSS Tone Intelligence
    rss_sent = 0
    try:
        rss_sent = check_and_send_official_releases(history, webhook_url)
    except Exception as rss_err:
        logger.warning(f"[!] Official RSS check error (non-fatal): {rss_err}")

    # 6. Auto Live Reaction Tracker (T-1m -> T+5m -> T+15m -> T+60m)
    reaction_stats = process_pending_reactions(events, history, webhook_url)
    pending = load_pending_reactions()
    
    sleep_secs, mode_desc = get_adaptive_interval(
        events,
        pending_reactions=pending,
        flash_sent=history.get("flash_sent", {}),
    )
    
    return {
        "status": "ok",
        "timestamp": now_bkk,
        "weekly_radar_sent": weekly_sent,
        "daily_brief_sent": daily_sent,
        "pre_alerts_sent": pre_count,
        "flash_alerts_sent": flash_count,
        "official_releases_sent": rss_sent,
        "reactions_completed": reaction_stats.get("completed", 0),
        "pending_reactions": len(pending),
        "events_monitored": len(events),
        "adaptive_interval": sleep_secs,
        "mode": mode_desc
    }


def run_daemon_loop(webhook_url: str = None, default_interval: int = 60):
    """
    24/7 Crash-Resilient Background Loop.
    Catches unexpected network / parsing errors, recovers after backoff, and logs all events.
    """
    logger = get_scheduler_logger()
    existing_pid = read_pid_file()
    if existing_pid and existing_pid != os.getpid() and is_pid_running(existing_pid):
        logger.warning(f"[!] Daemon is already running (PID: {existing_pid}). Aborting duplicate instance.")
        return

    write_pid_file()
    
    logger.info("[*] Starting News Analyzer Alert Daemon V3.0 (24/7 Adaptive Timing Engine)...")
    logger.info("    • 🚀 Active Sniping Window ([-3m, +3m]): Unified Cluster Poll every 5s")
    logger.info("    • 👀 Pre-News Window ([-60m, -3m]): Adaptive Pre-News & T-1m Baseline Capture")
    logger.info("    • 🏛️ Official RSS Monitor: Federal Reserve / BLS / BEA Statement Tone Shift")
    logger.info("    • 📈 Auto Reaction Tracker: T-1m -> T+5m -> T+15m -> T+60m -> live_reactions.json")
    logger.info("    • 🌅 Daily Morning Brief: Auto-dispatches 08:00 AM BKK on Red Folder days")
    logger.info("    • 📡 Weekly Radar: Auto-dispatches Monday 07:00 AM BKK")
    logger.info(f"    • 📝 Persistent Log: {LOG_FILE}")
    logger.info("Press Ctrl+C to stop.\n")
    
    consecutive_errors = 0
    try:
        while True:
            try:
                result = run_scheduler_tick(webhook_url)
                consecutive_errors = 0
                sleep_secs = result.get("adaptive_interval", default_interval)
                mode_desc = result.get("mode", "IDLE")
                logger.info(f"[{datetime.now(BKK_TZ).strftime('%H:%M:%S')}] {mode_desc}")
                time.sleep(sleep_secs)
            except KeyboardInterrupt:
                raise
            except Exception as e:
                consecutive_errors += 1
                logger.error(f"[!] Daemon tick error #{consecutive_errors} (auto-recovering in 30s): {e}", exc_info=True)
                try:
                    hist = load_alert_history()
                    report_daemon_health_issue(
                        reason_key="daemon_tick_error",
                        title="Repeated Daemon Tick Exception",
                        detail=f"พบข้อผิดพลาดระหว่างรันรอบ Daemon: `{type(e).__name__}: {e}`",
                        consecutive_failures=consecutive_errors,
                        history=hist,
                        webhook_url=webhook_url,
                    )
                except Exception:
                    pass
                time.sleep(30)
    except KeyboardInterrupt:
        logger.info("\n[!] Daemon stopped by user.")
    except BaseException as be:
        logger.error(f"[!] Daemon terminated by BaseException: {type(be).__name__}: {be}", exc_info=True)
        raise
    finally:
        if read_pid_file() == os.getpid():
            logger.info("[!] Daemon loop exited, cleaning up PID file.")
            remove_pid_file()


def main():
    parser = argparse.ArgumentParser(description="Automated Alert Scheduler for News Analyzer")
    parser.add_argument("--check-once", action="store_true", help="Run a single check and exit")
    parser.add_argument("--daemon", action="store_true", help="Run continuous background loop with Adaptive Timing")
    parser.add_argument("--interval", type=int, default=60, help="Default interval in seconds (default: 60s)")
    parser.add_argument("--send-weekly", action="store_true", help="Force send weekly radar now")
    parser.add_argument("--send-daily", action="store_true", help="Force send today's morning brief now")
    parser.add_argument("--webhook", type=str, default=None, help="Explicit webhook URL")
    parser.add_argument("--status", action="store_true", help="Show daemon status and log tail")
    parser.add_argument("--start-bg", action="store_true", help="Start background daemon process")
    parser.add_argument("--stop", action="store_true", help="Stop background daemon process")
    args = parser.parse_args()
    
    if args.status:
        st = get_daemon_status()
        state_str = "🟢 RUNNING" if st["running"] else "⚪ STOPPED"
        print(f"\n[News Analyzer Daemon Status]")
        print(f"Status:   {state_str}")
        print(f"PID:      {st['pid'] or 'None'}")
        print(f"Log File: {st['log_file']}")
        if st["log_tail"]:
            print(f"\n--- Recent Log Output (Last 10 lines) ---")
            for line in st["log_tail"]:
                print(f"  {line}")
        print()
        return

    if args.start_bg:
        ok, msg = start_background_daemon()
        print(f"[*] {msg}")
        return

    if args.stop:
        ok, msg = stop_background_daemon()
        print(f"[*] {msg}")
        return

    history = load_alert_history()
    
    if args.send_weekly:
        check_and_send_weekly_radar(history, args.webhook, force=True)
        return

    if args.send_daily:
        events = get_calendar_events(force_refresh=True, high_only=True)
        check_and_send_daily_brief(events, history, args.webhook, force=True)
        return
        
    if args.check_once:
        result = run_scheduler_tick(args.webhook)
        print(f"[{result['timestamp']}] Check Complete: {result['events_monitored']} events monitored. Pre-alerts: {result['pre_alerts_sent']}, Flash: {result['flash_alerts_sent']} | Mode: {result['mode']}")
        return
        
    if args.daemon:
        run_daemon_loop(args.webhook, args.interval)
    else:
        result = run_scheduler_tick(args.webhook)
        print(f"[{result['timestamp']}] Check Complete: {result['events_monitored']} events monitored. Pre-alerts: {result['pre_alerts_sent']}, Flash: {result['flash_alerts_sent']} | Mode: {result['mode']}")


if __name__ == "__main__":
    main()
