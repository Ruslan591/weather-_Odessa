"""regime_tf_study.py htf|m5 -- does the market-regime side filter (tg_regime.regime_at, same code as the bot) help the channel bounce,
and on WHICH timeframe should the regime be computed?
htf: signal TF 4h and 6h (1000 days, 25 pairs, regression channel bounce/opp as in chan_htf_study); regime on BTC 1h (bot), 4h, 1d (+6h for 6h).
m5 : signal TF 5m (60 days, 12 pairs); regime on BTC 1h (bot), 15m, 5m, 1m (1s history is not practical).
Regime = RG.regime_at on closed BTC bars of the regime TF (+ share of falling alts over 24 bars of that TF), raw (no hysteresis), known at bar close.
Filter as in bot (RG.cond): flat -> allow; up -> only long; down -> only short. Orders filtered BEFORE one-position-per-pair logic.
Compared: no filter, each regime TF; plus standalone result of the BLOCKED orders (what the filter throws away). CONTROL = same geometry at random bars."""
import sys, os, json, time, urllib.request
import numpy as np
sys.path.insert(0, "/opt/tg-notify")
import tg_regime as RG

MODE = sys.argv[1] if len(sys.argv) > 1 else "htf"
RAW = "https://raw.githubusercontent.com/ruslan591/weather-_Odessa/main/scripts/chan_htf_study.py"
SRC = urllib.request.urlopen(RAW, timeout=30).read().decode().rstrip()
assert SRC.endswith("main()")
SRC = SRC[:-6]
STEP = {"1m": 60000, "5m": 300000, "15m": 900000, "1h": 3600000, "4h": 14400000, "6h": 21600000, "1d": 86400000}
BASES = ["https://api.binance.com", "https://data-api.binance.vision"]


def load_ns(tf, days):
    sys.argv = ["x", tf, str(days)]
    ns = {"__name__": "htfstudy"}
    exec(compile(SRC, "chan_htf_study", "exec"), ns)
    return ns


def fetch(sym, tf, days):
    fn = "/tmp/rk_%s_%s_%d.npy" % (sym, tf, days)
    if os.path.exists(fn):
        return np.load(fn)
    need = int(days * 86400000 / STEP[tf]) + 1
    end, parts = None, []
    while need > 0:
        lim = min(1000, need); d = None
        for b in BASES:
            u = "%s/api/v3/klines?symbol=%s&interval=%s&limit=%d" % (b, sym, tf, lim) + ("&endTime=%d" % end if end else "")
            try:
                d = json.load(urllib.request.urlopen(u, timeout=20)); break
            except Exception:
                d = None
        if not d:
            break
        parts.insert(0, d); end = int(d[0][0]) - 1; need -= len(d)
        if len(d) < lim:
            break
        time.sleep(0.03)
    rows = [r for p in parts for r in p][:-1]
    a = np.array([[float(x) for x in r[:6]] for r in rows]); np.save(fn, a)
    return a


def regime_series(tf, days, alts, stride=1):
    step = STEP[tf]
    b = fetch("BTCUSDT", tf, days); t = b[:, 0].astype(np.int64); n = len(t)
    Hl, Ll, Cl = b[:, 2].tolist(), b[:, 3].tolist(), b[:, 4].tolist()
    ch = []
    for s in alts:
        a = fetch(s, tf, days); d = dict(zip(a[:, 0].astype(np.int64).tolist(), a[:, 4].tolist()))
        ca = np.array([d.get(int(x), np.nan) for x in t]); chg = np.full(n, np.nan); chg[24:] = ca[24:] / ca[:-24] - 1; ch.append(chg)
    ch = np.array(ch); ct, rg = [], []
    code = {"flat": 0, "up": 1, "down": -1}
    for i in range(210, n, stride):
        col = ch[:, i]; col = col[~np.isnan(col)]
        ds = float((col < 0).mean()) if len(col) >= 0.6 * len(alts) else None
        f = RG.regime_at(Hl[max(0, i - 499):i + 1], Ll[max(0, i - 499):i + 1], Cl[max(0, i - 499):i + 1], ds, None)
        if f:
            ct.append(int(t[i]) + step); rg.append(code[f["raw"]])
    ct = np.array(ct); rg = np.array(rg)
    share = {k: round(100.0 * (rg == v).mean()) for k, v in code.items()}
    print("regime %s: %d points, shares %%: %s, switches %d" % (tf, len(rg), share, int((np.diff(rg) != 0).sum())), flush=True)
    return ct, rg


