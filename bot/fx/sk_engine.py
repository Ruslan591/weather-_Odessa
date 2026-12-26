# -*- coding: utf-8 -*-
"""Тени стратегии SK на бумаге: по одному виртуальному счёту (карточке баланса) на каждый таймфрейм (5m без лимитов, 15m, 30m, 1h, 2h, 4h).
Один движок сигналов sk_strat, выход как у боевого счёта: цель 2R, безубыток после +1R с замком 0.7R, трейлинг 1.5 ATR после БУ. Без лимитов на слоты и пары,
единственное ограничение - свободная маржа виртуального счёта (минимальный лот, плечо 500). Состояние: POS_DIR/sk_state.json, настройки: POS_DIR/sk_cfg.json."""
import os, sys, time, json
import numpy as np
os.chdir("/opt/trading-bot/fx"); sys.path.insert(0, "/opt/trading-bot/fx")
import fx_boot, fx_sched
mod = fx_boot.boot(); mod.log = lambda m: None
import sk_strat as sk
POS = os.environ.get("POS_DIR", "/opt/trading-bot/positions_fx"); STF = POS + "/sk_state.json"; CFGF = POS + "/sk_cfg.json"
TFMS = {"5m": 300000, "15m": 900000, "30m": 1800000, "1h": 3600000, "2h": 7200000, "4h": 14400000}
P28 = "EURUSD GBPUSD AUDUSD NZDUSD USDJPY USDCAD USDCHF EURGBP EURJPY GBPJPY EURCHF EURAUD EURCAD EURNZD GBPCHF GBPAUD GBPCAD GBPNZD AUDJPY AUDCHF AUDCAD AUDNZD NZDJPY NZDCHF NZDCAD CADJPY CADCHF CHFJPY".split()
MAJ = set("EURUSD GBPUSD AUDUSD NZDUSD USDJPY USDCAD USDCHF EURGBP EURJPY GBPJPY".split())
USDV = {"USD": 1.0, "EUR": 1.07, "GBP": 1.27, "AUD": 0.64, "NZD": 0.58, "CAD": 0.72, "CHF": 1.10, "JPY": 1 / 162.0}
DEF = {"tfs": ["5m", "15m", "30m", "1h", "2h", "4h"], "pairs_5m": list(mod.PAIRS0), "pairs": P28, "start": 100.0, "lev": 500, "be_r": 1.0, "lock_r": 0.7, "trail_atr": 1.5,
       "tp_r": 2.0, "hold_bars": 96, "spr_maj": 1.3, "spr_oth": 2.0, "lag_ms": 5000}


def cfg():
    c = dict(DEF)
    try: c.update(json.load(open(CFGF)))
    except Exception: pass
    return c


def usd(sym, d, px):
    b, q = sym[:3], sym[3:]
    if q == "USD": return d * 1000
    if b == "USD": return d * 1000 / px
    return d * 1000 * USDV[q]


def marg(sym, lev): return 1000 * USDV[sym[:3]] / lev


def agg(rows, tfms):
    out = []; cur = None
    for r in rows:
        b = int(r[0]) // tfms * tfms
        if cur is None or cur[0] != b:
            if cur: out.append(cur)
            cur = [b, float(r[1]), float(r[2]), float(r[3]), float(r[4]), 1]
        else: cur[2] = max(cur[2], float(r[2])); cur[3] = min(cur[3], float(r[3])); cur[4] = float(r[4]); cur[5] += 1
    if cur: out.append(cur)
    k = tfms // 3600000
    return [x for x in out if x[5] >= max(1, int(k * 0.5))]


def bars(sym, tf, now, lag):
    if tf in ("2h", "4h"): rows = agg(mod.pos.kl(sym + "USDT", "1h", 1000), TFMS[tf])
    else: rows = mod.pos.kl(sym + "USDT", tf, 1000)
    tm = TFMS[tf]; rows = [r for r in rows if r[0] + tm + lag <= now]
    rows = [r for r in rows if not (fx_sched.closed_by_schedule(r[0] / 1000.0) and fx_sched.closed_by_schedule((r[0] + tm) / 1000.0 - 1))]    # WK1226
    if len(rows) < 80: return None
    return (np.array([int(r[0]) for r in rows]), np.array([float(r[1]) for r in rows]), np.array([float(r[2]) for r in rows]),
            np.array([float(r[3]) for r in rows]), np.array([float(r[4]) for r in rows]))


def load():
    try: return json.load(open(STF))
    except Exception: return {"tfs": {}, "draw": {}, "seq": 0}


