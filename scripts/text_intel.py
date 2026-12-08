"""
Official Macro Text & RSS Tone Intelligence Engine for News Analyzer V3.0
Fetches official Federal Reserve (FOMC Statements / Speeches), BLS, and BEA RSS/Atom feeds,
scores Hawkish vs Dovish policy tone shifts via deterministic rules + optional Gemini AI,
and outputs structured Thai macro intelligence for NAS100, S&P 500, and Dow Jones.
"""

import re
import html
import hashlib
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import requests

try:
    from scripts.calendar_fetcher import BKK_TZ, get_ny_timezone
    from scripts.ai_synthesizer import synthesize_statement_tone
except ImportError:
    from calendar_fetcher import BKK_TZ, get_ny_timezone
    from ai_synthesizer import synthesize_statement_tone


OFFICIAL_FEEDS = {
    "fed_monetary": {
        "label": "Federal Reserve (Monetary Policy)",
        "url": "https://www.federalreserve.gov/feeds/press_monetary.xml",
        "group": "fed",
    },
    "fed_speeches": {
        "label": "Federal Reserve (Speeches)",
        "url": "https://www.federalreserve.gov/feeds/speeches.xml",
        "group": "fed",
    },
    "bls_latest": {
        "label": "US Bureau of Labor Statistics (BLS)",
        "url": "https://www.bls.gov/feed/bls_latest.rss",
        "group": "bls",
    },
    "bea_news": {
        "label": "US Bureau of Economic Analysis (BEA)",
        "url": "https://apps.bea.gov/rss/rss.xml",
        "group": "bea",
    },
}

_FEED_HEADERS = {
    "User-Agent": "NewsAnalyzer/3.0 (+https://github.com/YaGusty/news-analyzer)"
}

_MARKET_MOVING_KEYWORDS = (
    "fomc",
    "federal reserve issues",
    "monetary policy",
    "minutes",
    "warsh",
    "powell",
    "fed chair",
    "consumer price index",
    "employment situation",
    "producer price",
    "gross domestic product",
    "personal income and outlays",
    "pce",
    "job openings",
)

_HAWKISH_PHRASES = (
    ("rate hike", 3),
    ("increase the target range", 3),
    ("raise the target range", 3),
    ("additional firming", 2),
    ("higher for longer", 2),
    ("inflation remains elevated", 2),
    ("upside risks to inflation", 2),
    ("sticky inflation", 2),
    ("persistent inflation", 2),
    ("re-accelerating", 2),
    ("tightening", 2),
    ("hawkish", 2),
    ("not appropriate to reduce", 2),
    ("restrictive", 1),
)

_DOVISH_PHRASES = (
    ("rate cut", 3),
    ("lower the target range", 3),
    ("reduce the target range", 3),
    ("disinflation", 2),
    ("cooling labor", 2),
    ("downside risks to employment", 2),
    ("greater confidence", 2),
    ("moderation in inflation", 2),
    ("accommodative", 2),
    ("easing", 2),
    ("dovish", 2),
    ("softening", 1),
    ("slowing growth", 1),
)


def _strip_ns(tag: str) -> str:
    """Strip XML namespace prefix from an ElementTree tag."""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _clean_html_text(raw: str, max_len: int = 800) -> str:
    """Decode HTML entities, strip tags, collapse whitespace, and cap length cleanly."""
    if not raw:
        return ""
    text = html.unescape(str(raw))
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        text = text[: max_len - 3].rstrip() + "..."
    return text


