import hashlib,shutil,subprocess,time,urllib.request,sqlite3,py_compile
D="/opt/trading-bot/strategist/"
db=sqlite3.connect(D+"journal.db")
if db.execute("select v from meta where k='slot'").fetchone()[0]!=str(int(time.time()-180)//14400): raise SystemExit("BUSY")
new={}
for f,old,want in [('runner.py', '9cb92fd540', '39c205a60e'), ('index.html', '87add82944', '6662a91e2b')]:
    cur=hashlib.sha1(open(D+f,"rb").read()).hexdigest()[:10]
    if cur==want: continue
    assert cur==old,("DIVERGED",f,cur)
    b=urllib.request.urlopen("https://raw.githubusercontent.com/ruslan591/weather-_Odessa/92b4b1798abef72aa05e74e5d89fb799e4a130b5/bot/strategist/"+f).read()
    assert hashlib.sha1(b).hexdigest()[:10]==want; new[f]=b
for f,b in new.items():
    shutil.copy2(D+f,D+f+".bak_hyd"); open(D+f,"wb").write(b)
py_compile.compile(D+"runner.py",doraise=True,cfile="/tmp/r2.pyc")
subprocess.run("systemctl restart strategist strategist-web",shell=True); time.sleep(20)
print(subprocess.run("systemctl is-active strategist strategist-web; journalctl -u strategist --since '-30s' --no-pager | tail -5",shell=True,capture_output=True,text=True,errors="replace").stdout)
