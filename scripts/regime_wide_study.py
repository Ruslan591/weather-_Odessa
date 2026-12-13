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

MODE = sys.argv[1] if len(sys.argv) > 1 else "wide"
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



import heapq


def pick_universe(n=120):
    """top-n USDT pairs by 24h volume (spot), only those that trade as USDT-M perpetuals when fapi is reachable"""
    tk = json.load(urllib.request.urlopen("https://data-api.binance.vision/api/v3/ticker/24hr", timeout=30))
    bad = ("USDC", "FDUSD", "TUSD", "USDP", "DAI", "EUR", "AEUR", "XUSD", "USD1", "BFUSD", "UST", "PAXG", "WBTC", "WBETH")
    rows = []
    for x in tk:
        s = x["symbol"]
        if not s.endswith("USDT"):
            continue
        b = s[:-4]
        if b in bad or b.endswith(("UP", "DOWN", "BULL", "BEAR")) or any(b == z for z in bad):
            continue
        rows.append((float(x["quoteVolume"]), s))
    rows.sort(reverse=True)
    minn, perp = {}, None
    try:
        ei = json.load(urllib.request.urlopen("https://fapi.binance.com/fapi/v1/exchangeInfo", timeout=30))
        perp = set()
        for sy in ei["symbols"]:
            if sy.get("contractType") == "PERPETUAL" and sy.get("quoteAsset") == "USDT" and sy.get("status") == "TRADING":
                perp.add(sy["symbol"])
                for f in sy["filters"]:
                    if f["filterType"] == "MIN_NOTIONAL":
                        minn[sy["symbol"]] = float(f["notional"])
        print("fapi ok: %d perps" % len(perp), flush=True)
    except Exception as e:
        print("fapi not reachable (%s): no perp filter, min notional 5 USD for all" % type(e).__name__, flush=True)
    out = [s for v, s in rows if (perp is None or s in perp)][:n]
    return out, minn


def portfolio(tr, B, f, MINN, L=5.0, hard=0.10):
    """tr: (t_in, t_out, rp%, net%, sym). risk f of equity per trade by stop; min notional of exchange; leverage L; hard cap: a forced min position may risk at most `hard` of equity."""
    E, used, h = float(B), 0.0, []
    peak, mdd, taken, skipped, forced, ruined = E, 0.0, 0, 0, 0, False
    for t_in, t_out, rp, net, sym in sorted(tr):
        while h and h[0][0] <= t_in:
            _, mg, pnl = heapq.heappop(h); used -= mg; E += pnl; peak = max(peak, E); mdd = max(mdd, 1 - E / peak)
        if E <= 0:
            ruined = True; break
        mn = MINN.get(sym, 5.0)
        notional = f * E / (rp / 100.0)
        if notional < mn:
            if mn * rp / 100.0 > hard * E:
                skipped += 1; continue
            notional = mn; forced += 1
        notional = min(notional, E * L)
        mg = notional / L
        if used + mg > E:
            skipped += 1; continue
        used += mg; taken += 1
        heapq.heappush(h, (t_out, mg, notional * net / 100.0))
    while h:
        _, mg, pnl = heapq.heappop(h); E += pnl; peak = max(peak, E); mdd = max(mdd, 1 - E / peak)
    return E, mdd, taken, skipped, forced, ruined


def concurrency(tr):
    ev = []
    for t_in, t_out, *_ in tr:
        ev.append((t_in, 1)); ev.append((t_out, -1))
    ev.sort(); cur, mx, samples = 0, 0, []
    for t, d in ev:
        cur += d; mx = max(mx, cur); samples.append(cur)
    return mx, float(np.percentile(samples, 95)) if samples else 0


def study(TF, DAYS, pairs, alts, rtfs, rdays, MINN):
    t0 = time.time(); ns = load_ns(TF, DAYS)
    ch_regression, atr14, gen_bounce, real_trades, control_trades, fmt = (ns[k] for k in ("ch_regression", "atr14", "gen_bounce", "real_trades", "control_trades", "fmt"))
    RS = {v: regime_series(v, rdays[v], alts, 1) for v in rtfs}
    variants = ["none"] + list(rtfs)
    acc = {v: dict(nord=0, real=[], ctl=[], blk=[], tr=[], att=0) for v in variants}
    rng = np.random.default_rng(7); used_pairs = 0
    for sym in pairs:
        try:
            a = ns["klines"](sym, TF, DAYS)
        except Exception as e:
            print(sym, "fetch fail", type(e).__name__, flush=True); continue
        if len(a) < 1000:
            continue
        used_pairs += 1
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
            A = acc[v]; A["nord"] += len(keep)
            rt, att = real_trades(o, h, l, c, keep); A["real"] += rt; A["att"] += att
            A["ctl"] += control_trades(o, h, l, c, atr, keep, rng)
            A["tr"] += [(int(ts[x["fill"]]), int(ts[x["exit"]]), x["rp"], x["gross"] - x["fee"], sym) for x in rt]
            if blk:
                A["blk"] += real_trades(o, h, l, c, blk)[0]
    print("\n==== SIGNAL TF %s, %d days, %d pairs used. bounce/opp, fees maker 0.02 / taker 0.05 per side as in chan_htf_study ====" % (TF, DAYS, used_pairs))
    allt = sorted(x[0] for x in acc["none"]["tr"]); tmid = allt[len(allt) // 2] if allt else 0
    for v in variants:
        A = acc[v]; tr = A["tr"]
        print("\n[regime: %s] orders %d" % (v, A["nord"]))
        print("  REAL    ", fmt(A["real"], max(A["att"], 1)))
        print("  CONTROL ", fmt(A["ctl"], A["nord"], ns["DRAWS"]))
        if v != "none":
            print("  BLOCKED standalone", fmt(A["blk"], 1))
        if tr:
            n1 = [x[3] for x in tr if x[0] < tmid]; n2 = [x[3] for x in tr if x[0] >= tmid]; rp = np.array([x[2] for x in tr])
            mx, p95 = concurrency(tr)
            print("  halves net: 1st %+.3f%% (n=%d)  2nd %+.3f%% (n=%d) | stop%% median %.1f p90 %.1f p99 %.1f | open positions at once: max %d, p95 %.0f" % (np.mean(n1), len(n1), np.mean(n2), len(n2), np.median(rp), np.percentile(rp, 90), np.percentile(rp, 99), mx, p95))
            for f in (0.02, 0.05):
                row = []
                for B in (7, 15, 30, 60, 120, 300):
                    E, mdd, tk, sk, fc, ru = portfolio(tr, B, f, MINN)
                    row.append("B%d: x%.3g dd%.0f%% take%d skip%d forced%d%s" % (B, E / B, 100 * mdd, tk, sk, fc, " RUIN" if ru else ""))
                print("  portfolio risk %.0f%%/trade, lev 5x, hard cap 10%%:" % (100 * f)); [print("     " + r) for r in row]
    json.dump({v: acc[v]["tr"] for v in variants}, open("/tmp/rk_wide_tr_%s.json" % TF, "w"))
    json.dump(MINN, open("/tmp/rk_wide_minn.json", "w"))
    print("\nDONE %.0fs" % (time.time() - t0), flush=True)


pairs, MINN = pick_universe(120)
print("universe %d pairs: %s ..." % (len(pairs), " ".join(p[:-4] for p in pairs[:30])), flush=True)
ns0 = load_ns("4h", 1000); SY = ns0["SYMS"]
for TF in ("4h", "6h"):
    study(TF, 1000, pairs, SY[1:], ["1h", "1d"], {"1h": 1030, "1d": 1300}, MINN)
