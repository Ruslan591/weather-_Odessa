import json, heapq, sys, time, numpy as np
TF = sys.argv[1] if len(sys.argv) > 1 else "4h"
tr = json.load(open("/tmp/rk_wide_tr_%s.json" % TF)); MINN = json.load(open("/tmp/rk_wide_minn.json"))
def port(t, B, f, L=5.0, hard=0.10):
    E, used, h, taken, Rs, peak, mdd = float(B), 0.0, [], 0, [], float(B), 0.0
    for t_in, t_out, rp, net, sym in sorted(t):
        while h and h[0][0] <= t_in:
            _, mg, pnl = heapq.heappop(h); used -= mg; E += pnl; peak = max(peak, E); mdd = max(mdd, 1 - E / peak)
        if E <= 0: break
        mn = MINN.get(sym, 5.0); nt = f * E / (rp / 100.0)
        if nt < mn:
            if mn * rp / 100.0 > hard * E: continue
            nt = mn
        nt = min(nt, E * L); mg = nt / L
        if used + mg > E: continue
        used += mg; taken += 1; Rs.append(net / rp)
        heapq.heappush(h, (t_out, mg, nt * net / 100.0))
    while h:
        _, mg, pnl = heapq.heappop(h); E += pnl
    return E / B, mdd, taken, (np.mean(Rs) if Rs else 0)
for v in ("none", "1d", "1h"):
    t = sorted(tr[v]); net = np.array([x[3] for x in t]); rp = np.array([x[2] for x in t]); R = net / rp
    print("== %s n=%d meanNet %+.3f%% meanR %+.3f medianR %+.3f R>1: %.1f%% R<-0.9: %.1f%% maxR %.1f minR %.1f" % (v, len(t), net.mean(), R.mean(), np.median(R), 100 * (R > 1).mean(), 100 * (R < -0.9).mean(), R.max(), R.min()))
    ys = {}
    for x in t:
        k = time.strftime("%Y-%m", time.gmtime(x[0] / 1000))[:4] + ("H1" if int(time.strftime("%m", time.gmtime(x[0] / 1000))) <= 6 else "H2")
        ys.setdefault(k, []).append(x[3] / x[2])
    print("   sumR by half-year:", {k: (len(a), round(sum(a), 1)) for k, a in sorted(ys.items())})
    o = sorted(t, key=lambda x: x[1]); cum = np.cumsum([x[3] / x[2] for x in o]); pk = np.maximum.accumulate(cum)
    print("   cumR end %.1f, max drawdown in R %.1f" % (cum[-1], (pk - cum).max()))
    for B, f in ((1e7, 0.0005), (300, 0.02), (60, 0.02), (30, 0.02), (15, 0.02)):
        E, mdd, tk, mR = port(t, B, f)
        print("   port B=%g f=%.2g -> x%.3g dd%.0f%% taken %d meanR of taken %+.3f" % (B, f, E, 100 * mdd, tk, mR))
