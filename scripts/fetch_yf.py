#!/usr/bin/env python3
"""Fetch US stock pullback + options anomaly data from Yahoo Finance (free, unofficial).

Usage:
  python fetch_yf.py                       # 10 default tickers -> stdout JSON
  python fetch_yf.py NVDA GOOGL TSM -o out.json
  python fetch_yf.py --max-expiries 12

All numbers come straight from Yahoo Finance or are computed from it; nothing is filled in.
Missing values are emitted as null and listed under "notes".
"""
import argparse
import datetime as dt
import json
import math
import sys
import time
from zoneinfo import ZoneInfo

import yfinance as yf

SH = ZoneInfo("Asia/Shanghai")
NY = ZoneInfo("America/New_York")


def num(x):
    try:
        if x is None:
            return None
        f = float(x)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except Exception:
        return None


def r(x, n=2):
    x = num(x)
    return None if x is None else round(x, n)


def retry(fn, tries=3, wait=3):
    last = None
    for i in range(tries):
        try:
            return fn()
        except Exception as e:  # noqa
            last = e
            time.sleep(wait * (i + 1))
    raise last


def fetch_ticker(sym, max_expiries, top_n):
    notes = []
    t = yf.Ticker(sym)
    hist = retry(lambda: t.history(period="1y", interval="1d", auto_adjust=False))
    if hist is None or hist.empty:
        raise RuntimeError(f"{sym}: no price history from Yahoo Finance")
    hist = hist.dropna(subset=["Close"])
    closes = [float(c) for c in hist["Close"].tolist()]
    dates = [d.strftime("%Y-%m-%d") for d in hist.index]

    # latest price: prefer fast_info last price if it matches the latest session
    price = closes[-1]
    last_date = dates[-1]
    prev_close = closes[-2] if len(closes) > 1 else None
    try:
        fi = t.fast_info
        lp = num(fi.get("lastPrice") if hasattr(fi, "get") else fi.last_price)
        if lp and abs(lp - price) / price > 0.0005:
            notes.append(f"fast_info lastPrice {lp} differs from last daily close {price}; using daily close")
    except Exception:
        pass
    chg = None if not prev_close else (price - prev_close) / prev_close * 100

    highs = [num(h) for h in hist["High"].tolist()]
    lows = [num(l) for l in hist["Low"].tolist()]
    hi52 = max(h for h in highs if h is not None)
    lo52 = min(l for l in lows if l is not None)
    if len(hist) < 240:
        notes.append(f"only {len(hist)} daily bars in the past year (short listing history); 52-week high/low cover available history only")
    hi52_close = max(closes)
    dd = (price - hi52) / hi52 * 100
    dd_close = (price - hi52_close) / hi52_close * 100
    hi_idx = highs.index(hi52)

    last60 = [{"date": d, "close": round(c, 4)} for d, c in zip(dates[-60:], closes[-60:])]

    # 30-day historical volatility (annualized stdev of daily log returns, last 30 returns)
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))][-30:]
    hv30 = None
    if len(rets) >= 2:
        m = sum(rets) / len(rets)
        var = sum((x - m) ** 2 for x in rets) / (len(rets) - 1)
        hv30 = math.sqrt(var) * math.sqrt(252) * 100

    # options
    today_ny = dt.datetime.now(NY).date()
    options_available = True
    try:
        expiries = list(retry(lambda: t.options, tries=2) or [])
    except Exception as ex:
        expiries = []
        options_available = False
        notes.append(f"options chain unavailable on Yahoo Finance: {ex}")
    if not expiries:
        options_available = False
        if not any("options chain unavailable" in n for n in notes):
            notes.append("no option expirations listed on Yahoo Finance")
    exp_info = []
    for e in expiries:
        d = dt.date.fromisoformat(e)
        exp_info.append((e, (d - today_ny).days))
    future = [(e, dte) for e, dte in exp_info if dte >= 0]

    chains = {}
    scanned = []
    for e, dte in future[:max_expiries]:
        try:
            ch = retry(lambda: t.option_chain(e))
        except Exception as ex:
            notes.append(f"option chain {e} failed: {ex}")
            continue
        chains[e] = ch
        scanned.append({"expiry": e, "dte": dte})

    # also make sure an expiry beyond 30 DTE is included for IV30 interpolation
    if scanned and scanned[-1]["dte"] < 30:
        for e, dte in future[max_expiries:]:
            try:
                chains[e] = retry(lambda: t.option_chain(e))
                scanned.append({"expiry": e, "dte": dte})
            except Exception as ex:
                notes.append(f"option chain {e} failed: {ex}")
            if dte >= 30:
                break

    call_vol = put_vol = call_oi = put_oi = 0.0
    missing_vol = missing_oi = 0
    contracts = []
    zero_oi_high_vol = []
    for s in scanned:
        ch = chains[s["expiry"]]
        for typ, df in (("Call", ch.calls), ("Put", ch.puts)):
            for _, row in df.iterrows():
                vol = num(row.get("volume"))
                oi = num(row.get("openInterest"))
                if vol is None:
                    missing_vol += 1
                if oi is None:
                    missing_oi += 1
                if typ == "Call":
                    call_vol += vol or 0
                    call_oi += oi or 0
                else:
                    put_vol += vol or 0
                    put_oi += oi or 0
                c = {
                    "expiry": s["expiry"],
                    "dte": s["dte"],
                    "type": typ,
                    "strike": r(row.get("strike")),
                    "contractSymbol": row.get("contractSymbol"),
                    "lastPrice": r(row.get("lastPrice")),
                    "bid": r(row.get("bid")),
                    "ask": r(row.get("ask")),
                    "volume": None if vol is None else int(vol),
                    "openInterest": None if oi is None else int(oi),
                    "vol_oi_ratio": None,
                    "impliedVolatility": r((num(row.get("impliedVolatility")) or 0) * 100, 1) if num(row.get("impliedVolatility")) is not None else None,
                    "lastTradeDate": str(row.get("lastTradeDate")) if row.get("lastTradeDate") is not None else None,
                }
                if vol and oi:
                    c["vol_oi_ratio"] = round(vol / oi, 2)
                    contracts.append(c)
                elif vol and vol >= 100 and not oi:
                    zero_oi_high_vol.append(c)

    cp_vol = call_vol / put_vol if (options_available and put_vol) else None
    cp_oi = call_oi / put_oi if (options_available and put_oi) else None
    if missing_vol:
        notes.append(f"{missing_vol} contracts had missing volume (treated as 0 in totals)")
    if missing_oi:
        notes.append(f"{missing_oi} contracts had missing open interest (treated as 0 in totals)")
    if zero_oi_high_vol:
        notes.append(f"{len(zero_oi_high_vol)} contracts had volume>=100 but OI 0/missing; Vol/OI undefined, excluded")

    # IV30: ATM IV per expiry (avg of call & put IV at strike nearest spot), interpolate in variance to 30 DTE
    atm = []
    for s in scanned:
        if s["dte"] <= 0:
            continue
        ch = chains[s["expiry"]]
        ivs = []
        for df in (ch.calls, ch.puts):
            if df is None or df.empty:
                continue
            d2 = df.copy()
            d2["dist"] = (d2["strike"] - price).abs()
            d2 = d2.sort_values("dist")
            for _, row in d2.head(3).iterrows():
                iv = num(row.get("impliedVolatility"))
                bid = num(row.get("bid"))
                if iv and iv > 0.01 and (bid is None or bid > 0):
                    ivs.append(iv)
                    break
        if ivs:
            atm.append({"expiry": s["expiry"], "dte": s["dte"], "atm_iv": round(sum(ivs) / len(ivs) * 100, 2)})
    iv30 = None
    iv30_method = None
    if atm:
        below = [a for a in atm if a["dte"] <= 30]
        above = [a for a in atm if a["dte"] >= 30]
        if below and above:
            a, b = below[-1], above[0]
            if a["dte"] == b["dte"]:
                iv30 = a["atm_iv"]
                iv30_method = f"ATM IV of {a['expiry']} ({a['dte']} DTE)"
            else:
                va = (a["atm_iv"] / 100) ** 2 * a["dte"]
                vb = (b["atm_iv"] / 100) ** 2 * b["dte"]
                w = (30 - a["dte"]) / (b["dte"] - a["dte"])
                v30 = (va + (vb - va) * w) / 30
                iv30 = math.sqrt(v30) * 100
                iv30_method = f"variance interpolation between {a['expiry']} ({a['dte']} DTE, ATM IV {a['atm_iv']}%) and {b['expiry']} ({b['dte']} DTE, ATM IV {b['atm_iv']}%)"
        else:
            a = min(atm, key=lambda x: abs(x["dte"] - 30))
            iv30 = a["atm_iv"]
            iv30_method = f"nearest expiry {a['expiry']} ({a['dte']} DTE) ATM IV, no bracketing pair"

    contracts.sort(key=lambda c: c["vol_oi_ratio"], reverse=True)
    meaningful = [c for c in contracts if (c["volume"] or 0) >= 100]
    flagged = [c for c in meaningful if c["vol_oi_ratio"] >= 2.0]
    top = flagged[:top_n] if len(flagged) >= 5 else meaningful[:max(5, len(flagged))][:top_n]
    # keep a wider list for interactive filtering on the page
    # Wider pool for interactive filtering: top by Vol/OI overall, plus top by Vol/OI
    # among contracts with OI >= 100 (tiny OI makes Vol/OI explode), deduplicated.
    pool = {}
    for c in meaningful[: max(top_n * 3, 30)]:
        pool[c["contractSymbol"]] = c
    liquid = sorted([c for c in meaningful if (c["openInterest"] or 0) >= 100],
                    key=lambda c: c["vol_oi_ratio"], reverse=True)
    for c in liquid[: max(top_n * 3, 30)]:
        pool[c["contractSymbol"]] = c
    wide = sorted(pool.values(), key=lambda c: c["vol_oi_ratio"], reverse=True)
    top_liquid = liquid[:top_n]

    return {
        "ticker": sym,
        "price": r(price),
        "previous_close": r(prev_close),
        "change_pct": r(chg),
        "trading_date": last_date,
        "high_52w": r(hi52),
        "high_52w_date": dates[hi_idx],
        "high_52w_close": r(hi52_close),
        "low_52w": r(lo52),
        "drawdown_from_52w_high_pct": r(dd),
        "drawdown_from_52w_high_close_pct": r(dd_close),
        "hv30_pct": r(hv30, 1),
        "iv30_pct": r(iv30, 1),
        "iv30_method": iv30_method,
        "atm_iv_by_expiry": atm,
        "options_available": options_available and len(scanned) > 0,
        "call_volume": int(call_vol) if scanned else None,
        "put_volume": int(put_vol) if scanned else None,
        "call_oi": int(call_oi) if scanned else None,
        "put_oi": int(put_oi) if scanned else None,
        "cp_volume_ratio": r(cp_vol),
        "cp_oi_ratio": r(cp_oi),
        "expirations_scanned": scanned,
        "expirations_available": len(expiries),
        "contracts_with_vol_and_oi": len(contracts),
        "top_unusual": top,
        "unusual_candidates": wide,
        "top_unusual_oi_ge_100": top_liquid,
        "zero_oi_high_volume": zero_oi_high_vol[:10],
        "history_60d": last60,
        "notes": notes,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tickers", nargs="*", default=["GOOGL", "TSLA", "MRVL", "TSM", "SPCX", "NVDA", "AAPL", "MSFT", "AMZN", "META"])
    ap.add_argument("-o", "--out", help="write JSON to this file instead of stdout")
    ap.add_argument("--max-expiries", type=int, default=10, help="number of upcoming expirations to scan")
    ap.add_argument("--top", type=int, default=10, help="top unusual contracts per ticker")
    a = ap.parse_args()
    tickers = [s.upper() for s in (a.tickers or ["GOOGL", "TSLA", "MRVL", "TSM", "SPCX", "NVDA", "AAPL", "MSFT", "AMZN", "META"])]
    groups = {
        "持仓正股": ["GOOGL", "TSLA", "MRVL", "TSM", "SPCX"],
        "自选白名单": ["NVDA", "AAPL", "MSFT", "AMZN", "META"],
    }
    out = {
        "source": "Yahoo Finance via yfinance (free, unofficial; options ~15 min delayed)",
        "fetched_at_beijing": dt.datetime.now(SH).strftime("%Y-%m-%d %H:%M:%S") + " (UTC+8)",
        "groups": groups,
        "tickers": {},
        "errors": {},
    }
    for s in tickers:
        try:
            out["tickers"][s] = fetch_ticker(s, a.max_expiries, a.top)
        except Exception as e:
            out["errors"][s] = str(e)
    txt = json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(txt)
        print(f"wrote {a.out}", file=sys.stderr)
    else:
        print(txt)
    return 0 if not out["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
