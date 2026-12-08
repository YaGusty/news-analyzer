"""
Quantitative Event Reaction Engine & Live Forward Tracker for News Analyzer
Tracks, logs, and analyzes verifiable market price movements following US Red Folder News:
- T-1m: Baseline Anchor Price
- T+5m: Initial Liquidity Shock (Spike / Move)
- T+15m: Absorption & Whipsaw Test (Reversal check)
- T+60m: Settled Macro Direction Alignment

Stores verifiable out-of-sample events in data/calendar/live_reactions.json.
"""

import sys
import os
import json
import re
import uuid
from pathlib import Path
from datetime import datetime, timezone

try:
    from scripts.storage_utils import atomic_write_json
except ImportError:
    from storage_utils import atomic_write_json

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_CALENDAR_DIR = PROJECT_ROOT / "data" / "calendar"
REACTIONS_FILE = DATA_CALENDAR_DIR / "live_reactions.json"


def get_available_reaction_years() -> list[str]:
    """Discover all available yearly reaction dataset files dynamically (e.g., 2015..2026+)."""
    if not DATA_CALENDAR_DIR.exists():
        return [str(y) for y in range(2015, 2026)]
    years = []
    for p in DATA_CALENDAR_DIR.glob("reactions_*.json"):
        m = re.match(r"^reactions_(\d{4})\.json$", p.name)
        if m:
            years.append(m.group(1))
    years.sort()
    return years or [str(y) for y in range(2015, 2026)]


