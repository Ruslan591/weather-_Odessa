
import urllib.request, json, time, datetime
H={"User-Agent":"Mozilla/5.0"}
now=time.time()
print("now UTC", datetime.datetime.utcfromtimestamp(now).strftime("%Y-%m-%d %H:%M:%S"), "weekday", datetime.datetime.utcfromtimestamp(now).weekday())
for sym in ("EURUSD=X","GBPJPY=X","XAUUSD=X"):
    for iv,rg in (("1m","1d"),("5m","5d"),("1h","60d")):
        try:
            t=time.time(); d=json.load(urllib.request.urlopen(urllib.request.Request("https://query1.finance.yahoo.com/v8/finance/chart/%s?interval=%s&range=%s"%(sym,iv,rg),headers=H),timeout=20))
            r=d["chart"]["result"][0]; ts=r["timestamp"]; q=r["indicators"]["quote"][0]; n=len(ts)
            last=max(i for i in range(n) if q["close"][i] is not None)
            print(sym,iv,rg,"bars",n,"last bar",datetime.datetime.utcfromtimestamp(ts[last]).strftime("%m-%d %H:%M"),"age min %.0f"%((now-ts[last])/60),"close",q["close"][last],"meta mktprice",r["meta"].get("regularMarketPrice"),"%.1fs"%(time.time()-t))
        except Exception as e: print(sym,iv,rg,"ERR",repr(e)[:80])
try:
    d=urllib.request.urlopen(urllib.request.Request("https://stooq.com/q/l/?s=eurusd&f=sd2t2ohlcv&h&e=csv",headers=H),timeout=20).read().decode(); print("stooq",d.strip()[:200])
except Exception as e: print("stooq ERR",repr(e)[:80])
