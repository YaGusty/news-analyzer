# 🔴 News Analyzer V2.0

ระบบวิเคราะห์ คาดการณ์ และรายงานข่าวเศรษฐกิจสหรัฐฯ กล่องแดง (**Red Folder News**) ที่มีผลต่อดัชนี **NAS100 (NQ)**, **S&P 500 (ES)**, และ **Dow Jones (YM)** พร้อมระบบแจ้งเตือนเข้า **Discord Webhook** แบบ Rich Embeds อัตโนมัติ, สถิติย้อนหลัง 11 ปี (`2015–2025`), Auto Live Reaction Tracker และระบบวิเคราะห์แบบ Hybrid (Rule Engine + Optional Gemini AI)

---

## 🚀 ฟังก์ชันหลัก (Core Features)

1. **🔴 Red Folder Calendar & Cluster Fetcher:** ดึงตารางข่าวเศรษฐกิจสำคัญของสหรัฐฯ อัตโนมัติ แปลงเวลาไทย (BKK UTC+7) และเวลานิวยอร์ก (ET) คำนวณ Deviation ข้ามสเกลหน่วย (`K`/`M`/`B`) และจัดกลุ่มข่าวที่ออกพร้อมกัน
2. **🔮 Hybrid Macro Forecasting & 11-Year Benchmark:** วิเคราะห์ความสำคัญรายดัชนี (NQ, ES, YM) 3 ฉากทัศน์ แนบสถิติปฏิกิริยาราคาจริงย้อนหลัง 11 ปี (`2015–2025`) พร้อมเสริมบทวิเคราะห์เชิงลึกด้วย **Gemini AI** อัตโนมัติเมื่อตั้งค่า `GEMINI_API_KEY`
3. **⚡ Post-News Flash & Growth Scare Detection:** ประเมินตัวเลขจริงทันทีหลังประกาศ แยกโหมดเงินเฟ้อ (Inflation) vs เศรษฐกิจถดถอย (Growth Scare) พร้อม Snapshot ราคาตลาด ณ วินาทีออกข่าว
4. **📈 Auto Live Reaction Tracker (`T-1m -> T+60m`):** Daemon เก็บราคาตลาดจริงอัตโนมัติที่ `T-1m`, `T+5m`, `T+15m`, `T+60m` ลง `data/calendar/live_reactions.json` และส่งการ์ด Market Reality Check เข้า Discord
5. **💬 Resilient Discord Webhook & Daily Brief:** รองรับ Rate Limit Retry (HTTP 429), ส่ง **Daily Morning Brief** เวลา 08:00 น., **Cluster Forecast/Flash** รวมข่าวออกพร้อมกันในการ์ดเดียว และ **Weekly Radar** ทุกเช้าวันจันทร์

---

## 🛠️ การตั้งค่าเริ่มต้น (Setup)

### 1. ตั้งค่า Discord Webhook
1. ใน Discord ไปที่ห้องที่ต้องการรับการแจ้งเตือน → กดรูปฟันเฟือง **Edit Channel**
2. ไปที่แถบ **Integrations** → เลือก **Webhooks** → กด **New Webhook**
3. ตั้งชื่อบอท (เช่น `News Analyzer`) แล้วกด **Copy Webhook URL**
4. เปิดไฟล์ `.env` แล้ววาง URL ลงไป:
   ```env
   DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/123456789/abcdef...
   ```

### 2. ทดสอบการเชื่อมต่อ
```bash
python scripts/main.py test-discord
```

---

## 📖 วิธีใช้งานผ่านคำสั่ง CLI (Usage)

### 1. ดูตารางข่าวกล่องแดง (Calendar)
```bash
# ดูข่าวกล่องแดงทั้งสัปดาห์
python scripts/main.py calendar

# ดูข่าวเฉพาะวันนี้
python scripts/main.py calendar --today

# ดูข่าวทั้งสัปดาห์พร้อมส่งสรุปเข้า Discord
python scripts/main.py calendar --discord
```

### 2. วิเคราะห์และคาดการณ์ก่อนข่าวออก (Pre-News Forecast)
```bash
# วิเคราะห์ข่าว Retail Sales ล่วงหน้า
python scripts/main.py forecast "Retail Sales"

# วิเคราะห์พร้อมส่งการ์ดเข้า Discord
python scripts/main.py forecast "Retail Sales" --discord

# วิเคราะห์ข่าว CPI โดยระบุตัวเลขคาดการณ์เอง
python scripts/main.py forecast "CPI" --consensus "2.6%" --previous "2.4%" --discord
```

