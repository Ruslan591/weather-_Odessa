# -*- coding: utf-8 -*-
"""SKC: фильтры входа и режимы БУ/трейла на длинной истории. Карточку и живые данные не трогает.
Сигналы и сопровождение берутся из skc_engine.py (каталог SKC_CODE). Каждая сделка считается независимо.
История делится по времени: первые 60% (IS) и последние 40% (OOS); вариант годен, только если лучше базы в обеих частях."""
import os, sys, time, json, math, pickle, urllib.request
os.environ["SKC_DIR"] = "/tmp/skc_study_data"
sys.path.insert(0, os.environ.get("SKC_CODE", "/tmp/skc_study")); sys.path.insert(1, "/opt/trading-bot/skc"); sys.path.insert(2, "/opt/trading-bot/positions")
import numpy as np
from multiprocessing import Pool
import skc_engine as E

BARS = int(os.environ.get("BARS", "6000")); NOW = int(time.time() * 1000)


def hist(sym):
    rows = []; end = None
    while len(rows) < BARS:
        u = "%s?symbol=%sUSDT&interval=%s&limit=1000%s" % (E.KL, sym, E.TF, "&endTime=%d" % end if end else "")
        r = json.load(urllib.request.urlopen(u, timeout=30))
        if not r: break
        rows = r + rows; end = int(r[0][0]) - 1
        if len(r) < 1000: break
    rows = [r for r in rows if int(r[0]) + E.TM + 5000 <= NOW]
    return (np.array([int(r[0]) for r in rows]),) + tuple(np.array([float(r[j]) for r in rows]) for j in (1, 2, 3, 4))


def collect(sym):
    try: t, o, h, l, c = hist(sym)
    except Exception as e:
        print(sym, "err", repr(e)[:80], flush=True); return sym, None, []
    seen = set(); out = []
    for i in range(999, len(c)):
        a = i - 998; w = (t[a:i + 1], o[a:i + 1], h[a:i + 1], l[a:i + 1], c[a:i + 1])
        for sg in E.sk.signals(sym, *w, E.TM):
            if sg["key"] in seen: continue
            seen.add(sg["key"])
            ds = E.snapshot(sym, *w, sg)["ds"]
            out.append((i, sg, {"levels": ds.get("levels", [])}, E.features(sg, w[4])))
    print(sym, len(c), len(out), flush=True)
    return sym, (t, o, h, l, c), out


def trade(sym, arr, i, sg, ds, ft, C):
    pl = E.plan(sg, ds, C)
    if pl is None: return None
    st, tp = pl
    if abs(sg["entry"] - st) / sg["entry"] * 100.0 < C["min_risk_pct"]: return None
    if E.gate(sg, ft, tp, st, C): return None
    t, o, h, l, c = arr
    p = {"id": 1, "sym": sym, "dir": sg["dir"], "entry": sg["entry"], "stop": st, "tp": tp, "atr": sg["atr"], "t_sig": int(t[i]), "status": "pend"}
    cs = {"pend": [p], "open": []}; S = {"closed": []}
    for k in range(i + 1, len(c)):
        E.manage_bar(S, cs, C, sym, t, o, h, l, c, k)
        if S["closed"]: return S["closed"][0]["r_mult"]
        if not cs["pend"] and not cs["open"]: return None
    return None


def stat(x):
    if len(x) < 2: return "n=%d" % len(x)
    a = np.array(x); wins = a[a > 0]
    return "n=%4d win=%2.0f%% avgR=%+.3f se=%.3f sumR=%+7.1f avgW=%.2f" % (len(a), 100 * len(wins) / len(a), a.mean(), a.std() / math.sqrt(len(a)), a.sum(), wins.mean() if len(wins) else 0)


def main():
    C0 = E.cfg()
    C0.update({"gate_htf": False, "gate_knife_atr": 0.0, "gate_room_r": 0.0, "be_mode": "touch"})
    cache = "/tmp/skc_study_%d.pkl" % BARS
    if os.path.exists(cache): data = pickle.load(open(cache, "rb"))
    else:
        coins = E.pairs(C0)
        with Pool(int(os.environ.get("PROCS", "2"))) as P: data = P.map(collect, coins, chunksize=1)
        pickle.dump(data, open(cache, "wb"))
    data = [d for d in data if d[1] is not None]
    ts = sorted(int(arr[0][i]) for _, arr, sg in data for i, *_ in sg)
    cut = ts[int(len(ts) * 0.6)]
    print("coins", len(data), "raw signals", len(ts), "days %.0f" % ((ts[-1] - ts[0]) / 86400000), "cut", time.strftime("%Y-%m-%d", time.gmtime(cut / 1000)))
    V = [("base", {}), ("gate_htf", {"gate_htf": True}), ("knife3", {"gate_knife_atr": 3.0}), ("knife5", {"gate_knife_atr": 5.0}),
         ("room0.8", {"gate_room_r": 0.8}), ("room1.0", {"gate_room_r": 1.0}), ("htf+knife3", {"gate_htf": True, "gate_knife_atr": 3.0}),
         ("be_close", {"be_mode": "close"}), ("be1.5", {"be_r": 1.5}), ("lock0.1", {"lock_r": 0.1}), ("trail2.5", {"trail_atr": 2.5}), ("trail_off", {"trail_atr": 0}),
         ("be_close+trail2.5", {"be_mode": "close", "trail_atr": 2.5})]
    for name, ov in V:
        C = dict(C0, **ov); res = {"IS": [], "OOS": []}; side = {}
        for sym, arr, sgs in data:
            for i, sg, ds, ft in sgs:
                r = trade(sym, arr, i, sg, ds, ft, C)
                if r is None: continue
                part = "IS" if arr[0][i] < cut else "OOS"; res[part].append(r)
                if name == "base": side.setdefault((ft["trend"], part), []).append(r)
        print("\n== " + name); print(" IS  " + stat(res["IS"])); print(" OOS " + stat(res["OOS"]))
        for key in sorted(side): print("  trend=%+d %-3s " % key + stat(side[key]))
        sys.stdout.flush()


if __name__ == "__main__": main()
