import hashlib, json, os, py_compile, shutil, sys, time, urllib.request
ITEMS = [["weather_tg_channel.py", "2ee1a6583055d76b0fcc3740b4aab8f1a1a63a6e", "31961e473304b522ddf07a86302166cd", "f5e61b2291eead0160041311a39ab3c6"]]
TOK = [l.strip().split("=", 1)[1] for l in open("/etc/vps-github-bridge/token") if l.startswith("GITHUB_TOKEN=")][0]
DST = "/opt/weather-tg/"
stamp = time.strftime("%m%d%H%M")
res = {}
for f, sha, base, new in ITEMS:
    rq = urllib.request.Request("https://api.github.com/repos/ruslan591/weather-_Odessa/contents/scripts/%s?ref=%s" % (f, sha), headers={"Authorization": "token " + TOK, "Accept": "application/vnd.github.raw"})
    data = urllib.request.urlopen(rq, timeout=60).read()
    if hashlib.md5(data).hexdigest() != new:
        res[f] = "BAD_DOWNLOAD"; continue
    p = DST + f
    cur = hashlib.md5(open(p, "rb").read()).hexdigest() if os.path.exists(p) else None
    if cur == new:
        res[f] = "ALREADY"; continue
    if cur not in (base, None):
        res[f] = "DIVERGED vps=" + cur; continue
    tmp = "/tmp/" + f + ".new"
    open(tmp, "wb").write(data)
    py_compile.compile(tmp, doraise=True)
    if os.path.exists(p):
        shutil.copy2(p, p + ".bak_" + stamp)
    shutil.copy2(tmp, p)
    res[f] = "DEPLOYED"
print(json.dumps(res))
