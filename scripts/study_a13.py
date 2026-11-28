import ast,json,os,time,base64,urllib.request
src=open("/opt/tg-notify/tg_shadow.py",encoding="utf-8").read()
fn=[n for n in ast.parse(src).body if isinstance(n,ast.FunctionDef) and n.name=="_side_block"][0]
code=ast.get_source_segment(src,fn)
c=json.load(open("/opt/trading-bot/positions_regr/shadow_cfg.json"))
g={"cfg":lambda:c,"json":json,"os":os,"time":time,"D":"/x"}; exec(code,g); f=g["_side_block"]
def it(tf,rg,kind,side="long"): return {"tf":tf,"rg":{"regime":rg},"kind":kind,"side":side}
for a in [("15m","flat","bounce"),("1h","flat","bounce"),("4h","flat","bounce"),("15m","up","break"),("4h","down","break","short"),("1h","up","break"),("15m","up","bounce"),("5m","flat","bounce")]:
    print(a,"->",(f(it(*a)) or "pass").encode("ascii","replace").decode())
tok=[l.split("=",1)[1].strip() for l in open("/etc/vps-github-bridge/token") if "=" in l][0]
H={"Authorization":"token "+tok,"Accept":"application/vnd.github+json","Content-Type":"application/json"}
u="https://api.github.com/repos/ruslan591/weather-_Odessa/contents/bot/positions/tg_shadow.py"
sha=json.load(urllib.request.urlopen(urllib.request.Request(u,headers=H)))["sha"]
r=urllib.request.urlopen(urllib.request.Request(u,method="PUT",data=json.dumps({"message":"tg_shadow: block flat on 15m/1h and breakouts on 15m/4h (sync with VPS)","content":base64.b64encode(src.encode()).decode(),"sha":sha}).encode(),headers=H))
print("committed",json.load(r)["commit"]["sha"][:8])
