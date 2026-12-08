"""
Discord Notifier for News Analyzer
Dispatches rich, beautiful Discord Embed notifications for Red Folder US Economic Events,
Forecasts, and Flash Post-News Analyses affecting NAS100, S&P 500, and Dow Jones.
"""

import sys
import os
import re
import json
import time
import argparse
from datetime import datetime, timezone, timedelta
from pathlib import Path
import requests

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = PROJECT_ROOT / ".env"

try:
    from scripts.calendar_fetcher import format_event_value, BKK_TZ, get_ny_timezone
except ImportError:
    try:
        from calendar_fetcher import format_event_value, BKK_TZ, get_ny_timezone
    except ImportError:
        BKK_TZ = timezone(timedelta(hours=7), name="BKK")
        def get_ny_timezone(dt_utc):
            return timezone(timedelta(hours=-5), name="EST")
        def format_event_value(val, unit=None, scale=None):
            return str(val) if val is not None else "N/A"

try:
    from scripts.market_pulse import format_pulse_for_discord
except ImportError:
    try:
        from market_pulse import format_pulse_for_discord
    except ImportError:
        format_pulse_for_discord = None


_THAI_WEEKDAYS = ["จันทร์", "อังคาร", "พุธ", "พฤหัสฯ", "ศุกร์", "เสาร์", "อาทิตย์"]
_THAI_MONTHS = ["", "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]


def _truncate(text: str, limit: int = 1024) -> str:
    """Truncate text cleanly at a line or word boundary without leaving broken formatting."""
    if not text:
        return ""
    if len(text) <= limit:
        return text
    if limit <= 3:
        return text[:limit]
    cut = text[: limit - 3]
    for sep in ("\n", " "):
        idx = cut.rfind(sep)
        if idx > limit // 2:
            cut = cut[:idx]
            break
    cut = cut.rstrip()
    # Close dangling inline code or bold markers if truncation split one open
    if cut.count("`") % 2 == 1 and len(cut) + 4 <= limit:
        cut += "`"
    if cut.count("**") % 2 == 1 and len(cut) + 5 <= limit:
        cut += "**"
    return cut + "..."


def _enforce_embed_limits(embed: dict, max_total: int = 5900) -> dict:
    """Ensure a Discord embed stays strictly within Discord API field and total character limits."""
    embed["title"] = _truncate(embed.get("title", ""), 256)
    if embed.get("description"):
        embed["description"] = _truncate(embed["description"], 4096)
    fields = embed.get("fields", [])[:25]
    for f in fields:
        f["name"] = _truncate(f.get("name", "-"), 256)
        f["value"] = _truncate(f.get("value", "-"), 1024) or "-"
    embed["fields"] = fields

    def _total_len():
        return (
            len(embed.get("title", ""))
            + len(embed.get("description", ""))
            + len(embed.get("footer", {}).get("text", ""))
            + sum(len(f["name"]) + len(f["value"]) for f in embed["fields"])
        )

    # Trim longest non-inline fields from the end if total still exceeds Discord's 6000-char limit
    for f in reversed(embed["fields"]):
        if _total_len() <= max_total:
            break
        if not f.get("inline") and len(f["value"]) > 120:
            excess = _total_len() - max_total
            new_limit = max(120, len(f["value"]) - excess)
            f["value"] = _truncate(f["value"], new_limit)
    return embed


def _format_subcomponent(item: str) -> str:
    """Format a subcomponent string into a clean bullet with bolded label."""
    cleaned = re.sub(r"^\s*(?:•|-|\*)?\s*\d+\.\s*", "", item.strip())
    if ":" in cleaned:
        label, rest = cleaned.split(":", 1)
        return f"• **{label.strip()}:** {rest.strip()}"
    return f"• {cleaned}"


def _format_bkk_datetime(bkk_str: str) -> str:
    """Make BKK datetime string easier to scan while preserving date and time."""
    if not bkk_str or bkk_str in ("-", "รอกำหนดการ"):
        return bkk_str or "-"
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})\s+(\d{2}:\d{2})", bkk_str.strip())
    if m:
        y, mo, d, hm = int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)
        month_name = _THAI_MONTHS[mo] if 1 <= mo <= 12 else str(mo)
        return f"{d} {month_name} {y} • {hm} น."
    return bkk_str


def _format_ny_datetime(ny_str: str) -> str:
    """Make NY datetime string easier to scan while preserving ET timezone."""
    if not ny_str or ny_str in ("-", "Pending"):
        return ny_str or "-"
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})\s+(.+)$", ny_str.strip())
    if m:
        try:
            dt = datetime.strptime(f"{m.group(1)}-{m.group(2)}-{m.group(3)}", "%Y-%m-%d")
            return f"{dt.strftime('%d %b %Y')} • {m.group(4)}"
        except Exception:
            pass
    return ny_str


def _extract_event_day_bkk(event: dict) -> tuple[str, str]:
    """Return (sort_key, Thai day heading) for grouping weekly events."""
    ts = event.get("timestamp_utc")
    if isinstance(ts, (int, float)) and ts > 0:
        dt = datetime.fromtimestamp(ts, tz=BKK_TZ)
        wd = _THAI_WEEKDAYS[dt.weekday()]
        mo = _THAI_MONTHS[dt.month]
        return dt.strftime("%Y-%m-%d"), f"วัน{wd} {dt.day} {mo} {dt.year}"

    bkk_str = str(event.get("date_bkk", "")).strip()
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", bkk_str)
    if m:
        try:
            dt = datetime.strptime(m.group(1), "%Y-%m-%d")
            wd = _THAI_WEEKDAYS[dt.weekday()]
            mo = _THAI_MONTHS[dt.month]
            return m.group(1), f"วัน{wd} {dt.day} {mo} {dt.year}"
        except Exception:
            return m.group(1), f"{m.group(1)}"

    return "9999-99-99", "กำหนดการเพิ่มเติม"


