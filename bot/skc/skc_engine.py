# -*- coding: utf-8 -*-
"""SKC: техника SK (линии по соседним пивотам, уровни из >=3 касаний, отскок и пробой+ретест) на крипте Binance, только 30m, только вживую.
Сигналы даёт skc_strat.py (копия sk_strat.py с форекса, без пипсового минимума стопа). Сопровождение как у SK: цель 2R, БУ после +1R с замком 0.7R, трейлинг 1.5 ATR, максимум 96 свечей.
Учёт денег: карточка баланса по правилам карточек 18111 (shadow_ledger._simulate): старт 25 $, плечо 5, ставка минимум биржи, 1 на монету, не больше 2 в сторону, риск до 1% баланса.
Данные: SKC_DIR/skc_state.json (внутреннее состояние), skc_trades.json (сделки для страницы), skc_card.json (карточка), skc_cfg.json (необязательные настройки)."""
import os, sys, time, json, urllib.request
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, "/opt/trading-bot/positions")
import skc_strat as sk
import shadow_ledger as SL

D = os.environ.get("SKC_DIR", os.path.join(HERE, "data")); os.makedirs(D, exist_ok=True)
STF = os.path.join(D, "skc_state.json"); OUT = os.path.join(D, "skc_trades.json"); CARD = os.path.join(D, "skc_card.json"); CFGF = os.path.join(D, "skc_cfg.json")
KL = "https://data-api.binance.vision/api/v3/klines"
PAIRS_F = os.environ.get("SKC_PAIRS", "/opt/trading-bot/positions_regr/pairs.json")
TF = "30m"; TM = 1800000
DEF = {"start": 25.0, "stake": 6.0, "lev": 5, "slot_eq": 2.0, "min_slots": 3, "max_side": 2, "one_sym": True, "grow": True, "rcap": 1.0, "min_buf": 1.1,
       "tp_r": 2.0, "be_r": 1.0, "lock_r": 0.7, "trail_atr": 1.5, "hold_bars": 96, "min_risk_pct": 0.5,
       "fee_in": 0.02, "fee_tp": 0.02, "fee_sl": 0.05, "slip": 0.02, "lag_ms": 5000, "skip_syms": ["BTC", "LINK", "LTC"], "id0": 700000,
       "stop_mode": "lvl", "stop_atr": 1.0, "tp_mode": "near", "tp_floor_r": 0.5,
       # фильтры входа и режим БУ (значения по умолчанию = выключено, проверяются scripts/skc_gate_study.py)
       "gate_htf": False, "gate_knife_atr": 0.0, "gate_knife_bars": 12, "gate_room_r": 0.0, "be_mode": "touch"}


def cfg():
    c = dict(DEF)
    try: c.update(json.load(open(CFGF, encoding="utf-8")))
    except Exception: pass
    return c


def jsave(p, o):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(o, f, ensure_ascii=False)
    os.replace(tmp, p)


def load():
    try: return json.load(open(STF, encoding="utf-8"))
    except Exception: return {"seq": 0, "coins": {}, "closed": [], "t0": int(time.time() * 1000)}


def kl(sym, limit=1000):
    u = "%s?symbol=%s&interval=%s&limit=%d" % (KL, sym, TF, limit)
    return json.load(urllib.request.urlopen(u, timeout=20))


def bars(sym, now, lag):
    rows = [r for r in kl(sym + "USDT") if int(r[0]) + TM + lag <= now]
    if len(rows) < 120: return None
    return (np.array([int(r[0]) for r in rows]), np.array([float(r[1]) for r in rows]), np.array([float(r[2]) for r in rows]),
            np.array([float(r[3]) for r in rows]), np.array([float(r[4]) for r in rows]))


def close_pos(S, cs, p, xp, t_out, reason, C):
    sd = p["dir"]; fp = p["fp"]
    if reason == "target": ex = float(xp); fo = C["fee_tp"]
    else: ex = float(xp) * (1 - sd * C["slip"] / 100.0); fo = C["fee_sl"]
    net = sd * (ex / fp - 1) * 100.0 - C["fee_in"] - fo
    cs["open"].remove(p)
    p.update(status="closed", t_out=int(t_out), exit=float(ex), reason=reason, net_pct=round(net, 4), r_mult=round(net / p["R_pct"], 3))
    S["closed"].append(p)
    if len(S["closed"]) > 4000: del S["closed"][:500]


