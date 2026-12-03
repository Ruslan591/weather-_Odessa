import json,glob,os,time,collections,subprocess
fs=subprocess.run("find /opt -name 'shadow*.json' -not -path '*backup*' 2>/dev/null",shell=True,capture_output=True,text=True).stdout.split()
for p in fs: print(p,os.path.getsize(p),time.strftime("%m-%d %H:%M",time.gmtime(os.path.getmtime(p))))
p=[x for x in fs if x.endswith("/shadow.json")]
j=json.load(open(p[0]))
items=j.get("items") if isinstance(j,dict) else j
print("items",len(items))
print("keys",sorted(items[-1].keys()))
st=collections.Counter(i.get("status") for i in items); print(dict(st))
def f(x,d=0.0):
    try: return float(x)
    except: return d
K=2*3600
def day(ms): return time.strftime("%m-%d",time.gmtime(f(ms)/1000+K))
cl=[i for i in items if i.get("status")=="closed" and i.get("p")]
print("closed with p",len(cl))
if cl: print({k:str(v)[:50] for k,v in cl[-1].items() if k not in("p","pb","cf","sw_hist","ext_hist","reg","ev")}); print({k:str(v)[:40] for k,v in cl[-1]["p"].items() if k not in("sw_hist","ext_hist")})