def _parse_feed_datetime(raw_date: str) -> datetime:
    """Parse RFC 2822 / ISO 8601 date string into UTC datetime."""
    if raw_date and str(raw_date).strip():
        s = str(raw_date).strip()
        try:
            dt = parsedate_to_datetime(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            pass
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            pass
    return datetime.now(timezone.utc)


def _child_text(elem: ET.Element, names: tuple[str, ...]) -> str:
    """Find first direct child matching any local tag name and return its text."""
    for child in elem:
        if _strip_ns(child.tag).lower() in names:
            if child.text and child.text.strip():
                return child.text.strip()
    return ""


def _extract_atom_link(elem: ET.Element) -> str:
    """Extract href or text link from RSS <link> or Atom <link href='...'>."""
    for child in elem:
        if _strip_ns(child.tag).lower() == "link":
            href = child.attrib.get("href")
            if href and href.strip():
                return href.strip()
            if child.text and child.text.strip():
                return child.text.strip()
    return ""


def parse_rss_xml(xml_text: str, source_key: str, source_label: str) -> list[dict]:
    """Parse RSS 2.0 or Atom XML string into normalized release item dicts."""
    if not xml_text or not xml_text.strip():
        return []
    try:
        root = ET.fromstring(xml_text.strip())
    except ET.ParseError:
        return []

    raw_items = [el for el in root.iter() if _strip_ns(el.tag).lower() in ("item", "entry")]
    parsed = []
    for el in raw_items:
        title = _clean_html_text(_child_text(el, ("title",)), max_len=280)
        if not title:
            continue
        summary = _clean_html_text(
            _child_text(el, ("description", "summary", "content")),
            max_len=800,
        )
        link = _extract_atom_link(el)
        raw_date = _child_text(el, ("pubdate", "updated", "published", "date"))
        dt_utc = _parse_feed_datetime(raw_date)
        dt_ny = dt_utc.astimezone(get_ny_timezone(dt_utc))
        dt_bkk = dt_utc.astimezone(BKK_TZ)

        raw_guid = _child_text(el, ("guid", "id"))
        uid_seed = raw_guid or link or f"{source_key}|{title}|{dt_utc.isoformat()}"
        item_id = f"rss_{hashlib.sha1(uid_seed.encode('utf-8')).hexdigest()[:16]}"

        parsed.append({
            "id": item_id,
            "source_key": source_key,
            "source_label": source_label,
            "title": title,
            "summary": summary,
            "link": link,
            "timestamp_utc": dt_utc.timestamp(),
            "date_utc": dt_utc.isoformat(),
            "date_bkk": f"{dt_bkk.strftime('%Y-%m-%d %H:%M')} น. (ไทย)",
            "date_ny": dt_ny.strftime("%Y-%m-%d %I:%M %p %Z"),
        })

    return parsed


def is_market_moving_release(item: dict) -> bool:
    """Filter official RSS items down to FOMC / Fed Chair / Tier-1 BLS & BEA macro releases."""
    if not isinstance(item, dict):
        return False
    if item.get("source_key") == "fed_monetary":
        return True
    blob = f"{item.get('title', '')} {item.get('summary', '')}".lower()
    return any(kw in blob for kw in _MARKET_MOVING_KEYWORDS)


def score_macro_tone(title: str, summary: str = "") -> dict:
    """Deterministically score Hawkish vs Dovish tone shifts from official text."""
    text = f"{title or ''} {summary or ''}".lower()
    hawkish_hits = []
    dovish_hits = []
    hawk_weight = 0
    dove_weight = 0

    for phrase, weight in _HAWKISH_PHRASES:
        if phrase in text:
            hawkish_hits.append(phrase)
            hawk_weight += weight

    for phrase, weight in _DOVISH_PHRASES:
        if phrase in text:
            dovish_hits.append(phrase)
            dove_weight += weight

    score = hawk_weight - dove_weight
    if score >= 2:
        tone = "HAWKISH"
    elif score <= -2:
        tone = "DOVISH"
    else:
        tone = "NEUTRAL"

    abs_score = abs(score)
    confidence = "HIGH" if abs_score >= 4 else ("MEDIUM" if abs_score >= 2 else "LOW")

    if tone == "HAWKISH":
        summary_th = (
            f"โทนถ้อยแถลงเอนเอียงฝั่งตึงตัว (Hawkish, Score {score:+d}) — "
            "กดดัน US2Y/US10Y ดีดตัวและหนุน DXY แข็งค่า สร้างแรงต้าน Valuation ต่อ NQ/ES"
        )
    elif tone == "DOVISH":
        summary_th = (
            f"โทนถ้อยแถลงเอนเอียงฝั่งผ่อนคลาย (Dovish, Score {score:+d}) — "
            "เปิดช่องให้ US2Y/US10Y และ DXY อ่อนตัว หนุนแรงซื้อกลับกลุ่ม Growth/Tech (NQ) และ ES/YM"
        )
    else:
        summary_th = (
            f"โทนถ้อยแถลงเป็นกลาง / ยึดข้อมูลสด (Neutral, Score {score:+d}) — "
            "ตลาดรอตัวเลขเงินเฟ้อและแรงงานรอบถัดไป ระวัง Whipsaw ช่วงตีความ Q&A"
        )

    return {
        "tone": tone,
        "score": score,
        "confidence": confidence,
        "hawkish_hits": hawkish_hits,
        "dovish_hits": dovish_hits,
        "summary_th": summary_th,
    }


def fetch_official_feeds(source_group: str = "all", timeout: int = 8) -> list[dict]:
    """Fetch, parse, deduplicate, and chronologically sort official Fed/BLS/BEA RSS feeds."""
    grp = (source_group or "all").strip().lower()
    selected = []
    for key, cfg in OFFICIAL_FEEDS.items():
        if grp == "all" or grp == key or grp == cfg.get("group"):
            selected.append((key, cfg))

    all_items = []
    seen_ids = set()
    for key, cfg in selected:
        try:
            resp = requests.get(cfg["url"], headers=_FEED_HEADERS, timeout=timeout)
            if resp.status_code != 200:
                continue
            items = parse_rss_xml(resp.text, source_key=key, source_label=cfg["label"])
            for it in items:
                if it["id"] not in seen_ids:
                    seen_ids.add(it["id"])
                    all_items.append(it)
        except Exception:
            continue

    all_items.sort(key=lambda x: x.get("timestamp_utc", 0), reverse=True)
    return all_items


def analyze_official_release(item: dict, use_ai: bool = True) -> dict:
    """Analyze an official Fed/BLS/BEA release item for Hawkish/Dovish tone and optional AI synthesis."""
    tone_info = score_macro_tone(item.get("title", ""), item.get("summary", ""))
    ai_text = synthesize_statement_tone(item, tone_info) if use_ai else None
    return {
        "id": item.get("id", ""),
        "source_key": item.get("source_key", ""),
        "source_label": item.get("source_label", "Official Macro Release"),
        "title": item.get("title", "-"),
        "link": item.get("link", ""),
        "summary": item.get("summary", ""),
        "date_bkk": item.get("date_bkk", "-"),
        "date_ny": item.get("date_ny", "-"),
        "timestamp_utc": item.get("timestamp_utc", 0),
        "tone": tone_info["tone"],
        "score": tone_info["score"],
        "confidence": tone_info["confidence"],
        "hawkish_hits": tone_info["hawkish_hits"],
        "dovish_hits": tone_info["dovish_hits"],
        "summary_th": tone_info["summary_th"],
        "ai_synthesis": ai_text,
    }