def manage_bar(S, cs, C, sym, t, o, h, l, c, k):
    for p in [x for x in cs["pend"] if x["sym"] == sym]:
        el = (int(t[k]) - p["t_sig"]) // TM
        if el < 1: continue
        sd = p["dir"]; E = p["entry"]
        if el > 3: cs["pend"].remove(p); continue
        if el > 1 and sd * (c[k - 1] - E) / p["atr"] > 0.5: cs["pend"].remove(p); continue
        if (sd > 0 and o[k] <= E) or (sd < 0 and o[k] >= E): fp = float(o[k])
        elif (sd > 0 and l[k] <= E) or (sd < 0 and h[k] >= E): fp = E
        else: continue
        cs["pend"].remove(p)
        R0 = abs(fp - p["stop"])
        if R0 <= 0: continue
        p.update(fp=fp, t_in=int(t[k]), risk0=R0, R_pct=R0 / fp * 100.0, stop0=p["stop"], armed=False, ext=fp, bars=-1, status="open", ev=[],
                 be_px=fp + sd * C["be_r"] * R0, lock_px=fp + sd * C["lock_r"] * R0)
        cs["open"].append(p)
    for p in [x for x in cs["open"] if x["sym"] == sym and int(t[k]) >= x["t_in"]]:
        sd = p["dir"]; R0 = p["risk0"]; p["bars"] += 1
        if (sd > 0 and l[k] <= p["stop"]) or (sd < 0 and h[k] >= p["stop"]):
            close_pos(S, cs, p, p["stop"], t[k] + TM, "trail/BE" if p["armed"] else "stop", C); continue
        if (sd > 0 and h[k] >= p["tp"]) or (sd < 0 and l[k] <= p["tp"]):
            close_pos(S, cs, p, p["tp"], t[k] + TM, "target", C); continue
        if not p["armed"]:
            hit = c[k] if C.get("be_mode") == "close" else (h[k] if sd > 0 else l[k])   # close: БУ только по закрытию свечи за порогом
            if sd * (hit - (p["fp"] + sd * C["be_r"] * R0)) >= 0:
                p["armed"] = True; lk = p["fp"] + sd * C["lock_r"] * R0; p["stop"] = max(p["stop"], lk) if sd > 0 else min(p["stop"], lk)
                p["ext"] = float(h[k] if sd > 0 else l[k]); p["ev"].append({"t": int(t[k]), "k": "be", "new": float(p["stop"])})
        else:
            p["ext"] = float(max(p["ext"], h[k]) if sd > 0 else min(p["ext"], l[k]))
            if C["trail_atr"] > 0:
                tr = p["ext"] - sd * C["trail_atr"] * p["atr"]; ns = max(p["stop"], tr) if sd > 0 else min(p["stop"], tr)
                if ns != p["stop"]:
                    if abs(ns - p["stop"]) >= 0.1 * p["atr"] and len(p["ev"]) < 40: p["ev"].append({"t": int(t[k]), "k": "stop", "new": float(ns)})
                    p["stop"] = ns
        if p["bars"] >= C["hold_bars"]: close_pos(S, cs, p, float(c[k]), t[k] + TM, "time", C)


def snapshot(sym, t, o, h, l, c, sg):
    try: ds = sk.draw_state(sym, t, o, h, l, c, TM)
    except Exception: ds = {"lines": [], "levels": [], "piv": [], "atr": 0}
    d = sg.get("draw") or {}
    return {"sc": sg["sc"], "kind": sg["kind"], "t_ev": sg["t_ev"], "lvl": sg["lvl"], "tgt": sg["tgt"], "line": d.get("line"), "t_sig": sg["t_sig"], "ds": ds}


