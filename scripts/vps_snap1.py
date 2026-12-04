import json,base64,urllib.request,re,sys
R="ruslan591/weather-_Odessa"
tok=[l.split('=',1)[1].strip() for l in open('/etc/vps-github-bridge/token') if l.startswith('GITHUB_TOKEN=')][0]
def api(path,method="GET",data=None):
    req=urllib.request.Request("https://api.github.com/repos/%s/contents/%s"%(R,path),method=method,headers={"Authorization":"token "+tok,"Accept":"application/vnd.github+json"})
    if data is not None: req.data=json.dumps(data).encode()
    return json.load(urllib.request.urlopen(req))
files={"/opt/trading-bot/live/index.html":"index.html","/opt/trading-bot/live/live_web.py":"live_web.py","/opt/trading-bot/positions/shadow_ledger.py":"shadow_ledger.py","/opt/trading-bot/live/data/bal_lines.json":"bal_lines.json"}
for src,n in files.items():
    p="data/snap/"+n
    try: sha=api(p)["sha"]
    except Exception: sha=None
    d={"message":"vps snapshot "+n,"content":base64.b64encode(open(src,'rb').read()).decode()}
    if sha: d["sha"]=sha
    api(p,"PUT",d); print("ok",n)
