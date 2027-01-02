#!/usr/bin/env python3
"""Range (consolidation) breakout study on Binance, no models.
A = stop orders on both borders; B = 1h close outside range (B2: volume >= 2x median).
Costs: 0.1% per side. Intrabar path by 5m bars, ambiguous bar = stop."""
import json, time, urllib.request, statistics as st

PAIRS = "ETH SOL XRP ZEC NEAR HYPE UNI LTC STRK".split()
DAYS, FEE, SLIP, WAIT, HOLD = 365, 0.001, 0.0002, 6, 24

def load(sym):
    end = int(time.time() * 1000) // 3600000 * 3600000
    t, out = end - DAYS * 86400000, []
    while t < end:
        url = ("https://api.binance.com/api/v3/klines?symbol=%sUSDT&interval=5m&startTime=%d&endTime=%d&limit=1000"
               % (sym, t, end - 1))
        k = json.load(urllib.request.urlopen(url, timeout=30))
        if not k:
            break
        out += [(x[0], float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[7])) for x in k]
        t = k[-1][0] + 300000
        time.sleep(0.15)
    return out

def hourly(m):
    h = []
    for i, b in enumerate(m):
        key = b[0] // 3600000
        if not h or h[-1]["k"] != key:
            h.append(dict(k=key, o=b[1], h=b[2], l=b[3], c=b[4], v=b[5], i0=i, i1=i + 1))
        else:
            x = h[-1]
            x["h"], x["l"], x["c"] = max(x["h"], b[2]), min(x["l"], b[3]), b[4]
            x["v"] += b[5]
            x["i1"] = i + 1
    return h

def follow(m, i, side, entry, stop, take, first):
    """exit price and 5m index; i = first bar to check"""
    end = min(len(m), i + HOLD * 12)
    for j in range(i, end):
        _, o, hi, lo, c, _v = m[j]
        gap = j != first
        if (lo <= stop) if side > 0 else (hi >= stop):
            px = o if gap and (o - stop) * side < 0 else stop
            return px * (1 - SLIP * side), j, "stop"
        if j != first and ((hi >= take) if side > 0 else (lo <= take)):
            return take, j, "take"
    return m[end - 1][4], end - 1, "time"

def run(m, h, atr, N, k, mode, stopmode, rr):
    res, i = [], 100
    while i < len(h) - 1:
        win = h[i - N + 1:i + 1]
        hi, lo = max(b["h"] for b in win), min(b["l"] for b in win)
        if k and hi - lo > k * atr[i]:
            i += 1
            continue
        mid = (hi + lo) / 2
        trade = None
        if mode == "A":
            for j in range(h[i]["i1"], h[min(i + WAIT, len(h) - 1)]["i1"]):
                _, o, bh, bl, c, _v = m[j]
                up, dn = bh > hi, bl < lo
                if up or dn:
                    side = 1 if up else -1
                    if up and dn:
                        side = 1 if abs(o - hi) < abs(o - lo) else -1
                    lvl = hi if side > 0 else lo
                    entry = (max(o, lvl) if side > 0 else min(o, lvl)) * (1 + SLIP * side)
                    trade = (j, side, entry, j)
                    break
        else:
            med = st.median(b["v"] for b in win)
            for n in range(i + 1, min(i + 1 + WAIT, len(h) - 1)):
                c = h[n]["c"]
                if c > hi or c < lo:
                    if mode == "B" or h[n]["v"] >= 2 * med:
                        side = 1 if c > hi else -1
                        trade = (h[n]["i1"], side, c * (1 + SLIP * side), -1)
                    break
        if not trade or trade[0] >= len(m) - 1:
            i += WAIT
            continue
        j, side, entry, first = trade
        stop = mid if stopmode == "mid" else (lo if side > 0 else hi)
        risk = (entry - stop) * side
        if risk / entry < 0.005:          # bot rule: stop not closer than 0.5%
            i += WAIT
            continue
        px, jx, why = follow(m, j, side, entry, stop, entry + side * rr * risk, first)
        net = (px - entry) * side / entry - FEE * (1 + px / entry)
        res.append(dict(t=m[j][0], side=side, net=net, r=net / (risk / entry), why=why, sp=risk / entry))
        while i < len(h) - 1 and h[i]["i1"] <= jx:
            i += 1
        i += 1
    return res

def main():
    data = {}
    for s in PAIRS:
        try:
            m = load(s)
        except Exception as e:
            print("skip", s, e)
            continue
        h = hourly(m)
        tr = [h[0]["h"] - h[0]["l"]] + [max(b["h"] - b["l"], abs(b["h"] - a["c"]), abs(b["l"] - a["c"]))
                                       for a, b in zip(h, h[1:])]
        atr = [sum(tr[max(0, i - 99):i + 1]) / len(tr[max(0, i - 99):i + 1]) for i in range(len(h))]
        data[s] = (m, h, atr)
        print("loaded", s, len(m), flush=True)
    half = (time.time() - DAYS / 2 * 86400) * 1000
    print("N k mode stop rr | n win% stop% avgStop% netPct netR | R_h1 R_h2 long_R short_R pairs+")
    for N, k in ((12, 2.5), (12, 3.5), (24, 4.0), (12, 0)):
        for mode in ("A", "B", "B2"):
            for stopmode in ("mid", "opp"):
                for rr in (1, 2):
                    per = {s: run(*data[s], N, k, mode, stopmode, rr) for s in data}
                    a = [x for v in per.values() for x in v]
                    if not a:
                        continue
                    av = lambda l, f="r": sum(x[f] for x in l) / len(l) if l else 0
                    print("%d %.1f %s %s %d | %d %.0f %.0f %.2f %+.3f %+.3f | %+.3f %+.3f %+.3f %+.3f %d/%d" % (
                        N, k, mode, stopmode, rr, len(a),
                        100 * sum(x["net"] > 0 for x in a) / len(a),
                        100 * sum(x["why"] == "stop" for x in a) / len(a),
                        100 * av(a, "sp"), 100 * av(a, "net"), av(a),
                        av([x for x in a if x["t"] < half]), av([x for x in a if x["t"] >= half]),
                        av([x for x in a if x["side"] > 0]), av([x for x in a if x["side"] < 0]),
                        sum(sum(x["net"] for x in v) > 0 for v in per.values() if v), len(per)), flush=True)
    print("DONE")

if __name__ == "__main__":
    main()
