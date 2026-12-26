import sqlite3,time,subprocess,re,collections
c=sqlite3.connect("file:/opt/trading-bot/strategist/journal.db?mode=ro",uri=True)
f=lambda t: time.strftime("%d %H:%M",time.gmtime(t)) if t else "-"
print("acc",[(p,f(t),b,e) for p,t,b,e in c.execute("select * from acc")])
for r in c.execute("select prov,market,state,count(*),round(sum(pnl),2),sum(pnl>0) from trades group by 1,2,3"): print(*r)
print("OPEN",[tuple(r) for r in c.execute("select sid,prov,market,sym,side,state,fill,stop,take from trades where state in('open','pending')")])
print("sig24",list(c.execute("select substr(model,1,40),action,status,count(*) from signals where t>? group by 1,2,3",(time.time()-86400,)))) if "model" in [x[1] for x in c.execute("pragma table_info(signals)")] else print([x[1] for x in c.execute("pragma table_info(signals)")])
L=subprocess.run(["journalctl","-u","strategist","--since","-24h","--no-pager","-o","cat"],capture_output=True,text=True).stdout.splitlines()
E=collections.Counter()
for l in L:
    m=re.search(r"(gemini\d?|groq) \S+ error( batch)?: (.{0,70})",l)
    if m: E[m.group(1)+": "+m.group(3)]+=1
print(E.most_common(8))
