# -*- coding: utf-8 -*-
"""fx_download.py -- hourly BID candles from Dukascopy datafeed (month files), 2021-01 .. now, saved to /tmp/fx/<PAIR>.npy [t_ms, o, h, l, c, vol]. Throttled, with retries (the server answers 503 when asked too fast)."""
import urllib.request, lzma, struct, time, os, calendar, datetime
import numpy as np
PAIRS = "EURUSD GBPUSD USDJPY AUDUSD USDCAD USDCHF NZDUSD EURJPY GBPJPY EURGBP XAUUSD".split()
os.makedirs("/tmp/fx", exist_ok=True)
now = datetime.datetime.now(datetime.timezone.utc)
def month_file(pair, y, m):
    u = "https://datafeed.dukascopy.com/datafeed/%s/%d/%02d/BID_candles_hour_1.bi5" % (pair, y, m)
    for k in range(7):
        try:
            d = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=30).read()
            return d
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return b""
            time.sleep(15 * (k + 1))
        except Exception:
            time.sleep(15 * (k + 1))
    return None
for pair in PAIRS:
    fn = "/tmp/fx/%s.npy" % pair
    if os.path.exists(fn):
        continue
    sc = 1000.0 if (pair.endswith("JPY") or pair.startswith("XAU")) else 100000.0
    rows, miss = [], 0
    for y in range(2021, now.year + 1):
        for m in range(0, 12):
            if y == now.year and m + 1 > now.month:
                break
            d = month_file(pair, y, m)
            time.sleep(3.0)
            print(pair, y, m + 1, "ok" if d else ("none" if d is not None else "FAILED"), flush=True)
            if d is None:
                miss += 1; continue
            if not d:
                continue
            raw = lzma.decompress(d)
            t0 = calendar.timegm((y, m + 1, 1, 0, 0, 0))
            for i in range(len(raw) // 24):
                ts, o, c, l, h, v = struct.unpack(">iiiiif", raw[i * 24:(i + 1) * 24])
                if v > 0:
                    rows.append((t0 * 1000 + ts * 1000, o / sc, h / sc, l / sc, c / sc, v))
    a = np.array(rows); np.save(fn, a)
    print(pair, len(a), "missing months", miss, time.strftime("%H:%M:%S"), flush=True)
print("DONE", flush=True)
