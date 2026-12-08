"""
Optional Hybrid Gemini AI Synthesizer for News Analyzer
Provides concise Thai macro synthesis using the official `google-genai` Interactions API
only when GEMINI_API_KEY is configured and `features.enable_hybrid_ai` is enabled.
Automatically falls back to None on any missing key, SDK issue, timeout, or API error.
"""

import os
import json
import logging
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = PROJECT_ROOT / ".env"
CONFIG_PATH = PROJECT_ROOT / "config.json"

DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"
_LAST_AI_ERROR: str | None = None

SYSTEM_INSTRUCTION = (
    "คุณคือนักวิเคราะห์เศรษฐกิจมหภาคระดับสถาบัน (Macro Intelligence Analyst) สำหรับดัชนีหุ้นสหรัฐฯ NAS100 (NQ), S&P 500 (ES), "
    "Dow Jones (YM) และ Intermarket (DXY, US10Y, US2Y, VIX).\n"
    "กฎเหล็ก:\n"
    "1. วิเคราะห์เฉพาะข่าวเศรษฐกิจมหภาค กลไกบอนด์ยีลด์ ดอลลาร์ และผลกระทบต่อดัชนีหุ้นเท่านั้น\n"
    "2. ห้ามแนะนำการเทรด จุดเข้าซื้อ Lot Size, Stop Loss, Take Profit หรือคำสั่ง Buy/Sell โดยเด็ดขาด\n"
    "3. ตอบเป็นภาษาไทยที่กระชับ คมชัด อ่านง่ายบนมือถือ ความยาว 3-5 บรรทัด (ไม่เกิน 650 ตัวอักษร) โดยอ้างอิงตัวเลขจริงที่ให้ไปเท่านั้น\n"
    "4. ห้ามใส่อิโมจิฟุ่มเฟือย ให้ใช้ตัวอักษรและสัญลักษณ์ Bullet เรียบสะอาดสไตล์รายงานสถาบัน"
)


def _load_env_value(key: str) -> str:
    """Read key from environment variable first, then fallback to project .env file."""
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
                        if parsed:
                            return parsed
        except Exception:
            pass
    return ""


def _is_feature_enabled() -> bool:
    """Check features.enable_hybrid_ai flag in config.json (defaults to True)."""
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            return bool(cfg.get("features", {}).get("enable_hybrid_ai", True))
        except Exception:
            return True
    return True


def is_ai_available() -> bool:
    """Return True if GEMINI_API_KEY is set and Hybrid AI feature flag is enabled."""
    if not _is_feature_enabled():
        return False
    return bool(_load_env_value("GEMINI_API_KEY"))


