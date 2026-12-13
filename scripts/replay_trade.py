# -*- coding: utf-8 -*-
"""replay_trade.py -- replay a screenshot trade on M1 BID history (HistData). Step 1: find the year/timezone offset where open and close prices match the trade.
Step 2: for the matched trade print path stats (MAE/MFE). Step 3: grid-style statistics: entry at any time (every 30 min), fixed target +T pips, no stop: share that reaches the target within 1 day / 1 week / by year end, and the adverse excursion before target (the tail that kills grid accounts)."""
import urllib.request, urllib.parse, re, io, zipfile, time, os, datetime, sys
import numpy as np, pandas as pd
H = {"User-Agent": "Mozilla/5.0"}
os.makedirs("/tmp/fxm", exist_ok=True)
def grab(pair, year, month=None):
    path = "%s/%d" % (pair.lower(), year) + ("/%d" % month if month else "")
    page = "https://www.histdata.com/download-free-forex-historical-data/?/ascii/1-minute-bar-quotes/" + path
    for k in range(4):
        try:
            html = urllib.request.urlopen(urllib.request.Request(page, headers=H), timeout=40).read().decode("utf8", "ignore")
            tk = re.search(r'id="tk"[^>]*value="([^"]+)"', html) or re.search(r'name="tk"[^>]*value="([^"]+)"', html)
            if not tk:
                return None
            f = {"tk": tk.group(1), "date": str(year), "datemonth": ("%d%02d" % (year, month)) if month else str(year), "platform": "ASCII", "timeframe": "M1", "fxpair": pair}
            d = urllib.request.urlopen(urllib.request.Request("https://www.histdata.com/get.php", data=urllib.parse.urlencode(f).encode(), headers=dict(H, Referer=page)), timeout=120).read()
            z = zipfile.ZipFile(io.BytesIO(d)); n = [x for x in z.namelist() if x.endswith(".csv")][0]
            return pd.read_csv(z.open(n), sep=";", header=None, names=["dt", "o", "h", "l", "c", "v"])
        except Exception:
            time.sleep(5 * (k + 1))
    return None