def reg_at(ct, rg, ts):
    idx = np.searchsorted(ct, ts, side="right") - 1
    return np.where(idx >= 0, rg[np.clip(idx, 0, None)], 99)


def allowed(side, r):
    return r == 0 or (side > 0 and r == 1) or (side < 0 and r == -1)


def study(TF, DAYS, pairs, alts, rtfs, rdays, strides):
    t0 = time.time(); ns = load_ns(TF, DAYS)
    ch_regression, atr14, gen_bounce, real_trades, control_trades, fmt = (ns[k] for k in ("ch_regression", "atr14", "gen_bounce", "real_trades", "control_trades", "fmt"))
    RS = {v: regime_series(v, rdays[v], alts, strides.get(v, 1)) for v in rtfs}
    print("regimes ready %.0fs" % (time.time() - t0), flush=True)
    variants = ["none"] + list(rtfs)
    acc = {v: dict(nord=0, real=[], ctl=[], blk=[], nblk=0, ls=[0, 0]) for v in variants}
    rng = np.random.default_rng(7)
    for sym in pairs:
        a = ns["klines"](sym, TF, DAYS)
        if len(a) < 1000:
            print(sym, "short", len(a)); continue
        ts, o, h, l, c = a[:, 0].astype(np.int64), a[:, 1], a[:, 2], a[:, 3], a[:, 4]
        atr = atr14(h, l, c); up, lw, dr = ch_regression(h, l, c, atr)
        orders = gen_bounce(c, atr, up, lw, dr, "opp")
        R = {v: reg_at(RS[v][0], RS[v][1], ts) for v in rtfs}
        ok = np.ones(len(ts), bool)
        for v in rtfs:
            ok &= R[v] != 99
        orders = [od for od in orders if ok[od["i0"]]]
        for v in variants:
            keep = orders if v == "none" else [od for od in orders if allowed(od["side"], R[v][od["i0"]])]
            blk = [] if v == "none" else [od for od in orders if not allowed(od["side"], R[v][od["i0"]])]
            A = acc[v]; A["nord"] += len(keep); A["nblk"] += len(blk)
            rt, att = real_trades(o, h, l, c, keep); ct = control_trades(o, h, l, c, atr, keep, rng)
            A["real"] += rt; A["ctl"] += ct; A["att"] = A.get("att", 0) + att
            A["ls"][0] += sum(1 for x in keep if x["side"] > 0); A["ls"][1] += sum(1 for x in keep if x["side"] < 0)
            if blk:
                bt, _ = real_trades(o, h, l, c, blk); A["blk"] += bt
        print("%s done %.0fs" % (sym, time.time() - t0), flush=True)
    print("\n==== SIGNAL TF %s, %d days, %d pairs. bounce/opp. net after fees; CONTROL = same geometry at random bars x%d ====" % (TF, DAYS, len(pairs), ns["DRAWS"]))
    for v in variants:
        A = acc[v]
        print("\n[regime: %s] orders kept %d (long %d / short %d), blocked %d" % (v, A["nord"], A["ls"][0], A["ls"][1], A["nblk"]))
        print("  REAL    ", fmt(A["real"], max(A.get("att", 1), 1)))
        print("  CONTROL ", fmt(A["ctl"], A["nord"], ns["DRAWS"]))
        if v != "none":
            print("  BLOCKED (standalone, thrown away by the filter)", fmt(A["blk"], 1))
    print("\nDONE %.0fs" % (time.time() - t0), flush=True)


if MODE == "htf":
    ns0 = load_ns("4h", 1000); SY = ns0["SYMS"]
    for TF, rtfs in (("4h", ["1h", "4h", "1d"]), ("6h", ["1h", "4h", "6h", "1d"])):
        study(TF, 1000, SY, SY[1:], rtfs, {"1h": 1030, "4h": 1080, "6h": 1080, "1d": 1300}, {})
elif MODE == "m5l":
    ns0 = load_ns("5m", 240); SY = ns0["SYMS"]
    study("5m", 240, SY[:12], SY[1:13], ["1h", "4h", "1d"], {"1h": 270, "4h": 300, "1d": 500}, {})
elif MODE == "m5h":
    ns0 = load_ns("5m", 60); SY = ns0["SYMS"]
    study("5m", 60, SY[:12], SY[1:13], ["1h", "4h", "1d"], {"1h": 80, "4h": 120, "1d": 330}, {})
else:
    ns0 = load_ns("5m", 60); SY = ns0["SYMS"]
    study("5m", 60, SY[:12], SY[1:13], ["1h", "15m", "5m", "1m"], {"1h": 80, "15m": 64, "5m": 62, "1m": 61}, {"1m": 5})
