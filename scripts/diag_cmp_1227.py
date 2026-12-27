import json,hashlib,os,urllib.request as u,glob
tree=json.load(u.urlopen("https://api.github.com/repos/ruslan591/weather-_Odessa/git/trees/main?recursive=1"))["tree"]
R={os.path.basename(x["path"]):x["sha"] for x in tree if x["path"].startswith("scripts/weather_tg_") and x["path"].endswith(".py")}
def bh(p):
    b=open(p,"rb").read(); return hashlib.sha1(b"blob %d\0"%len(b)+b).hexdigest()
os.chdir("/opt/weather-tg")
for f in sorted(glob.glob("weather_tg_*.py")):
    if f not in R: print("NOREPO",f)
    elif bh(f)!=R[f]: print("DIFF",f,os.path.getsize(f))
for f in sorted(glob.glob("/tmp/dep/*.py")): print("DEP",os.path.basename(f),int(os.path.getmtime(f)))