def get_gemini_model() -> str:
    """Return configured Gemini model name (defaults to gemini-4-hydrogen)."""
    return _load_env_value("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL


def get_last_ai_error() -> str | None:
    """Return the most recent Gemini AI error string (if any) for diagnostics."""
    return _LAST_AI_ERROR


def _call_gemini(prompt: str, timeout: int = 10) -> str | None:
    """Call Gemini Interactions API safely and return synthesized text or None on failure."""
    global _LAST_AI_ERROR
    if not is_ai_available():
        return None

    api_key = _load_env_value("GEMINI_API_KEY")
    model = get_gemini_model()

    try:
        from google import genai
        client = genai.Client(api_key=api_key)
        interaction = client.interactions.create(
            model=model,
            input=prompt,
            system_instruction=SYSTEM_INSTRUCTION,
            store=False,
            timeout=timeout,
        )
        _LAST_AI_ERROR = None
        text = getattr(interaction, "output_text", None)
        if not text:
            return None
        cleaned = str(text).strip()
        return cleaned[:800] if cleaned else None
    except Exception as e:
        _LAST_AI_ERROR = f"{type(e).__name__}: {e}"
        logging.getLogger("NewsScheduler").warning(f"Gemini AI synthesis fallback ({_LAST_AI_ERROR})")
        return None


def synthesize_forecast_insight(analysis: dict) -> str | None:
    """Synthesize pre-news forecast insight connecting pulse, benchmark, and domino memory."""
    if not is_ai_available():
        return None

    pulse = analysis.get("market_pulse") or {}
    nq = pulse.get("NQ", {})
    us10y = pulse.get("US10Y", {})
    us2y = pulse.get("US2Y", {})
    us30y = pulse.get("US30Y", {})
    hyg = pulse.get("HYG", {})
    dxy = pulse.get("DXY", {})
    rot = (pulse.get("rotation") or {}).get("summary", "-")
    d2h = pulse.get("intraday_drift_2h") or {}

    prompt = (
        f"สรุปมุมมองมหภาคก่อนข่าวออก (Pre-News Forecast Synthesis):\n"
        f"- ข่าว: {analysis.get('event')} ({analysis.get('category')})\n"
        f"- Consensus: {analysis.get('consensus')} | Previous: {analysis.get('previous')}\n"
        f"- Macro Regime: {analysis.get('macro_regime')}\n"
        f"- Positioning Risk: {analysis.get('positioning_risk')}\n"
        f"- Live Pulse: NQ={nq.get('price')} ({nq.get('change_pct')}%), "
        f"US10Y={us10y.get('price')}% ({us10y.get('change_bps')} bps), "
        f"US2Y={us2y.get('price')}%, US30Y={us30y.get('price')}%, HYG={hyg.get('price')} ({hyg.get('change_pct')}%), DXY={dxy.get('price')}\n"
        f"- 2h Intraday Drift: NQ={d2h.get('NQ_pct')}%, YM={d2h.get('YM_pct')}%, US10Y={d2h.get('US10Y_bps')} bps | Rotation: {rot}\n"
        f"- สถิติย้อนหลัง: {analysis.get('benchmark_text', '-')}\n"
        f"- Domino Context: {analysis.get('domino_thinking', '-')}\n\n"
        f"จงสรุป 3-4 บรรทัดว่าตลาดกำลังกังวล/คาดหวังอะไรเป็นพิเศษ และตัวเลขไส้ในหรือ Yield จุดไหนคือตัวชี้ขาดทิศทาง NQ vs YM รอบนี้"
    )
    return _call_gemini(prompt)


def synthesize_flash_insight(flash_data: dict) -> str | None:
    """Synthesize immediate post-news flash insight."""
    if not is_ai_available():
        return None

    rev_note = flash_data.get("revision_note") or "-"
    prompt = (
        f"สรุปความหมายมหภาคทันทีหลังตัวเลขออก (Post-News Flash Synthesis):\n"
        f"- ข่าว: {flash_data.get('event')}\n"
        f"- Actual: {flash_data.get('actual')} | Consensus: {flash_data.get('consensus')} | Previous: {flash_data.get('previous')}\n"
        f"- Previous Revision: {rev_note}\n"
        f"- Diff: {flash_data.get('deviation_str')} | Verdict: {flash_data.get('verdict')}\n"
        f"- Live Market Snapshot: {flash_data.get('live_snapshot_text', '-')}\n"
        f"- Domino Forward: {flash_data.get('domino_forward', '-')}\n"
        f"- สถิติย้อนหลัง: {flash_data.get('benchmark_text', '-')}\n\n"
        f"จงสรุป 3-4 บรรทัดว่าตัวเลขนี้ (รวมถึงการปรับทบทวนตัวเลขเดิมถ้ามี) เปลี่ยนสมดุลเงินเฟ้อ/การเติบโตและทิศทางดอกเบี้ย Fed อย่างไร และ NQ/ES/YM/DXY มีความเสี่ยง Whipsaw หรือ Rotation แบบไหน"
    )
    return _call_gemini(prompt)


def synthesize_cluster_insight(cluster_data: dict, mode: str = "forecast") -> str | None:
    """Synthesize simultaneous multi-release macro bundle insight."""
    if not is_ai_available():
        return None

    if mode == "flash":
        items = cluster_data.get("items", [])
        lines = [
            f"• {it.get('event_title', it.get('event'))}: Actual={it.get('actual')} vs Exp={it.get('consensus')} ({it.get('deviation_str')}, {it.get('verdict')})"
            for it in items
        ]
        rev_part = f"\n- Revisions: {cluster_data.get('revision_note')}" if cluster_data.get("revision_note") else ""
        prompt = (
            f"สรุปผลกระทบข่าวเศรษฐกิจสหรัฐฯ ที่ประกาศพร้อมกัน ({cluster_data.get('cluster_title')}):\n"
            + "\n".join(lines)
            + f"\n- Overall Verdict: {cluster_data.get('overall_verdict')}{rev_part}\n"
            + f"- Live Snapshot: {cluster_data.get('live_snapshot_text', '-')}\n"
            + "จงสรุปภาพรวม 3-4 บรรทัดว่าตัวเลขชุดนี้ขัดแย้งกันหรือเสริมทิศทางเดียวกัน และดัชนี NQ/ES/YM จะให้น้ำหนักตัวไหนมากที่สุด"
        )
    else:
        items = cluster_data.get("events", [])
        lines = [
            f"• {it.get('title')}: คาด={it.get('consensus')} | เดิม={it.get('previous')}"
            for it in items
        ]
        prompt = (
            f"สรุปโฟกัสก่อนชุดข่าวออกพร้อมกัน ({cluster_data.get('cluster_title')}):\n"
            + "\n".join(lines)
            + "\nจงสรุป 3-4 บรรทัดว่าในชุดข่าวนี้ตัวไหนเป็นตัวชี้ขาดหลักสำหรับ NQ และตลาดพันธบัตร"
        )
    return _call_gemini(prompt)


def synthesize_statement_tone(item: dict, tone_info: dict) -> str | None:
    """Synthesize Hawkish/Dovish policy shift from an official Fed/BLS/BEA release."""
    if not is_ai_available():
        return None

    hawk_hits = ", ".join(tone_info.get("hawkish_hits") or []) or "-"
    dove_hits = ", ".join(tone_info.get("dovish_hits") or []) or "-"
    prompt = (
        f"วิเคราะห์โทนถ้อยแถลง/ประกาศทางการสหรัฐฯ (Official Statement Tone Shift):\n"
        f"- แหล่งที่มา: {item.get('source_label')}\n"
        f"- หัวข้อ: {item.get('title')}\n"
        f"- เวลา: {item.get('date_bkk')} | {item.get('date_ny')}\n"
        f"- Rule Tone: {tone_info.get('tone')} (Score {tone_info.get('score'):+d}, Confidence {tone_info.get('confidence')})\n"
        f"- Hawkish Hits: {hawk_hits} | Dovish Hits: {dove_hits}\n"
        f"- เนื้อหาย่อ: {item.get('summary') or '-'}\n\n"
        f"จงสรุป 3-4 บรรทัดว่าโทนข้อความนี้เปลี่ยนมุมมองนโยบายดอกเบี้ย Fed (Hawkish vs Dovish Shift) อย่างไร "
        f"และส่งผลต่อ US2Y / US10Y / DXY รวมถึงดัชนี NQ, ES, YM ด้านใดมากที่สุด"
    )
    return _call_gemini(prompt)