def load_live_reactions(year: str = None) -> list:
    """Load existing verified reactions log for specified year or default live log."""
    year_str = str(year).strip() if year else None
    if year_str and re.match(r"^\d{4}$", year_str):
        candidate = DATA_CALENDAR_DIR / f"reactions_{year_str}.json"
        if candidate.exists():
            target = candidate
        else:
            return []
    else:
        target = REACTIONS_FILE

    if target.exists():
        try:
            with open(target, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[!] Warning: Unable to parse {target}: {e}")
            return []
    return []


def save_live_reactions(records: list):
    """Save records to live reactions log atomically."""
    atomic_write_json(REACTIONS_FILE, records)


def record_reaction_event(
    event_name: str,
    actual: str,
    consensus: str,
    previous: str,
    verdict: str,
    baseline: dict,
    shock_t5: dict = None,
    absorption_t15: dict = None,
    settled_t60: dict = None,
    notes: str = "",
    date_bkk: str = None,
    date_ny: str = None,
    event_id: str = None,
) -> dict:
    """
    Record or update a verified live event reaction.
    """
    records = load_live_reactions()
    now_utc = datetime.now(timezone.utc).isoformat()
    
    # Calculate point and percent changes if t5 / t15 / t60 provided
    def calculate_deltas(target_snap: dict, base_snap: dict) -> dict:
        if not target_snap or not base_snap:
            return {}
        result = dict(target_snap)
        for ticker in ["NQ", "ES", "YM", "US10Y", "US2Y", "DXY"]:
            p_base = base_snap.get(ticker)
            p_tgt = target_snap.get(ticker)
            if p_base is not None and p_tgt is not None and p_base != 0:
                diff = round(p_tgt - p_base, 2)
                pct = round((diff / p_base) * 100, 2)
                result[f"{ticker.lower()}_pts"] = diff
                result[f"{ticker.lower()}_pct"] = pct
        return result

    t5_calc = calculate_deltas(shock_t5, baseline)
    t15_calc = calculate_deltas(absorption_t15, baseline)
    t60_calc = calculate_deltas(settled_t60, baseline)

    # Check for whipsaw (if T5 was positive but T15 reversed to negative, or vice versa)
    whipsaw_detected = False
    nq_t5 = t5_calc.get("nq_pts")
    nq_t15 = t15_calc.get("nq_pts")
    if nq_t5 is not None and nq_t15 is not None:
        if (nq_t5 > 30 and nq_t15 < -20) or (nq_t5 < -30 and nq_t15 > 20):
            whipsaw_detected = True

    # Check macro model alignment using explicit None fallback (handles 0.0 safely)
    # Hawkish/Hot/Growth_Scare -> NQ negative; Dovish/Cool -> NQ positive
    macro_aligned = None
    nq_final = t60_calc.get("nq_pts")
    if nq_final is None:
        nq_final = nq_t15
    if nq_final is None:
        nq_final = nq_t5

    if nq_final is not None:
        if verdict in ("HAWKISH", "HOT", "GROWTH_SCARE") and nq_final < 0:
            macro_aligned = True
        elif verdict in ("DOVISH", "COOL") and nq_final > 0:
            macro_aligned = True
        elif verdict in ("IN-LINE", "NEUTRAL") and abs(nq_final) < 60:
            macro_aligned = True
        else:
            macro_aligned = False

    now_dt = datetime.now(timezone.utc)
    clean_suffix = re.sub(r"[^A-Za-z0-9_-]", "", str(event_id))[-16:] if event_id else ""
    rand_suffix = uuid.uuid4().hex[:6]
    id_suffix = f"{clean_suffix}_{rand_suffix[:4]}" if clean_suffix else rand_suffix
    record_id = f"REACT_{now_dt.strftime('%Y%m%d_%H%M%S_%f')}_{id_suffix}"
    
    entry = {
        "id": record_id,
        "event_id": event_id,
        "event": event_name,
        "recorded_at": now_utc,
        "date_bkk": date_bkk,
        "date_ny": date_ny,
        "consensus": consensus,
        "actual": actual,
        "previous": previous,
        "verdict": verdict,
        "baseline": baseline,
        "shock_t5": t5_calc,
        "absorption_t15": t15_calc,
        "settled_t60": t60_calc,
        "whipsaw_detected": whipsaw_detected,
        "macro_model_aligned": macro_aligned,
        "notes": notes
    }
    
    records.append(entry)
    save_live_reactions(records)
    return entry


EVENT_BENCHMARK_ALIASES = {
    "core cpi": ["core cpi", "cpi", "consumer price"],
    "cpi": ["cpi", "consumer price"],
    "core pce": ["core pce", "pce"],
    "pce": ["pce", "personal consumption"],
    "ppi": ["ppi", "producer price"],
    "nonfarm": ["non-farm", "nonfarm", "nfp", "payroll"],
    "unemployment": ["unemployment", "jobless claims"],
    "jobless claims": ["jobless claims", "unemployment"],
    "fomc": ["fomc", "fed", "powell", "warsh", "fed chair", "jackson hole", "rate cut", "rate hike"],
    "retail sales": ["retail sales"],
    "gdp": ["gdp"],
    "ism": ["ism", "pmi"],
    "jolts": ["jolts"],
    "adp": ["adp"],
}


def _match_benchmark_group(event_name: str) -> tuple[str | None, list[str]]:
    """Return canonical benchmark key and alias substrings for an event name."""
    lower = (event_name or "").strip().lower()
    if not lower:
        return None, []
    sorted_keys = sorted(EVENT_BENCHMARK_ALIASES.keys(), key=len, reverse=True)
    for key in sorted_keys:
        if key in lower:
            return key, EVENT_BENCHMARK_ALIASES[key]
    for key in sorted_keys:
        aliases = EVENT_BENCHMARK_ALIASES[key]
        if any(alias in lower for alias in aliases):
            return key, aliases
    return lower, [lower]


def _filter_records_by_event(records: list, event_filter: str) -> tuple[str | None, list]:
    """Filter reaction records by canonical event alias or substring."""
    if not event_filter:
        return None, records
    key, aliases = _match_benchmark_group(event_filter)
    matched = []
    for r in records:
        ev_lower = str(r.get("event", "")).lower()
        if any(alias in ev_lower for alias in aliases):
            matched.append(r)
    return key, matched


def _percentile(sorted_vals: list[float], pct: float) -> float:
    """Compute linear-interpolated percentile (0-100) on a non-empty sorted float list."""
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo])


def _summarize_distribution(values: list[float], ndigits: int = 2) -> dict | None:
    """Return count, mean, median, P25, and P75 for a numeric sample list."""
    if not values:
        return None
    s = sorted(float(v) for v in values)
    return {
        "count": len(s),
        "mean": round(sum(s) / len(s), ndigits),
        "median": round(_percentile(s, 50.0), ndigits),
        "p25": round(_percentile(s, 25.0), ndigits),
        "p75": round(_percentile(s, 75.0), ndigits),
    }


