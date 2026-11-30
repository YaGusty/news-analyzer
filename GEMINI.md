# Project: News Analyzer

**What this is:** ระบบค้นหาข้อมูล คาดการณ์ วิเคราะห์ข่าวเศรษฐกิจสหรัฐฯ กล่องแดง (Red Folder News) ที่ส่งผลต่อ **NAS100**, **S&P 500**, และ **Dow Jones** พร้อมระบบส่งสรุปและแจ้งเตือนเข้า **Discord** โดยอัตโนมัติ

## กฎและขอบเขตของโปรเจกต์ (Scope & Principles)

1. **เน้นที่ข่าวอย่างเดียว (Pure News & Macro Intelligence):**
   - โฟกัสที่: การหาข้อมูล, การคาดการณ์ (Forecast), การวิเคราะห์ผลกระทบเชิงมหภาค (Macro Analysis) และการแจ้งเตือนเข้า Discord
   - **ไม่ต้องทำเรื่องการเทรด:** ไม่ยุ่งกับ Position, Lot Size, จุดเข้าซื้อ, Stop Loss หรือกลยุทธ์การกดออเดอร์
2. **ดัชนีและสินทรัพย์เป้าหมาย:**
   - **NAS100 (NQ / QQQ):** หุ้นเทคโนโลยีและการเติบโต ไวต่ออัตราผลตอบแทนพันธบัตร (Yield) และ P/E Valuation
   - **S&P 500 (ES / SPY):** ดัชนีภาพรวมตลาด บาลานซ์ระหว่าง Tech, การเงิน และอุตสาหกรรม
   - **Dow Jones (YM / DIA):** หุ้นคุณค่าและวัฏจักร (Cyclicals & Industrials) ไวต่อยอดค้าปลีกและ GDP
   - **Intermarket Anchors:** DXY (Dollar Index) และ US10Y (10-Year Treasury Yield)
3. **การแปลงเวลา:**
   - ต้องระบุทั้ง **New York Time (ET)** และ **เวลาไทย (UTC+7 / BKK Time)** เสมอ
4. **Python Environment:**
   - ใช้ `python` (Python 3.13) สำหรับรันสคริปต์ใน `scripts/` ห้ามใช้ `python3`

## Directory Structure

- `scripts/`:
  - `calendar_fetcher.py` — ดึงตารางข่าวกล่องแดง (Red Folder) USD อัตโนมัติ, แปลงสเกลหน่วย K/M/B, จัดกลุ่มคลัสเตอร์
  - `analyzer.py` — วิเคราะห์ 3 Scenarios + สถิติ 11 ปี (`2015–2025`) + แยกโหมด Inflation vs Growth Scare
  - `ai_synthesizer.py` — (Optional) สังเคราะห์บทวิเคราะห์มหภาคด้วย Gemini AI (`GEMINI_API_KEY`) แบบมี fallback
  - `discord_notifier.py` — Discord Embeds (Single/Cluster/Daily/Reality Check) พร้อม 429 Retry/Backoff
  - `market_pulse.py` — ดึง Market Pulse แบบขนาน (DXY, US10Y, US2Y, VIX, WTI, GOLD, NQ, ES, YM)
  - `reaction_logger.py` — สถิติปฏิกิริยาราคา 2015–2025 และตัวบันทึกปฏิกิริยาสด `T-1m -> T+60m`
  - `alert_scheduler.py` — 24/7 Daemon, Non-blocking Cluster Sniping, Daily Brief, Auto Reaction Tracker
  - `main.py` — Master CLI จัดการทุกฟังก์ชัน
- `tests/`:
  - ชุดทดสอบอัตโนมัติ `pytest` (`python -m pytest -v`)
- `data/`:
  - `calendar/` — แคชตารางข่าวเศรษฐกิจ
  - `reports/` — รายงานวิเคราะห์คาดการณ์ (Forecast) และรายงานหลังข่าวออก (Flash Report) ในรูปแบบ Markdown
- `.agents/skills/`:
  - `news-calendar` — ดูตารางข่าวกล่องแดงวันนี้ / สัปดาห์นี้
  - `news-forecast` — หาข้อมูลและวิเคราะห์คาดการณ์ 3 ฉากทัศน์
  - `post-news` — วิเคราะห์ผลตัวเลขจริงทันทีหลังประกาศ
  - `weekly-radar` — ส่งสรุปภาพรวมข่าวสำคัญทั้งสัปดาห์เข้า Discord
  - `discord-alert` — ทดสอบหรือส่งการแจ้งเตือนเข้า Discord
- `.env`:
  - ตั้งค่า `DISCORD_WEBHOOK_URL` สำหรับส่งการแจ้งเตือน

## Workflows & CLI Commands

1. **ตรวจสอบตารางข่าวกล่องแดง:**
   - ทั้งสัปดาห์: `python scripts/main.py calendar`
   - วันนี้: `python scripts/main.py calendar --today`
   - รีเฟรชและส่ง Discord: `python scripts/main.py calendar --discord --refresh`
2. **วิเคราะห์เจาะลึกข่าวล่วงหน้า (Forecast):**
   - วิเคราะห์: `python scripts/main.py forecast "<EVENT>"`
   - ส่ง Discord: `python scripts/main.py forecast "<EVENT>" --discord`
   - กำหนด Consensus/Previous: `python scripts/main.py forecast "<EVENT>" --consensus "2.6%" --previous "2.4%" --discord`
3. **วิเคราะห์ด่วนหลังตัวเลขออก (Post-News Flash):**
   - วิเคราะห์และส่ง Discord: `python scripts/main.py flash "<EVENT>" "<ACTUAL>" --discord`
4. **Market Pulse:**
   - เช็คบรรยากาศตลาดและพันธบัตร: `python scripts/main.py pulse`
5. **Discord Alert Test:**
   - ทดสอบการเชื่อมต่อ: `python scripts/main.py test-discord`
