# -*- coding: utf-8 -*-
"""rg1d.py -- daily BTC regime for the shadow balance cards 4h/6h (tg_regime.regime_at, the same code as the bot, but on 1d bars).
Writes live/data/rg1d.json {t, ct: [close times ms], rg: [0 flat, 1 up, -1 down]}. Run from cron every 10 min (cheap: 21 requests).
Why: the bot regime is BTC 1h (last 24 h), too fast for 4h/6h signals; history study 13.12 (docs/topics/htf_trend_4h.md) showed the 1d regime keeps winners, the 1h one throws them away."""
import sys, os, json, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, "/opt/tg-notify")
import tg_regime as RG

OUT = os.environ.get("RG1D_OUT", "/opt/trading-bot/live/data/rg1d.json")
DAY = 86400000
CODE = {"flat": 0, "up": 1, "down": -1}


def main():
    now = int(time.time() * 1000)
    btc = [k for k in RG.klines("BTC", "1d", 420) if int(k[0]) + DAY <= now]
    if len(btc) < 260:
        print("no btc data", len(btc)); return 1
    t = [int(k[0]) for k in btc]; H = [float(k[2]) for k in btc]; L = [float(k[3]) for k in btc]; C = [float(k[4]) for k in btc]
    alts = []
    for s in RG.BASKET:
        alts.append({int(k[0]): float(k[4]) for k in RG.klines(s, "1d", 420)})
    ct, rg = [], []
    for i in range(210, len(btc)):
        ch = []
        for d in alts:
            a = d.get(t[i]); b = d.get(t[i] - 24 * DAY)
            if a and b:
                ch.append(a / b - 1)
        ds = (sum(1 for x in ch if x < 0) / len(ch)) if len(ch) >= 12 else None
        f = RG.regime_at(H[max(0, i - 499):i + 1], L[max(0, i - 499):i + 1], C[max(0, i - 499):i + 1], ds, None)
        if f:
            ct.append(t[i] + DAY); rg.append(CODE[f["raw"]])
    if not rg:
        print("no regime"); return 1
    tmp = OUT + ".tmp"
    with open(tmp, "w") as fh:
        json.dump({"t": now, "ct": ct[-120:], "rg": rg[-120:]}, fh)
    os.replace(tmp, OUT)
    print("ok", len(rg[-120:]), "last", rg[-1], "closed", time.strftime("%Y-%m-%d %H:%M", time.gmtime(ct[-1] / 1000)))
    return 0


sys.exit(main())
