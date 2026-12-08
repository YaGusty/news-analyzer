"""
Economic Calendar Fetcher for News Analyzer
Fetches Tier-1 / Red Folder US Economic News using TradingView & ForexFactory data
with local caching, timezone conversion (NY & Bangkok), and filtering.
"""

import sys
import os
import json
import re
import time
import argparse
from datetime import datetime, timezone, timedelta
from pathlib import Path
import requests

try:
    from scripts.storage_utils import atomic_write_json
except ImportError:
    from storage_utils import atomic_write_json

# Base paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.json"
CACHE_DIR = PROJECT_ROOT / "data" / "calendar"
CACHE_FILE = CACHE_DIR / "cache_events.json"


def load_config():
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {
        "cache_duration_hours": 3,
        "high_impact_keywords": [
            "cpi", "pce", "nonfarm", "payroll", "unemployment", "fomc", 
            "interest rate", "powell", "warsh", "fed chair", "gdp", "ppi", "retail sales", 
            "ism", "jobless claims"
        ]
    }


def get_ny_timezone(dt_utc: datetime) -> timezone:
    """Return EDT (UTC-4) or EST (UTC-5) depending on US daylight saving time."""
    year = dt_utc.year
    march_1 = datetime(year, 3, 1, 2, 0, tzinfo=timezone.utc)
    dst_start = march_1 + timedelta(days=(6 - march_1.weekday()) % 7 + 7)
    nov_1 = datetime(year, 11, 1, 2, 0, tzinfo=timezone.utc)
    dst_end = nov_1 + timedelta(days=(6 - nov_1.weekday()) % 7)
    
    if dst_start <= dt_utc < dst_end:
        return timezone(timedelta(hours=-4), name="EDT")
    return timezone(timedelta(hours=-5), name="EST")


BKK_TZ = timezone(timedelta(hours=7), name="BKK")


def parse_date_to_utc(date_str: str) -> datetime:
    """Parse various ISO date strings to UTC datetime."""
    # Handle '2026-11-15T16:30:00-05:00' or '2026-11-16T13:30:00.000Z'
    clean_str = date_str.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(clean_str)
        return dt.astimezone(timezone.utc)
    except Exception:
        # Fallback format parsing
        for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(clean_str[:19], fmt[: len(clean_str[:19])])
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc)
            except Exception:
                continue
    return datetime.now(timezone.utc)


def format_relative_time(target_utc: datetime, now_utc: datetime) -> str:
    """Format human readable countdown or elapsed time."""
    delta = target_utc - now_utc
    total_seconds = int(delta.total_seconds())
    
    if total_seconds > 0:
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        if hours > 24:
            days = hours // 24
            rem_hours = hours % 24
            return f"in {days}d {rem_hours}h"
        elif hours > 0:
            return f"in {hours}h {minutes}m"
        else:
            return f"in {minutes}m (UPCOMING)"
    else:
        past_seconds = abs(total_seconds)
        hours = past_seconds // 3600
        minutes = (past_seconds % 3600) // 60
        if hours > 24:
            days = hours // 24
            return f"{days}d ago"
        elif hours > 0:
            return f"{hours}h {minutes}m ago"
        else:
            return f"{minutes}m ago (RELEASED)"


def is_high_impact(event: dict, keywords: list) -> bool:
    """Determine if an event is high impact (Red Folder)."""
    importance = event.get("importance")
    if importance == 1 or str(importance).lower() in ("1", "high"):
        return True
        
    impact = event.get("impact", "")
    if str(impact).lower() == "high":
        return True
        
    title = event.get("title", "").lower()
    indicator = event.get("indicator", "").lower()
    
    for kw in keywords:
        if kw in title or kw in indicator:
            return True
            
    return False


def fetch_from_tradingview(days_back=1, days_forward=8):
    """Fetch US economic calendar from TradingView endpoint."""
    now = datetime.now(timezone.utc)
    start_dt = (now - timedelta(days=days_back)).strftime("%Y-%m-%dT00:00:00.000Z")
    end_dt = (now + timedelta(days=days_forward)).strftime("%Y-%m-%dT23:59:59.000Z")
    
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Origin": "https://www.tradingview.com",
        "Referer": "https://www.tradingview.com/",
    }
    params = {
        "from": start_dt,
        "to": end_dt,
        "countries": "US",
    }
    
    url = "https://economic-calendar.tradingview.com/events"
    resp = requests.get(url, headers=headers, params=params, timeout=12)
    resp.raise_for_status()
    data = resp.json()
    return data.get("result", [])