def _extract_time_pair(event: dict) -> tuple[str, str]:
    """Extract compact (BKK time, NY time) strings for an event inside a day group."""
    bkk_raw = str(event.get("date_bkk", "")).strip()
    ny_raw = str(event.get("date_ny", "")).strip()

    m_bkk = re.search(r"(\d{2}:\d{2})", bkk_raw)
    bkk_t = f"{m_bkk.group(1)} น." if m_bkk else (bkk_raw or "-")

    m_ny = re.search(r"(\d{1,2}:\d{2}\s*(?:AM|PM)?\s*(?:EST|EDT|ET)?)", ny_raw, re.IGNORECASE)
    ny_t = m_ny.group(1).strip() if m_ny else (ny_raw or "-")
    return bkk_t, ny_t


def _read_env_key(key: str) -> str:
    """Read an env variable from os.environ first, falling back to project .env."""
    val = os.environ.get(key)
    if val is not None and val.strip():
        return val.strip()

    if ENV_PATH.exists():
        try:
            with open(ENV_PATH, "r", encoding="utf-8") as f:
                for line in f:
                    s = line.strip()
                    if not s or s.startswith("#"):
                        continue
                    if s.startswith(f"{key}="):
                        parsed = s.split("=", 1)[1].strip().strip('"').strip("'")
                        if parsed and not parsed.startswith("#"):
                            return parsed
        except Exception:
            pass
    return ""


def load_webhook_url(channel: str = None) -> str:
    """
    Load Discord Webhook URL with optional multi-channel routing:
    - 'urgent': DISCORD_WEBHOOK_URGENT -> DISCORD_WEBHOOK_URL
    - 'digest': DISCORD_WEBHOOK_DIGEST -> DISCORD_WEBHOOK_URL
    - 'health': DISCORD_WEBHOOK_HEALTH -> DISCORD_WEBHOOK_DIGEST -> DISCORD_WEBHOOK_URL
    - None: DISCORD_WEBHOOK_URL
    """
    ch = (channel or "").strip().lower()
    if ch == "urgent":
        keys = ("DISCORD_WEBHOOK_URGENT", "DISCORD_WEBHOOK_URL")
    elif ch == "digest":
        keys = ("DISCORD_WEBHOOK_DIGEST", "DISCORD_WEBHOOK_URL")
    elif ch == "health":
        keys = ("DISCORD_WEBHOOK_HEALTH", "DISCORD_WEBHOOK_DIGEST", "DISCORD_WEBHOOK_URL")
    else:
        keys = ("DISCORD_WEBHOOK_URL",)

    for k in keys:
        url = _read_env_key(k)
        if url:
            return url
    return ""


# Discord Embed Color Constants
COLOR_RED = 0xE74C3C     # Hawkish / Hot inflation / Alert
COLOR_GREEN = 0x2ECC71   # Dovish / Soft landing / Cool data
COLOR_BLUE = 0x3498DB    # Weekly Radar / Calendar / Daily Brief
COLOR_GOLD = 0xF1C40F    # Pre-News Forecast / In-line scenario
COLOR_ORANGE = 0xE67E22  # Growth Scare / Mixed Shock
COLOR_PURPLE = 0x9B59B6  # FOMC / Fed Chair Speech / Reality Check


def send_discord_payload(
    payload: dict,
    webhook_url: str = None,
    max_retries: int = 3,
    channel: str = None,
) -> tuple[bool, str]:
    """Send payload to Discord Webhook with HTTP 429 rate-limit and transient retry handling."""
    url = webhook_url or load_webhook_url(channel=channel)
    
    if not url:
        return False, "DISCORD_WEBHOOK_URL is not set. Please set it in .env or pass --webhook."
        
    if not url.startswith("https://discord.com/api/webhooks/") and not url.startswith("https://discordapp.com/api/webhooks/"):
        return False, f"Invalid Discord webhook URL format: {url[:30]}..."
        
    headers = {"Content-Type": "application/json"}
    last_error = "Unknown error"

    for attempt in range(max_retries + 1):
        try:
            resp = requests.post(url, json=payload, headers=headers, timeout=10)
            if resp.status_code in (200, 204):
                return True, "Notification successfully sent to Discord!"

            if resp.status_code == 429 and attempt < max_retries:
                retry_after = 1.0
                try:
                    data = resp.json()
                    retry_after = float(data.get("retry_after", 1.0))
                except Exception:
                    hdr = resp.headers.get("Retry-After")
                    if hdr:
                        try:
                            retry_after = float(hdr)
                        except Exception:
                            retry_after = 1.0
                time.sleep(max(0.01, min(retry_after, 15.0)))
                continue

            if 500 <= resp.status_code < 600 and attempt < max_retries:
                time.sleep(min(2 ** attempt, 4))
                last_error = f"Discord API returned status {resp.status_code}: {resp.text}"
                continue

            return False, f"Discord API returned status {resp.status_code}: {resp.text}"
        except requests.RequestException as e:
            last_error = f"Failed to send Discord webhook: {str(e)}"
            if attempt < max_retries:
                time.sleep(min(2 ** attempt, 4))
                continue
            return False, last_error
        except Exception as e:
            return False, f"Failed to send Discord webhook: {str(e)}"

    return False, last_error