### 3. วิเคราะห์ด่วนหลังตัวเลขออก (Post-News Flash)
```bash
# วิเคราะห์ตัวเลขจริงที่เพิ่งประกาศ พร้อมส่งเข้า Discord
python scripts/main.py flash "Retail Sales" "0.4%" --discord
```

### 4. ตรวจสอบ Market Pulse แบบเรียลไทม์ (DXY, US10Y, US2Y, VIX, WTI, GOLD, NQ, ES, YM)
```bash
# ดูบรรยากาศตลาดและตัวเลขอ้างอิงก่อนข่าวออก (ดึงพร้อมกันแบบขนาน)
python scripts/main.py pulse

# ดูหรือส่ง Daily Morning Brief ประจำวันนี้
python scripts/main.py daily --discord

# ดูสถิติปฏิกิริยาราคาย้อนหลังเฉพาะประเภทข่าว (2015-2025)
python scripts/main.py reaction --event CPI
```

### 5. เปิดระบบมอนิเตอร์และส่งแจ้งเตือนอัตโนมัติ (Automated Scheduler)
```bash
# เช็ครอบเดียว (Single Tick) เหมาะกับตั้ง Task Scheduler หรือ Cron
python scripts/main.py scheduler --check-once

# รัน Background มอนิเตอร์อัตโนมัติ (Cluster Sniping + Auto Reaction Tracker)
python scripts/main.py scheduler --daemon --interval 60

# รันชุดทดสอบอัตโนมัติ (Automated Test Suite)
python -m pytest -v
```

---

## 🤖 การใช้งานร่วมกับ AI (Antigravity Workspace Skills)

เมื่อใช้งานผ่าน Antigravity ระบบจะตรวจจับกฎของโปรเจกต์จาก `GEMINI.md` (หรือ `AGENTS.md`) และโหลด Skills จาก `.agents/skills/` โดยอัตโนมัติ:
- `news-calendar` — ดูตารางข่าวกล่องแดงสัปดาห์นี้หรือวันนี้
- `news-forecast` — วิเคราะห์เจาะลึกข่าวเศรษฐกิจล่วงหน้า
- `post-news` — วิเคราะห์ด่วนหลังตัวเลขจริงออก
- `weekly-radar` — ส่งสรุปตารางข่าวทั้งสัปดาห์เข้า Discord
- `discord-alert` — ทดสอบและจัดการการแจ้งเตือน Discord

---

## 📂 โครงสร้างโฟลเดอร์

```text
news-analyzer/
├── .env                  # ตั้งค่า Discord Webhook URL
├── config.json           # การตั้งค่า Timezone, ดัชนีเป้าหมาย และ Keywords
├── GEMINI.md             # กฎและขอบเขตของโปรเจกต์สำหรับ Antigravity
├── AGENTS.md             # กฎมาตรฐาน Multi-Agent Instructions
├── scripts/
│   ├── calendar_fetcher.py # ดึงตารางข่าว คำนวณ Deviation และจัดกลุ่มคลัสเตอร์
│   ├── analyzer.py         # โมเดลวิเคราะห์มหภาค 11-Year Benchmark และ Growth Scare
│   ├── ai_synthesizer.py   # (Optional) Gemini AI Macro Synthesis แบบ Hybrid
│   ├── discord_notifier.py # ส่ง Rich Embed เข้า Discord พร้อม Retry/Backoff
│   ├── market_pulse.py     # ดึง Market Pulse แบบขนาน (NQ, ES, YM, DXY, US10Y, US2Y, WTI, GOLD)
│   ├── reaction_logger.py  # สถิติ 2015-2025 และบันทึกปฏิกิริยาสด T-1m -> T+60m
│   ├── alert_scheduler.py  # 24/7 Cluster Sniping, Daily Brief & Auto Reaction Tracker
│   └── main.py             # จุดรวมคำสั่ง Master CLI
├── tests/                  # ชุดทดสอบอัตโนมัติ (pytest)
├── data/
│   ├── calendar/           # แคชตารางข่าวเศรษฐกิจ
│   └── reports/            # บันทึกไฟล์บทวิเคราะห์ Markdown
└── .agents/skills/       # Antigravity Workspace Skills
```
