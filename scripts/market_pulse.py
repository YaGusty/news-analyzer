"""
Market Pulse Fetcher for News Analyzer
Fetches real-time market snapshot for:
- DXY (US Dollar Index)
- US10Y (10-Year Treasury Yield)
- VIX (Volatility Index)
- NQ=F (Nasdaq 100 Futures)
- ES=F (S&P 500 Futures)
- YM=F (Dow Jones Futures)
"""

import sys
import os
import json
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
import requests

PROJECT_ROOT = Path(__file__).resolve().parent.parent

_YAHOO_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

# Tickers to track
PULSE_TICKERS = {
    "DXY": {"symbol": "DX-Y.NYB", "name": "US Dollar Index", "category": "currency"},
    "US10Y": {"symbol": "^TNX", "name": "10-Yr US Treasury Yield", "category": "yield"},
    "US2Y": {"symbol": "2YY=F", "fallbacks": ["^IRX", "^FVX"], "name": "2-Yr US Treasury Yield", "category": "yield"},
    "VIX": {"symbol": "^VIX", "name": "CBOE Volatility Index", "category": "volatility"},
    "WTI": {"symbol": "CL=F", "name": "WTI Crude Oil Futures", "category": "commodity"},
    "GOLD": {"symbol": "GC=F", "name": "Gold Futures", "category": "commodity"},
    "NQ": {"symbol": "NQ=F", "name": "Nasdaq 100 Futures", "category": "index"},
    "ES": {"symbol": "ES=F", "name": "S&P 500 Futures", "category": "index"},
    "YM": {"symbol": "YM=F", "name": "Dow Jones Futures", "category": "index"}
}


_YIELD_TENORS = {
    "2YY=F": ("2Y", False),
    "^IRX": ("3M", True),
    "^FVX": ("5Y", True),
    "^TNX": ("10Y", False),
}


def fetch_single_quote(symbol: str, session: requests.Session = None) -> dict:
    """Fetch quote metadata from Yahoo v8 chart endpoint (no crumb required)."""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range=1d"
    client = session or requests

    try:
        resp = client.get(url, headers=_YAHOO_HEADERS, timeout=6)
        if resp.status_code == 200:
            result = resp.json().get("chart", {}).get("result", [])
            if result:
                meta = result[0].get("meta", {})
                price = meta.get("regularMarketPrice")
                prev_close = meta.get("chartPreviousClose")

                if price is not None and prev_close is not None and prev_close != 0:
                    change = price - prev_close
                    change_pct = (change / prev_close) * 100
                else:
                    change = 0.0
                    change_pct = 0.0

                return {
                    "symbol": symbol,
                    "price": price,
                    "change": change,
                    "change_pct": change_pct,
                    "change_bps": round(change * 100, 1) if price is not None else None,
                    "market_time": meta.get("regularMarketTime"),
                    "success": price is not None
                }
    except Exception as e:
        return {"symbol": symbol, "error": str(e), "success": False}

    return {"symbol": symbol, "error": "Not found", "success": False}


def fetch_quote_with_fallback(symbols: list[str], session: requests.Session = None) -> dict:
    """Try primary symbol and ordered fallbacks until a valid quote is returned."""
    last_res = {"symbol": symbols[0] if symbols else "", "error": "No symbols", "success": False}
    if session is not None:
        for sym in symbols:
            res = fetch_single_quote(sym, session=session)
            if res.get("success") and res.get("price") is not None:
                return res
            last_res = res
        return last_res

    with requests.Session() as local_sess:
        local_sess.headers.update(_YAHOO_HEADERS)
        for sym in symbols:
            res = fetch_single_quote(sym, session=local_sess)
            if res.get("success") and res.get("price") is not None:
                return res
            last_res = res
    return last_res


def _fetch_all_tickers(keys: list[str] = None) -> dict:
    """Concurrently fetch quotes for specified PULSE_TICKERS keys using thread-local sessions."""
    target_keys = keys or list(PULSE_TICKERS.keys())
    results = {}
    with ThreadPoolExecutor(max_workers=min(9, max(1, len(target_keys)))) as pool:
        future_map = {}
        for key in target_keys:
            info = PULSE_TICKERS[key]
            symbols = [info["symbol"]] + info.get("fallbacks", [])
            fut = pool.submit(fetch_quote_with_fallback, symbols, None)
            future_map[fut] = (key, info)

        for fut in as_completed(future_map):
            key, info = future_map[fut]
            try:
                data = fut.result()
            except Exception as e:
                data = {"symbol": info["symbol"], "error": str(e), "success": False}
            results[key] = (info, data)
    return results


