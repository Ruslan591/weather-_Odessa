# patch_tfs1: сканер теней и цепочка контроля получают 30m, 2h, 6h; новые ТФ тестовые (test_tfs): в ①-⑦ не входят, у каждого свой раздел. Бэкапы и откат.
import sys, os, shutil, time, subprocess, json
TS = time.strftime("%Y%m%d_%H%M%S")
F = {"gate": "/opt/trading-bot/positions/tg_gate.py", "notify": "/opt/tg-notify/tg_notify.py", "co": "/opt/trading-bot/positions/chan_orders.py", "sh": "/opt/tg-notify/tg_shadow.py",
     "scan": "/opt/tg-notify/tg_shadow_scan.py", "lw": "/opt/trading-bot/live/live_web.py", "led": "/opt/trading-bot/positions/shadow_ledger.py",
     "scfg": "/opt/trading-bot/positions_regr/shadow_cfg.json", "bal": "/opt/trading-bot/positions_regr/shadow_bal.json"}
OLD5 = '"5m": 300000, "15m": 900000, "1h": 3600000, "4h": 14400000, "1d": 86400000}'
NEW8 = '"5m": 300000, "15m": 900000, "30m": 1800000, "1h": 3600000, "2h": 7200000, "4h": 14400000, "6h": 21600000, "1d": 86400000}'
TXT = {k: open(v, encoding="utf-8").read() for k, v in F.items()}
def rep(k, a, b, name):
    if TXT[k].count(a) != 1: print("ANCHOR_FAIL", k, name, TXT[k].count(a)); sys.exit(1)
    TXT[k] = TXT[k].replace(a, b)
if '"6h"' in TXT["scan"]: print("ALREADY"); sys.exit(0)
rep("gate", "TFS = {" + OLD5, "TFS = {" + NEW8, "gate TFS")
rep("notify", "TFMS = {" + OLD5, "TFMS = {" + NEW8, "notify TFMS")
rep("co", "TFMS = {" + OLD5, "TFMS = {" + NEW8, "co TFMS")
rep("co", '_CTRL_TF = {"5m": "1m", "15m": "5m", "1h": "15m", "4h": "1h", "1d": "4h"}', '_CTRL_TF = {"5m": "1m", "15m": "5m", "30m": "5m", "1h": "15m", "2h": "15m", "4h": "1h", "6h": "1h", "1d": "4h"}', "co ctrl")
rep("co", '"1d": ["4h", "1h", "15m", "5m", "1m"]}', '"1d": ["4h", "1h", "15m", "5m", "1m"], "30m": ["15m", "5m", "1m"], "2h": ["1h", "15m", "5m", "1m"], "6h": ["4h", "1h", "15m", "5m", "1m"]}', "co chain")
rep("co", 'tf in ("15m", "1h", "4h", "1d")', 'tf in ("15m", "30m", "1h", "2h", "4h", "6h", "1d")', "co sig_tf")
rep("sh", 'TFMS = {"1m": 60000, "5m": 300000, "15m": 900000, "1h": 3600000, "4h": 14400000, "1d": 86400000}', 'TFMS = {"1m": 60000, "5m": 300000, "15m": 900000, "30m": 1800000, "1h": 3600000, "2h": 7200000, "4h": 14400000, "6h": 21600000, "1d": 86400000}', "sh TFMS")
rep("sh", 'TFL = ("5m", "15m", "1h", "4h", "1d")', 'TFL = ("5m", "15m", "30m", "1h", "2h", "4h", "6h", "1d")', "sh TFL")
rep("scan", 'ALL = ("5m", "15m", "1h", "4h", "1d")', 'ALL = ("5m", "15m", "30m", "1h", "2h", "4h", "6h", "1d")', "scan ALL")
rep("lw", '"1h": 3600000, "4h": 14400000, "1d": 86400000}', '"30m": 1800000, "1h": 3600000, "2h": 7200000, "4h": 14400000, "6h": 21600000, "1d": 86400000}', "lw IVS")
sc = json.loads(TXT["scfg"]); sc["tfs"] = [t for t in ["5m", "15m", "30m", "1h", "2h", "4h", "6h", "1d"] if t in sc.get("tfs", []) or t in ("30m", "2h", "6h")]
TXT["scfg"] = json.dumps(sc, ensure_ascii=False, indent=1)
bl = json.loads(TXT["bal"]); bl["test_tfs"] = ["30m", "2h", "6h"]; TXT["bal"] = json.dumps(bl, ensure_ascii=False, indent=1)
rep("led", '    F = [r for r in allr.values() if r["k"] == "in"]; N = list(allr.values())', '    test_tfs = set(str(x) for x in (cfg.get("test_tfs") or []))      # тестовые таймфреймы: свой раздел, в общий баланс не входят\n    TST = [r for r in allr.values() if r.get("tf") in test_tfs]\n    for key in list(allr):\n        if allr[key].get("tf") in test_tfs: allr.pop(key)\n    F = [r for r in allr.values() if r["k"] == "in"]; N = list(allr.values())', "led test")
rep("led", 'GT = [r_ for r_ in N if r_.get("tf") == tf_]', 'GT = [r_ for r_ in (N + TST) if r_.get("tf") == tf_]', "led GT")
rep("led", '            if tf_ in brk_tfs: ex_.append("без пробоев")\n', '            if tf_ in brk_tfs: ex_.append("без пробоев")\n            if tf_ in test_tfs: ex_.append("тестовый: в общий баланс ①-⑦ не входит")\n', "led note")
bk = {}
for k, p in F.items(): shutil.copy2(p, p + ".bak_" + TS); bk[k] = p + ".bak_" + TS
owner = {k: os.stat(p) for k, p in F.items()}
for k, p in F.items(): open(p, "w", encoding="utf-8").write(TXT[k]); os.chown(p, owner[k].st_uid, owner[k].st_gid)
def undo():
    for k, p in F.items(): shutil.copy2(bk[k], p)
    for u in ("tg-shadow-scan", "tg-bot-regr", "live-web"): subprocess.run(["systemctl", "restart", u])
