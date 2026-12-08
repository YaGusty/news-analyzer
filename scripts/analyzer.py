"""
Macro Economic Analyzer & Scenario Forecasting Engine
Analyzes US Red Folder economic news and models their impact on:
- NAS100 (NQ): Tech growth, valuation multiples, yield sensitivity
- S&P 500 (ES): Broad market, corporate earnings, balance of sectors
- Dow Jones (YM): Cyclicals, industrials, consumer and GDP health
- Intermarket: DXY (US Dollar) and US10Y (10-Year Treasury Yield)
"""

import sys
import os
import json
import argparse
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REPORTS_DIR = PROJECT_ROOT / "data" / "reports"
CONFIG_PATH = PROJECT_ROOT / "config.json"
KNOWLEDGE_DIR = PROJECT_ROOT / "data" / "knowledge"
EVENTS_KB_FILE = KNOWLEDGE_DIR / "events.json"
MACRO_CHAIN_FILE = KNOWLEDGE_DIR / "macro_chain.json"
MEMORY_FILE = PROJECT_ROOT / "data" / "calendar" / "macro_memory.json"

try:
    from scripts.calendar_fetcher import get_calendar_events, BKK_TZ, get_ny_timezone, calculate_deviation, format_event_value, titles_match_strict, detect_previous_revision
    from scripts.market_pulse import get_market_pulse, format_pulse_text, capture_price_snapshot
    from scripts.reaction_logger import get_event_historical_benchmark, format_benchmark_summary
    from scripts.ai_synthesizer import synthesize_forecast_insight, synthesize_flash_insight, synthesize_cluster_insight
    from scripts.discord_notifier import (
        format_forecast_embed,
        format_flash_embed,
        send_discord_payload,
        load_webhook_url
    )
    from scripts.storage_utils import atomic_write_json
except ImportError:
    from calendar_fetcher import get_calendar_events, BKK_TZ, get_ny_timezone, calculate_deviation, format_event_value, titles_match_strict, detect_previous_revision
    from market_pulse import get_market_pulse, format_pulse_text, capture_price_snapshot
    from reaction_logger import get_event_historical_benchmark, format_benchmark_summary
    from ai_synthesizer import synthesize_forecast_insight, synthesize_flash_insight, synthesize_cluster_insight
    from discord_notifier import (
        format_forecast_embed,
        format_flash_embed,
        send_discord_payload,
        load_webhook_url
    )
    from storage_utils import atomic_write_json