def capture_price_snapshot() -> dict:
    """
    Fast concurrent capture of flat numeric prices for reaction tracking and flash reports.
    Returns dict with keys NQ, ES, YM, US10Y, US2Y, DXY, VIX, captured_at.
    """
    keys = ["NQ", "ES", "YM", "US10Y", "US2Y", "DXY", "VIX"]
    raw = _fetch_all_tickers(keys)
    snapshot = {"captured_at": datetime.now(timezone.utc).isoformat()}
    for k in keys:
        _, data = raw.get(k, ({}, {}))
        snapshot[k] = round(float(data["price"]), 4) if data.get("success") and data.get("price") is not None else None
    return snapshot


def get_market_pulse() -> dict:
    """Concurrently fetch current market pulse for all key intermarket assets."""
    pulse = {}
    raw = _fetch_all_tickers()

    for key, info in PULSE_TICKERS.items():
        _, data = raw.get(key, (info, {}))
        if data.get("success"):
            resolved_sym = data.get("symbol", info["symbol"])
            entry = {
                "name": info["name"],
                "symbol": resolved_sym,
                "price": data["price"],
                "change": data["change"],
                "change_pct": data["change_pct"],
            }
            if info["category"] == "yield":
                entry["change_bps"] = data.get("change_bps")
                tenor, is_fb = _YIELD_TENORS.get(resolved_sym, (key.replace("US", ""), resolved_sym != info["symbol"]))
                entry["tenor"] = tenor
                entry["is_fallback"] = is_fb
            pulse[key] = entry
        else:
            entry = {
                "name": info["name"],
                "symbol": info["symbol"],
                "price": None,
                "change": None,
                "change_pct": None,
            }
            if info["category"] == "yield":
                entry["change_bps"] = None
                tenor, _ = _YIELD_TENORS.get(info["symbol"], (key.replace("US", ""), False))
                entry["tenor"] = tenor
                entry["is_fallback"] = False
            pulse[key] = entry

    # 2s10s Yield Curve Spread (only when true 2YY=F is available)
    us10y = pulse.get("US10Y", {})
    us2y = pulse.get("US2Y", {})
    pulse["yield_spread_fallback"] = None
    if us10y.get("price") is not None and us2y.get("price") is not None:
        spread_val = round(us10y["price"] - us2y["price"], 3)
        if us2y.get("symbol") == "2YY=F" and not us2y.get("is_fallback", False):
            pulse["yield_spread_2s10s"] = spread_val
        else:
            pulse["yield_spread_2s10s"] = None
            tenor = us2y.get("tenor") or _YIELD_TENORS.get(us2y.get("symbol", ""), ("Proxy", True))[0]
            pulse["yield_spread_fallback"] = {
                "label": f"{tenor}10s",
                "value": spread_val,
            }
    else:
        pulse["yield_spread_2s10s"] = None

    # Macro Intermarket Sentiment Synthesis
    sentiment_notes = []

    # 1. Yield (bps) & Dollar Assessment
    us10y_bps = us10y.get("change_bps")
    if us10y_bps is not None and us10y_bps >= 5.0:
        sentiment_notes.append(f"US 10Y Yield พุ่ง +{us10y_bps:.1f} bps (กดดัน Valuation หุ้นเทค)")
    elif us10y_bps is not None and us10y_bps <= -5.0:
        sentiment_notes.append(f"US 10Y Yield ย่อ {us10y_bps:.1f} bps (ผ่อนคลายแรงกดดัน Tech)")

    us2y_bps = us2y.get("change_bps")
    if us2y_bps is not None and abs(us2y_bps) >= 6.0:
        dir_txt = "ดีดแรง" if us2y_bps > 0 else "ร่วงแรง"
        if us2y.get("is_fallback"):
            tenor_lbl = us2y.get("tenor", "Proxy")
            sentiment_notes.append(f"US {tenor_lbl} Yield ({us2y.get('symbol')}) {dir_txt} ({us2y_bps:+.1f} bps — ตลาด Reprice ทิศทางดอกเบี้ย Fed)")
        else:
            sentiment_notes.append(f"US2Y {dir_txt} ({us2y_bps:+.1f} bps — ตลาด Reprice ทิศทางดอกเบี้ย Fed)")

    dxy = pulse.get("DXY", {})
    if dxy.get("change_pct") is not None and dxy["change_pct"] > 0.25:
        sentiment_notes.append("ดอลลาร์ (DXY) แข็งค่า (ตึงตัวต่อสภาพคล่องโลก)")

    wti = pulse.get("WTI", {})
    if wti.get("change_pct") is not None and wti["change_pct"] >= 2.5:
        sentiment_notes.append(f"น้ำมัน WTI พุ่ง +{wti['change_pct']:.1f}% (ระวังแรงกดดันเงินเฟ้อ Headline)")

    # 2. VIX Assessment
    vix = pulse.get("VIX", {})
    if vix.get("price") is not None:
        if vix["price"] > 22:
            sentiment_notes.append("VIX สูงเกิน 22 (ตลาดระแวงและป้องกันความเสี่ยงสูง)")
        elif vix["price"] < 15:
            sentiment_notes.append("VIX ต่ำกว่า 15 (ตลาดนิ่ง ไร้ความตระหนก)")

    # 3. Equities Assessment & Pre-News Drift Skew
    nq = pulse.get("NQ", {})
    positioning_risk = "Neutral Positioning (ตลาดทรงตัวสมดุลก่อนข่าวออก ไม่เอนเอียงฝั่งใดชัดเจน)"
    macro_regime = "Goldilocks / Macro Normalcy"

    if nq.get("change_pct") is not None:
        if nq["change_pct"] >= 0.8:
            sentiment_notes.append("NQ ปรับตัวขึ้นแรงนำตลาดล่วงหน้า")
            positioning_risk = "Asymmetric Downside Risk (Priced for Perfection): ตลาดแรลลี่ดักหน้าไปแล้ว หากตัวเลขออกมาเพียง In-line หรือ Hot เล็กน้อย อาจเผชิญแรง Sell-on-fact ทันที"
        elif nq["change_pct"] <= -0.8:
            sentiment_notes.append("NQ ถูกเทขายซึมซับความกลัวนำตลาด")
            positioning_risk = "Asymmetric Upside Risk (Priced for Fear): ตลาดซึมซับความกลัวไปล่วงหน้า หากตัวเลขไม่ออกมาแย่กว่าคาด มีโอกาสเกิด Short Squeeze / Relief Rally รวดเร็ว"

    # Macro Regime Context Identification
    if us10y.get("price") is not None and us10y["price"] > 4.5:
        macro_regime = "Yield Dominance (ดอกเบี้ยและบอนด์ยีลด์ระดับสูงเป็นตัวบงการ Valuation ของหุ้น Growth)"
    elif vix.get("price") is not None and vix["price"] > 24:
        macro_regime = "High Volatility / Growth Recession Fear (ตลาดกังวลความเสี่ยงเศรษฐกิจถดถอยและสภาพคล่อง)"
    else:
        macro_regime = "Equilibrium / Disinflation Watch (ตลาดตอบสนองตามตรรกะดอกเบี้ยแท้จริง)"

    pulse["sentiment_summary"] = " | ".join(sentiment_notes) if sentiment_notes else "สภาวะตลาดอยู่ในเกณฑ์ปกติก่อนการประกาศตัวเลข"
    pulse["positioning_risk"] = positioning_risk
    pulse["macro_regime"] = macro_regime
    return pulse