def format_forecast_embed(analysis: dict) -> dict:
    """
    Format in-depth Pre-News Forecast into a clean, scannable, mobile-friendly Discord Embed.
    """
    event_name = analysis.get("event", "US Macro Event")
    bkk_time = _format_bkk_datetime(analysis.get("time_bkk", "-"))
    ny_time = _format_ny_datetime(analysis.get("time_ny", "-"))
    consensus = analysis.get("consensus", "-")
    previous = analysis.get("previous", "-")
    period = analysis.get("period", "")
    tldr = analysis.get("tldr", "")

    title = f"[FORECAST] {event_name}"
    if period:
        title += f" ({period})"

    embed = {
        "title": _truncate(title, 256),
        "description": f"> {tldr}" if tldr else "",
        "color": COLOR_GOLD,
        "fields": [
            {"name": "เวลาไทย (BKK)", "value": bkk_time, "inline": True},
            {"name": "เวลา New York", "value": ny_time, "inline": True},
            {"name": "ตัวเลขตลาด", "value": f"คาด: `{consensus}`\nเดิม: `{previous}`", "inline": True},
        ],
        "footer": {
            "text": "News Analyzer • Macro Intelligence (NAS100 / SP500 / DOW)"
        }
    }

    # 3-Scenario Forecast Matrix
    scenarios = []
    if analysis.get("scenario_hot"):
        scenarios.append(f"🔴 **Hot (สูงกว่าคาด):**\n{analysis['scenario_hot']}")
    if analysis.get("scenario_cool"):
        scenarios.append(f"🟢 **Cool (ต่ำกว่าคาด):**\n{analysis['scenario_cool']}")
    if analysis.get("scenario_inline"):
        scenarios.append(f"🟡 **In-line (ตามคาด):**\n{analysis['scenario_inline']}")

    if scenarios:
        embed["fields"].append({
            "name": "ฉากทัศน์หลังข่าวออก (3-Scenario Matrix)",
            "value": _truncate("\n\n".join(scenarios), 1024),
            "inline": False
        })

    # Granular Sub-Components Watchlist
    if analysis.get("subcomponents"):
        sub_text = "\n".join(_format_subcomponent(s) for s in analysis["subcomponents"])
        embed["fields"].append({
            "name": "จุดชี้ขาดไส้ใน (Key Sub-Components)",
            "value": _truncate(sub_text, 1024),
            "inline": False
        })

    # Core Index Impacts
    impact_lines = []
    if analysis.get("nas100_impact"):
        impact_lines.append(f"• **NAS100 (NQ):** {analysis['nas100_impact']}")
    if analysis.get("sp500_impact"):
        impact_lines.append(f"• **S&P 500 (ES):** {analysis['sp500_impact']}")
    if analysis.get("dow_impact"):
        impact_lines.append(f"• **Dow Jones (YM):** {analysis['dow_impact']}")

    if impact_lines:
        combined_impacts = "\n\n".join(impact_lines)
        if len(combined_impacts) <= 1024:
            embed["fields"].append({
                "name": "ผลกระทบรายดัชนี (Index Sensitivity)",
                "value": combined_impacts,
                "inline": False
            })
        else:
            if analysis.get("nas100_impact"):
                embed["fields"].append({
                    "name": "NAS100 (NQ) Sensitivity",
                    "value": _truncate(analysis["nas100_impact"], 1024),
                    "inline": False
                })
            other_lines = [l for l in impact_lines[1:]]
            if other_lines:
                embed["fields"].append({
                    "name": "S&P 500 (ES) & Dow (YM)",
                    "value": _truncate("\n\n".join(other_lines), 1024),
                    "inline": False
                })

    # Domino Critical Thinking (Macro Causal Chain)
    if analysis.get("domino_thinking"):
        embed["fields"].append({
            "name": "เชื่อมโยงลูกโซ่ (Domino Thinking)",
            "value": _truncate(analysis["domino_thinking"], 1024),
            "inline": False
        })

    # 11-Year Historical Benchmark
    if analysis.get("benchmark_text"):
        embed["fields"].append({
            "name": "สถิติย้อนหลัง 11 ปี (2015-2025 Benchmark)",
            "value": _truncate(analysis["benchmark_text"], 1024),
            "inline": False
        })

    # Optional Hybrid Gemini AI Synthesis
    if analysis.get("ai_synthesis"):
        embed["fields"].append({
            "name": "AI Macro Synthesis",
            "value": _truncate(analysis["ai_synthesis"], 1024),
            "inline": False
        })

    # Live Market Pulse (or Intermarket fallback)
    if analysis.get("market_pulse") and format_pulse_for_discord:
        embed["fields"].append({
            "name": "ตลาดสดก่อนข่าว (Live Market Pulse)",
            "value": _truncate(format_pulse_for_discord(analysis["market_pulse"]), 1024),
            "inline": False
        })
    elif analysis.get("intermarket"):
        embed["fields"].append({
            "name": "Intermarket (DXY & US10Y)",
            "value": _truncate(analysis["intermarket"], 1024),
            "inline": False
        })

    return {
        "username": "News Analyzer",
        "avatar_url": "https://img.icons8.com/color/96/bullish.png",
        "embeds": [_enforce_embed_limits(embed)]
    }