def plan(sg, ds, C):
    """Стоп и цель сделки (одинаково для лонга и шорта, d=+1/-1).
    Стоп: за линией/уровнем сигнала (sg[lvl]) на stop_atr ATR: лонг ниже, шорт выше. stop_mode=sk вернёт стоп стратегии (экстремум +0.5 ATR).
    Цель: ближайшее из tp_r*R, ориентира стратегии (tgt) и ближайшего горизонтального уровня по ходу сделки (ближний край зоны, не ближе tp_floor_r*R). tp_mode=r даёт просто tp_r*R.
    Возвращает (стоп, цель) или None."""
    en = sg["entry"]; d = sg["dir"]; a = sg["atr"]; st = sg["stop"]
    if C.get("stop_mode", "lvl") == "lvl" and sg.get("lvl") is not None and a > 0: st = sg["lvl"] - d * C.get("stop_atr", 1.0) * a
    if (d > 0 and st >= en) or (d < 0 and st <= en): return None
    risk = abs(en - st); dist = C["tp_r"] * risk
    if C.get("tp_mode", "near") == "near":
        if sg.get("tgt") is not None: dist = min(dist, abs(sg["tgt"] - en))
        best = None
        for V in (ds or {}).get("levels", []):
            dd = d * ((V["lo"] if d > 0 else V["hi"]) - en)
            if dd >= C.get("tp_floor_r", 0.5) * risk and (best is None or dd < best): best = dd
        if best is not None: dist = min(dist, best)
    return float(st), float(en + d * dist)


def features(sg, c):
    """Контекст на свече сигнала: trend = +1 по тренду, -1 против, 0 неясно (цена и наклон EMA200 30m за 24 свечи);
    against = ход цены против сделки за gate_knife_bars свечей, в ATR."""
    d = sg["dir"]; a = sg["atr"]; k = 2.0 / 201; e = float(c[0]); es = [e]
    for x in c[1:]:
        e += k * (float(x) - e); es.append(e)
    px = 1 if c[-1] > es[-1] else -1
    sl = 1 if es[-1] > es[-25] else -1
    trend = (1 if px == d else -1) if px == sl else 0
    n = int(cfg().get("gate_knife_bars", 12))
    return {"trend": trend, "against": float(-d * (c[-1] - c[-1 - n]) / a) if a > 0 else 0.0}


def gate(sg, ft, tp, st, C):
    """Причина отказа от входа или None."""
    if C.get("gate_htf") and ft["trend"] < 0: return "htf"
    if C.get("gate_knife_atr", 0) > 0 and ft["against"] > C["gate_knife_atr"]: return "knife"
    if C.get("gate_room_r", 0) > 0 and abs(tp - sg["entry"]) < C["gate_room_r"] * abs(sg["entry"] - st): return "room"
    return None


def step(S, C, sym, now):
    cs = S["coins"].setdefault(sym, {"last": 0, "pend": [], "open": [], "seen": {}})
    exp_ = (now - C["lag_ms"]) // TM * TM - TM
    if cs["last"] >= exp_: return False
    arr = bars(sym, now, C["lag_ms"])
    if arr is None: return False
    t, o, h, l, c = arr; M = len(c); last = cs["last"]
    if int(t[-1]) <= last: return False
    ks = [k for k in range(M) if int(t[k]) > last][-300:] if last else [M - 1]
    for k in ks: manage_bar(S, cs, C, sym, t, o, h, l, c, k)
    i = M - 1
    for p in cs["open"]: p["last_px"] = float(c[i])
    try: sgs = sk.signals(sym, t, o, h, l, c, TM, i=i)
    except Exception as e: print("signals", sym, repr(e)[:120], flush=True); sgs = []
    for sg in sgs:
        if sg["key"] in cs["seen"]: continue
        cs["seen"][sg["key"]] = int(t[i])
        snap = snapshot(sym, t, o, h, l, c, sg)
        pl = plan(sg, snap.get("ds"), C)
        if pl is None: continue
        st, tp = pl
        if abs(sg["entry"] - st) / sg["entry"] * 100.0 < C["min_risk_pct"]: continue
        why = gate(sg, features(sg, c), tp, st, C)
        if why: print("gate", sym, sg["sc"], why, flush=True); continue
        S["seq"] += 1
        cs["pend"].append({"id": C["id0"] + S["seq"], "key": sg["key"], "sym": sym, "sc": sg["sc"], "dir": sg["dir"], "entry": sg["entry"], "stop": st, "tp": tp, "tgt": sg["tgt"],
                           "atr": sg["atr"], "planR": sg["planR"], "t_sig": int(t[i]), "status": "pend", "sk": snap})
    if len(cs["seen"]) > 800:
        for kk in sorted(cs["seen"], key=cs["seen"].get)[:300]: cs["seen"].pop(kk, None)
    cs["last"] = int(t[i]); return True


