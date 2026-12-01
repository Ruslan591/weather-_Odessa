import json, collections
P="/opt/trading-bot/positions_regr/"
b=json.load(open("/opt/trading-bot/live/data/bal_lines.json")); l4=set(str(i) for i in b["lines"]["l2"]["ids"])
items=json.load(open(P+"shadow.json"))["items"]
def rows(sel):
    out=[]
    for x in items:
        if x.get("var")!="A": continue
        st=x.get("status"); s=(x.get("p") if st in ("closed","open") else x.get("cf")) or {}
        if not s.get("t_out") or not s.get("tp") or not s.get("stop0") or s.get("tf")=="5m": continue
        if sel=="l4" and str(x.get("id")) not in l4: continue
        sd=1 if s["side"]=="long" else -1; e=s["entry"]; R=abs(e-s["stop0"])
        ext=s.get("hi") if sd==1 else s.get("lo")
        if ext is None or R<=0: continue
        mfe=(ext-e)*sd/R; tpR=abs(s["tp"]-e)/R; beR=abs(s["be_px"]-e)/R if s.get("be_px") else None
        out.append((mfe,tpR,beR,s.get("tf"),s.get("reason")))
    return out
def hist(vals,lab,edges):
    c=collections.Counter()
    for v in vals:
        for a,b_ in zip(edges,edges[1:]):
            if a<=v<b_: c[(a,b_)]+=1;break
    print(lab,"n=%d"%len(vals),"|"," ".join("%.2f-%.2f:%d"%(a,b_,c[(a,b_)]) for a,b_ in zip(edges,edges[1:])))
for sel in ("all","l4"):
    R=rows(sel); print("\n=== set",sel,"n=",len(R))
    print("tp in R: median %.2f min %.2f max %.2f | be in R: median %.2f min %.2f max %.2f"%(sorted(r[1] for r in R)[len(R)//2],min(r[1] for r in R),max(r[1] for r in R),sorted(r[2] for r in R if r[2])[len(R)//2],min(r[2] for r in R if r[2]),max(r[2] for r in R if r[2])))
    E=[0,0.5,0.7,0.8,0.9,1.0,1.1,1.2,1.5,2.0,99]
    hist([r[0]/r[1] for r in R if r[0]>=0],"MFE / dist_to_TP  ",E)
    hist([r[0]/r[2] for r in R if r[2] and r[0]>=0],"MFE / dist_to_BE  ",E)
    print("trades with MFE below 0:",sum(1 for r in R if r[0]<0))
    nr=[r for r in R if r[2] and r[0]/r[2]<1.0]
    print("never reached BE:",len(nr),"| of them within 10%% of BE distance: %d, within 20%%: %d"%(sum(1 for r in nr if r[0]/r[2]>=0.9),sum(1 for r in nr if r[0]/r[2]>=0.8)))
    nt=[r for r in R if r[0]/r[1]<1.0]
    print("never reached TP:",len(nt),"| within 10%%: %d, within 20%%: %d"%(sum(1 for r in nt if r[0]/r[1]>=0.9),sum(1 for r in nt if r[0]/r[1]>=0.8)))