def _verdict_style(verdict: str) -> tuple[int, str]:
    """Return (Discord embed color, emoji) for a macro verdict."""
    v = (verdict or "IN-LINE").upper()
    if v in ("HAWKISH", "HOT"):
        return COLOR_RED, "🔴"
    if v in ("DOVISH", "COOL"):
        return COLOR_GREEN, "🟢"
    if v in ("GROWTH_SCARE", "MIXED"):
        return COLOR_ORANGE, "🟠"
    return COLOR_GOLD, "🟡"


def format_flash_embed(flash_data: dict) -> dict:
    """
    Format Post-News Flash analysis into an instant, high-contrast, mobile-first Discord Embed.
    """
    event_name = flash_data.get("event", "US Macro Event")
    actual = flash_data.get("actual", "-")
    consensus = flash_data.get("consensus", "-")
    previous = flash_data.get("previous", "-")
    verdict = flash_data.get("verdict", "NEUTRAL")
    delta_str = flash_data.get("deviation_str", "-")
    badge = flash_data.get("deviation_badge", verdict)
    tldr = flash_data.get("tldr", "")

    color, verdict_emoji = _verdict_style(verdict)

    prev_field_val = f"**`{previous}`**"
    rev = flash_data.get("previous_revision")
    if rev:
        prev_field_val += f"\n⚠️ เดิม `{rev['old_previous']}` (`{rev['delta_str']}`)"
    elif flash_data.get("revision_note"):
        prev_field_val += f"\n{flash_data['revision_note']}"

    embed = {
        "title": _truncate(f"[FLASH] {event_name} — {badge}", 256),
        "description": f"> {tldr}" if tldr else "",
        "color": color,
        "fields": [
            {"name": "ตัวเลขจริง (Actual)", "value": f"**`{actual}`**\n{verdict_emoji} {verdict}", "inline": True},
            {"name": "คาดการณ์ (Expected)", "value": f"**`{consensus}`**\nต่าง: `{delta_str}`", "inline": True},
            {"name": "ครั้งก่อน (Previous)", "value": _truncate(prev_field_val, 1024), "inline": True},
        ],
        "footer": {
            "text": "News Analyzer • ระวังราคาสะบัด (Whipsaw) ช่วง 5-15 นาทีแรก ก่อนเลือกทิศทางจริง"
        }
    }

    if flash_data.get("live_snapshot_text"):
        embed["fields"].append({
            "name": "ราคาตลาด ณ เวลาข่าวออก (Live Snapshot)",
            "value": _truncate(flash_data["live_snapshot_text"], 1024),
            "inline": False
        })

    if flash_data.get("market_reaction"):
        embed["fields"].append({
            "name": "ผลกระทบรายดัชนี & ค่าเงิน (Market Reaction)",
            "value": _truncate(flash_data["market_reaction"], 1024),
            "inline": False
        })

    outlook_parts = []
    if flash_data.get("fed_outlook"):
        outlook_parts.append(flash_data["fed_outlook"])
    if flash_data.get("domino_forward"):
        outlook_parts.append(f"**ส่งไม้ต่อข่าวถัดไป:** {flash_data['domino_forward']}")

    if outlook_parts:
        combined_outlook = "\n\n".join(outlook_parts)
        if len(combined_outlook) <= 1024:
            embed["fields"].append({
                "name": "ท่าที Fed & ผลต่อเนื่อง (Outlook & Domino)",
                "value": combined_outlook,
                "inline": False
            })
        else:
            if flash_data.get("fed_outlook"):
                embed["fields"].append({
                    "name": "มุมมองดอกเบี้ย Fed",
                    "value": _truncate(flash_data["fed_outlook"], 1024),
                    "inline": False
                })
            if flash_data.get("domino_forward"):
                embed["fields"].append({
                    "name": "ส่งไม้ต่อข่าวถัดไป (Domino)",
                    "value": _truncate(flash_data["domino_forward"], 1024),
                    "inline": False
                })

    if flash_data.get("benchmark_text"):
        embed["fields"].append({
            "name": "สถิติย้อนหลัง 11 ปี (Benchmark)",
            "value": _truncate(flash_data["benchmark_text"], 1024),
            "inline": False
        })

    if flash_data.get("ai_synthesis"):
        embed["fields"].append({
            "name": "AI Macro Synthesis",
            "value": _truncate(flash_data["ai_synthesis"], 1024),
            "inline": False
        })

    return {
        "username": "News Analyzer",
        "avatar_url": "https://img.icons8.com/color/96/flash-on.png",
        "embeds": [_enforce_embed_limits(embed)]
    }


