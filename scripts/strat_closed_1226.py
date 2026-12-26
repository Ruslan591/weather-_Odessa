import sqlite3,time,collections
c=sqlite3.connect("file:/opt/trading-bot/strategist/journal.db?mode=ro",uri=True)
for r in c.execute("select prov,ver,upto,t,model,length(text) from lessons order by t"): print("L",r)
for r in c.execute("select market,count(*),sum(state='closed') from trades where prov='groq' group by 1"): print(r)
g=[r for r in c.execute("select sid,market from trades where prov='groq' and state='closed' order by t_out,sid")]
print("groq order",g)
print("sid prov mkt sym side fill stop0 stop take exit pnl R how | manage")
for sid,p,m,s,side,fill,s0,st,tk,ex,pnl,err,t0,t1 in c.execute("select sid,prov,market,sym,side,fill,stop0,stop,take,exit,pnl,err,t_in,t_out from trades where state='closed' order by t_out").fetchall():
    k=1 if side=="buy" else -1; s0=s0 or st; R=k*(ex-fill)/abs(fill-s0) if ex and fill and fill!=s0 else 0
    mg=["%s:%s@%.5g>%.6g"%(time.strftime("%H:%M",time.gmtime(t)),res,px or 0,sl) for t,res,sl,px in c.execute("select t,result,stop,price from manage where sid=? and result<>'hold' order by t",(sid,))]
    print(sid,p,m[0],s,side,"%.6g %.6g %.6g %.6g %.6g %+.3f R%+.2f"%(fill,s0,st,tk,ex or 0,pnl or 0,R),err or "",int((t1-(t0 or t1))/60),"m","|",*mg)