def minute(pair, year):
    fn = "/tmp/fxm/%s_%d.npy" % (pair, year)
    if os.path.exists(fn): return np.load(fn)
    d = grab(pair, year)
    if d is None: return None
    t = pd.to_datetime(d["dt"], format="%Y%m%d %H%M%S") + pd.Timedelta(hours=5)       # EST no DST -> UTC
    a = np.column_stack([(t - pd.Timestamp("1970-01-01")) // pd.Timedelta("1s"), d["o"], d["h"], d["l"], d["c"]]).astype(float)
    a = a[np.argsort(a[:, 0])]; np.save(fn, a); return a
PIP = {"EURGBP": 0.0001, "EURUSD": 0.0001}
def ts(y, mo, d, hh, mm, ss, off):          # broker time -> UTC seconds
    return datetime.datetime(y, mo, d, hh, mm, ss, tzinfo=datetime.timezone.utc).timestamp() - off * 3600
def bar_at(a, t):
    i = np.searchsorted(a[:, 0], t, side="right") - 1
    return i
# ---- step 1: which year / offset matches EURGBP buy 0.89490 (1 Jul 17:57:28) -> 0.89570 (2 Jul 12:25:16) ----
print("STEP 1: match the trade (EURGBP buy, open 0.89490 at 1 Jul 17:57:28, close 0.89570 at 2 Jul 12:25:16, broker time)", flush=True)
best = None
for year in (2019, 2020, 2018, 2017):
    a = minute("EURGBP", year)
    if a is None: print(year, "no data"); continue
    for off in (0, 1, 2, 3, 4):
        io_ = bar_at(a, ts(year, 7, 1, 17, 57, 28, off)); ic = bar_at(a, ts(year, 7, 2, 12, 25, 16, off))
        if io_ < 0 or ic < 0: continue
        bo, bc = a[io_], a[ic]
        # buy opens at ASK: bid ~ 0.89490 - spread(0.5..2 pips); closes at BID
        okopen = (bo[3] - 0.0003) <= 0.89490 <= (bo[2] + 0.0003); okclose = bc[3] - 0.00003 <= 0.89570 <= bc[2] + 0.00003
        dist = abs(bo[4] - 0.89490) + abs(bc[4] - 0.89570)
        print("year %d offset UTC+%d: open bar close %.5f [%.5f..%.5f], close bar close %.5f [%.5f..%.5f] | in-range open %s close %s | dist %.5f" % (year, off, bo[4], bo[3], bo[2], bc[4], bc[3], bc[2], okopen, okclose, dist))
        if okopen and okclose and (best is None or dist < best[0]): best = (dist, year, off, io_, ic)
if best:
    _, year, off, io_, ic = best; a = minute("EURGBP", year)
    seg = a[io_:ic + 1]; ent = 0.89490
    print("\nMATCH: year %d, broker time = UTC+%d. Path of the trade (bid): bars %d, hold %.1f h" % (year, off, len(seg), (a[ic, 0] - a[io_, 0]) / 3600))
    print("  worst bid low %.5f (%.1f pips below entry ask), best bid high %.5f (%.1f pips above entry)" % (seg[:, 3].min(), (ent - seg[:, 3].min()) / 0.0001, seg[:, 2].max(), (seg[:, 2].max() - ent) / 0.0001))
    hit = np.flatnonzero(seg[:, 2] >= ent + 0.0008)
    print("  first minute where bid high reached entry+8.0 pips: %s" % (("after %.1f h" % ((seg[hit[0], 0] - seg[0, 0]) / 3600)) if len(hit) else "never inside the window"))
else:
    print("no (year, offset) matched both prices; data may need other pairs/years")
# ---- step 3: grid-style statistics ----
print("\nSTEP 3: fixed target, no stop (grid level-1 logic): entry every 30 min, buy at ask = bid + spread, target bid >= entry + T pips", flush=True)
def grid(pair, year, T, spread_pips):
    a = minute(pair, year); h, l, c, t = a[:, 2], a[:, 3], a[:, 4], a[:, 0]; pip = PIP[pair]; n = len(c)
    res = []
    for i in range(0, n - 5, 30):
        tgt = c[i] + (spread_pips + T) * pip; ent = c[i] + spread_pips * pip
        j = i + 1; end = min(n, i + 60 * 24 * 14)
        seg = h[j:end] >= tgt
        k = np.argmax(seg) if seg.any() else -1
        stop_at = (j + k) if k >= 0 else end - 1
        mae = (ent - l[j:stop_at + 1].min()) / pip if stop_at >= j else 0.0
        res.append((k >= 0, (t[stop_at] - t[i]) / 3600.0, mae))
    r = np.array(res); hit = r[:, 0] == 1
    print("%s %d target +%d pips spread %.1f: entries %d | reach target within 24h %.0f%%, 72h %.0f%%, within 14 days %.0f%% | adverse excursion before target (pips): median %.0f, p90 %.0f, p99 %.0f, max %.0f | time to target median %.1f h, p90 %.0f h" % (
        pair, year, T, spread_pips, len(r), 100 * (hit & (r[:, 1] <= 24)).mean(), 100 * (hit & (r[:, 1] <= 72)).mean(), 100 * hit.mean(), np.median(r[:, 2]), np.percentile(r[:, 2], 90), np.percentile(r[:, 2], 99), r[:, 2].max(), np.median(r[hit, 1]), np.percentile(r[hit, 1], 90)))
    return r
yr = best[1] if best else 2019
for pair, sp in (("EURGBP", 1.2), ("EURUSD", 0.8)):
    if minute(pair, yr) is not None:
        for T in (8,):
            r = grid(pair, yr, T, sp)
            # equity of a "no-stop" series: wins +T pips each vs the worst unresolved loss
            unresolved = r[r[:, 0] == 0]
            print("   unresolved after 14 days: %.1f%% of entries; mean +%d pips per resolved entry vs the largest adverse excursion %.0f pips = %.0f wins to pay for one such loss" % (100 * len(unresolved) / len(r), T, r[:, 2].max(), r[:, 2].max() / T))
print("DONE")