def rec(p):
    sd = p["dir"]; st = p["status"]
    r = {"id": p["id"], "sn": p["id"], "var": "A", "sym": p["sym"], "side": "long" if sd > 0 else "short", "kind": "sk_" + p["sc"], "sc": p["sc"], "tf": TF,
         "status": "gate" if st == "pend" else st, "t_sig": p["t_sig"], "t_in": p.get("t_in"), "entry": p.get("fp", p["entry"]), "stop": p.get("stop0", p["stop"]), "stop_now": p["stop"],
         "tp": p["tp"], "tgt": p.get("tgt"), "armed": p.get("armed", False), "be": p.get("be_px"), "lock": p.get("lock_px"), "ev": p.get("ev", []), "sk": p["sk"], "rr": p.get("planR"), "rp": p.get("R_pct")}
    if st == "closed": r.update(t_out=p["t_out"], exit=p["exit"], reason=p["reason"], net_pct=p["net_pct"], r_mult=p["r_mult"])
    return r


def publish(S, C):
    items = []
    for cs in S["coins"].values():
        for p in cs["pend"]: items.append(rec(p))
        for p in cs["open"]: items.append(rec(p))
    for p in S["closed"]: items.append(rec(p))
    items.sort(key=lambda x: x.get("t_out") or x.get("t_in") or x.get("t_sig") or 0, reverse=True)
    t0 = S.get("t0", 0); FM = {}
    try: FM = SL._filters(D)
    except Exception: pass
    tr = []
    for x in items:
        if x["status"] not in ("open", "closed") or not x.get("t_in") or x["t_in"] < t0: continue
        n0 = SL.min_notional(x["sym"], x["entry"], FM, C["min_buf"]) if FM else None
        tpe = round(abs(x["tp"] - x["entry"]) / x["entry"] * 100, 4)
        tr.append({"id": str(x["id"]), "sn": x["id"], "sym": x["sym"], "side": x["side"], "tf": TF, "kind": x["kind"], "k": "in", "t_in": int(x["t_in"]), "t_out": x.get("t_out"), "net_pct": x.get("net_pct"),
                   "r": x.get("r_mult"), "entry": x["entry"], "rp": x.get("rp"), "tpe": tpe, "n0": n0})
    skip = {s.upper() for s in C["skip_syms"]}
    tr = [x for x in tr if x["sym"].upper() not in skip]
    sim = SL._simulate(tr, C["start"], C["stake"], C["lev"], C["slot_eq"], C["min_slots"], C["one_sym"], C["max_side"], C["grow"], C["rcap"])
    taken = {str(r[0]): r for r in sim.get("tl", [])}
    for x in items:
        row = taken.get(str(x["id"]))
        x["taken"] = bool(row); x["n"] = row[11] if row else None
        x["usd"] = round(row[11] * x["net_pct"] / 100.0, 4) if (row and x.get("net_pct") is not None) else None
    sim.pop("ids", None)
    card = dict(sim, start=C["start"], t0=t0, stake=C["stake"], lev=C["lev"], max_side=C["max_side"], rcap=C["rcap"], skip_syms=sorted(skip), now=int(time.time() * 1000),
                pairs=len(S.get("pairs", [])), signals=sum(len(cs["seen"]) for cs in S["coins"].values()))
    jsave(OUT, {"t": int(time.time() * 1000), "items": items[:600]}); jsave(CARD, card)


def pairs(C):
    try: j = json.load(open(PAIRS_F, encoding="utf-8"))
    except Exception: return []
    ex = {str(x).upper() for x in (j.get("exclude") or [])} | {s.upper() for s in C["skip_syms"]}
    return [p for p in (j.get("pairs") or []) if p.upper() not in ex]


def run():
    S = load(); C = cfg(); jsave(STF, S); print("skc_engine start, t0", S["t0"], flush=True)
    while True:
        now = int(time.time() * 1000); ch = False; C = cfg(); S["pairs"] = pairs(C)
        for sym in S["pairs"]:
            try: ch = step(S, C, sym, now) or ch
            except Exception as e: print("step", sym, repr(e)[:120], flush=True)
            time.sleep(0.15)
        try:
            if ch or not os.path.exists(CARD): jsave(STF, S); publish(S, C)
        except Exception as e: print("publish", repr(e)[:200], flush=True)
        time.sleep(15)


if __name__ == "__main__": run()