def _extract_stage_metric(record: dict, stage_key: str, ticker: str, as_bps: bool = False) -> float | None:
    """Extract % change (or bps change for yields) for a ticker from stage dict or baseline comparison."""
    stage = record.get(stage_key) or {}
    base = record.get("baseline") or {}
    if not isinstance(stage, dict):
        return None
    if as_bps:
        pts = stage.get(f"{ticker.lower()}_pts")
        if pts is not None:
            return round(float(pts) * 100.0, 1)
        b_val = base.get(ticker) if isinstance(base, dict) else None
        s_val = stage.get(ticker)
        if b_val is not None and s_val is not None:
            return round((float(s_val) - float(b_val)) * 100.0, 1)
        return None

    pct_val = stage.get(f"{ticker.lower()}_pct")
    if pct_val is not None:
        return round(float(pct_val), 2)
    b_val = base.get(ticker) if isinstance(base, dict) else None
    s_val = stage.get(ticker)
    if b_val is not None and s_val is not None and float(b_val) != 0.0:
        return round(((float(s_val) - float(b_val)) / float(b_val)) * 100.0, 2)
    return None


def _compute_stats_from_records(records: list, label: str) -> dict:
    """Compute core reaction statistics (pts, % median/IQR, multi-asset medians) for reaction records."""
    if not records:
        return {
            "year": label,
            "total_events": 0,
            "message": f"ยังไม่มีข้อมูลบันทึกราคาจริงสำหรับ {label}",
        }

    total = len(records)
    hot_events = [r for r in records if r.get("verdict") in ("HAWKISH", "HOT", "GROWTH_SCARE")]
    cool_events = [r for r in records if r.get("verdict") in ("DOVISH", "COOL")]
    inline_events = [r for r in records if r.get("verdict") in ("IN-LINE", "NEUTRAL")]

    whipsaws = sum(1 for r in records if r.get("whipsaw_detected"))
    aligned = sum(1 for r in records if r.get("macro_model_aligned") is True)

    def avg_nq(events_list, key="shock_t5"):
        pts = [e.get(key, {}).get("nq_pts") for e in events_list if e.get(key, {}).get("nq_pts") is not None]
        return round(sum(pts) / len(pts), 1) if pts else 0.0

    def avg_pct(events_list, ticker="nq", key="shock_t5"):
        vals = [
            v for v in (_extract_stage_metric(e, key, ticker.upper(), as_bps=False) for e in events_list)
            if v is not None
        ]
        return round(sum(vals) / len(vals), 2) if vals else 0.0

    def dist_pct(events_list, ticker="NQ", key="shock_t5", as_bps=False):
        nd = 1 if as_bps else 2
        vals = [
            v for v in (_extract_stage_metric(e, key, ticker, as_bps=as_bps) for e in events_list)
            if v is not None
        ]
        return _summarize_distribution(vals, ndigits=nd)

    def multi_medians(events_list, key="settled_t60"):
        out = {}
        for field, tkr, is_bps in (
            ("es_pct", "ES", False),
            ("ym_pct", "YM", False),
            ("us10y_bps", "US10Y", True),
            ("dxy_pct", "DXY", False),
        ):
            d = dist_pct(events_list, tkr, key, as_bps=is_bps)
            out[field] = d["median"] if d else None
        return out

    return {
        "year": label,
        "total_events": total,
        "hot_count": len(hot_events),
        "cool_count": len(cool_events),
        "inline_count": len(inline_events),
        "whipsaw_count": whipsaws,
        "whipsaw_rate": round((whipsaws / total) * 100, 1),
        "macro_alignment_rate": round((aligned / total) * 100, 1),
        "hot_avg_nq_t5_pts": avg_nq(hot_events, "shock_t5"),
        "hot_avg_nq_t5_pct": avg_pct(hot_events, "nq", "shock_t5"),
        "hot_avg_nq_t60_pts": avg_nq(hot_events, "settled_t60"),
        "cool_avg_nq_t5_pts": avg_nq(cool_events, "shock_t5"),
        "cool_avg_nq_t5_pct": avg_pct(cool_events, "nq", "shock_t5"),
        "cool_avg_nq_t60_pts": avg_nq(cool_events, "settled_t60"),
        "hot_nq_t5_dist": dist_pct(hot_events, "NQ", "shock_t5"),
        "hot_nq_t60_dist": dist_pct(hot_events, "NQ", "settled_t60"),
        "cool_nq_t5_dist": dist_pct(cool_events, "NQ", "shock_t5"),
        "cool_nq_t60_dist": dist_pct(cool_events, "NQ", "settled_t60"),
        "hot_multi_t5": multi_medians(hot_events, "shock_t5"),
        "hot_multi_t60": multi_medians(hot_events, "settled_t60"),
        "cool_multi_t5": multi_medians(cool_events, "shock_t5"),
        "cool_multi_t60": multi_medians(cool_events, "settled_t60"),
        "records": records,
    }


