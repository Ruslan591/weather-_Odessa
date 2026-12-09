import hashlib, json, os, py_compile, shutil, sys, time, urllib.request
ITEMS = [["weather_tg_synop.py", "b198b4002b2a5c3783f8ab57be9b0ed33b9eb7c4", "3ee339cf1721f46ac5cb083d0b0263e8", "156ba56b3832c78764decf0f8a231466"], ["weather_tg_outlook.py", "d7c4dc96af981ea5d46702960c93280ff6b9b073", "aaa4836358d3ceaa58e595b12c6f0df3", "ec68bb3c4ed24755439fb447923581cf"], ["weather_tg_radio.py", "ee4ac1be21613ada7bddc58d12daf01e03a73c41", "5083bad71dbd86911fcc38e2512dc551", "d6de87d11dc6c188cbf0cc7ae90e219f"], ["weather_tg_channel.py", "866c467a909bf760f70db43c4c9bd2958f5ce0a9", "e8b250b1d138b31b04ac01c73dc5c1de", "3945b5c409fe3be5859f04e04bb55097"], ["weather_tg_issue.py", "b5d6fdced4e2a4616ba550e2020f58dac0bdff98", "96a0860f817995ed9baf6821967565fe", "fd76c21d770feb7b14d1ff4ed44f2106"], ["weather_tg_tts.py", "1f18b1b0a2b354eb96d26e0ad1cc0279c85e0ef4", "41d87231c1ac5aebe2bf1ecc690c8b27", "1dae56ac003c4dc898a559ff0f43c736"]]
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