def fetch_from_forexfactory():
    """Fallback fetch from ForexFactory JSON."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    }
    url = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
    resp = requests.get(url, headers=headers, timeout=10)
    resp.raise_for_status()
    raw_events = resp.json()
    
    normalized = []
    for item in raw_events:
        if item.get("country") == "USD":
            actual_val = item.get("actual")
            if actual_val == "" or actual_val is None:
                actual_val = None
            normalized.append({
                "id": f"ff_{item.get('title')}_{item.get('date')}",
                "title": item.get("title"),
                "indicator": item.get("title"),
                "country": "US",
                "importance": 1 if item.get("impact") == "High" else 0,
                "impact": item.get("impact"),
                "previous": item.get("previous"),
                "forecast": item.get("forecast"),
                "actual": actual_val,
                "date": item.get("date"),
                "comment": "ForexFactory High Impact Event",
                "source": "ForexFactory",
                "source_url": "https://www.forexfactory.com/calendar"
            })
    return normalized


def format_event_value(val, unit: str = None, scale: str = None) -> str:
    """Format an event numeric/string value with its unit or scale (e.g. %, K, M, $)."""
    if val is None or str(val).strip() in ("", "-", "None"):
        return "N/A"
    s = str(val).strip()
    has_suffix = s[-1] in ("%", "k", "K", "M", "B", "T")
    if unit == "$" and not s.startswith("$"):
        s = f"${s}"
    if not has_suffix:
        if scale in ("K", "M", "B", "T"):
            s = f"{s}{scale}"
        elif unit == "%":
            s = f"{s}%"
    return s


_SCALE_MULTIPLIERS = {
    "k": 1_000.0,
    "K": 1_000.0,
    "M": 1_000_000.0,
    "m": 1_000_000.0,
    "B": 1_000_000_000.0,
    "b": 1_000_000_000.0,
    "T": 1_000_000_000_000.0,
    "t": 1_000_000_000_000.0,
}


def _parse_numeric_with_scale(raw_val) -> tuple[float, str, str]:
    """Parse value into (base_number, suffix_char, scale_suffix) where suffix_char may be '%' or scale."""
    s = str(raw_val).strip()
    suffix = ""
    scale_char = ""
    for ch in ("%", "k", "K", "M", "m", "B", "b", "T", "t"):
        if s.endswith(ch) or ch in s:
            if ch in ("m", "b", "t"):
                suffix = ch.upper()
                scale_char = ch.upper()
            else:
                suffix = ch
                if ch in _SCALE_MULTIPLIERS:
                    scale_char = ch
            break
    cleaned = s
    for ch in ("%", "k", "K", "M", "m", "B", "b", "T", "t", "$", ",", " "):
        cleaned = cleaned.replace(ch, "")
    return float(cleaned), suffix, scale_char


def _format_scaled_delta(scaled_delta: float, preferred_suffix: str = "") -> str:
    """Format scaled delta into readable unit string (e.g. +350K, +0.35M, +6.0k, +0.20%)."""
    if preferred_suffix == "%":
        if abs(scaled_delta) >= 10:
            return f"{scaled_delta:+.0f}%"
        if abs(scaled_delta) >= 1:
            return f"{scaled_delta:+.1f}%"
        return f"{scaled_delta:+.2f}%"

    abs_d = abs(scaled_delta)
    if preferred_suffix in _SCALE_MULTIPLIERS:
        # Choose preferred_suffix if readable (>= 0.1 unit), otherwise step down to K
        mult = _SCALE_MULTIPLIERS[preferred_suffix]
        val_in_pref = scaled_delta / mult
        if abs(val_in_pref) >= 1.0 or preferred_suffix in ("k", "K"):
            if abs(val_in_pref) >= 10:
                return f"{val_in_pref:+.0f}{preferred_suffix}"
            if abs(val_in_pref) >= 1:
                return f"{val_in_pref:+.1f}{preferred_suffix}"
            return f"{val_in_pref:+.2f}{preferred_suffix}"
        if abs_d >= 1_000:
            k_val = scaled_delta / 1_000.0
            return f"{k_val:+.0f}K" if abs(k_val) >= 10 else f"{k_val:+.1f}K"
        return f"{val_in_pref:+.2f}{preferred_suffix}"

    if abs_d >= 1_000_000_000:
        return f"{scaled_delta / 1e9:+.2f}B"
    if abs_d >= 1_000_000:
        return f"{scaled_delta / 1e6:+.2f}M"
    if abs_d >= 1_000:
        k_val = scaled_delta / 1_000.0
        return f"{k_val:+.0f}K" if abs(k_val) >= 10 else f"{k_val:+.1f}K"
    if abs_d >= 10:
        return f"{scaled_delta:+.0f}"
    if abs_d >= 1:
        return f"{scaled_delta:+.1f}"
    return f"{scaled_delta:+.2f}"


def calculate_deviation(actual_val, forecast_val, event_name: str = "") -> dict:
    """
    Calculate numerical difference (Actual - Forecast) and determine BEAT / MISS / IN_LINE.
    Supports scale conversion ('1.3M' vs '950K'), mixed-suffix feeds ('203k' vs '197'), and '%'.
    """
    if actual_val is None or forecast_val is None:
        return {"delta": None, "scaled_delta": None, "delta_str": "-", "direction": "UNKNOWN", "surprise_ratio": 0.0}

    s_act = str(actual_val).strip()
    s_fc = str(forecast_val).strip()

    if not s_act or not s_fc or s_act in ("-", "N/A") or s_fc in ("-", "N/A"):
        return {"delta": None, "scaled_delta": None, "delta_str": "-", "direction": "UNKNOWN", "surprise_ratio": 0.0}

    try:
        n_act, suf_act, scale_act = _parse_numeric_with_scale(s_act)
        n_fc, suf_fc, scale_fc = _parse_numeric_with_scale(s_fc)

        mult_act = _SCALE_MULTIPLIERS.get(scale_act, 1.0)
        mult_fc = _SCALE_MULTIPLIERS.get(scale_fc, 1.0)

        # Handle TradingView/FF mixed-suffix quirk (e.g., Actual="203k", Forecast="197")
        if scale_act and not scale_fc and abs(n_act) > 0 and abs(n_fc) > 0:
            if max(abs(n_act), abs(n_fc)) / max(1e-9, min(abs(n_act), abs(n_fc))) <= 10.0:
                mult_fc = mult_act
                suf_fc = suf_act
        elif scale_fc and not scale_act and abs(n_act) > 0 and abs(n_fc) > 0:
            if max(abs(n_act), abs(n_fc)) / max(1e-9, min(abs(n_act), abs(n_fc))) <= 10.0:
                mult_act = mult_fc
                suf_act = suf_fc

        scaled_act = n_act * mult_act
        scaled_fc = n_fc * mult_fc
        scaled_delta = scaled_act - scaled_fc

        preferred_suffix = suf_act or suf_fc
        if scale_act and scale_fc and scale_act != scale_fc:
            # Mixed explicit scales (e.g., 1.3M vs 950K -> +350K)
            smaller_scale = scale_fc if mult_fc < mult_act else scale_act
            delta_str = _format_scaled_delta(scaled_delta, smaller_scale)
            display_delta = scaled_delta / _SCALE_MULTIPLIERS[smaller_scale]
        elif preferred_suffix in _SCALE_MULTIPLIERS:
            mult_pref = _SCALE_MULTIPLIERS[preferred_suffix]
            display_delta = scaled_delta / mult_pref
            delta_str = _format_scaled_delta(scaled_delta, preferred_suffix)
        else:
            display_delta = scaled_delta
            delta_str = _format_scaled_delta(scaled_delta, preferred_suffix)

        if preferred_suffix == "%":
            tolerance = 0.05
            cmp_delta = round(abs(scaled_delta), 6)
        else:
            lower_ev = (event_name or "").lower()
            is_index_points = (not preferred_suffix) and (
                any(k in lower_ev for k in ("pmi", "ism", "sentiment", "confidence"))
                or (20.0 <= abs(scaled_fc) <= 200.0)
            )
            if is_index_points:
                tolerance = 0.3
            else:
                base = abs(scaled_fc) if scaled_fc != 0 else 1.0
                tolerance = max(1e-6, 0.025 * base)
            cmp_delta = round(abs(scaled_delta), 6)

        if cmp_delta < tolerance:
            direction = "IN_LINE"
        elif scaled_delta > 0:
            direction = "BEAT"
        else:
            direction = "MISS"

        denom = abs(scaled_fc) if abs(scaled_fc) > 1e-9 else 1.0
        surprise_ratio = round(abs(scaled_delta) / denom, 4)

        return {
            "delta": display_delta,
            "scaled_delta": scaled_delta,
            "delta_str": delta_str,
            "direction": direction,
            "surprise_ratio": surprise_ratio,
            "actual_num": scaled_act,
            "forecast_num": scaled_fc,
            "suffix": preferred_suffix,
        }
    except Exception:
        return {"delta": None, "scaled_delta": None, "delta_str": "-", "direction": "UNKNOWN", "surprise_ratio": 0.0}


_NON_NUMERIC_EVENT_KEYWORDS = (
    "press conference",
    "speaks",
    "speech",
    "minutes",
    "testimony",
    "remarks",
    "symposium",
    "beige book",
    "jackson hole",
)


def is_numeric_release_event(event: dict) -> bool:
    """Return True if an event is expected to release a numeric `actual` value (excludes speeches/pressers)."""
    for key in ("forecast", "previous"):
        val = event.get(key)
        if val is not None and str(val).strip() not in ("", "-", "N/A", "None"):
            return True
    title_lower = (event.get("title") or "").strip().lower()
    return not any(kw in title_lower for kw in _NON_NUMERIC_EVENT_KEYWORDS)


_EXCLUSIVE_MODIFIER_TOKENS = frozenset({
    "core",
    "minutes",
    "speech",
    "continuing",
    "initial",
    "manufacturing",
    "services",
})
_PERIOD_TOKENS = frozenset({"yoy", "mom", "qoq"})


def _normalize_event_title(title: str) -> str:
    """Normalize macro event title for strict matching."""
    text = (title or "").strip().lower()
    text = text.replace("non-farm", "nonfarm")
    text = re.sub(r"\s+", " ", text)
    for prefix in ("united states ", "u.s. ", "us "):
        if text.startswith(prefix):
            text = text[len(prefix):].strip()
            break
    return text


def titles_match_strict(a: str, b: str) -> bool:
    """
    Compare two event titles strictly so distinct releases like
    'CPI YoY' vs 'Core CPI YoY', 'CPI YoY' vs 'CPI MoM', or
    'Initial Jobless Claims' vs 'Continuing Jobless Claims' do not collide.
    """
    norm_a = _normalize_event_title(a)
    norm_b = _normalize_event_title(b)
    if not norm_a or not norm_b:
        return False
    if norm_a == norm_b:
        return True

    tokens_a = set(re.findall(r"[a-z0-9]+", norm_a))
    tokens_b = set(re.findall(r"[a-z0-9]+", norm_b))

    if (tokens_a & _EXCLUSIVE_MODIFIER_TOKENS) != (tokens_b & _EXCLUSIVE_MODIFIER_TOKENS):
        return False

    periods_a = tokens_a & _PERIOD_TOKENS
    periods_b = tokens_b & _PERIOD_TOKENS
    if periods_a and periods_b and periods_a != periods_b:
        return False

    if min(len(norm_a), len(norm_b)) < 3:
        return False

    return norm_a in norm_b or norm_b in norm_a


def detect_previous_revision(old_previous, new_previous, event_name: str = "") -> dict | None:
    """Detect meaningful revision between cached pre-news previous and post-release previous."""
    invalid = ("", "-", "N/A", "None")
    if old_previous is None or new_previous is None:
        return None
    s_old = str(old_previous).strip()
    s_new = str(new_previous).strip()
    if s_old in invalid or s_new in invalid or s_old == s_new:
        return None

    dev = calculate_deviation(s_new, s_old, event_name=event_name)
    if dev.get("direction") in ("IN_LINE", "UNKNOWN") or not dev.get("scaled_delta"):
        return None

    return {
        "old_previous": s_old,
        "new_previous": s_new,
        "delta_str": dev["delta_str"],
        "scaled_delta": dev["scaled_delta"],
        "direction": "UP" if dev["scaled_delta"] > 0 else "DOWN",
        "summary": f"Previous Revised: {s_old} -> {s_new} ({dev['delta_str']})",
    }


def match_actual_for_event(event: dict, actuals_map: dict):
    """Safely look up actual value for an event from fetch_actual_fast() mapping."""
    if not actuals_map:
        return None
    ev_id = event.get("id")
    if ev_id is not None:
        id_key = f"id:{ev_id}"
        if id_key in actuals_map:
            return actuals_map[id_key]

    title = (event.get("title") or "").strip().lower()
    if not title:
        return None
    if title in actuals_map:
        return actuals_map[title]

    for k, val in actuals_map.items():
        if k.startswith("id:") or k.startswith("prev_"):
            continue
        if titles_match_strict(title, k):
            return val
    return None


def match_previous_for_event(event: dict, actuals_map: dict):
    """Safely look up released previous value for an event from fetch_actual_fast() mapping."""
    if not actuals_map:
        return None
    ev_id = event.get("id")
    if ev_id is not None:
        id_key = f"prev_id:{ev_id}"
        if id_key in actuals_map:
            return actuals_map[id_key]

    title = (event.get("title") or "").strip().lower()
    if not title:
        return None
    t_key = f"prev_title:{title}"
    if t_key in actuals_map:
        return actuals_map[t_key]

    for k, val in actuals_map.items():
        if not k.startswith("prev_title:"):
            continue
        raw_title = k[len("prev_title:"):]
        if titles_match_strict(title, raw_title):
            return val
    return None


def fetch_actual_fast(event_title=None, target_events: list[dict] | None = None) -> dict:
    """
    High-speed, low-timeout fetch specifically designed to check recent actual releases.
    Bypasses standard 3-hour cache and merges any newly found actual & revised previous into cache.
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Origin": "https://www.tradingview.com",
        "Referer": "https://www.tradingview.com/",
    }
    now = datetime.now(timezone.utc)
    start_dt = (now - timedelta(hours=2)).strftime("%Y-%m-%dT00:00:00.000Z")
    end_dt = (now + timedelta(hours=2)).strftime("%Y-%m-%dT23:59:59.000Z")
    
    params = {
        "from": start_dt,
        "to": end_dt,
        "countries": "US",
    }
    
    new_actuals = {}
    
    # 1. Fast check TradingView
    try:
        url = "https://economic-calendar.tradingview.com/events"
        resp = requests.get(url, headers=headers, params=params, timeout=4)
        if resp.status_code == 200:
            for item in resp.json().get("result", []):
                act = item.get("actual")
                if act is not None and str(act).strip() != "":
                    t = item.get("title", "").strip().lower()
                    if t:
                        new_actuals[t] = act
                    if item.get("id") is not None:
                        new_actuals[f"id:{item['id']}"] = act
                    prev = item.get("previous")
                    if prev is not None and str(prev).strip() != "":
                        if t:
                            new_actuals[f"prev_title:{t}"] = prev
                        if item.get("id") is not None:
                            new_actuals[f"prev_id:{item['id']}"] = prev
    except Exception:
        pass
        
    # 2. Fast check ForexFactory if target events are still missing (or TradingView returned nothing)
    if target_events:
        need_ff = any(match_actual_for_event(ev, new_actuals) is None for ev in target_events)
    elif event_title:
        need_ff = match_actual_for_event({"title": event_title}, new_actuals) is None
    else:
        need_ff = not any(not k.startswith("prev_") for k in new_actuals)

    if need_ff:
        try:
            ff_headers = {"User-Agent": "Mozilla/5.0"}
            ff_url = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
            ff_resp = requests.get(ff_url, headers=ff_headers, timeout=4)
            if ff_resp.status_code == 200:
                for item in ff_resp.json():
                    if item.get("country") == "USD":
                        act = item.get("actual")
                        if act is not None and str(act).strip() != "":
                            t = item.get("title", "").strip().lower()
                            if t:
                                new_actuals.setdefault(t, act)
                            ff_id = f"ff_{item.get('title')}_{item.get('date')}"
                            new_actuals.setdefault(f"id:{ff_id}", act)
                            prev = item.get("previous")
                            if prev is not None and str(prev).strip() != "":
                                if t:
                                    new_actuals.setdefault(f"prev_title:{t}", prev)
                                new_actuals.setdefault(f"prev_id:{ff_id}", prev)
        except Exception:
            pass
            
    # Update cache_events.json in-place atomically
    if new_actuals and CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                cached_data = json.load(f)
            updated = False
            for item in cached_data:
                act_val = match_actual_for_event(item, new_actuals)
                if act_val is not None and item.get("actual") != act_val:
                    item["actual"] = act_val
                    updated = True
                prev_val = match_previous_for_event(item, new_actuals)
                if prev_val is not None and item.get("previous") is not None and str(item.get("previous")) != str(prev_val):
                    item.setdefault("original_previous", item["previous"])
                    item["previous"] = prev_val
                    updated = True
            if updated:
                atomic_write_json(CACHE_FILE, cached_data)
        except Exception:
            pass
            
    return new_actuals


