# -*- coding: utf-8 -*-
"""fx_histdata.py -- M1 BID quotes from HistData.com (yearly zips; current year by month), converted to hourly bars UTC (source time is EST without DST = UTC-5)."""
import urllib.request, urllib.parse, re, io, zipfile, time, os, datetime
import numpy as np, pandas as pd
H = {"User-Agent": "Mozilla/5.0"}
PAIRS = "EURUSD GBPUSD USDJPY AUDUSD USDCAD USDCHF NZDUSD EURJPY GBPJPY EURGBP XAUUSD".split()
os.makedirs("/tmp/fxd", exist_ok=True)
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
    fn = "/tmp/fxd/%s.npy" % pair
    if os.path.exists(fn):
        continue
    days = []
    for y in range(2003, 2021):
        d = grab(pair, y); time.sleep(1.5)
        if d is None:
            print(pair, y, "none", flush=True); continue
        t = pd.to_datetime(d["dt"], format="%Y%m%d %H%M%S") + pd.Timedelta(hours=5)
        d = d.assign(t=t).drop_duplicates("t").set_index("t").sort_index()
        dd = d.resample("1D").agg({"o": "first", "h": "max", "l": "min", "c": "last", "v": "count"}).dropna()
        dd = dd[dd["v"] > 100]
        days.append(dd); print(pair, y, len(dd), flush=True)
    if days:
        df = pd.concat(days); df = df[~df.index.duplicated()]
        a_ = np.column_stack([(df.index - pd.Timestamp("1970-01-01")) // pd.Timedelta("1s") * 1000, df["o"], df["h"], df["l"], df["c"]])
        np.save(fn, a_); print("SAVED", pair, len(a_), flush=True)
print("DONE", flush=True)
