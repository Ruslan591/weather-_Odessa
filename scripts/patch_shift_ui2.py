# patch_shift_ui2: (1) карточки баланса сами несут номер/название/описание/цвет (L.num, L.title, L.desc, L.col) - подписаны всегда;
# (2) раздел баланса на каждый таймфрейм из shadow_cfg.tfs (t_<tf>, правила как у ④); (3) на графике закрытой тени показываем БУ и лок (be_px, lock_px).
import sys, os, shutil, time, subprocess
POS = "/opt/trading-bot/positions/"; LIVE = "/opt/trading-bot/live/"
LED = POS + "shadow_ledger.py"; IDX = LIVE + "index.html"; LW = LIVE + "live_web.py"; TS = time.strftime("%Y%m%d_%H%M%S")
L = open(LED, encoding="utf-8").read(); I = open(IDX, encoding="utf-8").read(); W = open(LW, encoding="utf-8").read()
def rep(s, a, b, name):
    if s.count(a) != 1: print("ANCHOR_FAIL", name, s.count(a)); sys.exit(1)
    return s.replace(a, b)
if "t_\" + tf_" in L: print("ALREADY"); sys.exit(0)
L = rep(L, 'lines.append(dict(k=gk, name=gn, **_simulate(', 'lines.append(dict(k=gk, name=gn, num=("⑥" if gk == "g0" else "⑦"), col=("#9aa5b1" if gk == "g0" else "#00d1c1"), title=("1h/4h: база" if gk == "g0" else "1h/4h: цель и БУ ближе"), desc=("те же правила, что у ④ (1 на монету, не больше 2 в сторону), только 1h и 4h; цель и БУ обычные" if gk == "g0" else "те же сделки, что в ⑥; цель на доле пути до обычной цели, точка БУ на доле пути до обычной точки БУ (доли в названии: " + gn + "); стоп тот же; повтор по 1m свечам"), **_simulate(', "g-meta")
blk = '''    try:        # раздел баланса на каждый таймфрейм из shadow_cfg.tfs (после отбора баланса, правила как у ④: 1 на монету, не больше 2 в сторону)
        order = ["5m", "15m", "30m", "1h", "2h", "4h", "6h", "12h", "1d"]; tl_ = [str(x) for x in (scfg.get("tfs") or [])]
        ctf = [t for t in order if t in tl_ and t not in skip_tf] + [t for t in tl_ if t not in order and t not in skip_tf]
        nums = "⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"; cols = ["#4cc9f0", "#f72585", "#b8f2e6", "#ffd166", "#06d6a0", "#ef476f", "#8338ec", "#fb8500", "#90be6d", "#577590"]
        for i_, tf_ in enumerate(ctf[:len(nums)]):
            GT = [r_ for r_ in N if r_.get("tf") == tf_]
            ex_ = []
            if tf_ in flat_tfs: ex_.append("без flat")
            if tf_ in brk_tfs: ex_.append("без пробоев")
            lines.append(dict(k="t_" + tf_, num=nums[i_], col=cols[i_ % len(cols)], title="Таймфрейм " + tf_, desc="только сделки " + tf_ + (" (" + ", ".join(ex_) + ")" if ex_ else "") + "; правила как у ④: 1 на монету, не больше 2 в сторону", name="таймфрейм " + tf_, **_simulate(GT, start, stake, lev, slot_eq, min_slots, one_sym, 2, grow, rcap))); TR["t_" + tf_] = (GT, one_sym, 2)
    except Exception: pass
'''
L = rep(L, '    for ln in lines:\n        T, osy, ms = TR[ln["k"]]', blk + '    for ln in lines:\n        T, osy, ms = TR[ln["k"]]', "tf-sections")
I = rep(I, "const tt=TT[L.k]||[", "const tt=L.title?[L.title,L.desc||'']:TT[L.k]||[", "tt")
I = rep(I, "(NUM[L.k]||'')+' '+tt[0]", "(L.num||NUM[L.k]||'')+' '+tt[0]", "num")
I = rep(I, "(COL[L.k]||'#8b94a7')", "(COL[L.k]||L.col||'#8b94a7')", "col")
I = rep(I, "be:lv_?p.be:undefined,lock:lv_?p.lock:undefined", "be:p.be,lock:p.lock", "chart-be")
W = rep(W, "# SHLIVE_V1: живой стоп тени для графика\n", "# SHLIVE_V1: живой стоп тени для графика\n        if cl and done: r[\"be\"] = cl.get(\"be_px\"); r[\"lock\"] = cl.get(\"lock_px\")      # БУ и лок закрытой тени тоже на графике\n", "lw-be")
bk = []
for p in (LED, IDX, LW): shutil.copy2(p, p + ".bak_" + TS); bk.append(p + ".bak_" + TS)
for p, s, b in ((LED, L, bk[0]), (IDX, I, bk[1]), (LW, W, bk[2])):
    st = os.stat(b); open(p, "w", encoding="utf-8").write(s); os.chown(p, st.st_uid, st.st_gid)
def undo():
    for p, b_ in zip((LED, IDX, LW), bk): shutil.copy2(b_, p)
for f in (LED, LW):
    r = subprocess.run(["/opt/trading-bot/venv/bin/python", "-m", "py_compile", f], capture_output=True, text=True)
    if r.returncode: print("COMPILE_FAIL", f, r.stderr[-300:]); undo(); sys.exit(1)
t = subprocess.run(["runuser", "-u", "tbot", "--", "/opt/trading-bot/venv/bin/python", "-c", "import sys; sys.path.insert(0, '/opt/trading-bot/positions'); import shadow_ledger as S; o = S.compute('/opt/trading-bot/positions_regr'); print([(l['k'], l.get('num'), l['taken'], l['closed'], l['pnl']) for l in o['lines']])"], capture_output=True, text=True)
print("TEST", t.stdout[-1200:], t.stderr[-300:])
if t.returncode: undo(); sys.exit(1)
subprocess.run(["systemctl", "restart", "live-web"]); time.sleep(6)
print("live-web", subprocess.run(["systemctl", "is-active", "live-web"], capture_output=True, text=True).stdout.strip(), "BACKUP", TS)
