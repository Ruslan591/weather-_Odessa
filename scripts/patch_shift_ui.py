# patch_shift_ui: добавляет в shadow_ledger.compute линии g0 (1h/4h база) и g1 (1h/4h сдвиг) и подписи в index.html. Бэкап и откат.
import sys, os, shutil, time, subprocess, hashlib
POS = "/opt/trading-bot/positions/"; LIVE = "/opt/trading-bot/live/"
LED = POS + "shadow_ledger.py"; IDX = LIVE + "index.html"; TS = time.strftime("%Y%m%d_%H%M%S")
EXP_LED = "fa3b51db9dce56e83f543d5fcd22b9cf"
def md5(p): return hashlib.md5(open(p, "rb").read()).hexdigest()
if md5(LED) != EXP_LED and "--force" not in sys.argv: print("LEDGER_DIVERGED", md5(LED)); sys.exit(1)
L = open(LED, encoding="utf-8").read(); I = open(IDX, encoding="utf-8").read()
def rep(s, a, b, name):
    if s.count(a) != 1: print("ANCHOR_FAIL", name, s.count(a)); sys.exit(1)
    return s.replace(a, b)
if "g0" in L and "shadow_shift" in L: print("ALREADY"); sys.exit(0)
# 1) подпись кэша учитывает файл сдвига
L = rep(L, 'os.path.getmtime(scp) if os.path.exists(scp) else 0)', 'os.path.getmtime(scp) if os.path.exists(scp) else 0, os.path.getmtime(os.path.join(jd, "shadow_shift.json")) if os.path.exists(os.path.join(jd, "shadow_shift.json")) else 0)', "mt")
# 2) линии g0 и g1
a = '    lines += [x[1] for x in lims]\n    TR = {"f": (F, False, None), "n": (N, False, None)}\n    for m, ln in lims: TR[ln["k"]] = (N, one_sym, m)\n'
b = '''    lines += [x[1] for x in lims]
    TR = {"f": (F, False, None), "n": (N, False, None)}
    for m, ln in lims: TR[ln["k"]] = (N, one_sym, m)
    try:        # группа 1h/4h со сдвигом цели и БУ: те же сделки, что в линии ④, у g1 результат из повтора по 1m свечам (shadow_shift.py)
        shd = _load(os.path.join(jd, "shadow_shift.json"), {}) or {}; shc = _load(os.path.join(pos_dir, "shadow_shift.json"), {}) or {}
        if shd.get("rows") is not None and shc.get("on", True):
            srows = shd["rows"]; stf = set(shc.get("tfs") or ["1h", "4h"]); G0 = []; G1 = []
            for key, r_ in allr.items():
                if r_.get("tf") not in stf: continue
                s_ = srows.get(key)
                if s_ is None and key not in live: continue          # закрытая сделка, повтор ещё не посчитан или записи нет: в группу не берём, чтобы линии были сравнимы
                G0.append(r_)
                if s_ and not s_.get("skip"): G1.append(dict(r_, t_out=int(s_["t_out"]), net_pct=float(s_["net_pct"]), r=s_.get("r")))
                elif s_ is None or s_.get("skip") is None: G1.append(dict(r_, t_out=None, net_pct=None, r=None) if (s_ is None) else r_)
                else: G1.append(r_)
            gms = 2
            for gk, gn, GG in (("g0", "1h/4h: база (как ④)", G0), ("g1", "1h/4h: цель x%s, БУ x%s" % (shc.get("tp_f", 0.9), shc.get("be_f", 0.8)), G1)):
                lines.append(dict(k=gk, name=gn, **_simulate(GG, start, stake, lev, slot_eq, min_slots, one_sym, gms, grow, rcap))); TR[gk] = (GG, one_sym, gms)
    except Exception: pass
'''
L = rep(L, a, b, "lines")
# 3) панель: номера, подписи, цвета
I = rep(I, "NUM={f:'①',n:'②',l3:'③',l2:'④',l1:'⑤'}", "NUM={f:'①',n:'②',l3:'③',l2:'④',l1:'⑤',g0:'⑥',g1:'⑦'}", "NUM")
I = rep(I, "n:['Без фильтра входа','все сигналы, вход по цене сигнала, без правил отбора']}", "n:['Без фильтра входа','все сигналы, вход по цене сигнала, без правил отбора'],g0:['1h/4h: база','те же правила, что у ④ (1 на монету, не больше 2 в сторону), только 1h и 4h; цель и БУ обычные'],g1:['1h/4h: цель и БУ ближе','те же сделки, что в ⑥, но цель на доле пути до обычной цели, точка БУ на доле пути до обычной точки БУ (доли в названии линии), стоп тот же; считается повтором по 1m свечам']}", "TT")
I = rep(I, "l1:'#ff8a4c'}", "l1:'#ff8a4c',g0:'#9aa5b1',g1:'#00d1c1'}", "BCOL")
bk = []
for p in (LED, IDX): shutil.copy2(p, p + ".bak_" + TS); bk.append(p + ".bak_" + TS)
open(LED, "w", encoding="utf-8").write(L); open(IDX, "w", encoding="utf-8").write(I)
st = os.stat(bk[0]); os.chown(LED, st.st_uid, st.st_gid); st = os.stat(bk[1]); os.chown(IDX, st.st_uid, st.st_gid)
def undo():
    for p, b_ in zip((LED, IDX), bk): shutil.copy2(b_, p)
r = subprocess.run(["/opt/trading-bot/venv/bin/python", "-m", "py_compile", LED], capture_output=True, text=True)
if r.returncode: print("COMPILE_FAIL", r.stderr[-300:]); undo(); sys.exit(1)
t = subprocess.run(["runuser", "-u", "tbot", "--", "/opt/trading-bot/venv/bin/python", "-c", "import sys; sys.path.insert(0, '/opt/trading-bot/positions'); import shadow_ledger as S; o = S.compute('/opt/trading-bot/positions_regr'); print([(l['k'], l['taken'], l['closed'], l['open'], l['pnl'], l['r']) for l in o['lines']])"], capture_output=True, text=True)
print("TEST", t.stdout[-900:], t.stderr[-300:])
if t.returncode or "g1" not in t.stdout: print("TEST_FAIL (g0/g1 appear only after the first worker pass; rolling back is NOT done if only g1 is missing)")
if t.returncode: undo(); sys.exit(1)
subprocess.run(["systemctl", "restart", "live-web"]); time.sleep(6)
print("live-web", subprocess.run(["systemctl", "is-active", "live-web"], capture_output=True, text=True).stdout.strip(), "BACKUP", TS)