def save(S):
    tmp = STF + ".tmp"; json.dump(S, open(tmp, "w"), ensure_ascii=False); os.replace(tmp, STF)


def tfs_of(S, tf, C):
    T = S["tfs"].setdefault(tf, {"pend": [], "open": [], "closed": [], "last": {}, "seen": {}, "skipped": 0, "signals": 0, "peak_open": 0, "peak_margin": 0.0,
                                  "start": C["start"], "t0": int(time.time() * 1000)})
    return T


def used_margin(T, C): return sum(marg(p["sym"], C["lev"]) for p in T["open"])


def close_pos(S, T, p, xp, t_out, why, C):
    sd = p["dir"]; R0 = p["risk0"]; pip = sk.pip_of(p["sym"]); spr = (C["spr_maj"] if p["sym"] in MAJ else C["spr_oth"]) * pip
    rg = (xp - p["fp"]) * sd / R0; rn = rg - spr / R0
    pnl = usd(p["sym"], (xp - p["fp"]) * sd, p["fp"]) - usd(p["sym"], spr, p["fp"])
    T["open"].remove(p)
    T["closed"].append({"id": p["id"], "sym": p["sym"], "sc": p["sc"], "dir": sd, "t_sig": p["t_sig"], "t_in": p["t_in"], "t_out": int(t_out), "entry": p["fp"], "stop0": p["stop0"], "tp": p["tp"], "exit": float(xp),
                        "why": why, "lvl": p.get("lvl"), "t_ev": p.get("t_ev"), "line": (p.get("draw") or {}).get("line"), "rg": round(rg, 3), "rn": round(rn, 3), "pnl": round(pnl, 3), "risk_pips": round(R0 / pip, 1), "be": bool(p["armed"])})
    if len(T["closed"]) > 6000: del T["closed"][:1000]


def manage_bar(S, T, C, sym, tf, t, o, h, l, c, k):
    tm = TFMS[tf]; lev = C["lev"]
    for p in [x for x in T["pend"] if x["sym"] == sym]:                     # заявки
        el = (int(t[k]) - p["t_sig"]) // tm
        if el < 1: continue
        sd = p["dir"]; E = p["entry"]
        if el > 3: T["pend"].remove(p); continue
        if el > 1 and sd * (c[k - 1] - E) / p["atr"] > 0.5: T["pend"].remove(p); continue
        if (sd > 0 and o[k] <= E) or (sd < 0 and o[k] >= E): fp = float(o[k])
        elif (sd > 0 and l[k] <= E) or (sd < 0 and h[k] >= E): fp = E
        else: continue
        T["pend"].remove(p)
        bal = T["start"] + sum(x["pnl"] for x in T["closed"])
        if bal - used_margin(T, C) < 1.1 * marg(sym, lev): T["skipped"] += 1; continue
        R0 = abs(fp - p["stop"])
        if R0 <= 0: continue
        p.update(fp=fp, t_in=int(t[k]), risk0=R0, stop0=p["stop"], armed=False, ext=fp, bars=-1, status="open")
        T["open"].append(p)
        mo = len(T["open"]); T["peak_open"] = max(T["peak_open"], mo); T["peak_margin"] = max(T["peak_margin"], used_margin(T, C))
    for p in [x for x in T["open"] if x["sym"] == sym and int(t[k]) >= x["t_in"]]:   # позиции
        sd = p["dir"]; R0 = p["risk0"]; p["bars"] += 1
        if (sd > 0 and l[k] <= p["stop"]) or (sd < 0 and h[k] >= p["stop"]):
            close_pos(S, T, p, p["stop"], t[k] + tm, "стоп" if not p["armed"] else "БУ/трейлинг", C); continue
        if (sd > 0 and h[k] >= p["tp"]) or (sd < 0 and l[k] <= p["tp"]):
            close_pos(S, T, p, p["tp"], t[k] + tm, "цель", C); continue
        if not p["armed"]:
            if (sd > 0 and h[k] >= p["fp"] + C["be_r"] * R0) or (sd < 0 and l[k] <= p["fp"] - C["be_r"] * R0):
                p["armed"] = True; lk = p["fp"] + sd * C["lock_r"] * R0; p["stop"] = max(p["stop"], lk) if sd > 0 else min(p["stop"], lk); p["ext"] = float(h[k] if sd > 0 else l[k])
        else:
            p["ext"] = float(max(p["ext"], h[k]) if sd > 0 else min(p["ext"], l[k]))
            if C["trail_atr"] > 0: tr = p["ext"] - sd * C["trail_atr"] * p["atr"]; p["stop"] = max(p["stop"], tr) if sd > 0 else min(p["stop"], tr)
        if p["bars"] >= C["hold_bars"]: close_pos(S, T, p, float(c[k]), t[k] + tm, "время", C)