def get_event_historical_benchmark(
    event_name: str,
    years: list[str] | None = None,
    include_live: bool = True,
) -> dict:
    """Aggregate all available yearly + live reaction statistics for a specific macro event type."""
    target_years = years if years is not None else get_available_reaction_years()
    year_span = f"{target_years[0]}-{target_years[-1]}" if target_years else "Live"
    all_records = []
    seen_ids = set()

    for yr in target_years:
        for r in load_live_reactions(yr):
            rid = r.get("id") or f"{r.get('event')}_{r.get('recorded_at')}"
            if rid not in seen_ids:
                seen_ids.add(rid)
                all_records.append(r)

    if include_live:
        for r in load_live_reactions("live"):
            rid = r.get("id") or f"{r.get('event')}_{r.get('recorded_at')}"
            if rid not in seen_ids:
                seen_ids.add(rid)
                all_records.append(r)

    matched_key, matched_records = _filter_records_by_event(all_records, event_name)
    matched_records.sort(key=lambda x: str(x.get("recorded_at", "")))

    stats = _compute_stats_from_records(matched_records, f"{event_name} ({year_span}+Live)")
    recent_examples = []
    for r in matched_records[-2:]:
        recent_examples.append({
            "event": r.get("event"),
            "date": str(r.get("date_bkk") or r.get("recorded_at", ""))[:10],
            "actual": r.get("actual"),
            "consensus": r.get("consensus"),
            "verdict": r.get("verdict"),
            "nq_t5": r.get("shock_t5", {}).get("nq_pts"),
            "nq_t5_pct": _extract_stage_metric(r, "shock_t5", "NQ"),
            "nq_t60": r.get("settled_t60", {}).get("nq_pts"),
            "nq_t60_pct": _extract_stage_metric(r, "settled_t60", "NQ"),
        })

    return {
        "matched_key": matched_key,
        "year_span": year_span,
        "sample_count": stats.get("total_events", 0),
        "hot_count": stats.get("hot_count", 0),
        "cool_count": stats.get("cool_count", 0),
        "inline_count": stats.get("inline_count", 0),
        "hot_avg_nq_t5_pts": stats.get("hot_avg_nq_t5_pts", 0.0),
        "hot_avg_nq_t60_pts": stats.get("hot_avg_nq_t60_pts", 0.0),
        "cool_avg_nq_t5_pts": stats.get("cool_avg_nq_t5_pts", 0.0),
        "cool_avg_nq_t60_pts": stats.get("cool_avg_nq_t60_pts", 0.0),
        "hot_nq_t5_dist": stats.get("hot_nq_t5_dist"),
        "hot_nq_t60_dist": stats.get("hot_nq_t60_dist"),
        "cool_nq_t5_dist": stats.get("cool_nq_t5_dist"),
        "cool_nq_t60_dist": stats.get("cool_nq_t60_dist"),
        "hot_multi_t60": stats.get("hot_multi_t60", {}),
        "cool_multi_t60": stats.get("cool_multi_t60", {}),
        "whipsaw_rate": stats.get("whipsaw_rate", 0.0),
        "alignment_rate": stats.get("macro_alignment_rate", 0.0),
        "recent_examples": recent_examples,
    }


def _fmt_multi_asset_line(multi: dict) -> str:
    """Format compact multi-asset T+60m median string (ES, YM, US10Y, DXY)."""
    if not isinstance(multi, dict):
        return ""
    parts = []
    if multi.get("es_pct") is not None:
        parts.append(f"ES `{multi['es_pct']:+.2f}%`")
    if multi.get("ym_pct") is not None:
        parts.append(f"YM `{multi['ym_pct']:+.2f}%`")
    if multi.get("us10y_bps") is not None:
        parts.append(f"US10Y `{multi['us10y_bps']:+.1f}bp`")
    if multi.get("dxy_pct") is not None:
        parts.append(f"DXY `{multi['dxy_pct']:+.2f}%`")
    return " | ".join(parts)


