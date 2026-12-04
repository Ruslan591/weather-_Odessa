import os,shutil,subprocess,time,py_compile,sys
L="/opt/trading-bot/positions/shadow_ledger.py"; H="/opt/trading-bot/live/index.html"
ts=time.strftime("%Y%m%d_%H%M%S"); bk="/opt/trading-bot/bak_sec5m_"+ts; os.makedirs(bk)
for f in (L,H): shutil.copy2(f,bk)
def rep(s,old,new,tag):
    if new in s: print("ALREADY",tag); return s
    n=s.count(old)
    if n!=1: print("FAIL",tag,"matches",n); sys.exit(1)
    print("ok",tag); return s.replace(old,new)
s=open(L,encoding="utf-8").read(); s0=s
s=rep(s,'pred, (skip_tf, skip_rg, flat_tfs, brk_tfs) = skip_pred(cfg, scfg)','PRE5 = [r for r in allr.values() if r.get("tf") == "5m"]      # 5m: свой раздел, в общий баланс не входит\n    pred, (skip_tf, skip_rg, flat_tfs, brk_tfs) = skip_pred(cfg, scfg)','C_pre5')
s=rep(s,'ctf = [t for t in order if t in tl_ and t not in skip_tf] +','ctf = [t for t in order if t in tl_ and (t not in skip_tf or t == "5m")] +','A_ctf')
s=rep(s,'GT = [r_ for r_ in (N + TST) if r_.get("tf") == tf_]','GT = ([r_ for r_ in PRE5 if str(r_.get("sym") or "").upper().replace("USDT", "") not in skip_syms] if tf_ == "5m" else [r_ for r_ in (N + TST) if r_.get("tf") == tf_])','B_gt')
s=rep(s,'            if tf_ in test_tfs: ex_.append("тестовый: в общий баланс ①-⑦ не входит")','            if tf_ in test_tfs: ex_.append("тестовый: в общий баланс ①-⑦ не входит")\n            if tf_ == "5m": ex_.append("в общий баланс ①-⑦ не входит")','D_ex')
h=open(H,encoding="utf-8").read(); h0=h
h=rep(h,"'сделок '+L.closed+' (плюс '+L.wins+')'+(L.open?","'сделок '+L.closed+' (плюс '+L.wins+') · Win '+(L.closed?Math.round(L.wins/L.closed*100)+'%':'—')+(L.open?",'E_win')
if s!=s0: open(L,"w",encoding="utf-8").write(s)
if h!=h0: open(H,"w",encoding="utf-8").write(h)
try: py_compile.compile(L,doraise=True); print("compile ok")
except Exception as e:
    print("COMPILE FAIL",e); shutil.copy2(bk+"/shadow_ledger.py",L); shutil.copy2(bk+"/index.html",H); sys.exit(1)
r=subprocess.run("systemctl restart live-web; sleep 6; systemctl is-active live-web",shell=True,capture_output=True,text=True); print("svc",r.stdout.strip(),r.stderr.strip())
if r.stdout.strip()!="active":
    shutil.copy2(bk+"/shadow_ledger.py",L); shutil.copy2(bk+"/index.html",H); subprocess.run("systemctl restart live-web",shell=True); print("ROLLED BACK"); sys.exit(1)
code='import sys;sys.path.insert(0,"/opt/trading-bot/positions");import shadow_ledger as S;o=S.compute("/opt/trading-bot/positions_regr")\nfor l in o["lines"]: print(l.get("num"),l["k"],l.get("closed"),l.get("wins"),l.get("open"),round(l.get("pnl",0),3),l.get("r"))'
r=subprocess.run(["sudo","-u","tbot","/opt/trading-bot/venv/bin/python","-c",code],capture_output=True,text=True); print(r.stdout[-3000:],r.stderr[-800:])
print("backup",bk)