def format_cluster_forecast_embed(cluster_analysis: dict) -> dict:
    """Format simultaneous Red Folder events into one unified Pre-News Cluster Forecast embed."""
    lead = cluster_analysis.get("lead_analysis", {})
    items = cluster_analysis.get("events", [])
    bkk_time = _format_bkk_datetime(cluster_analysis.get("time_bkk", lead.get("time_bkk", "-")))
    ny_time = _format_ny_datetime(cluster_analysis.get("time_ny", lead.get("time_ny", "-")))
    cluster_title = cluster_analysis.get("cluster_title", f"Macro Bundle ({len(items)} Events)")

    event_lines = []
    for it in items:
        event_lines.append(
            f"• **{it.get('title', '-')}** — คาด: `{it.get('consensus', 'N/A')}` | เดิม: `{it.get('previous', 'N/A')}`"
        )

    embed = {
        "title": _truncate(f"[CLUSTER FORECAST] {cluster_title}", 256),
        "description": f"> {lead.get('tldr')}" if lead.get("tldr") else "ชุดตัวเลขเศรษฐกิจสำคัญประกาศพร้อมกัน",
        "color": COLOR_GOLD,
        "fields": [
            {"name": "เวลาไทย (BKK)", "value": bkk_time, "inline": True},
            {"name": "เวลา New York", "value": ny_time, "inline": True},
            {"name": "จำนวนข่าวชุดนี้", "value": f"**{len(items)} รายการพร้อมกัน**", "inline": True},
            {"name": "รายการตัวเลขที่รอประกาศ", "value": _truncate("\n".join(event_lines) or "-", 1024), "inline": False},
        ],
        "footer": {
            "text": "News Analyzer • Cluster Forecast (NAS100 / SP500 / DOW)"
        }
    }

    scenarios = []
    if lead.get("scenario_hot"):
        scenarios.append(f"🔴 **Hot (สูงกว่าคาด):** {lead['scenario_hot']}")
    if lead.get("scenario_cool"):
        scenarios.append(f"🟢 **Cool (ต่ำกว่าคาด):** {lead['scenario_cool']}")
    if lead.get("scenario_inline"):
        scenarios.append(f"🟡 **In-line (ตามคาด):** {lead['scenario_inline']}")
    if scenarios:
        embed["fields"].append({
            "name": "ฉากทัศน์หลัก (3-Scenario Matrix)",
            "value": _truncate("\n\n".join(scenarios), 1024),
            "inline": False
        })

    if lead.get("subcomponents"):
        sub_text = "\n".join(_format_subcomponent(s) for s in lead["subcomponents"])
        embed["fields"].append({
            "name": "จุดชี้ขาดไส้ใน (Key Sub-Components)",
            "value": _truncate(sub_text, 1024),
            "inline": False
        })

    if lead.get("benchmark_text"):
        embed["fields"].append({
            "name": "สถิติย้อนหลัง 11 ปี (Benchmark)",
            "value": _truncate(lead["benchmark_text"], 1024),
            "inline": False
        })

    if cluster_analysis.get("ai_synthesis"):
        embed["fields"].append({
            "name": "AI Macro Synthesis",
            "value": _truncate(cluster_analysis["ai_synthesis"], 1024),
            "inline": False
        })

    pulse = cluster_analysis.get("market_pulse") or lead.get("market_pulse")
    if pulse and format_pulse_for_discord:
        embed["fields"].append({
            "name": "ตลาดสดก่อนข่าว (Live Market Pulse)",
            "value": _truncate(format_pulse_for_discord(pulse), 1024),
            "inline": False
        })

    return {
        "username": "News Analyzer",
        "avatar_url": "https://img.icons8.com/color/96/bullish.png",
        "embeds": [_enforce_embed_limits(embed)]
    }


def format_cluster_flash_embed(cluster_flash: dict) -> dict:
    """Format simultaneous post-news releases into one cohesive Cluster Flash embed."""
    verdict = cluster_flash.get("overall_verdict", "IN-LINE")
    color, emoji = _verdict_style(verdict)
    title_name = cluster_flash.get("cluster_title", "US Macro Cluster Release")
    items = cluster_flash.get("items", [])

    lines = []
    for it in items:
        _, it_emoji = _verdict_style(it.get("verdict"))
        lines.append(
            f"{it_emoji} **{it.get('event_title', it.get('event', '-'))}**: "
            f"จริง **`{it.get('actual', '-')}`** | คาด `{it.get('consensus', '-')}` ({it.get('deviation_str', '-')}) | เดิม `{it.get('previous', '-')}`"
        )

    embed = {
        "title": _truncate(f"[CLUSTER FLASH] {title_name} — {emoji} {verdict}", 256),
        "description": f"> {cluster_flash.get('tldr', '')}" if cluster_flash.get("tldr") else "",
        "color": color,
        "fields": [
            {"name": "ผลตัวเลขชุดนี้ (Actual vs Expected)", "value": _truncate("\n".join(lines) or "-", 1024), "inline": False},
        ],
        "footer": {
            "text": "News Analyzer • Cluster Sniping Report | ระวัง Whipsaw ช่วง 5-15 นาทีแรก"
        }
    }

    if cluster_flash.get("revision_note"):
        embed["fields"].append({
            "name": "การปรับทบทวนตัวเลขเดิม (Previous Revisions)",
            "value": _truncate(cluster_flash["revision_note"], 1024),
            "inline": False
        })

    if cluster_flash.get("live_snapshot_text"):
        embed["fields"].append({
            "name": "ราคาตลาด ณ เวลาข่าวออก (Live Snapshot)",
            "value": _truncate(cluster_flash["live_snapshot_text"], 1024),
            "inline": False
        })

    if cluster_flash.get("market_reaction"):
        embed["fields"].append({
            "name": "ผลกระทบรายดัชนี & ค่าเงิน",
            "value": _truncate(cluster_flash["market_reaction"], 1024),
            "inline": False
        })

    if cluster_flash.get("fed_outlook") or cluster_flash.get("domino_forward"):
        parts = [p for p in (cluster_flash.get("fed_outlook"), cluster_flash.get("domino_forward")) if p]
        embed["fields"].append({
            "name": "ท่าที Fed & Domino ต่อเนื่อง",
            "value": _truncate("\n\n".join(parts), 1024),
            "inline": False
        })

    if cluster_flash.get("ai_synthesis"):
        embed["fields"].append({
            "name": "AI Macro Synthesis",
            "value": _truncate(cluster_flash["ai_synthesis"], 1024),
            "inline": False
        })

    return {
        "username": "News Analyzer",
        "avatar_url": "https://img.icons8.com/color/96/flash-on.png",
        "embeds": [_enforce_embed_limits(embed)]
    }