def format_benchmark_summary(benchmark: dict, compact: bool = False) -> str:
    """Format multi-year historical benchmark (% median/IQR + multi-asset) into concise Thai text."""
    if not benchmark or benchmark.get("sample_count", 0) == 0:
        return "ยังไม่มีสถิติย้อนหลังเฉพาะหมวดข่าวนี้ในฐานข้อมูล (2015-2026+)"

    n = benchmark["sample_count"]
    span = benchmark.get("year_span", "2015-2025")

    def _fmt_side(emoji: str, label: str, count: int, t5_dist: dict | None, t60_dist: dict | None, avg_t5_pts: float, avg_t60_pts: float, multi_t60: dict) -> str:
        if count <= 0:
            return f"{emoji} **{label}:** ยังไม่มีข้อมูล"
        if t5_dist:
            t5_str = f"`{t5_dist['median']:+.2f}%` (IQR `{t5_dist['p25']:+.2f}%`..`{t5_dist['p75']:+.2f}%`)"
        else:
            t5_str = f"`{avg_t5_pts:+} pts`"
        if t60_dist:
            t60_str = f"`{t60_dist['median']:+.2f}%`"
        else:
            t60_str = f"`{avg_t60_pts:+} pts`"
        line = f"{emoji} **{label} ({count} รอบ):** NQ T+5m Median {t5_str} | T+60m `{t60_str}`" if not t60_dist else f"{emoji} **{label} ({count} รอบ):** NQ T+5m Median {t5_str} | T+60m {t60_str}"
        m_str = _fmt_multi_asset_line(multi_t60)
        if m_str:
            line += f"\n  ↳ T+60m Median: {m_str}"
        return line

    hot_line = _fmt_side(
        "🔴", "กรณี Hot", benchmark.get("hot_count", 0),
        benchmark.get("hot_nq_t5_dist"), benchmark.get("hot_nq_t60_dist"),
        benchmark.get("hot_avg_nq_t5_pts", 0.0), benchmark.get("hot_avg_nq_t60_pts", 0.0),
        benchmark.get("hot_multi_t60", {}),
    )
    cool_line = _fmt_side(
        "🟢", "กรณี Cool", benchmark.get("cool_count", 0),
        benchmark.get("cool_nq_t5_dist"), benchmark.get("cool_nq_t60_dist"),
        benchmark.get("cool_avg_nq_t5_pts", 0.0), benchmark.get("cool_avg_nq_t60_pts", 0.0),
        benchmark.get("cool_multi_t60", {}),
    )
    meta_line = (
        f"**Whipsaw Rate:** `{benchmark['whipsaw_rate']}%` | "
        f"**ตรงโมเดล T+60m:** `{benchmark['alignment_rate']}%` (จาก {n} รอบเด่นปี {span}+Live)"
    )

    lines = [meta_line, hot_line, cool_line]
    if not compact and benchmark.get("recent_examples"):
        ex_parts = []
        for ex in benchmark["recent_examples"]:
            t5 = f"{ex['nq_t5_pct']:+.2f}%" if ex.get("nq_t5_pct") is not None else (f"{ex['nq_t5']:+}p" if ex.get("nq_t5") is not None else "-")
            t60 = f"{ex['nq_t60_pct']:+.2f}%" if ex.get("nq_t60_pct") is not None else (f"{ex['nq_t60']:+}p" if ex.get("nq_t60") is not None else "-")
            ex_parts.append(f"{ex['date']} `{ex['actual']}/{ex['consensus']}` → NQ T+5m `{t5}`, T+60m `{t60}`")
        lines.append("**ตัวอย่างล่าสุด:** " + " | ".join(ex_parts))
    return "\n".join(lines)


