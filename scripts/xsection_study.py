import sys, os, json, time, urllib.request
import numpy as np
STEP = {"1m": 60000, "5m": 300000, "15m": 900000, "1h": 3600000, "4h": 14400000, "6h": 21600000, "1d": 86400000}
BASES = ["https://api.binance.com", "https://data-api.binance.vision"]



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



import heapq
from concurrent.futures import ThreadPoolExecutor
def fetch_fund(sym, days=1030):
    fn = "/tmp/rk_fund_%s.json" % sym
    if os.path.exists(fn):
        return json.load(open(fn))
    start = int((time.time() - days * 86400) * 1000); out = []
    while True:
        u = "https://fapi.binance.com/fapi/v1/fundingRate?symbol=%s&limit=1000&startTime=%d" % (sym, start)
        try:
            d = json.load(urllib.request.urlopen(u, timeout=20))
        except Exception:
            break
        if not d:
            break
        out += [(int(x["fundingTime"]), float(x["fundingRate"])) for x in d]
        if len(d) < 1000:
            break
        start = int(d[-1]["fundingTime"]) + 1; time.sleep(0.05)
    json.dump(out, open(fn, "w")); return out

def half(ts_ms):
    t = time.gmtime(ts_ms / 1000); return "%dH%d" % (t.tm_year, 1 if t.tm_mon <= 6 else 2)


pairs, MINN = pick_universe(120)
arr = [fetch(s, "1h", 1030) for s in pairs]
good = [i for i in range(len(pairs)) if len(arr[i]) > 2000]
pairs = [pairs[i] for i in good]; arr = [arr[i] for i in good]
T0 = int(min(a[0, 0] for a in arr) // 3600000); T1 = int(max(a[-1, 0] for a in arr) // 3600000)
N, P = T1 - T0 + 1, len(pairs)
O = np.full((N, P), np.nan)
for j, a in enumerate(arr):
    O[(a[:, 0] // 3600000).astype(int) - T0, j] = a[:, 1]
print("pairs %d, hours %d, from %s" % (P, N, time.strftime("%Y-%m-%d", time.gmtime(T0 * 3600))), flush=True)
def half(t_ms):
    g = time.gmtime(t_ms / 1000); return "%dH%d" % (g.tm_year, 1 if g.tm_mon <= 6 else 2)
first = ((24 - T0 % 24) % 24)
def run(Lh, Hh, k):
    rec = []
    i = first
    while i < Lh:
        i += 24
    while i + Hh < N:
        sig = O[i] / O[i - Lh] - 1; fwd = O[i + Hh] / O[i] - 1
        ids = np.where(~np.isnan(sig) & ~np.isnan(fwd))[0]
        if len(ids) >= 40:
            q = max(1, int(round(len(ids) * k))) if k < 1 else int(k)
            o = ids[np.argsort(sig[ids])]
            lo, hi = o[:q], o[-q:]
            rec.append(((i + T0) * 3600000, (fwd[lo].mean() - fwd[hi].mean()) * 100))
        i += Hh
    return np.array(rec)
print("\nCross-section of %d pairs: long the biggest LOSERS / short the biggest WINNERS over lookback L (reversal; momentum = the opposite sign). Per $1 on each side. Rebalance every H, full turnover. cost c = round trip per leg (maker 0.04%% / taker 0.10%%); funding and shorting borrow ignored." % P)
print("%-18s %5s | gross rev %%/period  t | net REV c.04  t  halves+ | net REV c.10 | net MOM c.04 halves+ | maxDD(cum net,best dir)  | since 2025 net" % ("L / H / names", "n"))
for Lh, Hh in ((24, 24), (72, 24), (168, 24), (336, 24), (72, 72), (168, 72), (336, 72), (720, 72)):
    for k in (0.2, 5):
        r = run(Lh, Hh, k)
        if len(r) < 50:
            continue
        g = r[:, 1]; t = g.mean() / (g.std() / len(g) ** 0.5)
        def hp(v):
            hv = {}
            for tt, x in zip(r[:, 0], v):
                hv.setdefault(half(tt), []).append(x)
            ok_ = [np.mean(a) > 0 for a in hv.values() if len(a) >= 8]
            return sum(ok_), len(ok_)
        rev4, rev10, mom4 = g - 0.08, g - 0.20, -g - 0.08
        tn = rev4.mean() / (rev4.std() / len(g) ** 0.5)
        best = rev4 if rev4.mean() >= mom4.mean() else mom4
        cum = np.cumsum(best); dd = (np.maximum.accumulate(cum) - cum).max()
        sel = r[:, 0] >= 1735689600000
        print("L%4dh H%3dh %-5s %5d | %+6.3f %+5.1f | %+6.3f %+5.1f %d/%d | %+6.3f | %+6.3f %d/%d | %6.1f%% (%s) | %+.3f" % (
            Lh, Hh, ("20%" if k < 1 else "5nm"), len(g), g.mean(), t, rev4.mean(), tn, *hp(rev4), rev10.mean(), mom4.mean(), *hp(mom4), dd, "rev" if best is rev4 else "mom", best[sel].mean() if sel.any() else float("nan")))
print("DONE")
