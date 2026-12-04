import sys,json,statistics as st
sys.path.insert(0,"/opt/trading-bot/positions")
import shadow_ledger as S
P="/opt/trading-bot/positions_regr"
o=S.compute(P)
d=json.load(open("/opt/trading-bot/live/data/shadow_bal_trades.json"))
t0=o["t0"]
by={}
for v in d.values():
    if v.get("r") is None or v["t_in"]<t0 or v.get("kind")!="bounce": continue
    by.setdefault(v["tf"],[]).append(v)
print("== bounce since t0, by tf (all trades, not only taken) ==")
for tf in ("5m","15m","30m","1h","2h","4h","6h"):
    L=by.get(tf,[])
    if not L: continue
    w=[x["r"] for x in L if x["r"]>0]; l=[x["r"] for x in L if x["r"]<=0]
    rp=[x["rp"] for x in L if x.get("rp")]
    dur=[(x["t_out"]-x["t_in"])/3600000.0 for x in L if x.get("t_out")]
    print(tf,"n",len(L),"win%%  %.0f"%(100.0*len(w)/len(L)),"avgR %+.2f"%(sum(x["r"] for x in L)/len(L)),"avgWin %+.2f"%(sum(w)/max(len(w),1)),"avgLoss %+.2f"%(sum(l)/max(len(l),1)),"stop%% %.2f"%(st.mean(rp) if rp else 0),"med_hold_h %.1f"%(st.median(dur) if dur else 0),"R/trade-sum %+.2f"%sum(x["r"] for x in L))
ln=[x for x in o["lines"] if x["k"]=="t_15m"][0]
ids=set(str(i) for i in ln.get("ids",[]))
print("== 15m section taken trades ==  usd",round(ln["pnl"],3),"R",ln["r"])
tot=0;totR=0
rows=[v for v in d.values() if v["id"] in ids and v["tf"]=="15m" and v["t_in"]>=t0 and v.get("r") is not None]
for v in sorted(rows,key=lambda x:x["t_in"]):
    n0=v.get("n0") or 6; usd=n0*v["net_pct"]/100.0; tot+=usd; totR+=v["r"]
    print(v["sn"],v["sym"],v["side"][0],v.get("kind"),v.get("rg"),"r%+.2f"%v["r"],"net%%%+.2f"%v["net_pct"],"stop%%%.2f"%(v.get("rp") or 0),"n0 %.1f"%n0,"usd %+.3f"%usd)
print("sum usd(approx)",round(tot,3),"sum R",round(totR,3))
