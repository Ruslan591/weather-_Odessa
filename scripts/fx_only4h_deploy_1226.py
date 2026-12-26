import hashlib,json,shutil,subprocess,time,urllib.request,glob,py_compile
F="/opt/trading-bot/fx/";P="/opt/trading-bot/positions_fx/";W="/opt/trading-bot/fx_live/index.html"
def sh(x): return subprocess.run(x,shell=True,capture_output=True,text=True,errors="replace").stdout
new={}
for f,old,want in [("sk_exec.py","9b5795581d","1bfb441b8d"),("sk_engine.py","85a0cc7e22","d939745b28")]:
    cur=hashlib.sha1(open(F+f,"rb").read()).hexdigest()[:10]
    if cur==want: continue
    assert cur==old,("DIVERGED",f,cur)
    b=urllib.request.urlopen("https://raw.githubusercontent.com/ruslan591/weather-_Odessa/f5d61bee1e15204a04cce1a479266a55343d4f6c/bot/fx/"+f).read()
    assert hashlib.sha1(b).hexdigest()[:10]==want; new[f]=b
print("cfg",sh("cat "+P+"sk_cfg.json"))
sh("systemctl stop sk-engine-fx sk-exec-fx")
try:
    for f,b in new.items():
        shutil.copy2(F+f,F+f+".bak_only4h"); open(F+f,"wb").write(b); py_compile.compile(F+f,doraise=True,cfile="/tmp/x.pyc")
    shutil.copy2(P+"sk_state.json",P+"sk_state.json.bak_only4h")
    S=json.load(open(P+"sk_state.json"))
    for tf in [t for t in S["tfs"] if t!="4h"]: S["tfs"].pop(tf)
    for v in S.get("draw",{}).values():
        for tf in [t for t in v if t!="4h"]: v.pop(tf)
    open(P+"sk_state.json","r+").truncate(0); open(P+"sk_state.json","w").write(json.dumps(S,ensure_ascii=False))
    try:
        C=json.load(open(P+"sk_cfg.json"))
        if "tfs" in C: C["tfs"]=["4h"]; open(P+"sk_cfg.json","w").write(json.dumps(C))
    except FileNotFoundError: pass
    h=open(W,encoding="utf-8").read()
    if "skOpen(\'5m\',s_" in h:
        shutil.copy2(W,W+".bak_only4h")
        h=h.replace("skOpen(\'5m\',s_","skOpen(\'4h\',s_").replace("SK: стратегия по таймфреймам (тени на бумаге, свой баланс у каждого ТФ)","SK: стратегия 4h (тень на бумаге и счёт у брокера)")
        open(W,"w",encoding="utf-8").write(h)
finally:
    sh("systemctl start sk-engine-fx sk-exec-fx")
time.sleep(10)
print(sh("systemctl is-active sk-engine-fx sk-exec-fx live-web-fx"))
print("tfs",list(json.load(open(P+"sk_state.json"))["tfs"]))
print(sh("grep -n 'sk_state\\|skf\\|sk_exec_view' /opt/trading-bot/fx_live/live_web.py | head -20"))
print(sh("cat /etc/systemd/system/skc-engine.service | grep -E 'Exec|Env'"))
for f in glob.glob("/opt/trading-bot/*skc*/*.json")+glob.glob("/opt/trading-bot/*/skc*.json"):
    try:
        j=json.load(open(f))
        for tf,T in (j.get("tfs") or {}).items():
            c=T.get("closed",[]); print("SKC",f,tf,"start",T.get("start"),"n",len(c),"pnl",round(sum(x.get("pnl",0) for x in c),2),"win",sum(x.get("pnl",0)>0 for x in c),"open",len(T.get("open",[])),"t0",T.get("t0"))
    except Exception as e: print(f,e)
