import sys,time,collections
sys.path.insert(0,"/opt/trading-bot/fx"); import fx_exec as F
api=F.Api()
_,a=api.call("GET","/api/v1/accounts")
now=int(time.time())
for x in a.get("data") or []:
    n=str(x.get("name"))[:8]
    if n not in ("92233851","92234291","92234292","92234293","92234294","92234295"): continue
    time.sleep(0.6); st,r=api.call("GET","/api/v1/accounts/%s/orders?history_from=%d&history_to=%d&limit=1000"%(x["id"],now-7200,now+60))
    d=(r.get("data") if isinstance(r,dict) else None) or []
    print(n,st,len(d),dict(collections.Counter(o.get("status") for o in d)))
    if d: print("  keys",list(d[0])); print("  ",[{k:o.get(k) for k in ("id","status","type","created_time","time","create_time","ticker") if k in o} for o in (d[0],d[-1])])
print("--- 3 days")
for x in a.get("data") or []:
    n=str(x.get("name"))[:8]
    if n not in ("92234292","92234293"): continue
    time.sleep(0.6); st,r=api.call("GET","/api/v1/accounts/%s/orders?history_from=%d&history_to=%d&limit=1000"%(x["id"],now-3*86400,now+60))
    d=(r.get("data") if isinstance(r,dict) else None) or []
    print(n,st,len(d),dict(collections.Counter(o.get("status") for o in d)))
import sqlite3,glob
for p in glob.glob("/opt/trading-bot/strategist*/**/*.db",recursive=True):
    c=sqlite3.connect("file:%s?mode=ro"%p,uri=True)
    try: print(p,c.execute("select prov,sym,state,t from trades where market='forex' and state in('pending','open')").fetchall())
    except Exception as e: print(p,e)