def group_simultaneous_events(events: list, window_seconds: int = 120) -> list[list[dict]]:
    """Group chronologically sorted events releasing within window_seconds of each cluster's start."""
    if not events:
        return []
    ordered = sorted(events, key=lambda e: e.get("timestamp_utc", 0))
    clusters = [[ordered[0]]]
    anchor_ts = ordered[0].get("timestamp_utc", 0)
    for ev in ordered[1:]:
        ev_ts = ev.get("timestamp_utc", 0)
        if abs(ev_ts - anchor_ts) <= window_seconds:
            clusters[-1].append(ev)
        else:
            clusters.append([ev])
            anchor_ts = ev_ts
    return clusters


def get_calendar_events(force_refresh=False, high_only=True):
    """Retrieve calendar events, using cache if fresh."""
    config = load_config()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    
    cache_duration_secs = config.get("cache_duration_hours", 3) * 3600
    cache_valid = False
    raw_events = []
    
    if not force_refresh and CACHE_FILE.exists():
        try:
            mtime = CACHE_FILE.stat().st_mtime
            if time.time() - mtime < cache_duration_secs:
                with open(CACHE_FILE, "r", encoding="utf-8") as f:
                    raw_events = json.load(f)
                    cache_valid = True
        except Exception:
            cache_valid = False

    # Proactive Live Sniping: If cache is valid but a numeric event occurred recently (<30 mins) without actual, check fast
    if not force_refresh and cache_valid and raw_events:
        now_ts = datetime.now(timezone.utc).timestamp()
        pending_targets = []
        for it in raw_events:
            dt = parse_date_to_utc(it.get("date", "")).timestamp()
            if 0 <= (now_ts - dt) <= 1800 and it.get("actual") is None and is_numeric_release_event(it):
                pending_targets.append(it)
        if pending_targets:
            try:
                new_acts = fetch_actual_fast(target_events=pending_targets)
            except TypeError:
                new_acts = fetch_actual_fast()
            if new_acts:
                try:
                    with open(CACHE_FILE, "r", encoding="utf-8") as f:
                        raw_events = json.load(f)
                except Exception:
                    pass
            
    if not cache_valid:
        try:
            raw_events = fetch_from_tradingview()
            atomic_write_json(CACHE_FILE, raw_events)
        except Exception as e:
            # Fallback to ForexFactory or stale cache
            try:
                raw_events = fetch_from_forexfactory()
                atomic_write_json(CACHE_FILE, raw_events)
            except Exception:
                if CACHE_FILE.exists():
                    with open(CACHE_FILE, "r", encoding="utf-8") as f:
                        raw_events = json.load(f)
                else:
                    raw_events = []

    # Process and normalize events
    now_utc = datetime.now(timezone.utc)
    keywords = config.get("high_impact_keywords", [])
    
    processed = []
    for item in raw_events:
        is_red = is_high_impact(item, keywords)
        if high_only and not is_red:
            continue
            
        dt_utc = parse_date_to_utc(item.get("date", ""))
        ny_tz = get_ny_timezone(dt_utc)
        dt_ny = dt_utc.astimezone(ny_tz)
        dt_bkk = dt_utc.astimezone(BKK_TZ)
        
        status = "PASSED" if dt_utc < now_utc else "UPCOMING"
        relative_str = format_relative_time(dt_utc, now_utc)
        
        date_bkk_formatted = f"{dt_bkk.strftime('%Y-%m-%d %H:%M')} น. (ไทย)"
        time_bkk_short_formatted = f"{dt_bkk.strftime('%d/%m %H:%M')} น."
        
        processed.append({
            "id": item.get("id"),
            "title": item.get("title"),
            "indicator": item.get("indicator", item.get("title")),
            "is_red_folder": is_red,
            "importance": item.get("importance", 0),
            "date_utc": dt_utc.isoformat(),
            "date_ny": dt_ny.strftime("%Y-%m-%d %I:%M %p %Z"),
            "date_bkk": date_bkk_formatted,
            "time_bkk_short": time_bkk_short_formatted,
            "timestamp_utc": dt_utc.timestamp(),
            "time_relative": relative_str,
            "status": status,
            "previous": item.get("previous"),
            "original_previous": item.get("original_previous"),
            "forecast": item.get("forecast"),
            "actual": item.get("actual"),
            "unit": item.get("unit") or "",
            "scale": item.get("scale") or "",
            "period": item.get("period", item.get("referencePeriod")),
            "comment": item.get("comment", ""),
            "source": item.get("source", ""),
            "source_url": item.get("source_url", "")
        })
        
    # Sort chronologically
    processed.sort(key=lambda x: x["timestamp_utc"])
    return processed


