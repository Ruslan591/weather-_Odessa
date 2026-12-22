# -*- coding: utf-8 -*-
"""Пробой после сжатия, 30m spot. Параметры и критерий зафиксированы до прогона.
Диапазон: max high - min low за 24 свечи / close. Сжатие: диапазон до свечи сигнала в нижних 10% за прошлые 1440 значений.
Вход: close за границей диапазона прошлых 24 свечей, открытие следующей свечи, выход close через 6/12/24. Кулдаун 24 свечи на монету (отдельно для групп).
Контроль: тот же пробой без сжатия. Издержки 0.14% (abs), 0.14*(1+|beta|) (rel). Критерий допуска к отложенному периоду:
abs и rel > 0, дней в плюсе > 55%, обе половины > 0, лучше контроля. Запуск: squeeze.py main|hold"""
import sys, os, time, json, math, urllib.request
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view as swv
KL = "https://data-api.binance.vision/api/v3/klines"; TM = 1800000; DAY = 86400000
W, L, Q, COST = 1440, 24, 0.10, 0.14; HS = (6, 12, 24)
T_END = 1797897600000          # 2026-12-22 00:00 UTC
T_SPLIT = 1776902400000        # 2026-04-23 00:00 UTC: раньше отложенный период
T_HOLD = T_SPLIT - 122 * DAY; LOAD = T_HOLD - 40 * DAY; CACHE = "/tmp/rs/cache"


def hist(sym):
    f = "%s/%s.npy" % (CACHE, sym)
    if os.path.exists(f): return np.load(f)
    rows = []; s = LOAD
    while True:
        r = json.load(urllib.request.urlopen("%s?symbol=%sUSDT&interval=30m&limit=1000&startTime=%d&endTime=%d" % (KL, sym, s, T_END - 1), timeout=30))
        rows += r
        if len(r) < 1000: break
        s = int(r[-1][0]) + TM
    a = np.array([[float(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4])] for r in rows if int(r[0]) + TM <= T_END])
    np.save(f, a); return a


def roll(x, w):
    s = np.concatenate([[0.0], np.cumsum(x)]); out = np.full(len(x), np.nan); out[w - 1:] = s[w:] - s[:-w]; return out


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "main"
    START, END = (T_SPLIT, T_END) if mode == "main" else (T_HOLD, T_SPLIT)
    os.makedirs(CACHE, exist_ok=True)
    try: j = json.load(open("/opt/trading-bot/positions_regr/pairs.json"))
    except Exception: j = {}
    ex = {str(x).upper() for x in j.get("exclude") or []} | {"BTC", "LINK", "LTC"}
    coins = [p for p in j.get("pairs") or [] if p.upper() not in ex]
    grid = np.arange(LOAD, T_END, TM).astype(np.int64); n = len(grid)

    def on_grid(a):
        out = np.full((n, 4), np.nan)
        if len(a): out[((a[:, 0].astype(np.int64) - LOAD) // TM)] = a[:, 1:5]
        return out.T

    bc = on_grid(hist("BTC"))[3]; out = []; full = 0; used = 0
    iS = int((START - LOAD) // TM); iE = int((END - LOAD) // TM)
    for sym in coins:
        try: a = hist(sym)
        except Exception as e: print(sym, "err", repr(e)[:80], flush=True); continue
        op, hi, lo, cl = on_grid(a); used += 1
        ok = ~np.isnan(cl) & ~np.isnan(bc)
        hi24 = np.full(n, np.nan); lo24 = np.full(n, np.nan)
        hi24[L - 1:] = swv(hi, L).max(axis=1); lo24[L - 1:] = swv(lo, L).min(axis=1)   # NaN в окне дает NaN
        rg = (hi24 - lo24) / cl
        g = ok[1:] & ok[:-1]; x = np.zeros(n); y = np.zeros(n); good = np.zeros(n); good[1:] = g
        x[1:][g] = np.log(bc[1:][g] / bc[:-1][g]); y[1:][g] = np.log(cl[1:][g] / cl[:-1][g])
        sx, sy, sxx, sxy = (roll(v, W) for v in (x, y, x * x, x * y))
        with np.errstate(all="ignore"): beta = (sxy / W - sx * sy / W ** 2) / (sxx / W - (sx / W) ** 2)
        if (~np.isnan(rg[iS - 1 - W:iS - 1])).sum() >= 0.995 * W: full += 1
        last = {"sq": -10 ** 9, "ctl": -10 ** 9}
        for i in range(max(iS, W + L + 1), iE - max(HS) - 1):
            top, bot = hi24[i - 1], lo24[i - 1]
            if not (cl[i] > top or cl[i] < bot): continue
            d = 1 if cl[i] > top else -1
            past = rg[i - 1 - W:i - 1]; v = past[~np.isnan(past)]
            if len(v) < 0.995 * W: continue
            grp = "sq" if (v <= rg[i - 1]).mean() <= Q else "ctl"
            if i - last[grp] < L: continue
            if not ok[i + 1:i + max(HS) + 1].all() or not np.isfinite(beta[i - L]): continue
            last[grp] = i; b = beta[i - L]
            for h in HS:
                rc = cl[i + h] / op[i + 1] - 1; rb = bc[i + h] / bc[i] - 1
                ab = d * rc * 100; rel = d * (rc - b * rb) * 100
                out.append((grp, d, h, int(grid[i]), ab - COST, rel - COST * (1 + abs(b)), ab, rel))
    mid = START + (END - START) // 2
    print("mode", mode, "coins", used, "full 30d warmup at start", full, "period", time.strftime("%Y-%m-%d", time.gmtime(START / 1000)), "..", time.strftime("%Y-%m-%d", time.gmtime(END / 1000)))
    print("cols: grp side h kind | trades days | net%/day-mean t median posdays | gross | half1 half2")
    for side, ds in (("all", (1, -1)), ("long", (1,)), ("short", (-1,))):
        for h in HS:
            for kind, col, gcol in (("abs", 4, 6), ("rel", 5, 7)):
                for grp in ("sq", "ctl"):
                    sel = [r for r in out if r[0] == grp and r[1] in ds and r[2] == h]
                    days = {}
                    for r in sel: days.setdefault(r[3] // DAY, []).append((r[col], r[gcol]))
                    if len(days) < 5: print(grp, side, h, kind, "n=%d" % len(sel)); continue
                    keys = sorted(days); m = np.array([np.mean([v[0] for v in days[k]]) for k in keys]); gm = np.mean([np.mean([v[1] for v in days[k]]) for k in keys])
                    h1 = m[[k * DAY < mid for k in keys]]; h2 = m[[k * DAY >= mid for k in keys]]
                    print("%-3s %-5s %2d %s | %5d %3d | %+.3f t=%+.1f med=%+.3f pos=%2.0f%% | %+.3f | %+.3f %+.3f" % (
                        grp, side, h, kind, len(sel), len(keys), m.mean(), m.mean() / (m.std(ddof=1) / math.sqrt(len(m))), np.median(m), 100 * (m > 0).mean(), gm,
                        h1.mean() if len(h1) else float("nan"), h2.mean() if len(h2) else float("nan")))
    print("DONE")


main()