YEAR_THEMES = {
    "2015": "Liftoff / Zero-Lower-Bound Exit & Global Growth Fears",
    "2016": "Brexit Shock, Trump Election & The Reflation Trade",
    "2017": "Synchronized Global Growth & Low-Vol Goldilocks",
    "2018": "Trade War 1.0 & 'Long Way from Neutral' / Q4 Bear Market",
    "2019": "The Powell Pivot & 3 Mid-Cycle Insurance Rate Cuts",
    "2020": "COVID-19 Black Swan Shock, Emergency Zero Rates & Infinite QE",
    "2021": "Post-Vaccine Reopening Euphoria & The 'Transitory' Inflation Debate",
    "2022": "40-Year Inflation Peak (9.1%), Aggressive 75 bps Mega-Hikes & Tech Bear Market",
    "2023": "Regional Bank Crisis (SVB) & The AI Megatrend Kickoff (Nvidia Mania)",
    "2024": "The Great Rate Cut Debate (Sticky Q1 -> Disinflation -> 50bps Jumbo Cut)",
    "2025": "Pure Macro Fundamental Equilibrium & Rate Cutting Cycle",
    "2026": "Re-Tightening, Sticky Inflation & AI CapEx Regime"
}


def compute_reaction_statistics(year: str = None, event_filter: str = None) -> dict:
    """
    Calculate statistical distributions from verified reactions:
    - Percentage Median / IQR & Average Shock across NQ, ES, YM, US10Y, DXY
    - Whipsaw rate
    - Macro Model Alignment rate
    """
    year_str = str(year).strip().lower() if year else "2024"
    avail_years = get_available_reaction_years()
    if year_str in ("all", "2015-2019", "2020-2025", "2020-2026"):
        if year_str == "2015-2019":
            years = ["2015", "2016", "2017", "2018", "2019"]
            title = "MACRO REGIME REACTION COMPARISON (2015 - 2019)"
        elif year_str == "2020-2025":
            years = ["2020", "2021", "2022", "2023", "2024", "2025"]
            title = "MACRO REGIME REACTION COMPARISON (2020 - 2025)"
        elif year_str == "2020-2026":
            years = [y for y in avail_years if int(y) >= 2020] or ["2020", "2021", "2022", "2023", "2024", "2025"]
            title = f"MACRO REGIME REACTION COMPARISON ({years[0]} - {years[-1]})"
        else:
            years = avail_years
            span_lbl = f"{years[0]} - {years[-1]}" if years else "2015 - 2025"
            title = f"FULL QUANTITATIVE MACRO REGIME REACTION COMPARISON ({span_lbl})"

        if event_filter:
            combined = []
            for y in years:
                combined.extend(load_live_reactions(y))
            if year_str == "all":
                combined.extend(load_live_reactions("live"))
            _, filtered = _filter_records_by_event(combined, event_filter)
            filtered.sort(key=lambda x: str(x.get("recorded_at", "")))
            return _compute_stats_from_records(filtered, f"{event_filter.upper()} ({year_str})")

        results = {}
        for y in years:
            results[y] = compute_reaction_statistics(year=y)
        return {"mode": "comparison", "title": title, "years_list": years, "years": results}

    records = load_live_reactions(year_str)
    year_label = str(year).strip() if year else "Live Forward Tracker"
    if event_filter:
        _, records = _filter_records_by_event(records, event_filter)
        year_label = f"{event_filter.upper()} ({year_label})"
    return _compute_stats_from_records(records, year_label)


