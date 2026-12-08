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

try:
    from scripts.calendar_fetcher import get_calendar_events, BKK_TZ, get_ny_timezone, calculate_deviation, format_event_value, titles_match_strict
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
    from calendar_fetcher import get_calendar_events, BKK_TZ, get_ny_timezone, calculate_deviation, format_event_value, titles_match_strict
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


# Comprehensive Macro Knowledge Base for US Red Folder Events
EVENT_KNOWLEDGE = {
    "core cpi": {
        "full_name": "Core Consumer Price Index (Core CPI)",
        "category": "Inflation",
        "verdict_mode": "inflation",
        "description": "ดัชนีเงินเฟ้อพื้นฐาน (ไม่รวมอาหารและพลังงาน) ที่ Fed ใช้วัดแรงกดดันเงินเฟ้อเชิงโครงสร้างโดยตรง มีผลต่อ Yield และ NQ รุนแรงกว่า Headline",
        "subcomponents": [
            "1. SuperCore Services (Services ex-Housing): ตัวเลขที่ประธาน Fed เน้นย้ำที่สุดในการคุมเงินเฟ้อภาคบริการ",
            "2. Core Goods & Used Cars: จับตาสัญญาณการกลับมาเร่งตัวของราคาสินค้าจากต้นทุนนำเข้าและซัพพลายเชน",
            "3. Owners' Equivalent Rent (OER): สัดส่วนหลักใน Core CPI หากเริ่มลงตามค่าเช่าตลาดจริงจะเป็นข่าวดีมากต่อ Tech"
        ],
        "nas100": "Core CPI สูงกว่าคาดแม้เพียง +0.1% MoM จะกดดัน US2Y/US10Y พุ่งทันที และบีบ Valuation หุ้น Growth/AI อย่างรุนแรง",
        "sp500": "S&P 500 ถูกกดดันจาก Discount Rate ที่สูงขึ้น โดยเฉพาะกลุ่ม Tech และ Real Estate",
        "dow": "Dow Jones ทนทานกว่า NQ เล็กน้อย แต่หาก Core CPI หนืดนาน ตลาดจะลดคาดการณ์การลดดอกเบี้ยของ Fed",
        "intermarket": "Core CPI ร้อน → US2Y & US10Y พุ่ง + DXY แข็งค่า / Core CPI เย็น → Yields ร่วงเปิดทาง Tech Rally",
        "hot_direction": "DXY แข็งค่า, US2Y/US10Y พุ่ง, NQ ทุบหนัก, ES ร่วง, YM ย่อตัว",
        "cool_direction": "DXY ร่วง, Yields ลดลงแรง, NQ พุ่งนำตลาด, ES ดีดตัว, YM ปรับขึ้น",
        "inline_direction": "หาก Core MoM ตรงคาด ตลาดจะเจาะทศนิยมตำแหน่งที่ 2 (Unrounded) และเทียบ Headline CPI"
    },
    "cpi": {
        "full_name": "Consumer Price Index (CPI)",
        "category": "Inflation",
        "verdict_mode": "inflation",
        "description": "ดัชนีราคาผู้บริโภค ชี้วัดอัตราเงินเฟ้อหลักของสหรัฐฯ มีผลกระทบต่อการตัดสินใจเรื่องดอกเบี้ยของ Fed สูงสุด",
        "subcomponents": [
            "1. SuperCore Inflation (Core Services ex-Housing): มาตรวัดที่ประธาน Fed จับตาใกล้ชิดที่สุด หากส่วนนี้ยังเร่งตัว ดอกเบี้ยจะปรับลงยาก",
            "2. Shelter & OER (Owners' Equivalent Rent): สัดส่วน 36% ของ Headline CPI มักช้ากว่าตลาดจริง (Lagging) ต้องดูว่าเริ่มชะลอตัวจริงตามสัญญาเช่าใหม่หรือไม่",
            "3. Used Cars & Core Goods: สินค้าคงทนที่เป็นตัวชี้วัดการคืนสู่ภาวะปกติของซัพพลายเชนและผลกระทบของกำแพงภาษี"
        ],
        "nas100": "Tech Index มีความอ่อนไหวสูงสุดต่อเงินเฟ้อและอัตราผลตอบแทนพันธบัตร (US10Y) หากเงินเฟ้อร้อนแรง Yield พุ่ง จะเกิด Valuation Multiple Contraction กดดันหุ้น Tech ขนาดใหญ่",
        "sp500": "ดัชนีตลาดภาพรวม รับแรงกดดันจากต้นทุนทางการเงินที่ตึงตัวขึ้นและ P/E ที่อาจถูกปรับลดลง แต่มีกลุ่มพลังงานและการเงินช่วยพยุงบางส่วน",
        "dow": "ดัชนีหุ้นคุณค่าและอุตสาหกรรม (Value & Cyclicals) ได้รับผลกระทบน้อยกว่า Tech เล็กน้อย แต่หากเงินเฟ้อทำให้กำลังซื้อผู้บริโภคลดลง หุ้นค้าปลีกและอุตสาหกรรมจะเผชิญแรงกดดัน",
        "intermarket": "ตัวเลขเงินเฟ้อสูง → หนุน DXY แข็งค่าทันที + US10Y Yield พุ่งขึ้น / เงินเฟ้อชะลอ → DXY ร่วงแรง + Yield ปรับลดลง",
        "hot_direction": "DXY แข็งค่า, Yields พุ่ง, NQ ทุบหนัก, ES ร่วง, YM ย่อตัว",
        "cool_direction": "DXY ร่วง, Yields ปรับลดลง, NQ พุ่งแรง (Tech Rally), ES ดีดตัว, YM ปรับขึ้น",
        "inline_direction": "ราคาจะ Whipsaw สองฝั่งช่วง 5-15 นาทีแรก จากนั้นตลาดจะเจาะดูรายละเอียด Core CPI ไส้ใน (เช่น Shelter, SuperCore Services)"
    },
    "core pce": {
        "full_name": "Core PCE Price Index",
        "category": "Inflation",
        "verdict_mode": "inflation",
        "description": "มาตรวัดเงินเฟ้อหลักที่ Fed ใช้กำหนดเป้าหมาย 2% อย่างเป็นทางการ มีน้ำหนักต่อการตัดสินใจอัตราดอกเบี้ยสูงสุด",
        "subcomponents": [
            "1. Core PCE MoM (2-Decimal Precision): จับตาค่า 0.17% MoM ซึ่งเป็นระดับสอดคล้องกับเป้าเงินเฟ้อ 2% ต่อปี",
            "2. Core Services ex-Housing: แรงกดดันด้านค่าบริการที่อิงกับค่าจ้างแรงงาน",
            "3. Personal Spending & Income: วัดความสมดุลระหว่างรายได้กับการใช้จ่ายจริง"
        ],
        "nas100": "อ่อนไหวสูงต่อ Core PCE MoM หากเกิน 0.3% MoM จะกดดันหุ้น Tech และ Semiconductor จากโอกาสลดดอกเบี้ยที่หดตัว",
        "sp500": "กำหนดทิศทาง Discount Rate ของตลาดหุ้นสหรัฐฯ ภาพรวม",
        "dow": "สะท้อนต้นทุนภาคบริการและการบริโภคพื้นฐาน",
        "intermarket": "Core PCE สูงกว่าคาด → DXY & US2Y ดีดขึ้น / ต่ำกว่าคาด → Yield ลดลงหนุนหุ้น",
        "hot_direction": "บั่นทอนโอกาสลดดอกเบี้ยของ Fed, NQ และ ES เผชิญแรงขายทำกำไร",
        "cool_direction": "เปิดทาง Fed ผ่อนคลายนโยบายการเงิน, Equities ปรับตัวขึ้นทั่วกระดาน",
        "inline_direction": "ตลาดเคลื่อนไหวตามแนวโน้มเดิมและโฟกัสตัวเลข Personal Spending"
    },
    "pce": {
        "full_name": "PCE Price Index",
        "category": "Inflation",
        "verdict_mode": "inflation",
        "description": "มาตรวัดเงินเฟ้อการบริโภคส่วนบุคคล (PCE) ที่ Fed ใช้อ้างอิงนโยบายการเงินอย่างเป็นทางการ",
        "subcomponents": [
            "1. Core Services ex-Housing MoM: เป้าหมายเงินเฟ้อทางการของ Fed ที่ต้องกดให้เข้าใกล้ 0.17% MoM เพื่อบรรลุ 2% ต่อปี",
            "2. Personal Spending (MoM): กำลังการใช้จ่ายจริงของผู้บริโภค บ่งบอกว่าความต้องการซื้อยังร้อนแรงหรือเริ่มชะลอ",
            "3. Personal Income & Saving Rate: อัตราการออมและรายได้ที่สะท้อนสุขภาพกระเป๋าเงินครัวเรือนสหรัฐฯ"
        ],
        "nas100": "มีความอ่อนไหวสูงมากต่อ Core PCE MoM หากออกมาสูงกว่า 0.3% MoM จะบีบให้ Fed คงดอกเบี้ยสูงนานขึ้น (Higher-for-Longer) ฉุดหุ้นกลุ่ม Semiconductor และ Cloud",
        "sp500": "ส่งผลต่อการคาดการณ์ Discount Rate ของกระแสเงินสดในอนาคต หาก PCE สอดคล้องกับเป้าหมาย Fed ตลาดหุ้นภาพรวมจะตอบรับเชิงบวก",
        "dow": "สะท้อนแรงกดดันด้านค่าครองชีพและราคาสินค้าอุปโภคบริโภค มีผลต่อหุ้นกลุ่ม Defensive และ Consumer Staples",
        "intermarket": "Core PCE สูงกว่าคาด → DXY แข็งค่า, US10Y พุ่ง / Core PCE เย็นลง → DXY ปรับฐานลง, US10Y ย่อ",
        "hot_direction": "บั่นทอนโอกาสลดดอกเบี้ยของ Fed, NQ และ ES เผชิญแรงขายทำกำไรอย่างหนัก",
        "cool_direction": "เปิดทาง Fed ผ่อนคลายนโยบายการเงิน, Equities ปรับตัวขึ้นทั่วทั้งกระดาน",
        "inline_direction": "ตลาดเคลื่อนไหวตามแนวโน้มเดิม (Trend Continuation) ก่อนหน้าการประกาศ"
    },
    "ppi": {
        "full_name": "Producer Price Index (PPI)",
        "category": "Inflation",
        "verdict_mode": "inflation",
        "description": "ดัชนีราคาผู้ผลิต (เงินเฟ้อหน้าโรงงาน) ซึ่งเป็น Leading Indicator ที่ส่งผ่านเข้าสู่ Core PCE และ CPI",
        "subcomponents": [
            "1. Core PPI (ex-Food & Energy): ชี้วัดแรงกดดันต้นทุนแท้จริงของภาคธุรกิจ",
            "2. Healthcare, Airfares & Portfolio Management: ไส้ในสำคัญที่นักเศรษฐศาสตร์ใช้คำนวณตัวเลข Core PCE โดยตรง",
            "3. Final Demand Services vs Goods: แยกแรงกดดันระหว่างภาคบริการกับต้นทุนสินค้า"
        ],
        "nas100": "หาก PPI ร้อนแรงจะทำให้ตลาดปรับคาดการณ์ Core PCE สูงขึ้นทันที กดดัน US10Y และ NQ",
        "sp500": "ต้นทุนผู้ผลิตที่พุ่งขึ้นอาจบีบอัตรากำไร (Profit Margin) ของบริษัทใน S&P 500 หากส่งผ่านราคาไม่ได้",
        "dow": "กระทบกลุ่มอุตสาหกรรมและผู้ผลิตใน Dow โดยตรงผ่านต้นทุนวัตถุดิบและขนส่ง",
        "intermarket": "PPI สูงกว่าคาด → DXY & US2Y ดีดรับความกังวลเงินเฟ้อ / ต่ำกว่าคาด → Yield อ่อนตัวหนุน Risk Assets",
        "hot_direction": "กังวลต้นทุนส่งผ่านเข้า CPI/PCE, DXY แข็งค่า, NQ ย่อตัว",
        "cool_direction": "ลดความเสี่ยงเงินเฟ้อต้นน้ำ, Yield ย่อตัว, หุ้น Tech และ S&P 500 ตอบรับบวก",
        "inline_direction": "ตลาดเจาะดูหมวด Services ที่ส่งผลต่อการคำนวณ Core PCE"
    },
    "nonfarm": {
        "full_name": "Non-Farm Payrolls (NFP) & Unemployment Rate",
        "category": "Employment",
        "verdict_mode": "growth_activity",
        "description": "ตัวเลขการจ้างงานนอกภาคเกษตรและอัตราการว่างงาน ชี้วัดความแข็งแกร่งของตลาดแรงงานสหรัฐฯ",
        "subcomponents": [
            "1. Average Hourly Earnings (MoM/YoY): ปัจจัยชี้ขาดเงินเฟ้อค่าจ้าง หาก MoM > 0.3% ตลาดจะกังวลเรื่องการคงดอกเบี้ยนาน",
            "2. Unemployment Rate & Sahm Rule: หากอัตราว่างงานดีดแตะเงื่อนไข Sahm Rule ตลาดจะเข้าสู่โหมดกลัว Recession ทันที",
            "3. 2-Month Net Revisions: การปรับทบทวนตัวเลขย้อนหลัง 2 เดือนก่อนหน้า มักเป็นจุดที่ทำให้ตลาดกลับตัว (Reversal)"
        ],
        "nas100": "ตลาด Tech ตอบสนองต่อ NFP สองมิติ: ถ้าการจ้างงานแข็งแกร่งเกินไป ตลาดจะกลัวเงินเฟ้อค่าจ้าง (Average Hourly Earnings) และดอกเบี้ย แต่ถ้าการจ้างงานพังเกินไป ตลาดจะเริ่มกังวลภาวะเศรษฐกิจถดถอย (Hard Landing)",
        "sp500": "S&P 500 ชอบตัวเลขแบบ 'Goldilocks' (จ้างงานเติบโตปานกลาง 140k-180k อัตราว่างงานคงที่ ค่าจ้างไม่เร่งตัว) ซึ่งสะท้อนว่าเศรษฐกิจยังเติบโตโดยไม่สร้างเงินเฟ้อ",
        "dow": "Dow Jones ตอบรับเชิงบวกต่อการจ้างงานที่มั่นคง เพราะสะท้อนสุขภาพของภาคธุรกิจ อุตสาหกรรม และการจ้างงานจริง",
        "intermarket": "NFP สูงกว่าคาด + ว่างงานต่ำ → DXY พุ่งทะลุแนวต้าน, US10Y ดีดตัว / NFP ต่ำกว่าคาดมาก → DXY & Yield ร่วงแรง (Growth Scare)",
        "hot_direction": "ตลาดมองว่า Fed ไม่มีเหตุผลต้องรีบลดดอกเบี้ย ดอลลาร์แข็ง หุ้นเทคโนโลยีพักฐาน",
        "cool_direction": "หากชะลอตัวพอดีจะหนุนตลาดหุ้น (Soft Landing) แต่ถ้าต่ำกว่าคาดรุนแรงจะเกิด Growth Scare กดดันตลาดกลัว Recession",
        "inline_direction": "สายตาทุกคู่จะพุ่งไปที่ 'Unemployment Rate' และ 'Average Hourly Earnings MoM' เป็นตัวตัดสินทิศทาง"
    },
    "unemployment": {
        "full_name": "US Unemployment Rate",
        "category": "Employment",
        "verdict_mode": "labor_claims",
        "description": "อัตราการว่างงานของสหรัฐฯ เป็นตัวแปรหลักที่ Fed ใช้ประเมินความเสี่ยงตลาดแรงงานทรุดตัว (Sahm Rule Watch)",
        "subcomponents": [
            "1. Labor Force Participation Rate: อัตราการมีส่วนร่วมแรงงาน แยกว่าคนว่างงานเพิ่มเพราะคนหางานเพิ่มหรือโดนเลิกจ้าง",
            "2. U-6 Underemployment Rate: มาตรวัดการว่างงานและทำงานต่ำระดับในวงกว้าง",
            "3. Unrounded Rate (ทศนิยม 2 ตำแหน่ง): จุดกระตุ้นความผันผวนของอัลกอริทึมทันทีที่ประกาศ"
        ],
        "nas100": "หากขยับขึ้นเล็กน้อย (+0.1%) มักหนุนความหวังลดดอกเบี้ย แต่ถ้าพุ่งแรง (+0.2% ขึ้นไป) จะจุดชนวน Growth Scare",
        "sp500": "ตอบรับเชิงลบหากอัตราว่างงานส่งสัญญาณ Hard Landing เพราะกระทบรายได้และการบริโภค",
        "dow": "หุ้น Cyclicals และธนาคารไวต่อความเสี่ยงการผิดนัดชำระหนี้หากว่างงานพุ่ง",
        "intermarket": "ว่างงานพุ่ง → US2Y Yield ร่วงหนักจากการ Reprice ดอกเบี้ย Fed ลง / ว่างงานลดลง → DXY แข็งค่า",
        "hot_direction": "ตลาดแรงงานตึงตัวกว่าคาด (ว่างงานต่ำ) → ลดแรงหนุนการลดดอกเบี้ย",
        "cool_direction": "ว่างงานสูงขึ้นเล็กน้อยเปิดทางลดดอกเบี้ย แต่ถ้าพุ่งแรงเกินไปตลาดจะเข้าสู่โหมด Risk-Off (Growth Scare)",
        "inline_direction": "ตลาดหันไปให้น้ำหนักกับ NFP และค่าจ้าง Average Hourly Earnings"
    },
    "fomc minutes": {
        "full_name": "FOMC Meeting Minutes",
        "category": "Central Bank",
        "verdict_mode": "central_bank",
        "description": "รายงานบันทึกการประชุม FOMC ย้อนหลัง แสดงรายละเอียดความเห็นต่างและเงื่อนไขการปรับดอกเบี้ยของกรรมการ Fed",
        "subcomponents": [
            "1. 'Many / Most / Some' Modifiers: จำนวนกรรมการที่กังวลเงินเฟ้อเทียบกับความเสี่ยงตลาดแรงงาน",
            "2. QT Tapering / Liquidity Conditions: ความเห็นต่อจังหวะชะลอหรือยุติการลดงบดุล",
            "3. Neutral Rate (R-Star) Debate: มุมมองต่อระดับอัตราดอกเบี้ยสมดุลระยะยาว"
        ],
        "nas100": "หากบันทึกเผยท่าที Hawkish กว่าที่ตลาดตีความวันประชุมจริง NQ มักเกิดแรงขายทำกำไรท้ายตลาด",
        "sp500": "สะท้อนขอบเขตความอดทนของ Fed ต่อความผันผวนทางการเงิน",
        "dow": "กลุ่มการเงินจับตารายละเอียดเรื่องสภาพคล่องและงบดุลธนาคารกลาง",
        "intermarket": "Minutes โทน Hawkish → US10Y & DXY ดีดตัว / โทน Dovish → Yield ย่อหนุน Tech",
        "hot_direction": "กรรมการส่วนใหญ่ยังกังวลเงินเฟ้อและพร้อมคงดอกเบี้ยสูงนาน → กดดัน NQ/ES",
        "cool_direction": "กรรมการเริ่มหารือเงื่อนไขผ่อนคลายหรือชะลอ QT → หนุนหุ้นฟื้นตัว",
        "inline_direction": "ไม่มีข้อมูลใหม่เหนือกว่าแถลงการณ์ประธาน Fed ตลาดเคลื่อนไหวตามเทรนด์เดิม"
    },
    "fed chair": {
        "full_name": "Fed Chair Speech & Press Q&A (Kevin Warsh)",
        "category": "Central Bank",
        "verdict_mode": "central_bank",
        "description": "ถ้อยแถลงหรือช่วงตอบคำถามสื่อของประธาน Fed (Kevin Warsh) ซึ่งสามารถปรับความคาดหวังดอกเบี้ยตลาดได้ทันที",
        "subcomponents": [
            "1. Policy Guidance Shift: การเปลี่ยนคำจาก 'Restrictive for longer' หรือการเปิดประตูสู่การลด/ขึ้นดอกเบี้ย",
            "2. Labor vs Inflation Balance: น้ำหนักที่ประธาน Fed ให้กับเงินเฟ้อเทียบกับตลาดแรงงานล่าสุด",
            "3. Financial Conditions Comment: ความเห็นต่อระดับบอนด์ยีลด์และตลาดทุน"
        ],
        "nas100": "ผันผวนสูงแบบ Headline-by-Headline ทุกประโยคที่แตะเรื่องดอกเบี้ยหรือเงินเฟ้อจะสะท้อนใน US2Y และ NQ ทันที",
        "sp500": "ปรับราคาตามความน่าจะเป็นในการประชุม FOMC รอบถัดไป (CME FedWatch)",
        "dow": "กลุ่ม Value และ Financials แกว่งตามความชันของ Yield Curve",
        "intermarket": "Hawkish Headline → US2Y & DXY พุ่งทันที / Dovish Pivot → DXY ร่วง หนุน Risk-On",
        "hot_direction": "ย้ำยังไม่รีบลดดอกเบี้ย / กังวลเงินเฟ้อหนืด → กดดันหุ้น Tech และ S&P 500",
        "cool_direction": "ส่งสัญญาณมั่นใจเงินเฟ้อชะลอหรือห่วงตลาดแรงงาน → ดัชนีหุ้นดีดแรง",
        "inline_direction": "ย้ำจุดยืน Data-Dependent ตามเดิม ตลาดกลับเข้าสู่กรอบก่อนหน้า"
    },
    "warsh": {
        "full_name": "Fed Chair Kevin Warsh Speech",
        "category": "Central Bank",
        "verdict_mode": "central_bank",
        "description": "ถ้อยแถลงหรือช่วงตอบคำถามสื่อของประธาน Fed Kevin Warsh ซึ่งสามารถปรับความคาดหวังดอกเบี้ยตลาดได้ทันที",
        "subcomponents": [
            "1. Policy Guidance Shift: การเปลี่ยนคำจาก 'Restrictive for longer' หรือการเปิดประตูสู่การลด/ขึ้นดอกเบี้ย",
            "2. Labor vs Inflation Balance: น้ำหนักที่ Kevin Warsh ให้กับเงินเฟ้อเทียบกับตลาดแรงงานล่าสุด",
            "3. Balance Sheet & Financial Conditions: ท่าทีต่อสภาพคล่อง ขนาดงบดุล Fed และระดับบอนด์ยีลด์"
        ],
        "nas100": "ผันผวนสูงแบบ Headline-by-Headline ทุกประโยคที่แตะเรื่องดอกเบี้ยหรือเงินเฟ้อจะสะท้อนใน US2Y และ NQ ทันที",
        "sp500": "ปรับราคาตามความน่าจะเป็นในการประชุม FOMC รอบถัดไป (CME FedWatch)",
        "dow": "กลุ่ม Value และ Financials แกว่งตามความชันของ Yield Curve",
        "intermarket": "Hawkish Headline → US2Y & DXY พุ่งทันที / Dovish Pivot → DXY ร่วง หนุน Risk-On",
        "hot_direction": "ย้ำยังไม่รีบลดดอกเบี้ย / กังวลเงินเฟ้อหนืด → กดดันหุ้น Tech และ S&P 500",
        "cool_direction": "ส่งสัญญาณมั่นใจเงินเฟ้อชะลอหรือห่วงตลาดแรงงาน → ดัชนีหุ้นดีดแรง",
        "inline_direction": "ย้ำจุดยืน Data-Dependent ตามเดิม ตลาดกลับเข้าสู่กรอบก่อนหน้า"
    },
    "powell": {
        "full_name": "Fed Chair Speech (Historical / Powell)",
        "category": "Central Bank",
        "verdict_mode": "central_bank",
        "description": "ถ้อยแถลงหรือช่วงตอบคำถามสื่อของอดีตประธาน Fed Jerome Powell ซึ่งสามารถปรับความคาดหวังดอกเบี้ยตลาดได้ทันที",
        "subcomponents": [
            "1. Policy Guidance Shift: การเปลี่ยนคำจาก 'Restrictive for longer' หรือการเปิดประตูสู่การลด/ขึ้นดอกเบี้ย",
            "2. Labor vs Inflation Balance: น้ำหนักที่ Powell ให้กับเงินเฟ้อเทียบกับตลาดแรงงานล่าสุด",
            "3. Financial Conditions Comment: ความเห็นต่อระดับบอนด์ยีลด์และตลาดทุน"
        ],
        "nas100": "ผันผวนสูงแบบ Headline-by-Headline ทุกประโยคที่แตะเรื่องดอกเบี้ยหรือเงินเฟ้อจะสะท้อนใน US2Y และ NQ ทันที",
        "sp500": "ปรับราคาตามความน่าจะเป็นในการประชุม FOMC รอบถัดไป (CME FedWatch)",
        "dow": "กลุ่ม Value และ Financials แกว่งตามความชันของ Yield Curve",
        "intermarket": "Hawkish Headline → US2Y & DXY พุ่งทันที / Dovish Pivot → DXY ร่วง หนุน Risk-On",
        "hot_direction": "ย้ำยังไม่รีบลดดอกเบี้ย / กังวลเงินเฟ้อหนืด → กดดันหุ้น Tech และ S&P 500",
        "cool_direction": "ส่งสัญญาณมั่นใจเงินเฟ้อชะลอหรือห่วงตลาดแรงงาน → ดัชนีหุ้นดีดแรง",
        "inline_direction": "ย้ำจุดยืน Data-Dependent ตามเดิม ตลาดกลับเข้าสู่กรอบก่อนหน้า"
    },
    "fomc": {
        "full_name": "FOMC Rate Decision & Press Conference",
        "category": "Central Bank",
        "verdict_mode": "central_bank",
        "description": "การตัดสินใจอัตราดอกเบี้ยนโยบายของ Fed ถ้อยแถลง และการแถลงข่าวของประธาน Fed (Kevin Warsh)",
        "subcomponents": [
            "1. Dot Plot & SEP (Summary of Economic Projections): การกระจายตัวของคาดการณ์ดอกเบี้ยและเป้าเงินเฟ้อของกรรมการเฟด",
            "2. Balance Sheet / QT Runoff Rate: อัตราการลดขนาดงบดุลของเฟดที่ส่งผลต่อสภาพคล่องระบบธนาคาร",
            "3. Press Conference Q&A Tone: น้ำเสียงและความยืดหยุ่นของประธาน Fed ต่อการพิจารณาปรับดอกเบี้ย"
        ],
        "nas100": "อีเวนต์ที่มีน้ำหนักสูงสุดแห่งไตรมาส ทัศนะของประธาน Fed ต่ออัตราดอกเบี้ยและ Dot Plot จะกำหนดทิศทางของดัชนี Tech ทั้งเดือน",
        "sp500": "สะท้อนต้นทุนทางการเงินรวมของบริษัทจดทะเบียนในดัชนี และสภาพคล่องส่วนเกินในระบบการเงิน",
        "dow": "หุ้นสถาบันการเงิน (JPM, GS) และกลุ่มอุตสาหกรรมใน Dow ไวต่อการส่งสัญญาณเรื่อง Balance Sheet (QT) และ Neutral Rate",
        "intermarket": "มักเกิด Whipsaw รุนแรงตอน 14:00 NY และเกิดทิศทางแท้จริงตอนประธาน Fed ตอบคำถามสื่อช่วง 14:30 NY",
        "hot_direction": "Hawkish (ส่งสัญญาณคงดอกเบี้ยนาน/ขึ้นต่อ/กังวลเงินเฟ้อ) → NQ, ES, YM ร่วงลงทั้งกระดาน",
        "cool_direction": "Dovish (ส่งสัญญาณพร้อมผ่อนคลาย/กังวลตลาดแรงงานชะลอ) → ตลาดหุ้นระเบิดขึ้นทำจุดสูงสุดใหม่",
        "inline_direction": "คำศัพท์และน้ำเสียง (Tone) ในช่วงถาม-ตอบ (Q&A) ของประธาน Fed จะเป็นตัวขับเคลื่อนตลาดอย่างแท้จริง"
    },
    "retail sales": {
        "full_name": "US Retail Sales (MoM)",
        "category": "Consumption",
        "verdict_mode": "growth_activity",
        "description": "ยอดค้าปลีก ชี้วัดการใช้จ่ายของผู้บริโภค ซึ่งคิดเป็นเกือบ 70% ของ GDP สหรัฐฯ",
        "subcomponents": [
            "1. Control Group (Core-Core Retail): ไม่รวมยานยนต์ น้ำมัน อาหาร วัสดุก่อสร้าง นำไปคำนวณ GDP Personal Consumption โดยตรง",
            "2. Retail Sales ex-Autos & Gas: กำลังซื้อสินค้าบริโภคที่แท้จริง ตัดความผันผวนของราคาน้ำมันโลกออก",
            "3. Food Services & Drinking: ตัวชี้วัดการบริโภคภาคบริการนอกบ้าน (Discretionary Services)"
        ],
        "nas100": "สะท้อนกำลังซื้อด้านฮาร์ดแวร์ สินค้าอิเล็กทรอนิกส์ และ E-commerce (เช่น AMZN, AAPL) แต่หากร้อนเกินไปอาจดัน Yield ขึ้น",
        "sp500": "มีผลโดยตรงต่อกลุ่ม Consumer Discretionary และ Consumer Staples สะท้อนว่าผู้บริโภคยังแบกรับเศรษฐกิจได้หรือไม่",
        "dow": "Dow Jones มีความไวสูงมากต่อ Retail Sales ผ่านหุ้นค้าปลีกยักษ์ใหญ่อย่าง Home Depot (HD), Walmart (WMT), Nike (NKE)",
        "intermarket": "ยอดค้าปลีกแกร่ง → ตอกย้ำเศรษฐกิจไม่ถดถอย หนุน DXY แข็งค่า / หดตัวแรง → Yield ร่วงจากความกลัว Recession",
        "hot_direction": "ผู้บริโภคยังแข็งแกร่ง (No Landing) หนุนความเชื่อมั่นกำไร แต่อาจชะลอการลดดอกเบี้ย",
        "cool_direction": "ชะลอตัวเบาๆ ช่วยลดแรงกดดันเงินเฟ้อ แต่หากติดลบหนักจะเกิด Growth Scare กดดันหุ้นค้าปลีกและ Cyclicals",
        "inline_direction": "ตลาดจะโฟกัสไปที่ Control Group (Core Retail Sales) ซึ่งใช้คำนวณตัวเลข GDP โดยตรง"
    },
    "gdp": {
        "full_name": "Advance GDP (QoQ Annualized)",
        "category": "Growth",
        "verdict_mode": "growth_activity",
        "description": "อัตราการเติบโตทางเศรษฐกิจของสหรัฐฯ แบบรายไตรมาส",
        "subcomponents": [
            "1. Real PCE (Personal Consumption Expenditures): สัดส่วน 70% ของเศรษฐกิจ ต้องดูว่าเติบโตอย่างยั่งยืนหรือไม่",
            "2. Gross Private Domestic Investment: การลงทุนในเครื่องจักร เทคโนโลยี AI และสต็อกสินค้าของภาคธุรกิจ",
            "3. GDP Price Index & Core PCE QoQ: มาตรวัดเงินเฟ้อที่ซ่อนอยู่ในรายงาน GDP"
        ],
        "nas100": "ชอบการเติบโตที่สมดุล หาก GDP สูงเกิน 3% พร้อม GDP Price Index สูง อาจจุดชนวนความกังวลเรื่องดอกเบี้ย",
        "sp500": "ตัวขับเคลื่อนหลักของการเติบโตของรายได้ (Top-line Revenue Growth) ของบริษัทขนาดใหญ่",
        "dow": "สะท้อนความต้องการเครื่องจักร การขนส่ง และสินค้าอุตสาหกรรมหนักโดยตรง",
        "intermarket": "GDP เหนือคาดหมาย → ดอลลาร์แข็งค่าจากความโดดเด่นของเศรษฐกิจสหรัฐฯ (US Exceptionalism)",
        "hot_direction": "สะท้อนเศรษฐกิจแข็งแกร่ง ลดโอกาส Recession แต่อาจชะลอการลดดอกเบี้ยของ Fed",
        "cool_direction": "หาก GDP ต่ำกว่าคาดมากหรือติดลบ จะจุดกระแส Growth Scare กลัวเศรษฐกิจถดถอย",
        "inline_direction": "ตลาดจะแยกดูไส้ในระหว่าง Personal Consumption กับ GDP Price Index"
    },
    "ism": {
        "full_name": "ISM Manufacturing / Services PMI",
        "category": "Business Activity",
        "verdict_mode": "growth_activity",
        "description": "ดัชนีผู้จัดการฝ่ายจัดซื้อภาคการผลิตและบริการ ระดับ 50 คือเส้นแบ่งระหว่างการขยายตัวและการหดตัว",
        "subcomponents": [
            "1. Prices Paid Index: ดัชนีต้นทุนราคาที่ผู้ประกอบการจ่าย เป็นตัวทำนายเงินเฟ้อล่วงหน้า 1-2 เดือน",
            "2. New Orders Index: ดัชนีคำสั่งซื้อใหม่ ชี้วัดโมเมนตัมเศรษฐกิจในไตรมาสถัดไป",
            "3. Employment Sub-index: ดัชนีการจ้างงานภาคการผลิต/บริการ ชี้วัดภาวะตึงตัวของแรงงาน"
        ],
        "nas100": "ภาคบริการ (Services PMI) มีความสำคัญสูงเพราะคิดเป็นสัดส่วนใหญ่ของเศรษฐกิจ และไส้ใน 'Prices Paid' เป็นมาตรวัดเงินเฟ้อล่วงหน้า",
        "sp500": "สะท้อนความเชื่อมั่นและการส่งคำสั่งซื้อใหม่ (New Orders) ของผู้บริหารบริษัทชั้นนำ",
        "dow": "ภาคการผลิต (Manufacturing PMI) มีผลกระทบต่อหุ้น Dow Jones โดยตรงอย่างมีนัยสำคัญ",
        "intermarket": "ISM Services > 53 + Prices Paid พุ่ง → DXY แข็งค่า, Yield ปรับตัวขึ้น / หลุดต่ำกว่า 47 → Risk-Off",
        "hot_direction": "กิจกรรมทางเศรษฐกิจขยายตัวดี หนุนหุ้นกลุ่ม Cyclicals และ Industrials แต่อาจกดดันด้านดอกเบี้ย",
        "cool_direction": "หากดัชนีหลุดต่ำกว่า 47 ตลาดจะกังวล Growth Scare และการหดตัวของเศรษฐกิจ",
        "inline_direction": "พิจารณาองค์ประกอบย่อย: New Orders (แนวโน้มข้างหน้า) vs Prices Paid (เงินเฟ้อ)"
    },
    "jobless claims": {
        "full_name": "Initial Jobless Claims",
        "category": "Labor Flow",
        "verdict_mode": "labor_claims",
        "description": "จำนวนผู้ขอรับสวัสดิการว่างงานรายสัปดาห์ เป็น High-Frequency Data ที่รายงานทุกวันพฤหัสบดี",
        "subcomponents": [
            "1. Continuing Claims: จำนวนผู้ขอรับสวัสดิการต่อเนื่อง ชี้วัดความยากง่ายในการหางานใหม่ของผู้ว่างงาน",
            "2. 4-Week Moving Average: ค่าเฉลี่ย 4 สัปดาห์ เพื่อกรองสัญญาณรบกวน (Noise) รายสัปดาห์",
            "3. State-level Spikes: ดูว่ามีรัฐใหญ่แห่งใดที่เกิดการปลดพนักงานผิดปกติหรือไม่"
        ],
        "nas100": "ช่วยบอกทิศทางตลาดแรงงานแบบ Real-time ก่อนตัวเลข NFP รายเดือน",
        "sp500": "ใช้ประเมินเสถียรภาพรายได้ของผู้บริโภค",
        "dow": "ตอบสนองต่อแนวโน้มการปลดพนักงานในภาคอุตสาหกรรม",
        "intermarket": "ตัวเลขต่ำกว่าคาดมาก → ตลาดแรงงานตึงตัว หนุน DXY / พุ่งเกินคาดมาก → กังวลตลาดแรงงานชะลอ",
        "hot_direction": "ตัวเลขต่ำกว่าคาด = คนตกงานน้อยมาก = ตลาดแรงงานยังตึงตัว ไม่เอื้อให้ Fed รีบลดดอกเบี้ย",
        "cool_direction": "ตัวเลขขยับขึ้นเล็กน้อย = แรงงานคลายความตึงตัว (Dovish) แต่ถ้าพุ่งแรงผิดปกติจะกลายเป็น Growth Scare",
        "inline_direction": "หากตัวเลขใกล้เคียงคาดและ 4-Week Average นิ่ง ตลาดจะรอปัจจัยหลักอื่น"
    },
    "jolts": {
        "full_name": "JOLTS Job Openings",
        "category": "Employment",
        "verdict_mode": "growth_activity",
        "description": "จำนวนตำแหน่งงานเปิดรับใหม่ของสหรัฐฯ ใช้ประเมินความต้องการแรงงานส่วนเกินเทียบกับจำนวนผู้ว่างงาน",
        "subcomponents": [
            "1. Quits Rate: อัตราการลาออกเพื่อเปลี่ยนงาน สะท้อนความมั่นใจของแรงงานและแรงกดดันค่าจ้าง",
            "2. Layoffs & Discharges: อัตราการเลิกจ้างจริงทั่วประเทศ",
            "3. Openings-to-Unemployed Ratio: สัดส่วนงานเปิดรับต่อคนว่างงานที่ Fed ติดตามใกล้ชิด"
        ],
        "nas100": "ตำแหน่งงานเปิดรับที่ลดลงอย่างสมดุล (ไม่เกิดการเลิกจ้างพุ่ง) เป็นผลดีต่อ Tech ผ่าน Yield ที่ลดลง",
        "sp500": "ชี้วัดความต้องการแรงงานของภาคธุรกิจโดยรวม",
        "dow": "สะท้อนการจ้างงานในกลุ่มบริการ สุขภาพ และการผลิต",
        "intermarket": "JOLTS สูงกว่าคาดมาก → DXY & US2Y ดีดขึ้น / ต่ำกว่าคาด → Yield อ่อนตัว",
        "hot_direction": "ความต้องการแรงงานยังตึงตัว หนุน DXY และกดดันโอกาสลดดอกเบี้ย",
        "cool_direction": "ดีมานด์แรงงานคลายตัว ลดแรงกดดันค่าจ้าง (หาก Quits Rate นิ่งและ Layoffs ต่ำ)",
        "inline_direction": "ตลาดจับตา Quits Rate และ Layoffs Rate เป็นตัวชี้ขาด"
    },
    "adp": {
        "full_name": "ADP Non-Farm Employment Change",
        "category": "Employment",
        "verdict_mode": "growth_activity",
        "description": "ตัวเลขการจ้างงานภาคเอกชนของ ADP ประกาศล่วงหน้าก่อน NFP 2 วัน เพื่อตั้งความคาดหวังตลาดแรงงาน",
        "subcomponents": [
            "1. Job-Stayers vs Job-Changers Pay Growth: การเติบโตของค่าจ้างผู้ที่อยู่เดิมเทียบกับผู้ย้ายงาน",
            "2. Small vs Large Business Hiring: ดูว่าธุรกิจขนาดเล็กเริ่มชะลอจ้างงานหรือไม่",
            "3. Leisure & Hospitality vs Tech Hiring: แรงขับเคลื่อนการจ้างงานรายเซกเตอร์"
        ],
        "nas100": "มักสร้างความผันผวนระยะสั้นผ่าน US2Y Yield ก่อนตลาดปรับความคาดหวังเข้าสู่ NFP วันศุกร์",
        "sp500": "ส่งสัญญาณสุขภาพการจ้างงานภาคเอกชนและต้นทุนค่าจ้าง",
        "dow": "สะท้อนการจ้างงานในภาคบริการ การก่อสร้าง และการผลิต",
        "intermarket": "ADP ฉีกจากคาดการณ์แรง → ปรับทิศทาง DXY & US2Y ทันทีก่อน NFP",
        "hot_direction": "การจ้างงานภาคเอกชนแข็งแกร่ง กังวล NFP ออกร้อนตาม → หนุน DXY กดดัน NQ",
        "cool_direction": "ภาคเอกชนจ้างงานชะลอตัว → กด Yield ลงหนุน Tech",
        "inline_direction": "ตลาดรอตัวเลขยืนยันจาก Initial Jobless Claims และ NFP"
    },
    "consumer confidence": {
        "full_name": "CB Consumer Confidence",
        "category": "Consumption",
        "verdict_mode": "growth_activity",
        "description": "ดัชนีความเชื่อมั่นผู้บริโภคโดย Conference Board ที่เน้นมุมมองต่อตลาดแรงงานและรายได้ในอนาคต",
        "subcomponents": [
            "1. Present Situation vs Expectations Index: หาก Expectations ต่ำกว่า 80 มักเป็นสัญญาณเตือนชะลอตัว",
            "2. Jobs Plentiful vs Hard to Get: สะท้อนการรับรู้ความตึงตัวของตลาดแรงงานโดยตรง",
            "3. 12-Month Inflation Expectations: คาดการณ์เงินเฟ้อในสายตาผู้บริโภค"
        ],
        "nas100": "อ่อนไหวต่อองค์ประกอบ Inflation Expectations และแนวโน้มการใช้จ่าย Tech/Discretionary",
        "sp500": "ชี้วัดแนวโน้มการบริโภคภาคครัวเรือนในอีก 3-6 เดือนข้างหน้า",
        "dow": "กระทบกลุ่ม Consumer Staples, Retail และธนาคารใน Dow",
        "intermarket": "ความเชื่อมั่นพุ่ง → หนุนมุมมองเศรษฐกิจแกร่งและ DXY / ดิ่งแรง → Risk-Off",
        "hot_direction": "ผู้บริโภคมั่นใจต่อรายได้และงาน → สนับสนุนกำไรบริษัทแต่อาจหนุน Yield",
        "cool_direction": "ความเชื่อมั่นหดตัวแรง → กังวลกำลังซื้อชะลอตัว (Growth Scare)",
        "inline_direction": "ตลาดจับตาสัดส่วน Jobs Plentiful และคาดการณ์เงินเฟ้อ 1 ปี"
    },
    "michigan": {
        "full_name": "UoM Consumer Sentiment & Inflation Expectations",
        "category": "Consumption",
        "verdict_mode": "growth_activity",
        "description": "ดัชนีความเชื่อมั่นผู้บริโภคมหาวิทยาลัยมิชิแกน จุดเด่นสำคัญคือตัวเลขคาดการณ์เงินเฟ้อระยะสั้น-ยาวที่ Fed จับตา",
        "subcomponents": [
            "1. 5-Year Inflation Expectations: คาดการณ์เงินเฟ้อระยะยาว หากหลุดเกิน 3.2% Fed จะกังวล Inflation Unanchoring",
            "2. 1-Year Inflation Expectations: ความอ่อนไหวต่อราคาน้ำมันและค่าครองชีพปัจจุบัน",
            "3. Current Conditions vs Consumer Expectations: ชี้วัดทิศทางกำลังซื้อ"
        ],
        "nas100": "หาก 5-Year Inflation Expectations พุ่งขึ้น จะกดดัน NQ หนักกว่าตัวเลข Sentiment รวม",
        "sp500": "ตอบรับตามสมดุลระหว่างความเชื่อมั่นผู้บริโภคกับความกังวลเงินเฟ้อ",
        "dow": "ไวต่อภาวะการบริโภคและต้นทุนสินเชื่อครัวเรือน",
        "intermarket": "5Y Inflation Exp พุ่ง → US10Y & DXY ดีดแรงทันที",
        "hot_direction": "ความเชื่อมั่นดี (ระวังหากตัวเลขคาดการณ์เงินเฟ้อพุ่งตามจะกดดันหุ้น)",
        "cool_direction": "ความเชื่อมั่นตกต่ำหรือเงินเฟ้อคาดการณ์ลดลง → Yield อ่อนตัว",
        "inline_direction": "โฟกัสหลักอยู่ที่ 5-Year Inflation Expectations"
    },
    "durable goods": {
        "full_name": "US Durable Goods Orders",
        "category": "Growth",
        "verdict_mode": "growth_activity",
        "description": "ยอดสั่งซื้อสินค้าคงทน สะท้อนการลงทุนระยะยาวของภาคธุรกิจ (Capex) และคำสั่งซื้อภาคอุตสาหกรรม",
        "subcomponents": [
            "1. Core Capital Goods (Non-Defense ex-Air): มาตรวัดการลงทุนจริงของภาคธุรกิจ (Business Capex)",
            "2. Transportation / Boeing Orders: มักผันผวนสูงจนบิดเบือนตัวเลข Headline",
            "3. Shipments of Capital Goods: นำไปคำนวณ GDP Equipment Investment โดยตรง"
        ],
        "nas100": "Core Capital Goods ที่แข็งแกร่งสะท้อนงบลงทุนด้านอุปกรณ์และโครงสร้างพื้นฐานเทคโนโลยี",
        "sp500": "ชี้วัดรอบการลงทุนของภาคอุตสาหกรรมและบริษัทขนาดใหญ่",
        "dow": "มีผลโดยตรงต่อหุ้นอุตสาหกรรมหนัก การบิน และเครื่องจักรใน Dow (เช่น CAT, BA, HON)",
        "intermarket": "Core Capex แข็งแกร่ง → หนุน US Exceptionalism & DXY",
        "hot_direction": "ภาคธุรกิจยังลงทุนต่อเนื่อง หนุนหุ้นกลุ่ม Industrials & Value",
        "cool_direction": "การลงทุนภาคเอกชนชะลอ กดดัน Dow และหุ้นวัฏจักร",
        "inline_direction": "ตลาดตัดหมวด Transportation ออกแล้วดูเฉพาะ Core Capital Goods (ex-Air)"
    }
}


