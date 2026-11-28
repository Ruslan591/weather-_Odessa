import hashlib,shutil,subprocess,time,urllib.request,os,sys,py_compile
COM={'bot/live/index.html': '47e91d9efea822a5ce330465c82a73c22bb9089e', 'scripts/shadow_ledger.py': '674daf7bc20518578aa84a822c432e1630714817'}; T=[('bot/live/index.html', '/opt/trading-bot/live/index.html', '1bad7c04ac0612bcd85d2bc8d34e8612'), ('scripts/shadow_ledger.py', '/opt/trading-bot/positions/shadow_ledger.py', '8e6394fbddf8c3d93a20769eb9f905aa')]
tok=[l.split("=",1)[1].strip() for l in open("/etc/vps-github-bridge/token") if "=" in l][0]
def get(p,ref):
    r=urllib.request.Request("https://api.github.com/repos/ruslan591/weather-_Odessa/contents/%s?ref=%s"%(p,ref),headers={"Authorization":"token "+tok,"Accept":"application/vnd.github.raw"})
    return urllib.request.urlopen(r,timeout=60).read()
bak="/opt/trading-bot/bak_tl_"+time.strftime("%Y%m%d_%H%M%S"); os.makedirs(bak); new={}
for g,dst,md in T:
    if hashlib.md5(open(dst,"rb").read()).hexdigest()!=md: print("DIVERGED",dst); sys.exit(1)
    new[dst]=get(g,COM[g]); shutil.copy2(dst,bak)
def restore():
    for g,dst,md in T: shutil.copy2(os.path.join(bak,os.path.basename(dst)),dst)
for g,dst,md in T:
    st=os.stat(dst); open(dst,"wb").write(new[dst]); os.chown(dst,st.st_uid,st.st_gid); os.chmod(dst,st.st_mode)
try: py_compile.compile("/opt/trading-bot/positions/shadow_ledger.py",doraise=True)
except Exception as e: print("COMPILE FAIL",e); restore(); sys.exit(1)
subprocess.run("systemctl restart live-web",shell=True); time.sleep(6)
a=subprocess.run("systemctl is-active live-web",shell=True,capture_output=True,text=True).stdout.strip(); print("live-web",a,bak)
if a!="active": restore(); subprocess.run("systemctl restart live-web",shell=True); print("ROLLED BACK"); sys.exit(1)
sys.path.insert(0,"/opt/trading-bot/positions"); import shadow_ledger as SL
o=SL.compute("/opt/trading-bot/positions_regr")
for l in o["lines"]: print(l["k"],"closed",l["closed"],"open",l["open"],"ids",len(l["ids"]),"tl",len(l["tl"]))
