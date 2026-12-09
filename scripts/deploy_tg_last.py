import hashlib, json, os, py_compile, shutil, sys, time, urllib.request
ITEMS = [["weather_tg_video.py", "c5369a2d0c0e3480203ad2ea50c7eb449d09d7f7", "667640c8681b52735c177a72279b0783", "c688ccc714d342c1b39f32c5517a184d"], ["weather_tg_issue.py", "7ba6b2203fc8bb30855bc9112c749dd72ebd755a", "fd76c21d770feb7b14d1ff4ed44f2106", "f94c9ab7a0837eef6c2ee7e19285abea"], ["weather_tg_radio.py", "dc5f41f30b26bc200bef1abf685051903d029776", "2c76b7148a12dd1283b49c481f819c54", "5184a57a7beef474b2948c1b527abbf8"], ["weather_tg_channel.py", "46d43c37c68409c7bb45547e6b4d7fe16d3498d0", "f5e61b2291eead0160041311a39ab3c6", "e75f7a68a63a8013eec340a75492791d"]]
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