def format_daily_brief_embed(events: list, pulse: dict = None) -> dict:
    """Format Today's Morning Brief embed (08:00 AM BKK) with Red Folder schedule & Market Pulse."""
    now_bkk = datetime.now(BKK_TZ)
    wd = _THAI_WEEKDAYS[now_bkk.weekday()]
    mo = _THAI_MONTHS[now_bkk.month]
    date_label = f"วัน{wd} {now_bkk.day} {mo} {now_bkk.year}"

    embed = {
        "title": f"[MORNING BRIEF] ข่าวกล่องแดงประจำ{date_label}",
        "description": "สรุปกำหนดการข่าวเศรษฐกิจสหรัฐฯ High-Impact ประจำวันนี้ (**NAS100 • S&P 500 • Dow Jones**)",
        "color": COLOR_BLUE,
        "fields": [],
        "footer": {
            "text": "News Analyzer • Daily Morning Radar (เวลาไทย UTC+7 / NY ET)"
        }
    }

    if not events:
        embed["fields"].append({
            "name": "ตารางข่าววันนี้",
            "value": "วันนี้ไม่มีข่าว USD ระดับ Red Folder",
            "inline": False
        })
    else:
        lines = []
        for e in events:
            bkk_t, ny_t = _extract_time_pair(e)
            fc = format_event_value(e.get("forecast"), e.get("unit"), e.get("scale"))
            prev = format_event_value(e.get("previous"), e.get("unit"), e.get("scale"))
            lines.append(f"• **{bkk_t}** (`{ny_t}`) — **{e.get('title')}**\n↳ คาด: `{fc}` • เดิม: `{prev}`")
        embed["fields"].append({
            "name": f"กำหนดการวันนี้ ({len(events)} ข่าวสำคัญ)",
            "value": _truncate("\n".join(lines), 1024),
            "inline": False
        })

    if pulse and format_pulse_for_discord:
        embed["fields"].append({
            "name": "สถานะตลาดช่วงเช้า (Morning Market Pulse)",
            "value": _truncate(format_pulse_for_discord(pulse), 1024),
            "inline": False
        })

    return {
        "username": "News Analyzer",
        "avatar_url": "https://img.icons8.com/color/96/bullish.png",
        "embeds": [_enforce_embed_limits(embed)]
    }


def format_reaction_reality_embed(record: dict, stage: str = "T+60m") -> dict:
    """Format post-news T+15m / T+60m Market Reality Check embed comparing actual market moves."""
    event_name = record.get("event", "US Macro Event")
    verdict = record.get("verdict", "IN-LINE")
    whipsaw = bool(record.get("whipsaw_detected"))
    aligned = record.get("macro_model_aligned")

    color = COLOR_PURPLE if stage == "T+15m" else (COLOR_GREEN if aligned is True else (COLOR_ORANGE if whipsaw else COLOR_BLUE))

    def fmt_stage(label: str, snap: dict) -> str:
        if not snap:
            return f"• **{label}:** รอข้อมูล"
        parts = []
        if snap.get("nq_pts") is not None:
            parts.append(f"NQ `{snap['nq_pts']:+}p` (`{snap.get('nq_pct', 0):+}%`)")
        if snap.get("es_pts") is not None:
            parts.append(f"ES `{snap['es_pts']:+}p`")
        if snap.get("ym_pts") is not None:
            parts.append(f"YM `{snap['ym_pts']:+}p`")
        if snap.get("us10y_pts") is not None:
            parts.append(f"US10Y `{snap['us10y_pts']:+.2f}%`")
        if snap.get("dxy_pts") is not None:
            parts.append(f"DXY `{snap['dxy_pts']:+.2f}`")
        return f"• **{label}:** " + (" | ".join(parts) if parts else "-")

    rows = [
        fmt_stage("T+5m (Initial Shock)", record.get("shock_t5")),
        fmt_stage("T+15m (Absorption)", record.get("absorption_t15")),
    ]
    if stage == "T+60m":
        rows.append(fmt_stage("T+60m (Settled)", record.get("settled_t60")))

    whip_badge = "• **Whipsaw:** ตรวจพบการกระชากกลับทิศ (T+5m vs T+15m)" if whipsaw else "• **Whipsaw:** ไม่พบ (โครงสร้างราคาต่อเนื่อง)"
    align_str = "• **ทิศทาง:** ตรงตามโมเดลมหภาค" if aligned is True else ("• **ทิศทาง:** สวนทางโมเดลมหภาค (Divergence)" if aligned is False else "• **ทิศทาง:** กำลังประเมิน")

    embed = {
        "title": _truncate(f"[REALITY CHECK {stage}] {event_name}", 256),
        "description": f"จริง: `{record.get('actual', '-')}` | คาด: `{record.get('consensus', '-')}` | Verdict: **{verdict}**",
        "color": color,
        "fields": [
            {"name": "ปฏิกิริยาราคาจริงเทียบ T-1m Baseline", "value": _truncate("\n".join(rows), 1024), "inline": False},
            {"name": "สรุปพฤติกรรมตลาด", "value": f"{whip_badge}\n{align_str}", "inline": False},
        ],
        "footer": {
            "text": "News Analyzer • Auto Live Reaction Tracker (live_reactions.json)"
        }
    }

    return {
        "username": "News Analyzer",
        "avatar_url": "https://img.icons8.com/color/96/combo-chart.png",
        "embeds": [_enforce_embed_limits(embed)]
    }