def flatten(S, C, now, mode):
    """fx_sched.close_mode: снимаем виртуальные заявки и закрываем позиции ("all" - все, "profit" - в плюсе после спреда); sk_exec делает то же у брокера."""
    ch = False
    for tf, T in S["tfs"].items():
        if T["pend"]: T["pend"].clear(); ch = True
        for p in list(T["open"]):
            try: px = float(mod.pos.price(p["sym"] + "USDT"))
            except Exception: continue
            sd = p["dir"]; pip = sk.pip_of(p["sym"]); spr = (C["spr_maj"] if p["sym"] in MAJ else C["spr_oth"]) * pip
            win = (px - p["fp"]) * sd > spr
            if mode == "profit" and not win: continue
            close_pos(S, T, p, px, now, "перед перерывом: в плюсе" if win else "перед перерывом: всё", C); ch = True; print("flatten", mode, tf, p["id"], p["sym"], px, flush=True)
    return ch


def tf_cfg(C, tf):
    """Настройки выхода по таймфрейму: sk_cfg.json -> tf_exit -> <тф> (tp_r, be_r, lock_r, trail_atr) поверх общих."""
    d = dict(C); d.update((C.get("tf_exit") or {}).get(tf, {})); return d


def step(S, C0, tf, sym, now):
    C = tf_cfg(C0, tf); T = tfs_of(S, tf, C); tm = TFMS[tf]; last = T["last"].get(sym)
    if last and now < last + 2 * tm + C["lag_ms"]: return False
    arr = bars(sym, tf, now, C["lag_ms"])
    if arr is None: return False
    t, o, h, l, c = arr; M = len(c)
    if last and int(t[-1]) <= last: T["last"][sym] = max(last, int(t[-1])); return False
    ks = [k for k in range(M) if int(t[k]) > last] if last else [M - 1]
    ks = ks[-300:]
    for k in ks: manage_bar(S, T, C, sym, tf, t, o, h, l, c, k)
    i = M - 1
    for p in T["open"]:
        if p["sym"] == sym: p["last_px"] = float(c[i])
    try: S["draw"].setdefault(sym, {})[tf] = sk.draw_state(sym, t, o, h, l, c, tm)
    except Exception as e: print("draw", sym, tf, repr(e))
    try: sgs = sk.signals(sym, t, o, h, l, c, tm, i=i)
    except Exception as e: print("signals", sym, tf, repr(e)); sgs = []
    for sg in sgs:
        if sg["key"] in T["seen"]: continue
        T["seen"][sg["key"]] = int(t[i])
        if fx_sched.rollover(True, now / 1000.0): continue      # перед ролловером новые заявки не ставим
        T["signals"] += 1; S["seq"] += 1
        T["pend"].append({"id": S["seq"], "key": sg["key"], "sym": sym, "sc": sg["sc"], "dir": sg["dir"], "entry": sg["entry"], "stop": sg["stop"], "tp": (sg["entry"] + sg["dir"] * C["tp_r"] * abs(sg["entry"] - sg["stop"])) if abs(C["tp_r"] - 2.0) > 1e-9 else sg["tp"], "tgt": sg["tgt"], "atr": sg["atr"],
                          "t_sig": int(t[i]), "t_ev": sg["t_ev"], "lvl": sg["lvl"], "draw": sg["draw"], "status": "pend"})
    if len(T["seen"]) > 3000:
        for kk in sorted(T["seen"], key=T["seen"].get)[:1000]: T["seen"].pop(kk, None)
    T["last"][sym] = int(t[i]); return True


def run():
    S = load(); C = cfg(); print("sk_engine start", C["tfs"], len(C["pairs"]), flush=True)
    while True:
        if fx_sched.closed_by_schedule(): time.sleep(60); continue    # WK1226: rynok zakryt - k brokeru ne obrashchaemsya
        now = int(time.time() * 1000); ch = False; C = cfg()
        for tf in C["tfs"]:
            for sym in (C["pairs_5m"] if tf == "5m" else C["pairs"]):
                try: ch = step(S, C, tf, sym, now) or ch
                except Exception as e: print("step", tf, sym, repr(e)[:120], flush=True)
        try:
            mode = fx_sched.close_mode(now / 1000.0)
            if mode: ch = flatten(S, C, now, mode) or ch
        except Exception as e: print("flatten err", repr(e)[:150], flush=True)
        if ch: save(S)
        time.sleep(10)


if __name__ == "__main__": run()
