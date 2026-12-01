import sys, os, json, copy, time, math, urllib.request, statistics as S
sys.path.insert(0, "/opt/trading-bot/positions")
P = "/opt/trading-bot/positions_regr/"; os.environ["POS_DIR"] = P
import pos, exit_cfg
try: pos.decisions.auto = lambda *a, **k: None
except Exception: pass
STEP = getattr(pos, "_step_raw", pos.step)
SH = {"tp": 1, "be": 1}
_orig = exit_cfg.levels
def lv(p, *a, **kw):
    L = dict(_orig(p, *a, **kw)); side = 1 if p["side"] == "long" else -1; tk = p.get("_tick") or 0
    e = p["entry"]
    if L.get("tp") is not None and SH["tp"] != 1: L["tp"] = e + (L["tp"] - e) * SH["tp"]
    if L.get("be_px") is not None and SH["be"] != 1: L["be_px"] = e + (L["be_px"] - e) * SH["be"]
    return L
exit_cfg.levels = lv
def get(u): return json.load(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "x"}), timeout=40))
tick = {}
for s in get("https://fapi.binance.com/fapi/v1/exchangeInfo")["symbols"]:
    for f in s["filters"]:
        if f["filterType"] == "PRICE_FILTER": tick[s["symbol"]] = float(f["tickSize"])
b = json.load(open("/opt/trading-bot/live/data/bal_lines.json")); l4 = set(str(i) for i in b["lines"]["l2"]["ids"])
items = json.load(open(P + "shadow.json"))["items"]
RESET = ("exit", "t_out", "reason", "net_pct", "r_mult", "pnl_usd", "parts", "rem", "tp1_done", "tp1_t", "be2_done", "be2_t", "armed_t", "trail_t", "sr_t", "mfe_pct", "mae_pct", "tl")
trades = []
for x in items:
    if x.get("var") != "A": continue
    st = x.get("status"); s = (x.get("p") if st in ("closed", "open") else x.get("cf")) or {}
    if not s.get("t_out") or s.get("net_pct") is None or not s.get("tp") or s.get("sym") not in tick: continue
    trades.append((str(x.get("id")), s))
trades = [(i, s) for i, s in trades if s.get("tf") in ("1h", "4h", "15m")]
print("trades", len(trades), "line4", sum(1 for i, s in trades if i in l4), flush=True)
cache = {}
def candles(s):
    p = s; start = (p["t_in"] // 60000) * 60000 + 60000; end = start + int((p.get("max_h") or 24) * 3600000) + 7200000; out = []
    cur = start
    for _ in range(6):
        ks = pos.kl(s["sym"], "1m", 1000, cur)
        if not ks: break
        out += [k for k in ks if int(k[0]) < end]
        if len(ks) < 1000 or int(ks[-1][0]) + 60000 >= end: break
        cur = int(ks[-1][0]) + 60000
    now = int(time.time() * 1000)
    return [k for k in out if int(k[0]) + 60000 <= now]
def sim(s, ks, shtp, shbe):
    p = copy.deepcopy(s)
    for k in RESET: p.pop(k, None)
    p.update(status="open", stop=p["stop0"], armed=False, trail_act=False, hi=p["entry"], lo=p["entry"], last_t=(p["t_in"] // 60000) * 60000, _tick=tick[s["sym"]])
    SH["tp"] = shtp; SH["be"] = shbe
    for k in ks:
        STEP(p, k); p["last_t"] = int(k[0])
        if p["status"] != "open": break
    SH["tp"] = 1; SH["be"] = 1
    if p["status"] == "open": return None
    return p
base = {}; kl_ok = {}
t0 = time.time(); bad = 0
CF = "/tmp/near2_cache.json"
if os.path.exists(CF): cache = json.load(open(CF))
for i, s in trades:
    if i in cache: continue
    try: cache[i] = candles(s)
    except Exception as e: cache[i] = []; print("kl fail", i, str(e)[:60], flush=True)
json.dump(cache, open(CF, "w"))
print("candles loaded", round(time.time() - t0), "s", flush=True)
match = 0; res = {}
VAR = [(a, c) for a in (1, 0.95, 0.9, 0.85, 0.8) for c in (1, 0.9, 0.8, 0.7)]
for v in VAR:
    res[v] = {}
    for i, s in trades:
        if not cache[i]: continue
        p = sim(s, cache[i], *v)
        if p is not None: res[v][i] = (p["net_pct"], p.get("reason"), bool(p.get("armed") or p.get("trail_act")))
print("sim done", round(time.time() - t0), "s", flush=True)
b0 = res[(1, 1)]
rec = {i: s for i, s in trades}
ok = sum(1 for i in b0 if abs(b0[i][0] - rec[i]["net_pct"]) < 0.02); print("baseline reproduces recorded net (+-0.02): %d of %d" % (ok, len(b0)))
def report(name, ids):
    ids = [i for i in ids if i in b0]; n = len(ids)
    print("\n=== %s n=%d | recorded net sum %+.2f | replayed baseline sum %+.2f" % (name, n, sum(rec[i]["net_pct"] for i in ids), sum(b0[i][0] for i in ids)))
    for v in VAR:
        r = res[v]; ii = [i for i in ids if i in r]
        d = [r[i][0] - b0[i][0] for i in ii]
        sm = sum(r[i][0] for i in ii); mean = sum(d) / max(len(d), 1)
        sd = S.pstdev(d) if len(d) > 1 else 0; se = sd / math.sqrt(len(d)) if d else 0
        tp_hit = sum(1 for i in ii if r[i][1] == "target"); arm = sum(1 for i in ii if r[i][2]); win = sum(1 for i in ii if r[i][0] > 0)
        up = sum(1 for x in d if x > 0.005); dn = sum(1 for x in d if x < -0.005)
        print("tp x%.2f be x%.2f | sum %+7.2f | vs base %+6.2f (per trade %+.3f, se %.3f, t %+.1f) | tp %2d armed %3d win %3d | better %2d worse %2d" % (v[0], v[1], sm, sm - sum(b0[i][0] for i in ii), mean, se, (mean / se if se else 0), tp_hit, arm, win, up, dn))
report("line 4 1h/4h", [i for i, s in trades if i in l4 and s.get("tf") in ("1h", "4h")])
report("tf 1h/4h", [i for i, s in trades if i in b0 and s.get("tf") in ("1h", "4h")]); report("tf 1h only", [i for i, s in trades if i in b0 and s.get("tf") == "1h"]); report("tf 4h only", [i for i, s in trades if i in b0 and s.get("tf") == "4h"]); report("tf 15m (reference)", [i for i, s in trades if i in b0 and s.get("tf") == "15m"])
print("DONE")
