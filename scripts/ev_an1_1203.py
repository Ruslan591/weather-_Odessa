import json,time,collections
j=json.load(open("/opt/trading-bot/positions_regr/positions.json"))
items=j if isinstance(j,list) else list(j.get("positions",j).values())
def f(x,d=0.0):
    try: return float(x)
    except: return d
K=2*3600
def day(ms): return time.strftime("%m-%d",time.gmtime(f(ms)/1000+K))
def hm(ms): return time.strftime("%H:%M",time.gmtime(f(ms)/1000+K))
cl=[p for p in items if p.get("status")=="closed"]
op=[p for p in items if p.get("status")!="closed"]
def summ(ps,label):
    n=len(ps)
    if not n: print(label,"n=0"); return
    w=[p for p in ps if f(p.get("net_pct"))>0]
    net=sum(f(p.get("net_pct")) for p in ps); usd=sum(f(p.get("pnl_usd")) for p in ps); R=sum(f(p.get("r_mult")) for p in ps)
    gw=sum(f(p.get("net_pct")) for p in ps if f(p.get("net_pct"))>0); gl=-sum(f(p.get("net_pct")) for p in ps if f(p.get("net_pct"))<0)
    pf=gw/gl if gl else 99
    print("%-22s n=%3d win=%2d%% net%%=%7.2f usd=%7.3f R=%7.2f avgR=%6.3f PF=%.2f"%(label,n,100*len(w)//n,net,usd,R,R/n,pf))
summ(cl,"ALL closed")
print("open:",len(op))
days=sorted(set(day(p["t_in"]) for p in cl))
print("--- by day (Kyiv, entry)")
for d in days[-14:]: summ([p for p in cl if day(p["t_in"])==d],d)
last=days[-1]
print("--- last 7 days vs prior")
rec=[p for p in cl if day(p["t_in"]) in days[-7:]]
summ(rec,"last7d")
print("--- last 7d by rule")
for r in sorted(set(p.get("rule") for p in rec)): summ([p for p in rec if p.get("rule")==r],str(r))
print("--- last 7d by side")
for s in ("long","short"): summ([p for p in rec if p.get("side")==s],s)
print("--- last 7d by reason")
for r in sorted(set(p.get("reason") for p in rec)): summ([p for p in rec if p.get("reason")==r],str(r))
print("--- last 7d by src")
for r in sorted(set(p.get("src") for p in rec)): summ([p for p in rec if p.get("src")==r],str(r))
print("--- ALL by rule")
for r in sorted(set(p.get("rule") for p in cl)): summ([p for p in cl if p.get("rule")==r],str(r))
print("--- today/last day trades:",last)
for p in [p for p in cl if day(p["t_in"])==last]:
    print("#%s %s %s %s in %s out %s rule=%s why=%s net=%.3f R=%.2f mfe=%.2f mae=%.2f stakeusd=%.3f"%(p["id"],p["sym"],p["side"],"",hm(p["t_in"]),hm(p["t_out"]),p.get("rule"),p.get("reason"),f(p.get("net_pct")),f(p.get("r_mult")),f(p.get("mfe_pct")),f(p.get("mae_pct")),f(p.get("pnl_usd"))))
print("--- open")
for p in op: print("#%s %s %s in %s rule=%s entry=%s stop=%s tp=%s"%(p["id"],p["sym"],p["side"],hm(p["t_in"]),p.get("rule"),p.get("entry"),p.get("stop"),p.get("tp")))
print("--- top losers symbols last7d")
c=collections.defaultdict(float)
for p in rec: c[p["sym"]]+=f(p.get("net_pct"))
for k,v in sorted(c.items(),key=lambda x:x[1])[:6]: print(k,round(v,2))
print("top winners");
for k,v in sorted(c.items(),key=lambda x:-x[1])[:6]: print(k,round(v,2))
