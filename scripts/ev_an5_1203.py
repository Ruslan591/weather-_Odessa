import json,time,collections
j=json.load(open("/opt/trading-bot/live/data/shadow_bal_trades.json"))
T=list(j.values())
def f(x,d=0.0):
    try: return float(x)
    except: return d
K=2*3600
def day(ms): return time.strftime("%m-%d",time.gmtime(f(ms)/1000+K))
def summ(ps,label):
    n=len(ps)
    if not n: print("%-18s n=0"%label); return
    w=sum(1 for p in ps if f(p["net_pct"])>0)
    net=sum(f(p["net_pct"]) for p in ps); R=sum(f(p["r"]) for p in ps)
    gw=sum(f(p["net_pct"]) for p in ps if f(p["net_pct"])>0); gl=-sum(f(p["net_pct"]) for p in ps if f(p["net_pct"])<0)
    print("%-18s n=%3d win=%2d%% net%%=%7.2f R=%7.2f avgR=%6.3f PF=%.2f"%(label,n,100*w//n,net,R,R/n,(gw/gl if gl else 99)))
print("total",len(T),"first",day(min(f(p["t_in"]) for p in T)),"last",day(max(f(p["t_in"]) for p in T)))
for k in ("in","cf"):
    ps=[p for p in T if p["k"]==k]; print("=== k=",k); summ(ps,"ALL")
    days=sorted(set(day(p["t_in"]) for p in ps))
    for d in days[-10:]: summ([p for p in ps if day(p["t_in"])==d],d)
    print("-- by tf")
    for t in sorted(set(p["tf"] for p in ps)): summ([p for p in ps if p["tf"]==t],t)
    print("-- by kind")
    for t in sorted(set(p["kind"] for p in ps)): summ([p for p in ps if p["kind"]==t],t)
    print("-- by side")
    for t in ("long","short"): summ([p for p in ps if p["side"]==t],t)
    print("-- by regime")
    for t in sorted(set(p["rg"] for p in ps)): summ([p for p in ps if p["rg"]==t],t)
    if k=="in":
        print("-- tf x kind")
        for t in sorted(set(p["tf"] for p in ps)):
            for kd in sorted(set(p["kind"] for p in ps)): 
                q=[p for p in ps if p["tf"]==t and p["kind"]==kd]
                if q: summ(q,t+"/"+kd)
        print("-- last 3d trades (in)")
        lastd=sorted(set(day(p["t_in"]) for p in ps))[-2:]
        for p in sorted([p for p in ps if day(p["t_in"]) in lastd],key=lambda p:f(p["t_in"])):
            print("#%s %s %s %s %s %s %s in %s out %s net=%.2f R=%.2f"%(p["sn"],p["sym"],p["side"],p["tf"],p["kind"],p["rg"],day(p["t_in"]),time.strftime("%H:%M",time.gmtime(f(p["t_in"])/1000+K)),time.strftime("%H:%M",time.gmtime(f(p["t_out"])/1000+K)),f(p["net_pct"]),f(p["r"])))
