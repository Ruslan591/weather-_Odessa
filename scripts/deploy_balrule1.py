import json,hashlib,shutil,subprocess,time,urllib.request,py_compile,os,sys
COM={'bot/live/index.html': '5edb004f33f836ed04335d574d9bb5a094241be3', 'scripts/shadow_ledger.py': 'efadecf1176522ae68960e576f257ffe3be51ba2', 'bot/live/live_web.py': '5421b6c4926ff83141d34748c0626bbc361779d6'}; T=[('bot/live/index.html', '/opt/trading-bot/live/index.html', 'ad4488ec34e4b24030d40e314f7b8537'), ('scripts/shadow_ledger.py', '/opt/trading-bot/positions/shadow_ledger.py', 'c86a7e046fd9b83f11e9e4ba3a3f3b59'), ('bot/live/live_web.py', '/opt/trading-bot/live/live_web.py', 'fe6fb0f3fbc626f0f19eea1fc0dbae37')]
tok=[l.split("=",1)[1].strip() for l in open("/etc/vps-github-bridge/token") if "=" in l][0]
def get(path,ref):
    r=urllib.request.Request("https://api.github.com/repos/ruslan591/weather-_Odessa/contents/%s?ref=%s"%(path,ref),headers={"Authorization":"token "+tok,"Accept":"application/vnd.github.raw"})
    return urllib.request.urlopen(r,timeout=60).read()
ts=time.strftime("%Y%m%d_%H%M%S"); bak="/opt/trading-bot/bak_balrule_"+ts; os.makedirs(bak)
new={}
for g,dst,md in T:
    cur=hashlib.md5(open(dst,"rb").read()).hexdigest()
    if cur!=md: print("DIVERGED",dst,cur); sys.exit(1)
    new[dst]=get(g,COM[g]); shutil.copy2(dst,bak)
JP="/opt/trading-bot/live/data/shadow_bal_trades.json"; shutil.copy2(JP,bak)
def restore():
    for g,dst,md in T: shutil.copy2(os.path.join(bak,os.path.basename(dst)),dst)
    shutil.copy2(os.path.join(bak,"shadow_bal_trades.json"),JP)
for g,dst,md in T:
    st=os.stat(dst); open(dst,"wb").write(new[dst]); os.chown(dst,st.st_uid,st.st_gid); os.chmod(dst,st.st_mode)
try:
    py_compile.compile("/opt/trading-bot/positions/shadow_ledger.py",doraise=True); py_compile.compile("/opt/trading-bot/live/live_web.py",doraise=True)
except Exception as e: print("COMPILE FAIL",e); restore(); sys.exit(1)
# backfill kind
P="/opt/trading-bot/positions_regr/"
tr=json.load(open(JP)); kn={}
for l in open(P+"shadow_paths.jsonl"):
    try: d=json.loads(l); kn[str(d["id"])]=d["kind"]
    except Exception: pass
for i in json.load(open(P+"shadow.json"))["items"]:
    if i.get("kind"): kn[str(i["id"])]=i["kind"]
scan=[]
for l in open(P+"shadow_in.jsonl"):
    try: d=json.loads(l)
    except Exception: continue
    w=d.get("w") or {}; scan.append((d["t"],w.get("sym"),w.get("side"),d.get("tf") or w.get("tf"),w.get("line")))
def derive(r):
    best=None
    for t,sym,side,tf,line in scan:
        if sym==r["sym"] and side==r["side"] and tf==r["tf"] and -600000<=r["t_in"]-t<=3600000:
            if best is None or abs(r["t_in"]-t)<abs(r["t_in"]-best[0]): best=(t,line)
    if not best or not best[1]: return None
    return "break" if ((best[1]=="upper")==(r["side"]=="long")) else "bounce"
n1=n2=0
for r in tr.values():
    if r.get("kind"): continue
    k=kn.get(r["id"])
    if k: r["kind"]=k; n1+=1
    else:
        k=derive(r)
        if k: r["kind"]=k; n2+=1
tmp=JP+".tmp"; json.dump(tr,open(tmp,"w"),ensure_ascii=False); os.replace(tmp,JP)
print("backfill known",n1,"derived",n2,"unknown",sum(1 for r in tr.values() if not r.get("kind")),"of",len(tr))
subprocess.run("systemctl restart live-web",shell=True); time.sleep(6)
a=subprocess.run("systemctl is-active live-web",shell=True,capture_output=True,text=True).stdout.strip(); print("live-web",a)
if a!="active": restore(); subprocess.run("systemctl restart live-web",shell=True); print("ROLLED BACK"); sys.exit(1)
sys.path.insert(0,"/opt/trading-bot/positions"); import shadow_ledger as SL
o=SL.compute(P)
print({k:o[k] for k in ("skip_tf","skip_regime","skip_flat_tfs","skip_break_tfs")})
for l in o["lines"]: print(l["k"],l["bal"],l["pnl"],"R",l.get("r"),"closed",l["closed"],"open",l["open"],"rule",l.get("skip_rule"),"slots",l.get("skip_slots"),"ids",len(l["ids"]),"fullR",(l.get("full") or {}).get("r"),"need",(l.get("full") or {}).get("need"))
print("DEPLOY_OK",ts)
