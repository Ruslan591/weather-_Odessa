# -*- coding: utf-8 -*-
"""fx_histdata.py -- M1 BID quotes from HistData.com (yearly zips; current year by month), converted to hourly bars UTC (source time is EST without DST = UTC-5)."""
import urllib.request, urllib.parse, re, io, zipfile, time, os, datetime
import numpy as np, pandas as pd
H = {"User-Agent": "Mozilla/5.0"}
PAIRS = "EURUSD GBPUSD USDJPY AUDUSD USDCAD USDCHF NZDUSD EURJPY GBPJPY EURGBP XAUUSD".split()
os.makedirs("/tmp/fx", exist_ok=True)
now = datetime.datetime.now(datetime.timezone.utc)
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
for pair in PAIRS:
    fn = "/tmp/fx/%s.npy" % pair
    if os.path.exists(fn):
        continue
    parts = []
    for y in range(2021, now.year + 1):
        if y < now.year:
            d = grab(pair, y); time.sleep(1.5)
            print(pair, y, None if d is None else len(d), flush=True)
            if d is not None: parts.append(d)
        else:
            for m in range(1, now.month + 1):
                d = grab(pair, y, m); time.sleep(1.5)
                print(pair, y, m, None if d is None else len(d), flush=True)
                if d is not None: parts.append(d)
    if not parts:
        continue
    df = pd.concat(parts); df["t"] = pd.to_datetime(df["dt"], format="%Y%m%d %H%M%S") + pd.Timedelta(hours=5)
    df = df.drop_duplicates("t").set_index("t").sort_index()
    h = df.resample("1h").agg({"o": "first", "h": "max", "l": "min", "c": "last", "v": "count"}).dropna()
    a = np.column_stack([h.index.astype("int64") // 10**6, h["o"], h["h"], h["l"], h["c"], h["v"]])
    np.save(fn, a); print("SAVED", pair, len(a), time.strftime("%H:%M:%S"), flush=True)
print("DONE", flush=True)
