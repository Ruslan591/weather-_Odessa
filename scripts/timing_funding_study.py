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
print("universe", len(pairs), flush=True)
with ThreadPoolExecutor(4) as ex:
    arr = list(ex.map(lambda s: fetch(s, "1h", 1030), pairs))
    fund = list(ex.map(fetch_fund, pairs))
good = [i for i in range(len(pairs)) if len(arr[i]) > 2000]
pairs = [pairs[i] for i in good]; arr = [arr[i] for i in good]; fund = [fund[i] for i in good]
print("pairs with data", len(pairs), flush=True)
T0 = int(min(a[0, 0] for a in arr) // 3600000); T1 = int(max(a[-1, 0] for a in arr) // 3600000)
N, P = T1 - T0 + 1, len(pairs)
O = np.full((N, P), np.nan)
for j, a in enumerate(arr):
    O[(a[:, 0] // 3600000).astype(int) - T0, j] = a[:, 1]
print("grid hours %d pairs %d, from %s" % (N, P, time.strftime("%Y-%m-%d", time.gmtime(T0 * 3600))), flush=True)

# ---------- test A: hour-of-day ----------
print("\n=== A. time of day (UTC start hour), hold H hours, mean over pairs; excess = vs mean of all start hours. cost maker round trip 0.04%% ===")
for H in (1, 4, 8):
    R = O[H:] / O[:-H] - 1; cnt = (~np.isnan(R)).sum(1)
    m = np.where(cnt >= 40, np.nanmean(np.where(np.isnan(R), 0, R), 1) * P / np.maximum(cnt, 1), np.nan) * 100
    idx = np.arange(len(m)); hrs = (idx + T0) % 24; base = np.nanmean(m); rows = []
    hl = np.array([half((i + T0) * 3600000) for i in idx])
    for h in range(24):
        sel = (hrs == h) & ~np.isnan(m); x = m[sel] - base
        if len(x) < 300:
            continue
        t = x.mean() / (x.std() / len(x) ** 0.5)
        hv = {k: x[hl[sel] == k].mean() for k in sorted(set(hl[sel])) if (hl[sel] == k).sum() > 30}
        agree = sum(1 for v in hv.values() if np.sign(v) == np.sign(x.mean()))
        rows.append((abs(t), h, m[sel].mean(), x.mean(), t, agree, len(hv)))
    rows.sort(reverse=True)
    print("H=%d: all-hours mean %+.3f%% | top by |t| (72 tests overall, chance max |t| about 3.2):" % (H, base))
    for _, h, raw, exc, t, ag, nh in rows[:4]:
        print("   start %02d UTC: raw %+.3f%% excess %+.3f%% t %+.1f halves same sign %d/%d | excess minus cost %+.3f%%" % (h, raw, exc, t, ag, nh, abs(exc) - 0.04))

# ---------- test B: funding ----------
S = np.array([i for i in range(N) if (i + T0) % 8 == 0]); pos = {int(s): k for k, s in enumerate(S)}
FM = np.full((len(S), P), np.nan)
for j, fl in enumerate(fund):
    for t_ms, r in fl:
        i = int(round(t_ms / 3600000.0)) - T0
        if i in pos:
            FM[pos[i], j] = r
print("\n=== B. funding cross-section. signal = previous settlement rate; long lowest 20%%, short highest 20%% by funding; entry open of settlement hour; hold H hours (carry of crossed settlements included) ===")
for Hh, stride in ((9, 1), (25, 3)):
    rec = []
    nset = (Hh - 1) // 8
    for k in range(1, len(S) - nset - 1):
        if stride == 3 and (S[k] + T0) % 24 != 0:
            continue
        i = int(S[k])
        if i + Hh >= N:
            continue
        sig = FM[k - 1]; carry = np.zeros(P); okc = np.ones(P, bool)
        for q in range(1, nset + 1):
            carry += FM[k + q]; okc &= ~np.isnan(FM[k + q])
        r = O[i + Hh] / O[i] - 1
        ok = ~np.isnan(sig) & okc & ~np.isnan(r)
        if ok.sum() < 40:
            continue
        ids = np.where(ok)[0]; order = ids[np.argsort(sig[ids])]; q5 = max(1, len(ids) // 5)
        lo, hi = order[:q5], order[-q5:]
        ln = (r[lo] - carry[lo]).mean() * 100; sn = (-r[hi] + carry[hi]).mean() * 100; mk = (r[ids] - carry[ids]).mean() * 100
        rec.append(((i + T0) * 3600000, ln, sn, mk, (r[lo]).mean() * 100, (-r[hi]).mean() * 100))
    rec = np.array(rec); tt = rec[:, 0]
    print("\nH=%d h, %d independent-ish entries" % (Hh, len(rec)))
    print("  legs per $1 before cost: long lowest-funding %+.3f%%  short highest-funding %+.3f%% (of which price only: long %+.3f%% short %+.3f%%) | market long-all (with carry) %+.3f%%" % (rec[:, 1].mean(), rec[:, 2].mean(), rec[:, 4].mean(), rec[:, 5].mean(), rec[:, 3].mean()))
    for c in (0.04, 0.10):
        for name, v in (("long+short (per $1 each side)", rec[:, 1] + rec[:, 2] - 2 * c), ("short high-funding only", rec[:, 2] - c), ("long low-funding only", rec[:, 1] - c)):
            t = v.mean() / (v.std() / len(v) ** 0.5)
            hv = {}
            for x_t, x_v in zip(tt, v):
                hv.setdefault(half(x_t), []).append(x_v)
            hs = " ".join("%s %+.2f" % (k, np.mean(a)) for k, a in sorted(hv.items()))
            pos_h = sum(1 for a in hv.values() if np.mean(a) > 0)
            print("  cost %.2f%%/leg  %-30s net %+.3f%% t %+.1f | halves positive %d/%d | %s" % (c, name, v.mean(), t, pos_h, len(hv), hs))
print("\nDONE")