def load_knowledge_base() -> tuple[dict, dict]:
    """Load externalized Macro Knowledge Base and Causal Chain Map from data/knowledge/."""
    events_kb = {}
    chain_map = {}
    if EVENTS_KB_FILE.exists():
        try:
            with open(EVENTS_KB_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                events_kb = data
        except Exception:
            pass
    if MACRO_CHAIN_FILE.exists():
        try:
            with open(MACRO_CHAIN_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                chain_map = data
        except Exception:
            pass
    return events_kb, chain_map


EVENT_KNOWLEDGE, MACRO_CHAIN_MAP = load_knowledge_base()


def load_macro_memory() -> list:
    """Load chronologically stored macro events with their actual outcomes."""
    if MEMORY_FILE.exists():
        try:
            with open(MEMORY_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []


def record_macro_memory(entry: dict):
    """Save an event release outcome to memory for future critical thinking."""
    try:
        mem = load_macro_memory()
        evt_name = entry.get("event", "")
        mem = [m for m in mem if m.get("event") != evt_name]
        mem.append(entry)
        mem = mem[-30:]
        atomic_write_json(MEMORY_FILE, mem)
    except Exception:
        pass


def _match_longest_key(title_lower: str, mapping: dict) -> str | None:
    """Find longest matching key in mapping, with common macro aliases (e.g. nfp / non-farm -> nonfarm)."""
    normalized = title_lower.replace("non-farm", "nonfarm")
    if "nfp" in normalized and "nonfarm" not in normalized:
        normalized = f"{normalized} nonfarm"
    for k in sorted(mapping.keys(), key=len, reverse=True):
        if k in normalized:
            return k
    return None


def synthesize_domino_thinking(event_name: str) -> str:
    """Synthesize critical thinking connecting past data memory to this upcoming event."""
    title_lower = event_name.lower()
    mem = load_macro_memory()

    matched_key = _match_longest_key(title_lower, MACRO_CHAIN_MAP)
    chain_cfg = MACRO_CHAIN_MAP.get(matched_key, {})
    depends_on = chain_cfg.get("depends_on", [])
    
    past_evidence = []
    for m in reversed(mem):
        m_evt = m.get("event", "").lower()
        for dep in depends_on:
            if dep in m_evt:
                verdict = m.get("verdict", "")
                actual = m.get("actual", "")
                past_evidence.append(f"• ข้อมูลก่อนหน้า **{m.get('event')}** (`{actual}` - {verdict}): {m.get('domino_forward', '')}")
                break
        if len(past_evidence) >= 2:
            break
            
    points = []
    if past_evidence:
        points.extend(past_evidence)
    if chain_cfg.get("backward_prompt"):
        points.append(f"• **ความเชื่อมโยงต้นน้ำ:** {chain_cfg['backward_prompt']}")
    if chain_cfg.get("forward_prompt"):
        points.append(f"• **เป้าหมายปลายน้ำ:** {chain_cfg['forward_prompt']}")
        
    if not points:
        return "ติดตามความต่อเนื่องของข้อมูลเศรษฐกิจเพื่อประเมินจุดเปลี่ยนของนโยบายการเงิน Fed"
        
    return "\n".join(points)


def match_knowledge_entry(event_title: str) -> dict:
    """Find matching knowledge entry by longest matching keyword."""
    title_lower = event_title.lower()
    matched_key = _match_longest_key(title_lower, EVENT_KNOWLEDGE)
    if matched_key:
        return EVENT_KNOWLEDGE[matched_key]
            
    # Default fallback template
    return {
        "full_name": event_title,
        "category": "Economic Indicator",
        "verdict_mode": "growth_activity",
        "description": f"รายงานตัวเลขเศรษฐกิจสหรัฐฯ: {event_title}",
        "nas100": "ติดตามผลกระทบต่ออัตราดอกเบี้ยและต้นทุนเงินทุนของบริษัทเทคโนโลยี",
        "sp500": "สะท้อนภาพรวมสภาวะเศรษฐกิจมหภาคและความเชื่อมั่นของนักลงทุน",
        "dow": "สะท้อนสุขภาพของภาคธุรกิจและการใช้จ่ายในระบบเศรษฐกิจจริง",
        "intermarket": "จับตาความเคลื่อนไหวของ DXY และ US 10-Year Treasury Yield เป็นเข็มทิศชี้นำ",
        "hot_direction": "หากตัวเลขสูงกว่าคาดมาก อาจหนุนดอลลาร์และสร้างแรงกดดันต่อดัชนีหุ้น",
        "cool_direction": "หากตัวเลขต่ำกว่าคาด อาจลดแรงกดดันด้านดอกเบี้ยและเปิดโอกาสให้ตลาดหุ้นฟื้นตัว",
        "inline_direction": "หากตัวเลขเป็นไปตามคาดการณ์ ตลาดจะเคลื่อนไหวตามเทรนด์และปัจจัยพื้นฐานเดิม"
    }


def format_live_snapshot_text(snapshot: dict) -> str:
    """Format flat live price snapshot into a concise single-block display."""
    if not snapshot:
        return ""
    parts = []
    if snapshot.get("NQ") is not None:
        parts.append(f"NQ `{snapshot['NQ']:,.2f}`")
    if snapshot.get("ES") is not None:
        parts.append(f"ES `{snapshot['ES']:,.2f}`")
    if snapshot.get("YM") is not None:
        parts.append(f"YM `{snapshot['YM']:,.2f}`")
    if snapshot.get("US10Y") is not None:
        parts.append(f"US10Y `{snapshot['US10Y']:.2f}%`")
    if snapshot.get("US2Y") is not None:
        parts.append(f"US2Y `{snapshot['US2Y']:.2f}%`")
    if snapshot.get("DXY") is not None:
        parts.append(f"DXY `{snapshot['DXY']:.2f}`")
    if snapshot.get("VIX") is not None:
        parts.append(f"VIX `{snapshot['VIX']:.2f}`")
    return " | ".join(parts)


def classify_flash_verdict(event_name: str, dev_info: dict, kb: dict) -> tuple[str, str]:
    """
    Classify post-news macro verdict separating Inflation, Labor Claims, and Growth/Activity regimes.
    Detects GROWTH_SCARE when employment/growth collapses severely (Bad News is Bad News).
    """
    delta_str = dev_info.get("delta_str", "-")
    direction = dev_info.get("direction", "UNKNOWN")
    surprise_ratio = float(dev_info.get("surprise_ratio") or 0.0)
    actual_num = dev_info.get("actual_num")
    forecast_num = dev_info.get("forecast_num")

    if direction not in ("BEAT", "MISS"):
        return "IN-LINE", f"🟡 IN-LINE ({delta_str})"

    mode = kb.get("verdict_mode")
    if not mode:
        lower = (event_name or "").lower()
        if "unemployment" in lower or "claims" in lower:
            mode = "labor_claims"
        elif any(k in lower for k in ("cpi", "pce", "ppi", "inflation")):
            mode = "inflation"
        else:
            mode = "growth_activity"

    if mode == "inflation":
        if direction == "BEAT":
            return "HAWKISH", f"🔴 HOT ({delta_str})"
        return "DOVISH", f"🟢 COOL ({delta_str})"

    if mode == "labor_claims":
        if direction == "MISS":
            return "HAWKISH", f"🔴 TIGHT LABOR ({delta_str})"
        # Severe jump in unemployment or jobless claims -> Growth Scare
        is_unemp = "unemployment" in (event_name or "").lower()
        scaled_delta = dev_info.get("scaled_delta") or 0.0
        if (is_unemp and scaled_delta >= 0.2) or surprise_ratio >= 0.12:
            return "GROWTH_SCARE", f"🟠 GROWTH SCARE ({delta_str})"
        return "DOVISH", f"🟢 COOLING LABOR ({delta_str})"

    if mode == "central_bank":
        if direction == "BEAT":
            return "HAWKISH", f"🔴 HAWKISH SURPRISE ({delta_str})"
        return "DOVISH", f"🟢 DOVISH SURPRISE ({delta_str})"

    # growth_activity fallback
    if direction == "BEAT":
        return "HAWKISH", f"🔴 HOT GROWTH ({delta_str})"

    lower = (event_name or "").lower()
    is_ism = "ism" in lower or "pmi" in lower
    severe_contraction = surprise_ratio >= 0.35
    turned_negative = actual_num is not None and forecast_num is not None and forecast_num > 0 and actual_num < 0
    ism_recession = is_ism and actual_num is not None and actual_num < 47.0

    if severe_contraction or turned_negative or ism_recession:
        return "GROWTH_SCARE", f"🟠 GROWTH SCARE ({delta_str})"

    return "DOVISH", f"🟢 SOFT LANDING ({delta_str})"


def _find_matching_calendar_event(event_name: str):
    """Find best matching calendar event, prioritizing Red Folder, UPCOMING, and strict title matches."""
    try:
        events = get_calendar_events(high_only=False)
    except Exception:
        return None
    target = event_name.strip().lower()
    if not target:
        return None

    def score(e):
        title = (e.get("title") or "").strip().lower()
        if not titles_match_strict(event_name, title):
            return -1
        exact = 2 if title == target else (1 if title.startswith(target) else 0)
        red = 4 if e.get("is_red_folder") else 0
        upcoming = 3 if e.get("status") == "UPCOMING" else 0
        has_fc = 1 if e.get("forecast") is not None else 0
        return red + upcoming + exact * 2 + has_fc

    best = None
    best_score = -1
    for e in events:
        s = score(e)
        if s > best_score:
            best_score = s
            best = e
    return best


def analyze_forecast(
    event_name: str,
    consensus: str = None,
    previous: str = None,
    period: str = None,
    use_ai: bool = True,
) -> dict:
    """
    Generate comprehensive pre-news forecast & scenario matrix with 11-year historical benchmark
    and optional Gemini AI synthesis.
    """
    kb = match_knowledge_entry(event_name)
    
    # Check if we can find exact/Red-Folder match in upcoming calendar
    time_bkk = "รอกำหนดการ"
    time_ny = "Pending"
    matched_event = _find_matching_calendar_event(event_name)
    if matched_event:
        if not consensus and matched_event.get("forecast") is not None:
            consensus = format_event_value(matched_event["forecast"], matched_event.get("unit"), matched_event.get("scale"))
        if not previous and matched_event.get("previous") is not None:
            previous = format_event_value(matched_event["previous"], matched_event.get("unit"), matched_event.get("scale"))
        time_bkk = matched_event.get("date_bkk", time_bkk)
        time_ny = matched_event.get("date_ny", time_ny)
        if not period and matched_event.get("period"):
            period = str(matched_event["period"])
        
    consensus_val = consensus if consensus else "N/A"
    previous_val = previous if previous else "N/A"
    
    # Live Pre-News Market Pulse
    pulse_data = get_market_pulse()
    pulse_display = format_pulse_text(pulse_data)
    
    # Dynamic high-signal TL;DR
    if kb["category"] == "Inflation":
        tldr = f"**โฟกัสหลัก:** จับตาเงินเฟ้อเทียบคาด `{consensus_val}` — ร้อนเกินคาดกดดัน Tech (NQ) หนักสุด / เย็นลงหนุนตลาดดีดกลับ"
    elif kb["category"] == "Employment":
        tldr = f"**โฟกัสหลัก:** ตลาดลุ้นตัวเลขสมดุล (Goldilocks) เทียบคาด `{consensus_val}` — ร้อนเกินกลัวดอกเบี้ย / แย่เกินกลัวถดถอย"
    elif kb["category"] == "Central Bank":
        tldr = f"**โฟกัสหลัก:** ท่าที Fed, Dot Plot และถ้อยแถลงประธาน Fed (Kevin Warsh) — ชี้ชะตาทิศทาง NQ, ES, YM ทั้งสัปดาห์"
    elif kb["category"] == "Consumption":
        tldr = f"**โฟกัสหลัก:** กำลังซื้อผู้บริโภค (~70% ของ GDP) เทียบคาด `{consensus_val}` — กระทบตรงต่อ Dow Jones และหุ้นค้าปลีก"
    else:
        tldr = f"**โฟกัสหลัก:** ติดตามตัวเลขจริงเทียบคาด `{consensus_val}` เพื่อจับทิศทาง DXY และพันธบัตรสหรัฐฯ (US10Y)"
    
    # Synthesize Causal Chain Reaction (Domino Critical Thinking) & 11-Year Benchmark
    domino_thinking = synthesize_domino_thinking(event_name)
    subcomponents = kb.get("subcomponents", [])
    positioning_risk = pulse_data.get("positioning_risk", "Neutral")
    macro_regime = pulse_data.get("macro_regime", "Macro Equilibrium")
    benchmark = get_event_historical_benchmark(event_name)
    benchmark_text = format_benchmark_summary(benchmark)
    
    analysis = {
        "event": kb["full_name"],
        "category": kb["category"],
        "period": period or "",
        "time_bkk": time_bkk,
        "time_ny": time_ny,
        "consensus": consensus_val,
        "previous": previous_val,
        "tldr": tldr,
        "domino_thinking": domino_thinking,
        "subcomponents": subcomponents,
        "positioning_risk": positioning_risk,
        "macro_regime": macro_regime,
        "description": kb["description"],
        "nas100_impact": kb["nas100"],
        "sp500_impact": kb["sp500"],
        "dow_impact": kb["dow"],
        "intermarket": kb["intermarket"],
        "market_pulse": pulse_data,
        "pulse_text": pulse_display,
        "historical_benchmark": benchmark,
        "benchmark_text": benchmark_text,
        "scenario_hot": kb["hot_direction"],
        "scenario_cool": kb["cool_direction"],
        "scenario_inline": kb["inline_direction"],
        "ai_synthesis": None,
        "generated_at": datetime.now(timezone.utc).isoformat()
    }

    if use_ai:
        analysis["ai_synthesis"] = synthesize_forecast_insight(analysis)
    
    subcomponents_md = "\n".join([f"- {s}" for s in subcomponents]) if subcomponents else "- ติดตามตัวเลขรวมและการแจกแจงรายละเอียดตามรายงานทางการ"
    ai_md = f"\n## 🤖 AI Macro Synthesis\n{analysis['ai_synthesis']}\n" if analysis.get("ai_synthesis") else ""

    md_content = f"""# 🔴 Pre-News Forecast: {kb['full_name']} {f'({period})' if period else ''}

- **เวลาประกาศ (BKK):** {time_bkk} (New York: {time_ny})
- **Consensus:** `{consensus_val}` | **Previous:** `{previous_val}`

## 📌 TL;DR Focus
> {tldr}

## 🔍 จุดชี้ขาดไส้ใน (Granular Sub-Components Watch)
{subcomponents_md}

## 📚 สถิติย้อนหลัง 11 ปี (2015-2025 Benchmark)
{benchmark_text}
{ai_md}
## ⚖️ Pre-News Positioning & Macro Regime
- **Current Regime:** `{macro_regime}`
- **Positioning Risk:** {positioning_risk}

## 🧠 Domino Critical Thinking (การเชื่อมโยงลูกโซ่เศรษฐกิจ)
{domino_thinking}

## 🎯 3-Scenario Matrix
- **🔴 Hot / Hawkish:** {kb['hot_direction']}
- **🟢 Cool / Dovish:** {kb['cool_direction']}
- **🟡 In-line / Mixed:** {kb['inline_direction']}

## 📊 Market Impact Sensitivity
- **💻 NAS100 (NQ):** {kb['nas100']}
- **📈 S&P 500 (ES):** {kb['sp500']}
- **🏭 Dow Jones (YM):** {kb['dow']}
- **🌐 Intermarket:** {kb['intermarket']}

---
*Generated by News Analyzer at {analysis['generated_at']}*
"""
    
    # Save markdown report (resilient to filesystem permissions)
    try:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        slug = event_name.lower().replace(" ", "_").replace("/", "_")[:20]
        date_str = datetime.now().strftime("%Y%m%d")
        report_file = REPORTS_DIR / f"forecast_{slug}_{date_str}.md"
        with open(report_file, "w", encoding="utf-8") as f:
            f.write(md_content)
        analysis["report_path"] = str(report_file)
    except Exception:
        analysis["report_path"] = "Generated in-memory (File write skipped)"
        
    return analysis


def analyze_flash(
    event_name: str,
    actual: str,
    consensus: str = None,
    previous: str = None,
    use_ai: bool = True,
    capture_pulse: bool = True,
    prior_previous: str = None,
) -> dict:
    """
    Generate instant post-news flash breakdown with scale-aware deviation, Growth Scare detection,
    previous-revision detection, multi-year benchmark, live price snapshot, and optional Gemini AI synthesis.
    """
    kb = match_knowledge_entry(event_name)
    
    # Auto fill consensus/previous if not given
    matched_event = None
    if not consensus or not previous or prior_previous is None:
        matched_event = _find_matching_calendar_event(event_name)
        if matched_event:
            if not consensus and matched_event.get("forecast") is not None:
                consensus = format_event_value(matched_event["forecast"], matched_event.get("unit"), matched_event.get("scale"))
            if not previous and matched_event.get("previous") is not None:
                previous = format_event_value(matched_event["previous"], matched_event.get("unit"), matched_event.get("scale"))
            if prior_previous is None and matched_event.get("original_previous") is not None:
                prior_previous = format_event_value(matched_event["original_previous"], matched_event.get("unit"), matched_event.get("scale"))
            
    consensus_val = consensus or "N/A"
    previous_val = previous or "N/A"
    prev_revision = detect_previous_revision(prior_previous, previous_val, event_name=event_name)
    revision_note = f"⚠️ {prev_revision['summary']}" if prev_revision else ""
    
    # Calculate exact deviation & classify verdict
    dev_info = calculate_deviation(actual, consensus_val, event_name=event_name)
    delta_str = dev_info.get("delta_str", "-")
    verdict, deviation_badge = classify_flash_verdict(event_name, dev_info, kb)

    if verdict == "HAWKISH":
        tldr = f"🔴 **สรุปผล:** ตัวเลขร้อนกว่าคาด ({delta_str}) — หนุน DXY & US10Y พุ่ง กดดันหุ้นเทค (NQ) หนักสุด"
        nq_impact = "• **NQ (Tech):** [กดดันหนัก] Bond Yield ดีดตัวกดดัน P/E Multiples หุ้นเติบโตและ AI"
        es_impact = "• **ES (S&P 500):** [ย่อตัว] เผชิญแรงขายทำกำไรตามสภาพคล่องที่ตึงตัวขึ้น แต่มีกลุ่ม Defensive ช่วยพยุง"
        ym_impact = "• **YM (Dow):** [ปรับฐานปานกลาง] หุ้น Cyclicals กังวลต้นทุนกู้ยืมที่อาจสูงนานขึ้น"
        intermarket_impact = "• **DXY / US10Y:** [แข็งค่า / Yield พุ่ง] ดอลลาร์ทดสอบแนวต้าน / Yield พันธบัตรดีดตัว"
        fed_outlook = "ลดโอกาสที่ Fed จะผ่อนคลายนโยบายการเงินเร็ว หนุนธีม Higher-for-Longer"
    elif verdict == "GROWTH_SCARE":
        tldr = f"🟠 **สรุปผล:** สัญญาณเศรษฐกิจชะลอรุนแรง ({delta_str}) — ตลาดเข้าสู่โหมด Growth Scare (Bad News is Bad News)"
        nq_impact = "• **NQ (Tech):** [ผันผวนสองด้าน] Yield ร่วงช่วยพยุง Valuation แต่กังวลรายได้/Recession"
        es_impact = "• **ES (S&P 500):** [Risk-Off] เผชิญแรงขายจากความกังวลการหดตัวของกำไรบริษัทจดทะเบียน"
        ym_impact = "• **YM (Dow):** [กดดันหนัก] กลุ่ม Cyclicals, ธนาคาร และอุตสาหกรรมไวต่อวัฏจักรเศรษฐกิจ"
        intermarket_impact = "• **US10Y / DXY:** [Yield ร่วงแรง] Safe-Haven Bid กด Yield ลง / US2Y ปรับราคาลงรับความเสี่ยงลดดอกเบี้ย"
        fed_outlook = "เพิ่มแรงกดดันให้ Fed อาจต้องลดดอกเบี้ยเร็วกว่าแผนเดิมเพื่อพยุงเศรษฐกิจไม่ให้ Hard Landing"
    elif verdict == "DOVISH":
        tldr = f"🟢 **สรุปผล:** ตัวเลขเย็นกว่าคาด ({delta_str}) — กด DXY & US10Y ลง เปิดทางหุ้นเทค (NQ) และตลาดดีดตัว"
        nq_impact = "• **NQ (Tech):** [เด่นสุด / Outperform] Yields ลดลงหนุนแรงซื้อกลุ่ม Semiconductor และ Cloud"
        es_impact = "• **ES (S&P 500):** [Risk-On] ดัชนีภาพรวมเปิดรับความเสี่ยง หนุนความเชื่อมั่นกำไรบริษัทจดทะเบียน"
        ym_impact = "• **YM (Dow):** [ฟื้นตัว] รับความหวัง Soft Landing และแรงกดดันเงินเฟ้อที่เบาลง"
        intermarket_impact = "• **DXY / US10Y:** [อ่อนค่า / Yield ย่อ] ดอลลาร์ร่วงหลุดแนวรับ / Yield ปรับฐานลงเปิดทางหุ้นขึ้น"
        fed_outlook = "สนับสนุนสมมติฐานว่า Fed สามารถลดดอกเบี้ยได้ตามเป้า เพิ่มโอกาสผ่อนคลายนโยบายการเงิน"
    else:
        tldr = f"🟡 **สรุปผล:** ตัวเลขใกล้เคียงคาด ({delta_str}) — ตลาดซึมซับแล้ว ระวังสะบัดสองฝั่งช่วงแรก (Whipsaw)"
        nq_impact = "• **NQ (Tech):** [แกว่งในกรอบ] ผันผวนตาม Technical และกระแสเงินเฉพาะกลุ่ม"
        es_impact = "• **ES (S&P 500):** [แกว่งตัว] รอปัจจัยใหม่ สลับกลุ่มหมุนเวียน (Sector Rotation)"
        ym_impact = "• **YM (Dow):** [ทรงตัว] เคลื่อนไหวตามผลประกอบการและข้อมูลรายอุตสาหกรรม"
        intermarket_impact = "• **DXY / US10Y:** [ในกรอบเดิม] ไม่เกิด Breakout รุนแรง"
        fed_outlook = "ไม่เปลี่ยนแนวโน้ม Dot Plot ของ Fed ตลาดรอคอยชุดข้อมูลถัดไป"

    summary = f"ตัวเลข {kb['full_name']} รายงานออกมาที่ `{actual}` เทียบกับคาดการณ์ `{consensus_val}` (ส่วนต่าง: `{delta_str}` | ครั้งก่อน `{previous_val}`)"
    market_reaction = f"{nq_impact}\n{es_impact}\n{ym_impact}\n{intermarket_impact}"

    # Forward Domino Synthesis (Critical Chain Reaction)
    title_lower = event_name.lower()
    matched_key = _match_longest_key(title_lower, MACRO_CHAIN_MAP)
    chain_cfg = MACRO_CHAIN_MAP.get(matched_key, {})
    leads_to = chain_cfg.get("leads_to", [])
    leads_to_str = ", ".join([l.upper() for l in leads_to]) if leads_to else "การตัดสินใจของ Fed และภาพรวมตลาด"
    forward_prompt = chain_cfg.get("forward_prompt", "ส่งผลต่อการประเมินทิศทางนโยบายการเงินในภาพรวม")
    
    if verdict == "HAWKISH":
        domino_forward = f"ตัวเลขร้อนกว่าคาด ({delta_str}) เพิ่มแรงกดดันส่งต่อสู่ **{leads_to_str}** — {forward_prompt}"
    elif verdict == "GROWTH_SCARE":
        domino_forward = f"สัญญาณชะลอตัวรุนแรง ({delta_str}) เพิ่มความเสี่ยง Hard Landing ส่งต่อสู่ **{leads_to_str}** — {forward_prompt}"
    elif verdict == "DOVISH":
        domino_forward = f"ตัวเลขชะลอตัวลง ({delta_str}) ช่วยผ่อนคลายแรงกดดันส่งต่อสู่ **{leads_to_str}** — {forward_prompt}"
    else:
        domino_forward = f"ตัวเลขเป็นไปตามคาด ({delta_str}) ส่งไม้ต่อสู่ **{leads_to_str}** โดยยังคงมุมมองเดิม — {forward_prompt}"
        
    # Save to Macro Memory for future domino thinking
    record_macro_memory({
        "event": kb["full_name"],
        "actual": actual,
        "consensus": consensus_val,
        "previous": previous_val,
        "verdict": verdict,
        "delta_str": delta_str,
        "leads_to": leads_to,
        "domino_forward": domino_forward,
        "timestamp": datetime.now(timezone.utc).isoformat()
    })

    benchmark = get_event_historical_benchmark(event_name)
    benchmark_text = format_benchmark_summary(benchmark, compact=True)
    live_snapshot = capture_price_snapshot() if capture_pulse else {}
    live_snapshot_text = format_live_snapshot_text(live_snapshot)

    flash_data = {
        "event": kb["full_name"],
        "event_title": event_name,
        "actual": actual,
        "consensus": consensus_val,
        "previous": previous_val,
        "previous_revision": prev_revision,
        "revision_note": revision_note,
        "deviation_str": delta_str,
        "deviation_badge": deviation_badge,
        "verdict": verdict,
        "tldr": tldr,
        "summary": summary,
        "domino_forward": domino_forward,
        "market_reaction": market_reaction,
        "nq_impact": nq_impact,
        "es_impact": es_impact,
        "ym_impact": ym_impact,
        "intermarket_impact": intermarket_impact,
        "fed_outlook": fed_outlook,
        "historical_benchmark": benchmark,
        "benchmark_text": benchmark_text,
        "live_snapshot": live_snapshot,
        "live_snapshot_text": live_snapshot_text,
        "ai_synthesis": None,
        "generated_at": datetime.now(timezone.utc).isoformat()
    }

    if use_ai:
        flash_data["ai_synthesis"] = synthesize_flash_insight(flash_data)
    
    snap_md = f"\n## ⚡ Live Market Snapshot\n{live_snapshot_text}\n" if live_snapshot_text else ""
    ai_md = f"\n## 🤖 AI Macro Synthesis\n{flash_data['ai_synthesis']}\n" if flash_data.get("ai_synthesis") else ""

    rev_line = f"\nREVISION:  {prev_revision['summary']}" if prev_revision else ""
    md_content = f"""# ⚡ Flash Report: {kb['full_name']}
**Verdict:** {deviation_badge}

```text
ACTUAL:    {actual}
EXPECTED:  {consensus_val} (Diff: {delta_str})
PREVIOUS:  {previous_val}{rev_line}
```

## 📌 TL;DR
> {tldr}
{snap_md}
## 🔗 Forward Domino Impact (ส่งไม้ต่อให้ข่าวถัดไป)
{domino_forward}

## 📊 Index Reaction Dynamics
- {nq_impact}
- {es_impact}
- {ym_impact}
- {intermarket_impact}

## 🏛️ Fed Policy Outlook
{fed_outlook}

## 📚 สถิติย้อนหลัง 11 ปี (Benchmark)
{benchmark_text}
{ai_md}
---
*Generated by News Analyzer at {flash_data['generated_at']}*
"""
    
    # Save markdown report (resilient to filesystem permissions)
    try:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        slug = event_name.lower().replace(" ", "_").replace("/", "_")[:20]
        date_str = datetime.now().strftime("%Y%m%d_%H%M")
        report_file = REPORTS_DIR / f"flash_{slug}_{date_str}.md"
        with open(report_file, "w", encoding="utf-8") as f:
            f.write(md_content)
        flash_data["report_path"] = str(report_file)
    except Exception:
        flash_data["report_path"] = "Generated in-memory (File write skipped)"
        
    return flash_data


def _pick_lead_event(events: list[dict]) -> dict:
    """Pick highest-priority lead event from simultaneous releases (e.g. Core CPI / NFP / FOMC)."""
    priority_terms = ["core cpi", "core pce", "nonfarm", "non-farm", "fomc", "cpi", "pce", "ppi", "gdp", "retail sales"]
    for term in priority_terms:
        for ev in events:
            if term in (ev.get("title") or "").lower():
                return ev
    return events[0]


def analyze_cluster_forecast(events: list[dict], use_ai: bool = True) -> dict:
    """Analyze a cluster of simultaneous Red Folder events into one unified forecast payload."""
    lead_ev = _pick_lead_event(events)
    lead_cons = format_event_value(lead_ev.get("forecast"), lead_ev.get("unit"), lead_ev.get("scale")) if lead_ev.get("forecast") is not None else None
    lead_prev = format_event_value(lead_ev.get("previous"), lead_ev.get("unit"), lead_ev.get("scale")) if lead_ev.get("previous") is not None else None

    # Generate lead forecast without duplicate AI call first
    lead_analysis = analyze_forecast(
        event_name=lead_ev.get("title", "US Macro Event"),
        consensus=lead_cons,
        previous=lead_prev,
        period=str(lead_ev.get("period", "")),
        use_ai=False,
    )

    items = []
    for ev in events:
        items.append({
            "title": ev.get("title", "-"),
            "consensus": format_event_value(ev.get("forecast"), ev.get("unit"), ev.get("scale")) if ev.get("forecast") is not None else "N/A",
            "previous": format_event_value(ev.get("previous"), ev.get("unit"), ev.get("scale")) if ev.get("previous") is not None else "N/A",
        })

    cluster_title = " + ".join([ev.get("title", "-") for ev in events[:3]])
    if len(events) > 3:
        cluster_title += f" (+{len(events) - 3})"

    cluster_data = {
        "cluster_title": cluster_title,
        "time_bkk": lead_ev.get("date_bkk", lead_analysis.get("time_bkk", "-")),
        "time_ny": lead_ev.get("date_ny", lead_analysis.get("time_ny", "-")),
        "events": items,
        "lead_analysis": lead_analysis,
        "market_pulse": lead_analysis.get("market_pulse"),
        "ai_synthesis": None,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }

    if use_ai:
        cluster_data["ai_synthesis"] = synthesize_cluster_insight(cluster_data, mode="forecast")
    return cluster_data


def _pick_lead_flash_item(items: list[dict]) -> dict:
    """Pick highest-priority lead flash result from simultaneous releases."""
    priority_terms = ["core cpi", "core pce", "nonfarm", "non-farm", "fomc", "cpi", "pce", "ppi", "gdp", "retail sales"]
    for term in priority_terms:
        for it in items:
            title_lower = f"{it.get('event_title', '')} {it.get('event', '')}".lower().replace("non-farm", "nonfarm")
            if term in title_lower:
                return it
    return items[0]


def analyze_cluster_flash(event_results: list[dict], use_ai: bool = True) -> dict:
    """
    Aggregate multiple simultaneous actual releases into one unified Cluster Flash report.
    Each item in event_results: {"event_name", "actual", "consensus", "previous"}.
    """
    items = []
    for idx, req in enumerate(event_results):
        item_flash = analyze_flash(
            event_name=req["event_name"],
            actual=req["actual"],
            consensus=req.get("consensus"),
            previous=req.get("previous"),
            use_ai=False,
            capture_pulse=(idx == 0),
            prior_previous=req.get("prior_previous"),
        )
        items.append(item_flash)

    verdicts = [it["verdict"] for it in items]
    if "GROWTH_SCARE" in verdicts:
        overall_verdict = "GROWTH_SCARE"
    else:
        hawk = verdicts.count("HAWKISH")
        dov = verdicts.count("DOVISH")
        if hawk > 0 and dov > 0:
            overall_verdict = "MIXED"
        elif hawk > 0:
            overall_verdict = "HAWKISH"
        elif dov > 0:
            overall_verdict = "DOVISH"
        else:
            overall_verdict = "IN-LINE"

    lead = _pick_lead_flash_item(items)
    snap_source = items[0]
    if overall_verdict == "MIXED":
        tldr = f"🟠 **สรุปผลชุดข่าว ({len(items)} รายการ):** ตัวเลขออกมา **ผสมผสาน (Mixed Signals)** — ระวังราคา Whipsaw รุนแรงช่วง 5-15 นาทีแรก"
    else:
        tldr = lead.get("tldr", "")

    cluster_title = " + ".join([it.get("event_title", it.get("event", "-")) for it in items[:3]])
    if len(items) > 3:
        cluster_title += f" (+{len(items) - 3})"

    revisions = [
        f"{it.get('event_title', it.get('event', '-'))}: {it['previous_revision']['summary']}"
        for it in items
        if it.get("previous_revision")
    ]
    revision_note = "\n".join(f"⚠️ {r}" for r in revisions)

    cluster_flash = {
        "cluster_title": cluster_title,
        "overall_verdict": overall_verdict,
        "tldr": tldr,
        "items": items,
        "revisions": revisions,
        "revision_note": revision_note,
        "live_snapshot": snap_source.get("live_snapshot", {}),
        "live_snapshot_text": snap_source.get("live_snapshot_text", ""),
        "market_reaction": lead.get("market_reaction", ""),
        "fed_outlook": lead.get("fed_outlook", ""),
        "domino_forward": lead.get("domino_forward", ""),
        "ai_synthesis": None,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }

    if use_ai:
        cluster_flash["ai_synthesis"] = synthesize_cluster_insight(cluster_flash, mode="flash")
    return cluster_flash


def main():
    parser = argparse.ArgumentParser(description="Macro Analyzer for News Analyzer")
    subparsers = parser.add_subparsers(dest="command", help="Command: forecast or flash")
    
    # Forecast parser
    p_fc = subparsers.add_parser("forecast", help="Generate pre-news forecast & scenario matrix")
    p_fc.add_argument("event", type=str, help="Event name (e.g. CPI, NFP, Retail Sales, FOMC)")
    p_fc.add_argument("--consensus", type=str, default=None, help="Market consensus value")
    p_fc.add_argument("--previous", type=str, default=None, help="Previous release value")
    p_fc.add_argument("--period", type=str, default=None, help="Reference period")
    p_fc.add_argument("--discord", action="store_true", help="Send analysis directly to Discord")
    p_fc.add_argument("--webhook", type=str, default=None, help="Explicit webhook URL")
    p_fc.add_argument("--no-ai", action="store_true", help="Disable optional Gemini AI synthesis")
    
    # Flash parser
    p_fl = subparsers.add_parser("flash", help="Generate post-news flash analysis")
    p_fl.add_argument("event", type=str, help="Event name (e.g. CPI, NFP, Retail Sales)")
    p_fl.add_argument("actual", type=str, help="Actual released number")
    p_fl.add_argument("--consensus", type=str, default=None, help="Market consensus value")
    p_fl.add_argument("--previous", type=str, default=None, help="Previous release value")
    p_fl.add_argument("--discord", action="store_true", help="Send flash report to Discord")
    p_fl.add_argument("--webhook", type=str, default=None, help="Explicit webhook URL")
    p_fl.add_argument("--no-ai", action="store_true", help="Disable optional Gemini AI synthesis")
    
    args = parser.parse_args()
    
    if args.command == "forecast":
        analysis = analyze_forecast(args.event, args.consensus, args.previous, args.period, use_ai=not args.no_ai)
        print(f"\n[OK] Forecast generated for: {analysis['event']}")
        print(f"Time (BKK): {analysis['time_bkk']} | NY: {analysis['time_ny']}")
        print(f"Consensus: {analysis['consensus']} | Previous: {analysis['previous']}")
        print(f"Report saved: {analysis['report_path']}")
        if analysis.get("benchmark_text"):
            print("\n--- 📚 11-Year Benchmark ---")
            print(analysis["benchmark_text"])
        if analysis.get("ai_synthesis"):
            print("\n--- 🤖 AI Macro Synthesis ---")
            print(analysis["ai_synthesis"])
        if analysis.get('domino_thinking'):
            print("\n--- 🧠 Domino Critical Thinking ---")
            print(analysis['domino_thinking'])
        print("\n--- NAS100 Sensitivity ---")
        print(analysis['nas100_impact'])
        print("\n--- 3-Scenario Matrix ---")
        print(f"Hot: {analysis['scenario_hot']}")
        print(f"Cool: {analysis['scenario_cool']}")
        print(f"In-line: {analysis['scenario_inline']}")
        
        if args.discord:
            payload = format_forecast_embed(analysis)
            ok, msg = send_discord_payload(payload, args.webhook)
            print(f"\nDiscord Dispatch: {msg}")
            
    elif args.command == "flash":
        flash_data = analyze_flash(args.event, args.actual, args.consensus, args.previous, use_ai=not args.no_ai)
        print(f"\n[OK] Flash Report generated for: {flash_data['event']}")
        print(f"Actual: {flash_data['actual']} vs Exp: {flash_data['consensus']} (Verdict: {flash_data['verdict']})")
        print(f"Report saved: {flash_data['report_path']}")
        if flash_data.get("live_snapshot_text"):
            print(f"\nLive Snapshot: {flash_data['live_snapshot_text']}")
        if flash_data.get('domino_forward'):
            print("\n--- 🔗 Forward Domino Impact ---")
            print(flash_data['domino_forward'])
        print("\n--- Market Reaction ---")
        print(flash_data['market_reaction'])
        if flash_data.get("ai_synthesis"):
            print("\n--- 🤖 AI Macro Synthesis ---")
            print(flash_data["ai_synthesis"])
        
        if args.discord:
            payload = format_flash_embed(flash_data)
            ok, msg = send_discord_payload(payload, args.webhook)
            print(f"\nDiscord Dispatch: {msg}")
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
