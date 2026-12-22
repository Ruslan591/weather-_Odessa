# -*- coding: utf-8 -*-
"""Относительная сила к BTC, 30m spot. Параметры зафиксированы до прогона.
beta/sigma: 1440 свечей (30 дней) до начала сигнального окна. Сигнал: |spread за 24 свечи| >= 2 sigma.
rev: |BTC за 24| < 1 sigma, вход против spread. catch: |BTC за 24| > 1.5 sigma, монета отстала (spread против BTC), вход по BTC.
Вход open следующей свечи, выход close через 6/12/24. Пауза 24 свечи на монету и гипотезу. Самые старые 4 месяца года - holdout, не грузятся."""
import sys, time, json, math, urllib.request
sys.path.insert(0, "/opt/trading-bot/skc")
import numpy as np
KL = "https://data-api.binance.vision/api/v3/klines"; TM = 1800000
W, L, Z = 1440, 24, 2.0; HS = (6, 12, 24); COST = 0.14   # % за круг: тейкер 0.05 + скольжение 0.02 на каждой стороне
END = 1776902400000   # 2026-04-23 00:00 UTC: holdout кончается там, где начинался первый прогон
NOW = END; START = END - 122 * 86400000; LOAD = START - 40 * 86400000


def hist(sym):
    rows = []; s = LOAD
    while True:
        r = json.load(urllib.request.urlopen("%s?symbol=%sUSDT&interval=30m&limit=1000&startTime=%d&endTime=%d" % (KL, sym, s, END - 1), timeout=30))
        rows += r
        if len(r) < 1000: break
        s = int(r[-1][0]) + TM
    return {int(r[0]): (float(r[1]), float(r[4])) for r in rows if int(r[0]) + TM < NOW}


def roll(x, w):
    s = np.concatenate([[0.0], np.cumsum(x)]); out = np.full(len(x), np.nan); out[w - 1:] = s[w:] - s[:-w]; return out


def main():
    try: j = json.load(open("/opt/trading-bot/positions_regr/pairs.json"))
    except Exception: j = {}
    ex = {str(x).upper() for x in j.get("exclude") or []} | {"BTC", "LINK", "LTC"}
    coins = [p for p in j.get("pairs") or [] if p.upper() not in ex]
    B = hist("BTC"); grid = np.arange(min(B), max(B) + TM, TM); n = len(grid)
    bc = np.array([B.get(int(t), (np.nan, np.nan))[1] for t in grid])
    out = []; used = 0
    for sym in coins:
        try: H = hist(sym)
        except Exception as e: print(sym, "err", repr(e)[:80]); continue
        op = np.array([H.get(int(t), (np.nan, np.nan))[0] for t in grid]); cl = np.array([H.get(int(t), (np.nan, np.nan))[1] for t in grid])
        ok = ~np.isnan(cl) & ~np.isnan(bc)
        x = np.zeros(n); y = np.zeros(n); good = np.zeros(n)
        g = ok[1:] & ok[:-1]; good[1:] = g
        x[1:][g] = np.log(bc[1:][g] / bc[:-1][g]); y[1:][g] = np.log(cl[1:][g] / cl[:-1][g])
        cnt = roll(good, W); sx, sy, sxx, syy, sxy = (roll(v, W) for v in (x, y, x * x, y * y, x * y))
        vx = sxx / W - (sx / W) ** 2; vy = syy / W - (sy / W) ** 2; cov = sxy / W - sx * sy / W ** 2
        with np.errstate(all="ignore"):
            beta = cov / vx; se = np.sqrt(np.maximum(vy - beta * cov, 0)); sb = np.sqrt(vx)
        gl = roll(good, L); rx = roll(x, L); ry = roll(y, L)
        first = int(np.argmax(ok)) if ok.any() else n
        listed_late = first > 48                                   # листинг внутри периода: ещё 14 дней пропускаем
        lo = max(W + L, first + W + L + (672 if listed_late else 0))
        last = {"rev": -10 ** 9, "catch": -10 ** 9}; used += 1
        for i in range(lo, n - max(HS) - 1):
            if grid[i] < START: continue
            k = i - L
            if not (cnt[k] >= W * 0.995 and gl[i] == L and se[k] > 0 and sb[k] > 0): continue
            z = (ry[i] - beta[k] * rx[i]) / (se[k] * math.sqrt(L)); zb = rx[i] / (sb[k] * math.sqrt(L))
            if abs(z) < Z: continue
            if abs(zb) < 1.0: hyp, d = "rev", -1 if z > 0 else 1
            elif abs(zb) > 1.5 and z * zb < 0: hyp, d = "catch", 1 if zb > 0 else -1
            else: continue
            if i - last[hyp] < L: continue
            if not ok[i + 1:i + max(HS) + 1].all(): continue
            last[hyp] = i; e = i + 1
            for h in HS:
                q = i + h
                rc = cl[q] / op[e] - 1; rb = bc[q] / bc[i] - 1       # BTC: от close сигнальной свечи (это и есть open следующей)
                ab = d * rc * 100; rel = d * (rc - beta[k] * rb) * 100
                out.append((hyp, d, h, int(grid[i]), ab - COST, rel - COST * (1 + abs(beta[k])), ab, rel))
    mid = START + (NOW - START) // 2
    print("coins", used, "period", time.strftime("%Y-%m-%d", time.gmtime(START / 1000)), "..", time.strftime("%Y-%m-%d", time.gmtime(NOW / 1000)), "mid", time.strftime("%Y-%m-%d", time.gmtime(mid / 1000)))
    print("cols: hyp side h kind | trades days | net%/day-mean t median posdays | gross | half1 half2")
    for hyp in ("catch",):
        for side, ds in (("short", (-1,)),):
            for h in (12,):
                sel = [r for r in out if r[0] == hyp and r[1] in ds and r[2] == h]
                for kind, col, gcol in (("abs", 4, 6), ("rel", 5, 7)):
                    days = {}
                    for r in sel: days.setdefault(r[3] // 86400000, []).append((r[col], r[gcol]))
                    if len(days) < 5: print(hyp, side, h, kind, "n=%d" % len(sel)); continue
                    keys = sorted(days); m = np.array([np.mean([v[0] for v in days[d]]) for d in keys]); gm = np.mean([np.mean([v[1] for v in days[d]]) for d in keys])
                    h1 = m[[d * 86400000 < mid for d in keys]]; h2 = m[[d * 86400000 >= mid for d in keys]]
                    print("%-5s %-5s %2d %s | %4d %3d | %+.3f t=%+.1f med=%+.3f pos=%2.0f%% | %+.3f | %+.3f %+.3f" % (
                        hyp, side, h, kind, len(sel), len(keys), m.mean(), m.mean() / (m.std(ddof=1) / math.sqrt(len(m))), np.median(m), 100 * (m > 0).mean(), gm,
                        h1.mean() if len(h1) else float("nan"), h2.mean() if len(h2) else float("nan")))


main()