def format_weekly_radar_embed(events: list, today_only: bool = False) -> dict:
    """Format upcoming weekly (or today's) events into a day-grouped, readable Discord calendar radar."""
    embed = {
        "title": "ตารางข่าวกล่องแดงวันนี้ (USD)" if today_only else "ตารางข่าวกล่องแดงประจำสัปดาห์ (USD)",
        "description": (
            "ข่าวเศรษฐกิจสหรัฐฯ ระดับ High-Impact ที่มีผลต่อ **NAS100 • S&P 500 • Dow Jones**"
        ),
        "color": COLOR_BLUE,
        "fields": [],
        "footer": {
            "text": "News Analyzer • เวลาไทย (UTC+7) เทียบเวลา New York (ET)"
        }
    }

    if not events:
        embed["fields"].append({
            "name": "สถานะข่าว",
            "value": "ไม่มีข่าว Tier-1 / Red Folder ในช่วงเวลานี้ หรือตัวเลขยังไม่อัปเดต",
            "inline": False
        })
    else:
        # Group events by Bangkok calendar day
        grouped = {}
        for e in events:
            sort_key, day_label = _extract_event_day_bkk(e)
            if sort_key not in grouped:
                grouped[sort_key] = {"label": day_label, "items": []}
            grouped[sort_key]["items"].append(e)

        total_chars = len(embed["title"]) + len(embed["description"]) + len(embed["footer"]["text"])
        shown_count = 0
        total_events = len(events)

        for sort_key in sorted(grouped.keys()):
            day_info = grouped[sort_key]
            day_chunks = []  # list of (chunk_text, item_count)
            current_lines = []
            current_len = 0

            for e in day_info["items"]:
                bkk_t, ny_t = _extract_time_pair(e)
                unit = e.get("unit")
                scale = e.get("scale")

                fc_str = format_event_value(e.get("forecast"), unit, scale)
                prev_str = format_event_value(e.get("previous"), unit, scale)
                act_raw = e.get("actual")
                has_actual = act_raw is not None and str(act_raw).strip() != ""

                if has_actual:
                    act_str = format_event_value(act_raw, unit, scale)
                    header = f"[ออกแล้ว] **{bkk_t}** (`{ny_t}`) — **{e['title']}**"
                    detail = f"↳ จริง: `{act_str}` • คาด: `{fc_str}` • เดิม: `{prev_str}`"
                else:
                    rel = f" `{e['time_relative']}`" if e.get("time_relative") else ""
                    header = f"• **{bkk_t}** (`{ny_t}`) — **{e['title']}**{rel}"
                    detail = f"↳ คาด: `{fc_str}` • เดิม: `{prev_str}`"

                block = _truncate(f"{header}\n{detail}", 950)
                add_len = len(block) + (1 if current_lines else 0)

                if current_len + add_len > 950 and current_lines:
                    day_chunks.append(("\n".join(current_lines), len(current_lines)))
                    current_lines = [block]
                    current_len = len(block)
                else:
                    current_lines.append(block)
                    current_len += add_len

            if current_lines:
                day_chunks.append(("\n".join(current_lines), len(current_lines)))

            for idx, (chunk_text, item_cnt) in enumerate(day_chunks):
                field_name = day_info["label"] if idx == 0 else f"{day_info['label']} (ต่อ)"
                # Leave room for Focus Indices field (~220 chars) and Discord's 25-field / 6000-char limits
                if len(embed["fields"]) >= 23 or total_chars + len(field_name) + len(chunk_text) > 5500:
                    break
                embed["fields"].append({
                    "name": field_name,
                    "value": chunk_text,
                    "inline": False
                })
                total_chars += len(field_name) + len(chunk_text)
                shown_count += item_cnt
            else:
                continue
            break

        if shown_count < total_events:
            embed["footer"]["text"] = f"News Analyzer • แสดง {shown_count}/{total_events} ข่าว (เวลาไทย UTC+7 / NY ET)"

    embed["fields"].append({
        "name": "จุดโฟกัสรายดัชนี",
        "value": (
            "• **NAS100:** ไวต่อดอกเบี้ย & Bond Yield (กระทบ Tech Valuation)\n"
            "• **S&P 500:** ภาพรวมเศรษฐกิจ & กำไรบริษัทจดทะเบียน\n"
            "• **Dow Jones:** ไวต่อยอดค้าปลีก, PMI ภาคการผลิต & GDP"
        ),
        "inline": False
    })

    return {
        "username": "News Analyzer",
        "avatar_url": "https://img.icons8.com/color/96/bullish.png",
        "embeds": [_enforce_embed_limits(embed)]
    }


