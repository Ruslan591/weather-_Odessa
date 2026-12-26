#!/usr/bin/env python3
# one-off deploy 26.12: lessons per market, gemini3 out. Run as root on the VPS.
import hashlib,os,py_compile,shutil,sqlite3,subprocess,time,urllib.request
D="/opt/trading-bot/strategist/"
db=sqlite3.connect(D+"journal.db",timeout=30)
slot=str(int(time.time()-180)//14400)
if db.execute("select v from meta where k='slot'").fetchone()[0]!=slot: raise SystemExit("BUSY: cycle running")
new={}
for f,old,want in [("runner.py","01501b5c9c","9cb92fd540"),("index.html","070463fae9","87add82944")]:
    cur=hashlib.sha1(open(D+f,"rb").read()).hexdigest()[:10]
    if cur==want: continue
    if cur!=old: raise SystemExit("DIVERGED "+f+" "+cur)
    b=urllib.request.urlopen("https://raw.githubusercontent.com/ruslan591/weather-_Odessa/e9fd71f8e698ec95772717ca40cbfaf51d834028/bot/strategist/"+f).read()
    assert hashlib.sha1(b).hexdigest()[:10]==want
    new[f]=b
subprocess.run(["systemctl","stop","strategist"],check=True)
try:
    for f,b in new.items():
        shutil.copy2(D+f,D+f+".bak_books"); open(D+f,"wb").write(b)
    py_compile.compile(D+"runner.py",doraise=True,cfile="/tmp/r.pyc")
    if not db.execute("select 1 from lessons where prov='groq@forex'").fetchone():
        bk=sqlite3.connect(D+"journal.db.bak_books"); db.backup(bk); bk.close()
        db.execute("create table if not exists lessons_old as select * from lessons where 0")
        db.execute("insert into lessons_old select * from lessons")
        db.execute("delete from lessons where prov='groq' and ver>1")
        db.execute("update lessons set prov='groq@forex' where prov='groq'")
        db.commit()
    code="import sys;sys.path.insert(0,'/opt/trading-bot/strategist');import runner as R;d=R.init();R.review(d,R.S.keys())"
    p=subprocess.run(["sudo","-u","tbot","python3","-c",code],capture_output=True,text=True,timeout=280)
    print(p.stdout[-3000:],p.stderr[-1500:])
finally:
    subprocess.run(["systemctl","start","strategist"]); subprocess.run(["systemctl","restart","strategist-web"])
time.sleep(8)
print(subprocess.run(["systemctl","is-active","strategist","strategist-web"],capture_output=True,text=True).stdout)
for r in db.execute("select prov,ver,upto,text from lessons order by prov"): print(r[0],r[1],r[2]); print(r[3])
