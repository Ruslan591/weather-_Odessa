# -*- coding: utf-8 -*-
"""fx_boot.py -- запуск кода канала регрессии (chan_orders, pos, acct_api, live_web) на форексе БЕЗ правки файлов: копии боевых файлов лежат рядом, здесь подмена рынка и констант.
Что подменяется: pos.kl/price (Yahoo через market.py), счёт (START/STAKE/LEV/LIQ), издержки (спред вместо комиссий Binance), список пар, пороги в процентах цены (MIN_RISK, минимальный ход до цели MINTP),
живые свечи 1m (вместо BTC/пары Binance). Логика каналов (classic_trendline, chan_src), правила chan_orders, выходы pos/exit_cfg остаются как у счёта «Регрессия».
Параметры (env, значения по умолчанию в скобках): FX_START (1000) баланс $, FX_STAKE (1075) номинал для показа $ (по факту размер = FX_UNITS единиц базовой валюты пары), FX_LEV (500), FX_LIQ (0.9) % против входа до ликвидации,
FX_MAK (0.006) % за сторону лимитом (полуспред), FX_FEE (0.008) % за сторону рынком/стопом (полуспред + комиссия), FX_SLIP (0.004) % проскальзывания стопа,
FX_MIN_RISK (0.03) % цены: пол риска (у крипты 0.5), FX_MINTP (0.0004) доля цены: минимальный ход до цели (у крипты 0.0015)."""
import os, sys, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
E = os.environ.get
for k, v in (("POS_DIR", "/opt/trading-bot/positions_fx"), ("CHAN_SRC", "regr"), ("CHAN_EDGE", "1"), ("KL_CACHE_DIR", "/tmp/klcache_fx"), ("CLASSIC_DIR", HERE), ("CHAN_SLOT_EQ", "300")):
    os.environ.setdefault(k, v)
import market


def boot():
    import pos, exit_cfg
    pos.kl = market.kl; pos.price = market.price
    import sqlite3, statistics, time as _tm
    _SP = {}

    def HS(sym, t_ms):      # FIX1216: полуспред брокера на минуте t: свечи в quotes.db = mid, а брокер исполняет по bid/ask
        base = str(sym).replace("USDT", "")
        c = _SP.get(base)
        if not c or _tm.time() - c[0] > 60:
            m = {}
            try:
                db = sqlite3.connect("file:" + os.path.join(os.environ.get("POS_DIR", "."), "quotes.db") + "?mode=ro", uri=True, timeout=5)
                for t_, sp_, n_ in db.execute("select t,sp,n from bars where sym=? and t>?", (base, int(_tm.time()) - 4 * 86400)):
                    if sp_ and n_: m[int(t_) // 60] = float(sp_) / int(n_)    # sp = сумма спредов за минуту
                db.close()
            except Exception: pass
            c = _SP[base] = (_tm.time(), m, statistics.median(m.values()) if m else 0.0)
        return 0.5 * c[1].get(int(t_ms) // 60000, c[2])
    _st = pos.step

    def step_fx(p, k):      # выход: long закрывается по bid, short по ask -> сдвиг свечи на полуспред против позиции
        sg = 1 if p["side"] == "long" else -1; h = HS(p["sym"], k[0]) * sg
        return _st(p, [k[0]] + [float(x) - h for x in k[1:5]] + list(k[5:]))
    pos.step = step_fx
    pos.START = float(E("FX_START", "10")); pos.STAKE = float(E("FX_STAKE", "1075")); pos.LEV = int(E("FX_LEV", "500")); pos.LIQ = float(E("FX_LIQ", "0.9"))
    pos.FEE = float(E("FX_FEE", "0.008")); pos.SLIP = float(E("FX_SLIP", "0.004"))
    exit_cfg.FEE_TAKER = pos.FEE; exit_cfg.SLIP = pos.SLIP
    path = os.path.join(HERE, "chan_orders.py"); src = open(path, encoding="utf-8").read()
    assert src.count("0.0015") == 4, "chan_orders.py изменился: порог 0.0015 найден %d раз вместо 4" % src.count("0.0015")
    src = src.replace("0.0015", "MINTP")
    a2 = '"stake": pos.STAKE, "lev": pos.LEV'; assert src.count(a2) == 1, "chan_orders.py изменился: stake"
    src = src.replace(a2, '"stake": fx_stake(o["sym"]), "lev": pos.LEV')
    assert src.count('op, hi, lo = float(k[1]), float(k[2]), float(k[3]); last = ot') == 1, "chan_orders.py изменился: fill loop"
    src = src.replace('op, hi, lo = float(k[1]), float(k[2]), float(k[3]); last = ot', '_h = HS(o["sym"], ot) * (1 if o["side"] == "long" else -1); op, hi, lo = float(k[1]) + _h, float(k[2]) + _h, float(k[3]) + _h; last = ot   # вход: long по ask, short по bid')     # размер позиции = минимальный объём брокера (FX_UNITS единиц базовой валюты) в долларах
    head = "import json, os, sys, time\n"; assert head in src
    src = src.replace(head, head + "MINTP = float(os.environ.get('FX_MINTP', '0.0004'))\n", 1)
    mod = types.ModuleType("chan_orders"); mod.__file__ = path; sys.modules["chan_orders"] = mod
    UNITS = float(E("FX_UNITS", "1000"))

    def fx_stake(sym):
        """Номинал позиции в $: FX_UNITS единиц базовой валюты пары (у R StocksTrader мин. объём форекса 1000 единиц)."""
        base = sym[:3].upper()
        if base == "USD": return round(UNITS, 2)
        try: return round(UNITS * market.price(base + "USD"), 2)
        except Exception: return float(E("FX_STAKE", "1075"))
    mod.fx_stake = fx_stake
    mod.HS = HS
    exec(compile(src, path, "exec"), mod.__dict__)
    mod.PAIRS0 = list(market.PAIRS); mod.PAIRS = mod.PAIRS0
    mod.MAK = float(E("FX_MAK", "0.006")); mod.MIN_RISK = float(E("FX_MIN_RISK", "0.03"))
    mod._btc_live_candle = lambda: market.live_candle("EURUSD"); mod._pair_live_candle = lambda sym: market.live_candle(sym)
    try:
        import tg_target; tg_target._fetch = lambda sym, t0: [k for k in market.kl(sym, "5m", tg_target.HORIZON + 12, int(t0)) if k[0] > t0]
    except Exception: pass
    _cyc = mod.cycle

    def cycle(dry=False):
        if not market.is_open(): return None      # рынок закрыт (выходные, праздники, первые минуты после открытия): ничего не ставим и не двигаем
        return _cyc(dry=dry)
    mod.cycle = cycle
    return mod