def format_statement_tone_embed(analysis: dict) -> dict:
    """Format official Fed/BLS/BEA statement tone analysis into a Discord Embed."""
    tone = (analysis.get("tone") or "NEUTRAL").upper()
    if tone == "HAWKISH":
        color, emoji = COLOR_RED, "🔴"
    elif tone == "DOVISH":
        color, emoji = COLOR_GREEN, "🟢"
    else:
        color, emoji = COLOR_PURPLE, "🟣"

    title = analysis.get("title", "Official Macro Release")
    source_label = analysis.get("source_label", "Official RSS")
    score = int(analysis.get("score") or 0)
    confidence = analysis.get("confidence", "LOW")
    bkk_time = _format_bkk_datetime(analysis.get("date_bkk", "-"))
    ny_time = _format_ny_datetime(analysis.get("date_ny", "-"))

    hawk_hits = ", ".join(analysis.get("hawkish_hits") or []) or "-"
    dove_hits = ", ".join(analysis.get("dovish_hits") or []) or "-"

    embed = {
        "title": _truncate(f"[OFFICIAL TONE] {title}", 256),
        "description": f"> {analysis.get('summary_th', '')}" if analysis.get("summary_th") else "",
        "color": color,
        "fields": [
            {"name": "แหล่งประกาศ", "value": source_label, "inline": True},
            {"name": "เวลาไทย / NY", "value": f"{bkk_time}\n`{ny_time}`", "inline": True},
            {"name": "Tone & Score", "value": f"{emoji} **{tone}** (`{score:+d}` • {confidence})", "inline": True},
            {"name": "สัญญาณข้อความ (Keyword Hits)", "value": _truncate(f"• **Hawkish:** `{hawk_hits}`\n• **Dovish:** `{dove_hits}`", 1024), "inline": False},
        ],
        "footer": {
            "text": "News Analyzer V3.0 • Official Fed/BLS/BEA Text Intelligence"
        }
    }

    excerpt = analysis.get("summary") or ""
    link = analysis.get("link") or ""
    if excerpt or link:
        body = excerpt
        if link:
            body = f"{excerpt}\n\n[อ่านฉบับเต็มจากแหล่งทางการ]({link})" if excerpt else f"[อ่านฉบับเต็มจากแหล่งทางการ]({link})"
        embed["fields"].append({
            "name": "สาระสำคัญจากประกาศทางการ",
            "value": _truncate(body, 1024),
            "inline": False,
        })

    if analysis.get("ai_synthesis"):
        embed["fields"].append({
            "name": "AI Statement Tone Synthesis",
            "value": _truncate(analysis["ai_synthesis"], 1024),
            "inline": False,
        })

    return {
        "username": "News Analyzer",
        "avatar_url": "https://img.icons8.com/color/96/news.png",
        "embeds": [_enforce_embed_limits(embed)]
    }


def format_health_alert_embed(title: str, detail: str, consecutive_failures: int = 1) -> dict:
    """Format Daemon Health Alert notification into a high-visibility Discord Embed."""
    now_utc = datetime.now(timezone.utc)
    now_bkk = f"{now_utc.astimezone(BKK_TZ).strftime('%Y-%m-%d %H:%M:%S')} น. (ไทย)"
    now_ny = now_utc.astimezone(get_ny_timezone(now_utc)).strftime("%Y-%m-%d %I:%M %p %Z")
    color = COLOR_RED if consecutive_failures >= 5 else COLOR_ORANGE

    embed = {
        "title": _truncate(f"[DAEMON HEALTH ALERT] {title}", 256),
        "description": _truncate(detail, 2000),
        "color": color,
        "fields": [
            {"name": "เวลาที่ตรวจพบ (BKK)", "value": now_bkk, "inline": True},
            {"name": "เวลา New York", "value": now_ny, "inline": True},
            {"name": "ความถี่ผิดพลาดต่อเนื่อง", "value": f"**{consecutive_failures} รอบ**", "inline": True},
        ],
        "footer": {
            "text": "News Analyzer V3.0 • Daemon Self-Monitoring"
        }
    }
    return {
        "username": "News Analyzer",
        "avatar_url": "https://img.icons8.com/color/96/high-priority.png",
        "embeds": [_enforce_embed_limits(embed)]
    }


def test_webhook(webhook_url: str = None) -> bool:
    """Send a test message to confirm webhook functionality."""
    url = webhook_url or load_webhook_url()
    if not url:
        print("[!] DISCORD_WEBHOOK_URL is not set.")
        print("To configure:")
        print("1. In Discord: Open Channel Settings -> Integrations -> Webhooks -> New Webhook")
        print("2. Copy Webhook URL")
        print(f"3. Paste into '{ENV_PATH}' as DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...")
        return False
        
    test_payload = {
        "username": "News Analyzer",
        "avatar_url": "https://img.icons8.com/color/96/bullish.png",
        "embeds": [{
            "title": "✅ News Analyzer Connection Test",
            "description": "Discord Webhook เชื่อมต่อกับระบบ **News Analyzer** สำเร็จเรียบร้อย!\nพร้อมส่งข้อมูล คาดการณ์ และวิเคราะห์ข่าวกล่องแดง (NAS100, S&P 500, Dow) แล้วครับ",
            "color": COLOR_GREEN,
            "fields": [
                {"name": "Status", "value": "🟢 Active & Online", "inline": True},
                {"name": "Focus Targets", "value": "NAS100, S&P 500, Dow Jones, DXY", "inline": True}
            ],
            "footer": {"text": "News Analyzer • Discord Gateway"}
        }]
    }
    
    print(f"Sending test alert to Discord webhook ({url[:35]}...)...")
    success, msg = send_discord_payload(test_payload, url)
    print(msg)
    return success


def main():
    parser = argparse.ArgumentParser(description="Discord Notifier for News Analyzer")
    parser.add_argument("--test", action="store_true", help="Send test webhook message")
    parser.add_argument("--webhook", type=str, help="Specify webhook URL directly")
    args = parser.parse_args()
    
    if args.test:
        test_webhook(args.webhook)
    else:
        url = args.webhook or load_webhook_url()
        if url:
            print(f"[OK] Webhook configured: {url[:35]}...")
        else:
            print("[!] Webhook not configured in .env")


if __name__ == "__main__":
    main()