def format_pulse_text(pulse: dict) -> str:
    """Format market pulse into a clean text block."""
    lines = []
    lines.append("[PRE-NEWS MARKET PULSE & POSITIONING]")

    dxy = pulse.get("DXY", {})
    us10y = pulse.get("US10Y", {})
    us2y = pulse.get("US2Y", {})
    vix = pulse.get("VIX", {})
    wti = pulse.get("WTI", {})
    gold = pulse.get("GOLD", {})
    nq = pulse.get("NQ", {})
    es = pulse.get("ES", {})
    ym = pulse.get("YM", {})

    def fmt(item, unit="", is_yield=False):
        if item.get("price") is None:
            return "N/A"
        if is_yield and item.get("change_bps") is not None:
            return f"{item['price']:.2f}% ({item['change_bps']:+.1f} bps)"
        pct_sign = "+" if item.get("change_pct", 0) >= 0 else ""
        return f"{item['price']:.2f}{unit} ({pct_sign}{item.get('change_pct', 0):.2f}%)"

    spread = pulse.get("yield_spread_2s10s")
    spread_fb = pulse.get("yield_spread_fallback")
    if spread is not None:
        spread_str = f" | 2s10s: {spread:+.2f}%"
    elif spread_fb and spread_fb.get("value") is not None:
        spread_str = f" | {spread_fb['label']}: {spread_fb['value']:+.2f}%"
    else:
        spread_str = ""

    us2y_label = f"US2Y ({us2y['tenor']} proxy)" if us2y.get("is_fallback") and us2y.get("tenor") else "US2Y"

    lines.append(f"• DXY: {fmt(dxy)} | US10Y: {fmt(us10y, '%', True)} | {us2y_label}: {fmt(us2y, '%', True)}{spread_str}")
    lines.append(f"• VIX: {fmt(vix)} | WTI: {fmt(wti)} | GOLD: {fmt(gold)}")
    lines.append(f"• NQ (Tech): {fmt(nq)} | ES (S&P): {fmt(es)} | YM (Dow): {fmt(ym)}")
    lines.append(f"• สรุปบรรยากาศ: {pulse.get('sentiment_summary')}")
    lines.append(f"• Pre-News Drift: {pulse.get('positioning_risk')}")
    lines.append(f"• Macro Regime: {pulse.get('macro_regime')}")
    return "\n".join(lines)


