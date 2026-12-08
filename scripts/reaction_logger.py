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
REACTIONS_FILE = PROJECT_ROOT / "data" / "calendar" / "live_reactions.json"


def load_live_reactions(year: str = None) -> list:
    """Load existing verified reactions log for specified year or default live log."""
    year_str = str(year).strip() if year else None
    valid_years = [str(y) for y in range(2015, 2026)]
    if year_str in valid_years:
        target = PROJECT_ROOT / "data" / "calendar" / f"reactions_{year_str}.json"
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


def _compute_stats_from_records(records: list, label: str) -> dict:
    """Compute core reaction statistics for a given list of reaction records."""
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
        pcts = [e.get(key, {}).get(f"{ticker}_pct") for e in events_list if e.get(key, {}).get(f"{ticker}_pct") is not None]
        return round(sum(pcts) / len(pcts), 2) if pcts else 0.0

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
        "records": records,
    }


def get_event_historical_benchmark(
    event_name: str,
    years: list[str] | None = None,
    include_live: bool = True,
) -> dict:
    """Aggregate 2015-2025 + live reaction statistics for a specific macro event type."""
    target_years = years if years is not None else [str(y) for y in range(2015, 2026)]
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

    stats = _compute_stats_from_records(matched_records, f"{event_name} (2015-2025+Live)")
    recent_examples = []
    for r in matched_records[-2:]:
        recent_examples.append({
            "event": r.get("event"),
            "date": str(r.get("date_bkk") or r.get("recorded_at", ""))[:10],
            "actual": r.get("actual"),
            "consensus": r.get("consensus"),
            "verdict": r.get("verdict"),
            "nq_t5": r.get("shock_t5", {}).get("nq_pts"),
            "nq_t60": r.get("settled_t60", {}).get("nq_pts"),
        })

    return {
        "matched_key": matched_key,
        "sample_count": stats.get("total_events", 0),
        "hot_count": stats.get("hot_count", 0),
        "cool_count": stats.get("cool_count", 0),
        "inline_count": stats.get("inline_count", 0),
        "hot_avg_nq_t5_pts": stats.get("hot_avg_nq_t5_pts", 0.0),
        "hot_avg_nq_t60_pts": stats.get("hot_avg_nq_t60_pts", 0.0),
        "cool_avg_nq_t5_pts": stats.get("cool_avg_nq_t5_pts", 0.0),
        "cool_avg_nq_t60_pts": stats.get("cool_avg_nq_t60_pts", 0.0),
        "whipsaw_rate": stats.get("whipsaw_rate", 0.0),
        "alignment_rate": stats.get("macro_alignment_rate", 0.0),
        "recent_examples": recent_examples,
    }


def format_benchmark_summary(benchmark: dict, compact: bool = False) -> str:
    """Format 11-year historical benchmark into concise Thai text for CLI/Markdown/Discord."""
    if not benchmark or benchmark.get("sample_count", 0) == 0:
        return "ยังไม่มีสถิติย้อนหลังเฉพาะหมวดข่าวนี้ในฐานข้อมูล (2015-2025)"

    n = benchmark["sample_count"]
    hot_line = (
        f"🔴 **กรณี Hot ({benchmark['hot_count']} รอบ):** NQ T+5m เฉลี่ย `{benchmark['hot_avg_nq_t5_pts']:+} pts` "
        f"(T+60m `{benchmark['hot_avg_nq_t60_pts']:+} pts`)"
        if benchmark.get("hot_count", 0) > 0
        else "🔴 **กรณี Hot:** ยังไม่มีข้อมูล"
    )
    cool_line = (
        f"🟢 **กรณี Cool ({benchmark['cool_count']} รอบ):** NQ T+5m เฉลี่ย `{benchmark['cool_avg_nq_t5_pts']:+} pts` "
        f"(T+60m `{benchmark['cool_avg_nq_t60_pts']:+} pts`)"
        if benchmark.get("cool_count", 0) > 0
        else "🟢 **กรณี Cool:** ยังไม่มีข้อมูล"
    )
    meta_line = (
        f"**Whipsaw Rate:** `{benchmark['whipsaw_rate']}%` | "
        f"**ตรงโมเดล T+60m:** `{benchmark['alignment_rate']}%` (จาก {n} รอบเด่นปี 2015-2025+Live)"
    )

    lines = [meta_line, hot_line, cool_line]
    if not compact and benchmark.get("recent_examples"):
        ex_parts = []
        for ex in benchmark["recent_examples"]:
            t5 = f"{ex['nq_t5']:+}p" if ex.get("nq_t5") is not None else "-"
            t60 = f"{ex['nq_t60']:+}p" if ex.get("nq_t60") is not None else "-"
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
    "2025": "Pure Macro Fundamental Equilibrium & Rate Cutting Cycle"
}


def compute_reaction_statistics(year: str = None, event_filter: str = None) -> dict:
    """
    Calculate statistical distributions from verified reactions:
    - Average Shock (NQ/ES points on Hot vs Cool)
    - Whipsaw rate
    - Macro Model Alignment rate
    """
    year_str = str(year).strip().lower() if year else "2024"
    if year_str in ("all", "2015-2019", "2020-2025"):
        if year_str == "2015-2019":
            years = ["2015", "2016", "2017", "2018", "2019"]
            title = "MACRO REGIME REACTION COMPARISON (2015 - 2019)"
        elif year_str == "2020-2025":
            years = ["2020", "2021", "2022", "2023", "2024", "2025"]
            title = "MACRO REGIME REACTION COMPARISON (2020 - 2025)"
        else:
            years = [str(y) for y in range(2015, 2026)]
            title = "FULL QUANTITATIVE MACRO REGIME REACTION COMPARISON (2015 - 2025)"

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
    print(f"   • T+5m Initial Shock: NQ เฉลี่ย {stats['hot_avg_nq_t5_pts']:+} จุด ({stats['hot_avg_nq_t5_pct']:+}%)")
    print(f"   • T+60m Settled Move: NQ เฉลี่ย {stats['hot_avg_nq_t60_pts']:+} จุด")
    
    print(f"\n🟢 กรณีตัวเลข COOL / DOVISH ({stats['cool_count']} ครั้ง):")
    print(f"   • T+5m Initial Shock: NQ เฉลี่ย {stats['cool_avg_nq_t5_pts']:+} จุด ({stats['cool_avg_nq_t5_pct']:+}%)")
    print(f"   • T+60m Settled Move: NQ เฉลี่ย {stats['cool_avg_nq_t60_pts']:+} จุด")
    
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
