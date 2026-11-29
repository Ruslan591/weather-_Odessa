import os, re, sys, time, shutil, subprocess, json, py_compile
P = "/opt/trading-bot/positions/pos.py"
ts = time.strftime("%Y%m%d_%H%M%S")
src = open(P, encoding="utf-8").read()
if "SYNC_LOOP" in src:
    print("ALREADY patched")
else:
    old = re.search(r'    else:\n        while True:\n            try: cmd_update\(\)\n            except Exception as e: print\("err", e, flush=True\)\n            time\.sleep\(30\)\n', src)
    if not old:
        print("NOT FOUND: loop block differs on VPS, nothing changed"); sys.exit(3)
    func = '''
def sync_loop(once=False):
    """SYNC_LOOP: wake right after each 1m candle close (+0.8 s) instead of every 30 s; if an open position has not got the closed candle yet, retry every 0.7 s for up to ~8 s."""
    def lagged():
        try:
            cl = (int(time.time() * 1000) // 60000) * 60000 - 60000
            return any(p.get("status") == "open" and p.get("last_t", 0) < cl for p in load())
        except Exception: return False
    print("sync loop started (wake at candle close +0.8 s, retry up to 8 s)", flush=True)
    while True:
        try: cmd_update()
        except Exception as e: print("err", e, flush=True)
        n = 0
        while n < 8 and (time.time() % 60) < 10 and lagged():
            time.sleep(0.7); n += 1
            try: cmd_update()
            except Exception as e: print("err", e, flush=True)
        try:
            op = [p for p in load() if p.get("status") == "open"]
            if op: print("sync: %d open, done +%.1fs after candle close, retries %d" % (len(op), time.time() % 60, n), flush=True)
        except Exception: pass
        if once: return
        time.sleep(max(0.5, (int(time.time() // 60) + 1) * 60 + 0.8 - time.time()))

'''
    new_else = '    else:\n        sync_loop()\n'
    out = src[:old.start()] + new_else + src[old.end():]
    mark = 'if __name__ == "__main__":'
    assert out.count(mark) == 1
    out = out.replace(mark, func.lstrip("\n") + "\n" + mark)
    bdir = "/opt/trading-bot/bak_posloop_" + ts
    os.makedirs(bdir, exist_ok=True); shutil.copy2(P, bdir + "/pos.py")
    tmp = P + ".new"
    open(tmp, "w", encoding="utf-8").write(out)
    try: py_compile.compile(tmp, doraise=True)
    except Exception as e:
        os.remove(tmp); print("COMPILE FAIL", e); sys.exit(4)
    # functional test on a temporary account dir
    td = "/tmp/postest_" + ts; os.makedirs(td, exist_ok=True)
    now = int(time.time() * 1000); lt = (now // 60000) * 60000 - 5 * 60000
    import urllib.request
    px = float(json.load(urllib.request.urlopen("https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=2", timeout=20))[-1][4])
    fake = {"id": 1, "sym": "BTCUSDT", "side": "long", "t_in": now - 300000, "entry": px, "px_signal": px, "stop0": px * 0.5, "stop": px * 0.5, "tp": px * 3,
            "R": px * 0.5, "R_pct": 50.0, "be_r": 1.0, "lock_pct": 0.2, "be_px": px * 1.5, "lock_px": px * 1.002, "armed": False, "trail_dist": px * 0.1, "atr1h": px * 0.01, "max_h": 72,
            "stake": 6.0, "lev": 5, "thesis": "test", "last_t": lt, "hi": px, "lo": px, "status": "open"}
    json.dump([fake], open(td + "/positions.json", "w"))
    shutil.copy2(tmp, td + "/pos_new.py")
    for f in os.listdir("/opt/trading-bot/positions"):
        if f.endswith(".py") and f not in ("pos.py",) and not os.path.exists(td + "/" + f):
            try: os.symlink("/opt/trading-bot/positions/" + f, td + "/" + f)
            except Exception: pass
    shutil.copy2(tmp, td + "/pos.py")
    env = dict(os.environ, POS_DIR=td)
    r = subprocess.run(["/opt/trading-bot/venv/bin/python", "-c", "import pos; pos.sync_loop(once=True)"], cwd=td, env=env, capture_output=True, text=True, timeout=120)
    res = json.load(open(td + "/positions.json"))[0]
    adv = (res["last_t"] - lt) // 60000
    print("test rc", r.returncode, "candles advanced", adv, "status", res["status"])
    print("test out:", (r.stdout + r.stderr)[-300:].encode("ascii", "replace").decode())
    shutil.rmtree(td, ignore_errors=True)
    if r.returncode != 0 or adv < 4 or res["status"] != "open" or res["last_t"] < (int(time.time() * 1000) // 60000) * 60000 - 60000:
        os.remove(tmp); print("TEST FAIL, nothing changed"); sys.exit(5)
    os.replace(tmp, P)
    print("PATCHED, backup", bdir)
def sh(c): return subprocess.run(c, shell=True, capture_output=True, text=True).stdout.strip()
sh("systemctl restart pos-tracker-regr.service"); time.sleep(5)
act = sh("systemctl is-active pos-tracker-regr.service")
print("pos-tracker-regr", act)
print(sh("journalctl -u pos-tracker-regr.service --since '-30s' --no-pager | tail -4").encode("ascii", "replace").decode())
if act != "active":
    bs = sorted([d for d in os.listdir("/opt/trading-bot") if d.startswith("bak_posloop_")])
    if bs:
        shutil.copy2("/opt/trading-bot/" + bs[-1] + "/pos.py", P); sh("systemctl restart pos-tracker-regr.service"); time.sleep(4)
        print("ROLLED BACK", sh("systemctl is-active pos-tracker-regr.service"))
for u in ("chan-orders-regr", "tg-bot-regr", "live-web", "acct-api-regr", "tg-shadow-scan"):
    print(u, sh("systemctl is-active %s.service" % u))