def format_pulse_for_discord(pulse: dict) -> str:
    """Format market pulse into a clean, scannable block for a Discord Embed field."""
    dxy = pulse.get("DXY", {})
    us10y = pulse.get("US10Y", {})
    us2y = pulse.get("US2Y", {})
    vix = pulse.get("VIX", {})
    wti = pulse.get("WTI", {})
    gold = pulse.get("GOLD", {})
    nq = pulse.get("NQ", {})
    es = pulse.get("ES", {})
    ym = pulse.get("YM", {})

    def fmt(item, unit="", is_yield=False):
        if item.get("price") is None:
            return "`N/A`"
        if is_yield and item.get("change_bps") is not None:
            return f"`{item['price']:.2f}%` ({item['change_bps']:+.1f} bps)"
        pct_sign = "+" if item.get("change_pct", 0) >= 0 else ""
        return f"`{item['price']:,.2f}{unit}` ({pct_sign}{item.get('change_pct', 0):.2f}%)"

    spread = pulse.get("yield_spread_2s10s")
    spread_fb = pulse.get("yield_spread_fallback")
    if spread is not None:
        spread_part = f" | **2s10s:** `{spread:+.2f}%`"
    elif spread_fb and spread_fb.get("value") is not None:
        spread_part = f" | **{spread_fb['label']}:** `{spread_fb['value']:+.2f}%`"
    else:
        spread_part = ""

    us2y_label = f"US2Y ({us2y['tenor']} proxy)" if us2y.get("is_fallback") and us2y.get("tenor") else "US2Y"

    lines = [
        f"**DXY:** {fmt(dxy)} | **US10Y:** {fmt(us10y, '%', True)} | **{us2y_label}:** {fmt(us2y, '%', True)}{spread_part}",
        f"**VIX:** {fmt(vix)} | **WTI:** {fmt(wti)} | **GOLD:** {fmt(gold)}",
        f"**NQ:** {fmt(nq)} | **ES:** {fmt(es)} | **YM:** {fmt(ym)}",
        "",
        f"**ภาพรวม:** {pulse.get('sentiment_summary')}",
        f"**Positioning:** {pulse.get('positioning_risk')}"
    ]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Real-time Pre-News Market Pulse")
    parser.add_argument("--json", action="store_true", help="Output raw JSON")
    args = parser.parse_args()
    
    pulse = get_market_pulse()
    if args.json:
        print(json.dumps(pulse, ensure_ascii=False, indent=2))
    else:
        print(format_pulse_text(pulse))


if __name__ == "__main__":
    main()