def print_cli_table(events):
    """Print clean formatted table to stdout."""
    try:
        from rich.console import Console
        from rich.table import Table
        console = Console()
        table = Table(title="🔴 Red Folder US Economic Calendar (News Analyzer)", show_lines=True)
        table.add_column("Status / Relative", style="bold yellow", width=18)
        table.add_column("Event Title", style="bold white", width=32)
        table.add_column("Thai Time (BKK)", style="cyan", width=22)
        table.add_column("NY Time (ET)", style="magenta", width=20)
        table.add_column("Consensus", justify="right", style="green", width=12)
        table.add_column("Previous", justify="right", style="dim", width=12)
        table.add_column("Actual", justify="right", style="bold red", width=12)
        
        for e in events:
            actual_str = str(e["actual"]) if e["actual"] is not None else "-"
            forecast_str = str(e["forecast"]) if e["forecast"] is not None else "-"
            previous_str = str(e["previous"]) if e["previous"] is not None else "-"
            
            status_style = "[green]" if "ago" in e["time_relative"] else "[yellow bold]"
            rel_display = f"{status_style}{e['time_relative']}[/]"
            
            table.add_row(
                rel_display,
                e["title"],
                e["date_bkk"],
                e["date_ny"],
                forecast_str,
                previous_str,
                actual_str
            )
        console.print(table)
    except ImportError:
        # Standard ASCII format
        print(f"{'STATUS':<16} | {'EVENT':<30} | {'BKK TIME':<22} | {'FORECAST':<10} | {'PREV':<10}")
        print("-" * 95)
        for e in events:
            print(f"{e['time_relative']:<16} | {e['title'][:29]:<30} | {e['date_bkk']:<22} | {str(e['forecast']):<10} | {str(e['previous']):<10}")


def main():
    parser = argparse.ArgumentParser(description="Economic Calendar Fetcher for News Analyzer")
    parser.add_argument("--refresh", action="store_true", help="Force refresh cache from API")
    parser.add_argument("--all", action="store_true", help="Show all USD events (not just Red Folder high impact)")
    parser.add_argument("--today", action="store_true", help="Filter events for today only")
    parser.add_argument("--json", action="store_true", help="Output raw JSON format")
    args = parser.parse_args()
    
    events = get_calendar_events(force_refresh=args.refresh, high_only=not args.all)
    
    if args.today:
        now_bkk = datetime.now(BKK_TZ).date()
        events = [e for e in events if datetime.fromtimestamp(e["timestamp_utc"], tz=BKK_TZ).date() == now_bkk]
        
    if args.json:
        print(json.dumps(events, ensure_ascii=False, indent=2))
    else:
        print_cli_table(events)


if __name__ == "__main__":
    main()
