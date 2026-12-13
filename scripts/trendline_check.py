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

import pandas as pd, numpy as np
# 1) which year: daily closes of AUDUSD on 23 Aug, 26 Aug, 6 Sep
d=[]
for f in ("/tmp/fxd/AUDUSD.npy",):
    x=np.load(f); d.append(pd.Series(x[:,4],index=pd.to_datetime(x[:,0]//1000,unit="s").normalize()))
x=np.load("/tmp/fx/AUDUSD.npy").copy()
if x[:,0].max()<1e11: x[:,0]*=1000
h=pd.DataFrame({"c":x[:,4]},index=pd.to_datetime(x[:,0]//1000,unit="s")).resample("1D").last().dropna()["c"]; d.append(h[h.index>="2021-01-01"])
s=pd.concat(d); s=s[~s.index.duplicated()].sort_index()
cands=[]
for y in range(2005,2027):
    try:
        v=[s.asof(pd.Timestamp("%d-%s"%(y,md))) for md in ("08-23","08-26","09-06")]
        ok=abs(v[0]-0.6752)<0.012 and abs(v[1]-0.6734)<0.012 and abs(v[2]-0.6820)<0.012
        print(y,[round(z,4) for z in v],"<-- candidate" if ok else "")
        if ok: cands.append(y)
    except Exception as e: print(y,"n/a")
print("candidates",cands,flush=True)
yr=cands[0] if cands else 2019
a=minute("AUDUSD",yr)
def ts(m,dd,hh,mm,ss,off): return datetime.datetime(yr,m,dd,hh,mm,ss,tzinfo=datetime.timezone.utc).timestamp()-off*3600
print("\nSTEP 1: match 6 Sep: buy 0.68189 at 06:41:49 (ask), TP 0.68289 closed at 10:33:35 (bid >= TP)")
best=None
for off in (0,1,2,3,4):
    io=np.searchsorted(a[:,0],ts(9,6,6,41,49,off),side="right")-1; ic=np.searchsorted(a[:,0],ts(9,6,10,33,35,off),side="right")-1
    bo,bc=a[io],a[ic]
    ok1=bo[3]-0.0002<=0.68189<=bo[2]+0.0003; ok2=bc[3]-0.00002<=0.68289<=bc[2]+0.00002
    print("offset UTC+%d: open bar [%.5f..%.5f] %s | close bar [%.5f..%.5f] %s"%(off,bo[3],bo[2],ok1,bc[3],bc[2],ok2))
    if ok1 and ok2 and best is None: best=(off,io,ic)
if best:
    off,io,ic=best; print("MATCH offset UTC+%d, hold %.1f h"%(off,(a[ic,0]-a[io,0])/3600))
    seg=a[io:ic+1]; print("  worst bid low %.5f (%.1f pips below entry ask), best high %.5f"%(seg[:,3].min(),(0.68189-seg[:,3].min())/0.0001,seg[:,2].max()))
    # 2) trendline check on H1 and H4 (UTC bars) before entry
    df=pd.DataFrame(a[:,1:5],index=pd.to_datetime(a[:,0],unit="s"),columns=list("ohlc"))
    t_in=pd.Timestamp(a[io,0],unit="s")
    for rule,name in (("1h","H1"),("4h","H4"),("15min","M15")):
        b=df.resample(rule).agg({"o":"first","h":"max","l":"min","c":"last"}).dropna()
        b=b[b.index<t_in]; L=b["l"].values; Hh=b["h"].values; idx=b.index
        k=3; piv=[i for i in range(k,len(b)-k) if L[i]==L[i-k:i+k+1].min()]
        pivh=[i for i in range(k,len(b)-k) if Hh[i]==Hh[i-k:i+k+1].max()]
        print("\n[%s] last pivot lows before entry:"%name, [(str(idx[i]),round(L[i],5)) for i in piv[-4:]])
        print("[%s] last pivot highs:"%name, [(str(idx[i]),round(Hh[i],5)) for i in pivh[-3:]])
        # ascending support line through the last two pivot lows
        if len(piv)>=2:
            for j in (-1,):
                i1,i2=piv[-2],piv[-1]
                if L[i2]>L[i1]:
                    sl=(L[i2]-L[i1])/(i2-i1); n_now=len(b)  # entry bar index approx = len(b)
                    line=L[i2]+sl*(n_now-i2)
                    print("[%s] ascending line through last two pivot lows: value at entry %.5f, entry bid %.5f -> distance %.1f pips"%(name,line,a[io,4],(a[io,4]-line)/0.0001))
                else: print("[%s] last two pivot lows are descending (%.5f -> %.5f): no ascending support line"%(name,L[i1],L[i2]))
        # was entry near the recent low (bounce from support level)?
        win=b.iloc[-24:] if name!="M15" else b.iloc[-96:]
        print("[%s] entry bid %.5f vs recent low %.5f (%.1f pips above), recent high %.5f (%.1f pips below)"%(name,a[io,4],win["l"].min(),(a[io,4]-win["l"].min())/0.0001,win["h"].max(),(win["h"].max()-a[io,4])/0.0001))
    print("\nDONE")