def print_multi_year_reaction_comparison(all_results: dict):
    """Render comparison scorecard across specified years."""
    years = all_results.get("years_list", ["2020", "2021", "2022", "2023", "2024", "2025"])
    title = all_results.get("title", "QUANTITATIVE MACRO REGIME REACTION COMPARISON")
    
    col_width = 18
    header_line = f"{'มิติการประเมิน':<32}"
    for yr in years:
        short_theme = yr
        if yr == "2015": short_theme = "2015 (Liftoff)"
        elif yr == "2016": short_theme = "2016 (Brexit/DJT)"
        elif yr == "2017": short_theme = "2017 (Goldilocks)"
        elif yr == "2018": short_theme = "2018 (TradeWar)"
        elif yr == "2019": short_theme = "2019 (Pivot/Cuts)"
        elif yr == "2020": short_theme = "2020 (COVID)"
        elif yr == "2021": short_theme = "2021 (Transitory)"
        elif yr == "2022": short_theme = "2022 (75bps Hike)"
        elif yr == "2023": short_theme = "2023 (AI Boom)"
        elif yr == "2024": short_theme = "2024 (Rate Cuts)"
        elif yr == "2025": short_theme = "2025 (Soft Land)"
        elif yr == "2026": short_theme = "2026 (Re-Hike)"
        header_line += f" | {short_theme:<{col_width}}"
        
    sep_len = len(header_line)
    print("\n" + "=" * sep_len)
    print(f"🌐 {title}")
    print("=" * sep_len)
    print(header_line)
    print("-" * sep_len)
    
    y = all_results["years"]
    
    # 1. Total events
    row_events = f"{'จำนวนเหตุการณ์ที่ทดสอบ':<32}"
    for yr in years:
        tot = y[yr]['total_events']
        row_events += f" | {f'{tot} รอบ':<{col_width}}"
    print(row_events)
    
    # 2. Alignment
    row_align = f"{'1️⃣ ทิศทางตรงโมเดล (T+60m)':<32}"
    for yr in years:
        rate = y[yr]['macro_alignment_rate']
        tot = y[yr]['total_events']
        count = int(round(rate * tot / 100))
        val_str = f"{rate}% ({count}/{tot})"
        row_align += f" | {val_str:<{col_width}}"
    print(row_align)
    
    # 3. Whipsaw
    row_whip = f"{'2️⃣ อัตราเกิด Whipsaw (T+5 vs T+15)':<32}"
    for yr in years:
        rate = y[yr]['whipsaw_rate']
        cnt = y[yr]['whipsaw_count']
        tot = y[yr]['total_events']
        val_str = f"{rate}% ({cnt}/{tot})"
        row_whip += f" | {val_str:<{col_width}}"
    print(row_whip)
    
    # 4. Shock Hot
    row_hot = f"{'3️⃣ แรงกระชาก Hot (NQ T+5m)':<32}"
    for yr in years:
        pts = y[yr]['hot_avg_nq_t5_pts']
        pct = y[yr]['hot_avg_nq_t5_pct']
        val_str = f"{pts:+}p ({pct:+}%)" if y[yr]['hot_count'] > 0 else "-"
        row_hot += f" | {val_str:<{col_width}}"
    print(row_hot)
    
    # 5. Shock Cool
    row_cool = f"{'4️⃣ แรงกระชาก Cool (NQ T+5m)':<32}"
    for yr in years:
        pts = y[yr]['cool_avg_nq_t5_pts']
        pct = y[yr]['cool_avg_nq_t5_pct']
        val_str = f"{pts:+}p ({pct:+}%)" if y[yr]['cool_count'] > 0 else "-"
        row_cool += f" | {val_str:<{col_width}}"
    print(row_cool)
    
    print("=" * sep_len)
    print("\n💡 วิวัฒนาการของสภาวะตลาด (Macro Paradigm Evolution):")
    for y_idx in years:
        print(f"• ปี {y_idx}: {YEAR_THEMES.get(y_idx)}")
    print("=" * sep_len)