for k in ("gate", "notify", "co", "sh", "scan", "lw", "led"):
    r = subprocess.run(["/opt/trading-bot/venv/bin/python", "-m", "py_compile", F[k]], capture_output=True, text=True)
    if r.returncode: print("COMPILE_FAIL", k, r.stderr[-300:]); undo(); sys.exit(1)
t = subprocess.run(["runuser", "-u", "tbot", "--", "/opt/trading-bot/venv/bin/python", "-c", "import sys; sys.path.insert(0, '/opt/trading-bot/positions'); import shadow_ledger as S; o = S.compute('/opt/trading-bot/positions_regr'); print([(l['k'], l['taken'], l['pnl']) for l in o['lines']])"], capture_output=True, text=True)
print("TEST", t.stdout[-900:], t.stderr[-300:])
if t.returncode: undo(); sys.exit(1)
for u in ("tg-shadow-scan", "tg-bot-regr", "live-web"): subprocess.run(["systemctl", "restart", u])
time.sleep(40)
bad = []
for u in ("tg-shadow-scan", "tg-bot-regr", "live-web", "tg-shadow-shift", "tg-chron"):
    a = subprocess.run(["systemctl", "is-active", u], capture_output=True, text=True).stdout.strip()
    e = subprocess.run("journalctl -u %s --since '-50s' --no-pager | grep -ci 'traceback\\|error'" % u, shell=True, capture_output=True, text=True).stdout.strip()
    print(u, a, "errors", e)
    if a != "active": bad.append(u)
if bad: print("SERVICE_DOWN", bad, "-> rollback"); undo(); sys.exit(1)
print("DONE", TS)
