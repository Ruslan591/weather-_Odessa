#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""shadow_shift.py - группа баланса «1h/4h со сдвигом цели и БУ».
Что делает: раз в 5 минут берёт тени var A (1h/4h) из shadow.json и повторяет каждую по 1m свечам через pos.step, у которой цель и точка БУ
ближе ко входу (цель = вход + tp_f * (цель - вход), БУ = вход + be_f * (БУ - вход)); стоп и замок не трогаем. Итог закрытых повторов
кладёт в live/data/shadow_shift.json, его читает shadow_ledger.compute (линии g0 база и g1 сдвиг на одних и тех же сделках).
Ничего не пишет в shadow.json и боевые позиции. Параметры: positions_regr/shadow_shift.json {"on":true,"tfs":["1h","4h"],"tp_f":0.9,"be_f":0.8}."""
import sys, os, json, copy, time, traceback
sys.path.insert(0, "/opt/trading-bot/positions")
POSD = os.environ.get("POS_DIR", "/opt/trading-bot/positions_regr").rstrip("/") + "/"
os.environ["POS_DIR"] = POSD
import pos, exit_cfg
try: pos.decisions.auto = lambda *a, **k: None
except Exception: pass
STEP = getattr(pos, "_step_raw", pos.step)
OUT = os.environ.get("SHIFT_OUT", "/opt/trading-bot/live/data/shadow_shift.json")
SH = {"tp": 1.0, "be": 1.0}
_orig = exit_cfg.levels
def lv(p, *a, **kw):
    L = dict(_orig(p, *a, **kw)); e = p["entry"]
    if L.get("tp") is not None and SH["tp"] != 1.0: L["tp"] = e + (L["tp"] - e) * SH["tp"]
    if L.get("be_px") is not None and SH["be"] != 1.0: L["be_px"] = e + (L["be_px"] - e) * SH["be"]
    return L
exit_cfg.levels = lv        # подмена только в этом процессе, боевой код и файлы не трогаем
RESET = ("exit", "t_out", "reason", "net_pct", "r_mult", "pnl_usd", "parts", "rem", "tp1_done", "tp1_t", "be2_done", "be2_t", "armed_t", "trail_t", "sr_t", "mfe_pct", "mae_pct", "tl")
def log(m): print(time.strftime("%H:%M:%S"), m, flush=True)
def jl(p, d=None):
    try: return json.load(open(p, encoding="utf-8"))
    except Exception: return d
def candles(s):
    start = (s["t_in"] // 60000) * 60000 + 60000; end = start + int((s.get("max_h") or 24) * 3600000) + 7200000; out = []; cur = start
    for _ in range(6):
        ks = pos.kl(s["sym"], "1m", 1000, cur)
        if not ks: break
        out += [k for k in ks if int(k[0]) < end]
        if len(ks) < 1000 or int(ks[-1][0]) + 60000 >= end: break
        cur = int(ks[-1][0]) + 60000
    now = int(time.time() * 1000)
    return [k for k in out if int(k[0]) + 60000 <= now]
def sim(s, ks):
    p = copy.deepcopy(s)
    for k in RESET: p.pop(k, None)
    p.update(status="open", stop=p["stop0"], armed=False, trail_act=False, hi=p["entry"], lo=p["entry"], last_t=(p["t_in"] // 60000) * 60000)
    for k in ks:
        STEP(p, k); p["last_t"] = int(k[0])
        if p["status"] != "open": break
    return p if p["status"] != "open" else None
def run_pass():
    c = jl(POSD + "shadow_shift.json", {}) or {}
    if not c.get("on", True): return
    tfs = set(c.get("tfs") or ["1h", "4h"]); tpf = float(c.get("tp_f", 0.9)); bef = float(c.get("be_f", 0.8)); params = {"tfs": sorted(tfs), "tp_f": tpf, "be_f": bef}
    st = jl(OUT, {}) or {}
    if st.get("params") != params: st = {"params": params, "rows": {}}
    rows = st["rows"]; t0 = int((jl(POSD + "shadow_bal.json", {}) or {}).get("t0") or 0)
    items = (jl(POSD + "shadow.json", {}) or {}).get("items") or []
    todo = []
    for x in items:
        if x.get("var") not in ("A", None) or x.get("tf") not in tfs: continue
        s_ = x.get("status"); p = x.get("p") or {}; cf = x.get("cf") or {}
        if p.get("legacy"): continue
        if s_ in ("closed", "open") and p.get("t_in"): src, k = p, "in"
        elif s_ == "filtered" and cf.get("t_in"): src, k = cf, "cf"
        else: continue
        key = str(x.get("id")) + k
        if key in rows or src["t_in"] < t0: continue
        todo.append((key, src))
    SH["tp"] = tpf; SH["be"] = bef; n_new = n_open = n_skip = 0
    for key, src in todo:
        try:
            if not all(src.get(f) for f in ("tp", "stop0", "entry", "side", "sym", "t_in")): rows[key] = {"skip": 1}; n_skip += 1; continue
            ks = candles(src)
            if not ks: continue
            r = sim(src, ks)
            if r is None: n_open += 1; continue
            rows[key] = {"t_out": int(r["t_out"]), "net_pct": float(r["net_pct"]), "r": r.get("r_mult"), "reason": r.get("reason")}; n_new += 1
        except Exception as e: log("сделка %s: %r" % (key, e))
    SH["tp"] = 1.0; SH["be"] = 1.0
    st["upd"] = int(time.time() * 1000)
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(st, f, ensure_ascii=False)
    os.replace(tmp, OUT)
    log("проход: к расчёту %d, закрыто новых %d, ещё идут %d, пропущено %d, всего готово %d" % (len(todo), n_new, n_open, n_skip, len(rows)))
if __name__ == "__main__":
    log("shadow_shift старт, вывод %s" % OUT)
    while True:
        try: run_pass()
        except Exception: log("ошибка прохода: " + traceback.format_exc()[-600:])
        time.sleep(300)
