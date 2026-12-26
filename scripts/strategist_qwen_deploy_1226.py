import hashlib,shutil,subprocess,time,urllib.request,sqlite3,py_compile
D="/opt/trading-bot/strategist/"
db=sqlite3.connect(D+"journal.db")
if db.execute("select v from meta where k='slot'").fetchone()[0]!=str(int(time.time()-180)//14400): raise SystemExit("BUSY")
new={}
for f,old,want in [('runner.py', '39c205a60e', '481241a2d7'), ('strategist.py', 'fa91a988fd', '2ddd9d8b02'), ('index.html', '6662a91e2b', 'f7b1989ac1')]:
    cur=hashlib.sha1(open(D+f,"rb").read()).hexdigest()[:10]
    if cur==want: continue
    assert cur==old,("DIVERGED",f,cur)
    b=urllib.request.urlopen("https://raw.githubusercontent.com/ruslan591/weather-_Odessa/7dce1a5e80556ceb20d730fa43244cc6bcc859ba/bot/strategist/"+f).read()
    assert hashlib.sha1(b).hexdigest()[:10]==want; new[f]=b
for f,b in new.items():
    shutil.copy2(D+f,D+f+".bak_qwen"); open(D+f,"wb").write(b)
py_compile.compile(D+"runner.py",doraise=True,cfile="/tmp/r2.pyc")
subprocess.run("systemctl restart strategist strategist-web",shell=True); time.sleep(20)
print(subprocess.run("systemctl is-active strategist strategist-web; journalctl -u strategist --since '-30s' --no-pager | tail -5",shell=True,capture_output=True,text=True,errors="replace").stdout)
import sys; sys.path.insert(0,D); sys.path.insert(0,"/opt/trading-bot/fx")
code="import sys;sys.path.insert(0,'/opt/trading-bot/strategist');import runner as R,re,time,json;k=R.S.keys();t,p=R.S.snapshot('crypto','ADA');r=R.ask_one('qwen',k,t);print(r[0],r[2],r[3],r[1][:200])"
p=subprocess.run(["sudo","-u","tbot","python3","-c",code],capture_output=True,text=True,errors="replace",timeout=150); print(p.stdout[-900:],p.stderr[-900:])