MEMORY_FILE = PROJECT_ROOT / "data" / "calendar" / "macro_memory.json"

# Macro Causal Chain Reaction Map (การคิดวิเคราะห์เชิงลูกโซ่เศรษฐกิจ / Domino Effect)
MACRO_CHAIN_MAP = {
    "core cpi": {
        "depends_on": ["ppi", "nonfarm", "cpi"],
        "leads_to": ["fomc", "core pce"],
        "forward_prompt": "Core CPI เป็นตัวแปรหลักที่ส่งผ่านเข้าสู่ Core PCE และกำหนดน้ำเสียง Dot Plot ของ FOMC",
        "backward_prompt": "เชื่อมโยงกับต้นทุนภาคบริการใน PPI และแรงกดดันค่าจ้างจาก NFP"
    },
    "cpi": {
        "depends_on": ["ppi", "nonfarm", "oil"],
        "leads_to": ["fomc", "pce"],
        "forward_prompt": "ตัวเลข CPI นี้จะส่งผลต่อการตัดสินใจเรื่อง Dot Plot ในการประชุม FOMC และตัวเลข Core PCE อย่างมีนัยสำคัญ",
        "backward_prompt": "พิจารณาการส่งผ่านต้นทุนจาก PPI รอบก่อนหน้า และค่าจ้างแรงงานจาก NFP เป็นตัวเร่งเงินเฟ้อภาคบริการ"
    },
    "core pce": {
        "depends_on": ["cpi", "ppi"],
        "leads_to": ["fomc"],
        "forward_prompt": "Core PCE เป็นเป้าหมายทางการ 2% ของ Fed ผลลัพธ์นี้จะล็อกท่าทีของประธาน Fed ในการประชุม FOMC ทันที",
        "backward_prompt": "Core PCE สะท้อนไส้ในของ CPI และ PPI โดยเฉพาะค่ารักษาพยาบาลและค่าบริการการเงิน"
    },
    "pce": {
        "depends_on": ["cpi", "ppi"],
        "leads_to": ["fomc"],
        "forward_prompt": "Core PCE เป็นเป้าหมายทางการ 2% ของ Fed ผลลัพธ์นี้จะล็อกท่าทีของประธาน Fed ในการประชุม FOMC ทันที",
        "backward_prompt": "Core PCE สะท้อนไส้ในของ CPI และ PPI โดยเฉพาะค่ารักษาพยาบาลและค่าบริการการเงิน"
    },
    "ppi": {
        "depends_on": ["ism", "crude oil"],
        "leads_to": ["cpi", "pce", "fomc"],
        "forward_prompt": "PPI เป็นดัชนีชี้นำ (Leading Indicator) ที่หมวด Services จะถูกนำไปคำนวณ Core PCE โดยตรง",
        "backward_prompt": "สะท้อนแรงกดดันด้านซัพพลายเชนและดัชนี Prices Paid จาก ISM"
    },
    "retail sales": {
        "depends_on": ["nonfarm", "cpi"],
        "leads_to": ["gdp", "fomc"],
        "forward_prompt": "ยอดค้าปลีกสะท้อน 70% ของ GDP หากยังคงแข็งแกร่ง จะลดความจำเป็นที่ Fed ต้องรีบผ่อนคลายนโยบายการเงินในการประชุม FOMC",
        "backward_prompt": "กำลังซื้อของผู้บริโภคขึ้นอยู่กับอัตราการจ้างงานและค่าจ้างจริง (Real Wages หลังหักเงินเฟ้อ)"
    },
    "nonfarm": {
        "depends_on": ["initial jobless claims", "adp", "jolts", "ism"],
        "leads_to": ["retail sales", "cpi", "fomc"],
        "forward_prompt": "การเติบโตของค่าจ้าง (Hourly Earnings) จะส่งไม้ต่อไปยังยอดค้าปลีกและเงินเฟ้อภาคบริการ (SuperCore Inflation)",
        "backward_prompt": "ดูสัญญาณชี้นำล่วงหน้าจากยอดผู้ขอรับสวัสดิการว่างงานรายสัปดาห์ (Jobless Claims), ADP และ JOLTS"
    },
    "unemployment": {
        "depends_on": ["initial jobless claims", "jolts"],
        "leads_to": ["fomc", "retail sales"],
        "forward_prompt": "อัตราว่างงานที่ขยับเปลี่ยนจะกำหนดน้ำหนักของ Fed ระหว่างเป้าเงินเฟ้อกับเป้าการจ้างงานเต็มที่",
        "backward_prompt": "อิงสัญญาณความตึงตัวจาก Jobless Claims รายสัปดาห์"
    },
    "jolts": {
        "depends_on": ["initial jobless claims"],
        "leads_to": ["nonfarm", "fomc"],
        "forward_prompt": "Quits Rate และสัดส่วนตำแหน่งงานเปิดรับช่วยประเมินแรงกดดันค่าจ้างในรายงาน NFP และจุดยืน Fed",
        "backward_prompt": "สะท้อนสมดุลอุปสงค์-อุปทานแรงงานก่อนการประกาศ NFP"
    },
    "adp": {
        "depends_on": ["initial jobless claims"],
        "leads_to": ["nonfarm"],
        "forward_prompt": "ADP ทำหน้าที่ปรับความคาดหวังของตลาดก่อนรายงาน NFP ทางการในวันศุกร์",
        "backward_prompt": "เชื่อมโยงกับเทรนด์การขอรับสวัสดิการว่างงานรายสัปดาห์"
    },
    "fomc minutes": {
        "depends_on": ["fomc", "cpi", "nonfarm"],
        "leads_to": ["nas100", "sp500", "us10y"],
        "forward_prompt": "รายละเอียดความเห็นกรรมการ Fed จะกำหนดกรอบความคาดหวังดอกเบี้ยก่อนตัวเลขเงินเฟ้อและจ้างงานชุดถัดไป",
        "backward_prompt": "ขยายความเหตุผลเบื้องหลังมติ FOMC รอบล่าสุด"
    },
    "fed chair": {
        "depends_on": ["cpi", "pce", "nonfarm"],
        "leads_to": ["fomc", "nas100", "us10y"],
        "forward_prompt": "น้ำเสียงของประธาน Fed จะปรับราคาตลาดพันธบัตร (US2Y/US10Y) และความคาดหวัง FOMC ทันที",
        "backward_prompt": "ตอบสนองต่อชุดข้อมูลเงินเฟ้อและการจ้างงานล่าสุด"
    },
    "warsh": {
        "depends_on": ["cpi", "pce", "nonfarm"],
        "leads_to": ["fomc", "nas100", "us10y"],
        "forward_prompt": "น้ำเสียงของ Kevin Warsh จะปรับราคาตลาดพันธบัตร (US2Y/US10Y) และความคาดหวัง FOMC ทันที",
        "backward_prompt": "ตอบสนองต่อชุดข้อมูลเงินเฟ้อและการจ้างงานล่าสุด"
    },
    "powell": {
        "depends_on": ["cpi", "pce", "nonfarm"],
        "leads_to": ["fomc", "nas100", "us10y"],
        "forward_prompt": "น้ำเสียงของประธาน Fed จะปรับราคาตลาดพันธบัตร (US2Y/US10Y) และความคาดหวัง FOMC ทันที",
        "backward_prompt": "ตอบสนองต่อชุดข้อมูลเงินเฟ้อและการจ้างงานล่าสุด"
    },
    "fomc": {
        "depends_on": ["cpi", "pce", "nonfarm", "retail sales", "gdp"],
        "leads_to": ["nas100", "sp500", "dow", "dxy", "us10y"],
        "forward_prompt": "การตัดสินใจของ Fed และ Dot Plot จะกำหนดทิศทางสภาพคล่องและ Discount Rate ของตลาดหุ้นทั่วโลกทั้งไตรมาส",
        "backward_prompt": "Fed ชั่งน้ำหนักระหว่างเงินเฟ้อ (CPI/PCE) ที่ยังหนืด กับการชะลอตัวของตลาดแรงงาน (NFP) เพื่อหาจุดสมดุล Soft Landing"
    },
    "jobless claims": {
        "depends_on": [],
        "leads_to": ["nonfarm", "fomc"],
        "forward_prompt": "ตัวเลขความถี่สูงรายสัปดาห์นี้จะส่งสัญญาณล่วงหน้าไปยังรายงานตัวเลขจ้างงาน NFP ประจำเดือน",
        "backward_prompt": "สะท้อนความตึงตัวของตลาดแรงงานแบบ Real-Time"
    },
    "gdp": {
        "depends_on": ["retail sales", "durable goods"],
        "leads_to": ["fomc"],
        "forward_prompt": "หาก GDP ยังเติบโตเหนือแนวโน้มระยะยาว (Potential Growth) จะหนุนธีม No Landing และเปิดทางให้ Fed ตรึงดอกเบี้ยนานขึ้น",
        "backward_prompt": "ขับเคลื่อนด้วยการใช้จ่ายของผู้บริโภค (Retail Sales) และการลงทุนภาคธุรกิจ (Durable Goods)"
    },
    "ism": {
        "depends_on": [],
        "leads_to": ["ppi", "nonfarm", "gdp"],
        "forward_prompt": "หมวด Prices Paid ชี้นำ PPI/CPI ส่วนหมวด New Orders ชี้นำทิศทาง GDP และกำไรภาคอุตสาหกรรม",
        "backward_prompt": "สะท้อนมุมมองผู้จัดการฝ่ายจัดซื้อแบบ Real-Time ต้นเดือน"
    },
    "consumer confidence": {
        "depends_on": ["nonfarm", "cpi"],
        "leads_to": ["retail sales", "gdp"],
        "forward_prompt": "ความเชื่อมั่นผู้บริโภคส่งสัญญาณล่วงหน้าต่อยอดค้าปลีกและการบริโภคใน GDP",
        "backward_prompt": "ขึ้นอยู่กับภาวะเงินเฟ้อค่าครองชีพและความมั่นคงของตลาดแรงงาน"
    },
    "michigan": {
        "depends_on": ["cpi"],
        "leads_to": ["fomc", "retail sales"],
        "forward_prompt": "ตัวเลขคาดการณ์เงินเฟ้อ 5 ปีในผลสำรวจมิชิแกนมีผลโดยตรงต่อความกังวลของคณะกรรมการ FOMC",
        "backward_prompt": "ได้รับอิทธิพลจากราคาพลังงานและอัตราเงินเฟ้อล่าสุด"
    },
    "durable goods": {
        "depends_on": ["ism"],
        "leads_to": ["gdp"],
        "forward_prompt": "ยอดสั่งซื้อสินค้าทุน (Core Capex) ส่งผลโดยตรงต่อตัวเลข GDP ภาคการลงทุนเอกชน",
        "backward_prompt": "สอดคล้องกับคำสั่งซื้อใหม่ใน ISM Manufacturing"
    }
}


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
) -> dict:
    """
    Generate instant post-news flash breakdown with scale-aware deviation, Growth Scare detection,
    11-year benchmark, live price snapshot, and optional Gemini AI synthesis.
    """
    kb = match_knowledge_entry(event_name)
    
    # Auto fill consensus/previous if not given
    if not consensus or not previous:
        matched_event = _find_matching_calendar_event(event_name)
        if matched_event:
            if not consensus and matched_event.get("forecast") is not None:
                consensus = format_event_value(matched_event["forecast"], matched_event.get("unit"), matched_event.get("scale"))
            if not previous and matched_event.get("previous") is not None:
                previous = format_event_value(matched_event["previous"], matched_event.get("unit"), matched_event.get("scale"))
            
    consensus_val = consensus or "N/A"
    previous_val = previous or "N/A"
    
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

    md_content = f"""# ⚡ Flash Report: {kb['full_name']}
**Verdict:** {deviation_badge}

```text
ACTUAL:    {actual}
EXPECTED:  {consensus_val} (Diff: {delta_str})
PREVIOUS:  {previous_val}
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

    cluster_flash = {
        "cluster_title": cluster_title,
        "overall_verdict": overall_verdict,
        "tldr": tldr,
        "items": items,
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
