import hashlib, json, os, py_compile, shutil, sys, time, urllib.request
ITEMS = [['weather_tg_petgrid.json', 'e82500835290cadfd71e0ec8a31915954d12adaf', None, '0c09d5e391e56a79d66070ee4b46c795'], ['weather_tg_synop.py', '82c30c07f2c59b9121ace72d1c9fef9fb2237616', '156ba56b3832c78764decf0f8a231466', '3f988e8fa1868910a6eddaca5f65c8fe'], ['weather_tg_radio.py', '3265b5a1f169d41e39c709f54764291e5b02cbe2', '8bc43abadffb2873a68c88bc5d75ff18', '47ac10bf3ccaaef7a6d40c02f442cb42'], ['weather_tg_channel.py', 'd49adc7d4fa5d8cd1e15fc076f697020aa408a7a', '22f5e5e39a93bd89b9e0d0d2b3958f1a', '9e10efac2d0fbb615cd7e01b1a80022e'], ['weather_tg_video.py', 'c1174dc3224f219a49d281d4fa159bcb6b23a78f', '683ab5d31159108fe199cdb88dfdd255', '9da18a680055eed669ef3b1c1796eb0f']]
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
    if f.endswith(".py"):
        py_compile.compile(tmp, doraise=True)
    if os.path.exists(p):
        shutil.copy2(p, p + ".bak_" + stamp)
    shutil.copy2(tmp, p)
    res[f] = "DEPLOYED"
print(json.dumps(res))
