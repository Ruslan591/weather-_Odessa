# fx weekend/holiday gate (idempotent)
import json, os, shutil, py_compile
D = "/opt/trading-bot/fx"
def patch(f, old, new, count=1):
    p = D + "/" + f; s = open(p, encoding="utf-8").read()
    if new in s: print(f, "ALREADY"); return
    n = s.count(old); assert n == count, (f, old, n)
    if not os.path.exists(p + ".bak_wk1226"): shutil.copy2(p, p + ".bak_wk1226")
    open(p, "w", encoding="utf-8").write(s.replace(old, new)); py_compile.compile(p, doraise=True); print(f, "ok")
W = "    while True:\n"
G = "        if fx_sched.closed_by_schedule(): time.sleep(60); continue    # WK1226: rynok zakryt - k brokeru ne obrashchaemsya\n"
patch("sk_exec.py", "import fx_exec as F\n", "import fx_exec as F\nimport fx_sched\n")
patch("sk_exec.py", W + "        try:\n            SK = ", W + G + "        try:\n            SK = ")
patch("sk_exec.py", "                            elif k in cls:\n", "                            elif time.time() - m.get(\"del_t\", 0) <= 300: pass    # WK1226: povtor zakrytiya ne chashche raza v 5 min\n                            elif k in cls:\n")
p = D + "/sk_exec.py"; s = open(p, encoding="utf-8").read()
a = 'stp, _ = call("DELETE", "/api/v1/accounts/%s/deals/%s"'
if 'm["del_t"] = time.time()' not in s:
    assert s.count(a) == 2; open(p, "w", encoding="utf-8").write(s.replace(a, 'm["del_t"] = time.time(); ' + a)); py_compile.compile(p, doraise=True)
patch("fx_exec.py", W + "        try:\n            orders_p", W + G + "        try:\n            orders_p")
E = "        now = int(time.time() * 1000); ch = False; C = cfg()\n"
patch("sk_engine.py", W + E, W + G + E)
R = "    tm = TFMS[tf]; rows = [r for r in rows if r[0] + tm + lag <= now]\n"
patch("sk_engine.py", R, R + "    rows = [r for r in rows if not (fx_sched.closed_by_schedule(r[0] / 1000.0) and fx_sched.closed_by_schedule((r[0] + tm) / 1000.0 - 1))]    # WK1226\n")
H = "    if wd == 5 or (wd == 4 and h >= 22) or (wd == 6 and h < 22): return False\n"
patch("market.py", H, H + "    if _fs.closed_by_schedule(now): return False    # WK1226: prazdniki iz holidays.json\n")
h = D + "/holidays.json"
if not os.path.exists(h):
    json.dump({"closures": [{"from": "2026-12-24 22:00", "to": "2026-12-27 22:00"}, {"from": "2026-12-31 20:00", "to": "2027-01-03 22:00"}]}, open(h, "w")); os.chmod(h, 0o644); print("holidays.json created")
else: print("holidays.json exists:", open(h).read())