def print_reaction_report(stats: dict):
    """Print readable CLI statistical report for reactions."""
    if stats.get("mode") == "comparison":
        print_multi_year_reaction_comparison(stats)
        return

    year_label = stats.get("year", "Live Forward Tracker")
    print("\n" + "=" * 90)
    print(f"📈 QUANTITATIVE MACRO EVENT REACTION BACKTEST: {year_label}")
    if year_label in YEAR_THEMES:
        print(f"ธีมเศรษฐกิจ: {YEAR_THEMES[year_label]}")
    print("=" * 90)
    
    if stats.get("total_events", 0) == 0:
        print(f"ยังไม่มีประวัติการบันทึก Reaction สำหรับ {year_label}")
        print("=" * 90)
        return

    print(f"จำนวนเหตุการณ์สำคัญที่ทดสอบ: {stats['total_events']} รอบ")
    print(f"• อัตราทิศทางวิ่งตรงตาม Macro Model (T+60m): {stats['macro_alignment_rate']}%")
    print(f"• อัตราเกิด Whipsaw (กระชากสลับฝั่ง T+5 vs T+15): {stats['whipsaw_rate']}% ({stats['whipsaw_count']}/{stats['total_events']} ครั้ง)")
    print("-" * 90)
    
    print(f"🔴 กรณีตัวเลข HOT / HAWKISH ({stats['hot_count']} ครั้ง):")
    hot_t5_d = stats.get("hot_nq_t5_dist")
    hot_t60_d = stats.get("hot_nq_t60_dist")
    if hot_t5_d:
        print(f"   • T+5m  NQ Median: {hot_t5_d['median']:+.2f}% (IQR {hot_t5_d['p25']:+.2f}%..{hot_t5_d['p75']:+.2f}% | เฉลี่ย {stats['hot_avg_nq_t5_pts']:+} pts)")
    else:
        print(f"   • T+5m  Initial Shock: NQ เฉลี่ย {stats['hot_avg_nq_t5_pts']:+} จุด ({stats['hot_avg_nq_t5_pct']:+}%)")
    if hot_t60_d:
        print(f"   • T+60m NQ Median: {hot_t60_d['median']:+.2f}% (IQR {hot_t60_d['p25']:+.2f}%..{hot_t60_d['p75']:+.2f}% | เฉลี่ย {stats['hot_avg_nq_t60_pts']:+} pts)")
    else:
        print(f"   • T+60m Settled Move: NQ เฉลี่ย {stats['hot_avg_nq_t60_pts']:+} จุด")
    hot_m = _fmt_multi_asset_line(stats.get("hot_multi_t60", {}))
    if hot_m:
        print(f"   • Multi-Asset T+60m Median: {hot_m}")
    
    print(f"\n🟢 กรณีตัวเลข COOL / DOVISH ({stats['cool_count']} ครั้ง):")
    cool_t5_d = stats.get("cool_nq_t5_dist")
    cool_t60_d = stats.get("cool_nq_t60_dist")
    if cool_t5_d:
        print(f"   • T+5m  NQ Median: {cool_t5_d['median']:+.2f}% (IQR {cool_t5_d['p25']:+.2f}%..{cool_t5_d['p75']:+.2f}% | เฉลี่ย {stats['cool_avg_nq_t5_pts']:+} pts)")
    else:
        print(f"   • T+5m  Initial Shock: NQ เฉลี่ย {stats['cool_avg_nq_t5_pts']:+} จุด ({stats['cool_avg_nq_t5_pct']:+}%)")
    if cool_t60_d:
        print(f"   • T+60m NQ Median: {cool_t60_d['median']:+.2f}% (IQR {cool_t60_d['p25']:+.2f}%..{cool_t60_d['p75']:+.2f}% | เฉลี่ย {stats['cool_avg_nq_t60_pts']:+} pts)")
    else:
        print(f"   • T+60m Settled Move: NQ เฉลี่ย {stats['cool_avg_nq_t60_pts']:+} จุด")
    cool_m = _fmt_multi_asset_line(stats.get("cool_multi_t60", {}))
    if cool_m:
        print(f"   • Multi-Asset T+60m Median: {cool_m}")
    
    print("-" * 90)
    print("📋 บันทึกรายละเอียดการเคลื่อนไหวราคาจริง (Real Price Reaction Logs):")
    print(f"{'วันที่ (ไทย)':<17} | {'ข่าว':<26} | {'จริง vs คาด':<13} | {'T+5m':<10} | {'T+15m':<10} | {'T+60m':<10} | {'Whip'}")
    print("-" * 90)
    for r in stats.get("records", []):
        nq_t5 = f"{r.get('shock_t5', {}).get('nq_pts', 0):+} pts" if r.get('shock_t5', {}).get('nq_pts') is not None else "-"
        nq_t15 = f"{r.get('absorption_t15', {}).get('nq_pts', 0):+} pts" if r.get('absorption_t15', {}).get('nq_pts') is not None else "-"
        nq_t60 = f"{r.get('settled_t60', {}).get('nq_pts', 0):+} pts" if r.get('settled_t60', {}).get('nq_pts') is not None else "-"
        whip = "⚡ Whip" if r.get("whipsaw_detected") else "✅ Smooth"
        bkk_date = r.get("date_bkk", r.get("recorded_at", "-"))[:16]
        act_exp = f"{r.get('actual')} / {r.get('consensus')}"[:13]
        evt_title = r.get('event', '-')[:26]
        print(f"{bkk_date:<17} | {evt_title:<26} | {act_exp:<13} | {nq_t5:<10} | {nq_t15:<10} | {nq_t60:<10} | {whip}")
    print("=" * 90)
