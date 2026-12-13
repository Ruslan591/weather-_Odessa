
import urllib.request, lzma, struct, time
def duka(pair, y, m):
    u="https://datafeed.dukascopy.com/datafeed/%s/%d/%02d/BID_candles_hour_1.bi5"%(pair,y,m)
    try:
        d=urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":"Mozilla/5.0"}),timeout=25).read()
    except Exception as e:
        return u, "ERR %s"%e
    if not d: return u,"empty"
    raw=lzma.decompress(d); n=len(raw)//24
    rows=[struct.unpack(">iiiiif",raw[i*24:(i+1)*24]) for i in range(n)]
    return u,(n,rows[:2],rows[-1])
for pair,y,m in (("EURUSD",2024,0),("EURUSD",2020,5),("USDJPY",2024,0),("XAUUSD",2024,0)):
    print(duka(pair,y,m))
try:
    r=urllib.request.urlopen(urllib.request.Request("https://query1.finance.yahoo.com/v8/finance/chart/EURUSD=X?interval=1h&range=730d",headers={"User-Agent":"Mozilla/5.0"}),timeout=20).read()
    print("yahoo ok", len(r))
except Exception as e:
    print("yahoo", e)
