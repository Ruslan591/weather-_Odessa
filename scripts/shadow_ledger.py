"""Виртуальный баланс теней (только чтение shadow.json, подсчёт теней не трогает).

Две линии стартуют с одного значения (эквити счёта на момент запуска, shadow_bal.json: t0, start):
  f - «с фильтрами»: тени, которые вошли (A, статус closed/open);
  n - «без фильтра»: все сигналы A: вошедшие по их результату, отфильтрованные по холостому результату cf (вход сразу по цене сигнала).
Правила как у счёта: ставка stake (нотионал), плечо lev, маржа stake/lev на сделку,
слотов max(min_slots, int(баланс // slot_eq)), свободная маржа не меньше маржи сделки.
Результат сделки: stake * net_pct / 100 (net_pct уже с комиссиями, как pos.py).
Линии l<N> (shadow_bal.json: one_per_sym, max_side=[3,2,1]): сделки «без фильтра» с правилами «не больше одной позиции на монету» и «не больше N в одну сторону».
Линия full: стартовый баланс need, при котором не пропущена ни одна сделка, и итог при нём; open_list: открытые сделки (для живого баланса на странице).
Закрытые сделки копятся в shadow_bal_trades.json (не теряются при чистке shadow.json); файл лежит в /opt/trading-bot/live/data (папка tbot внутри единственного пути записи live-web), иначе в pos_dir.
Фильтр обеих линий (shadow_bal.json: skip_tf, skip_regime; по умолчанию ["5m"] и ["flat"]): сделки с таким таймфреймом или режимом
на момент сигнала (x.rg.regime) в баланс не берутся. Пустые списки отключают фильтр. Решение 2026-11-25 по разбору сливов (shadow_notes №20).
"""
import json, math, os, time, urllib.request

_CACHE = {"mt": None, "out": None}


def _load(p, dflt=None):
    try:
        with open(p, encoding="utf-8") as f: return json.load(f)
    except Exception: return dflt


def _save(p, o):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(o, f, ensure_ascii=False)
    os.replace(tmp, p)


_FIL = {"ts": 0.0, "m": {}}


def _filters(jd):
    """Фильтры USDT-M перпетуалов Binance [шаг, мин. количество, мин. нотионал] из кэша jd/fapi_filters.json, обновление раз в сутки; при сбое остаётся старый кэш (повтор через час)."""
    now = time.time()
    if _FIL["m"] and now - _FIL["ts"] < 86400: return _FIL["m"]
    p = os.path.join(jd, "fapi_filters.json"); c = _load(p, {}) or {}
    if c.get("m") and now - c.get("ts", 0) < 86400:
        _FIL["m"], _FIL["ts"] = c["m"], c["ts"]; return _FIL["m"]
    try:
        d = json.load(urllib.request.urlopen("https://fapi.binance.com/fapi/v1/exchangeInfo", timeout=12)); m = {}
        for s_ in d["symbols"]:
            if s_.get("quoteAsset") != "USDT" or s_.get("contractType") != "PERPETUAL" or s_.get("status") != "TRADING": continue
            f = {x["filterType"]: x for x in s_["filters"]}
            m[s_["symbol"]] = [float(f["LOT_SIZE"]["stepSize"]), float(f["LOT_SIZE"]["minQty"]), float(f.get("MIN_NOTIONAL", {}).get("notional", 5))]
        if m:
            _FIL["m"], _FIL["ts"] = m, now
            try: _save(p, {"ts": now, "m": m})
            except Exception: pass
            return m
    except Exception: pass
    if c.get("m"): _FIL["m"], _FIL["ts"] = c["m"], now - 82800
    return _FIL["m"]


def min_notional(sym, price, F, buf=1.1):
    """Минимальный нотионал позиции в $ для монеты по правилам биржи (шаг количества, мин. количество, мин. нотионал) с запасом buf; None, если монеты нет среди перпетуалов."""
    s_ = str(sym or "").upper(); s_ = s_ if s_.endswith("USDT") else s_ + "USDT"; mult = 1.0
    if s_ not in F and ("1000" + s_) in F: s_ = "1000" + s_; mult = 1000.0
    f = F.get(s_)
    if not f or not price: return None
    step, minq, minn = f; pr = float(price) * mult
    q = math.ceil(max(minq, minn * buf / pr) / step - 1e-9) * step
    while q * pr < minn * buf: q += step
    return round(q * pr, 4)


def n0_for(sym, price, buf=1.1):
    """Для live-web: минимальный нотионал монеты по уже загруженному кэшу фильтров (без сети)."""
    try: return min_notional(sym, price, _FIL["m"], buf)
    except Exception: return None


def skip_pred(cfg, scfg):
    """Какие сигналы не идут в баланс: те же правила, что фильтры бота (shadow_cfg.json: block_flat_tfs, block_break_tfs) + skip_tf/skip_regime из shadow_bal.json."""
    skip_tf = set(cfg.get("skip_tf", ["5m"])); skip_rg = set(cfg.get("skip_regime", []))
    ft = set(cfg.get("skip_flat_tfs", (scfg or {}).get("block_flat_tfs", ["15m", "1h"]))); bt = set(cfg.get("skip_break_tfs", (scfg or {}).get("block_break_tfs", ["15m", "4h"])))
    def f(tf, rg, kind): return tf in skip_tf or (rg is not None and rg in skip_rg) or (rg == "flat" and tf in ft) or (kind == "break" and tf in bt)
    return f, (skip_tf, skip_rg, ft, bt)


def _tpe(x, src):
    """Цель позиции по движку выхода (exit_cfg.levels: настройки счёта, персональный xo, ручная цель), % от входа; None если посчитать нельзя."""
    try:
        import exit_cfg as _EC
        pp = dict(src); pp.setdefault("side", x.get("side")); pp.setdefault("entry", src.get("entry"))
        tp = _EC.levels(pp).get("tp"); e = float(pp["entry"])
        return round(abs(float(tp) - e) / e * 100, 4) if tp else None
    except Exception: return None


def _simulate(trades, start, stake, lev, slot_eq, min_slots, one_sym=False, max_side=None, grow=False, rcap=None):
    """trades: [{t_in, t_out|None, net_pct|None, n0?}] -> итог одной линии. Нотионал сделки: n0 (минимум биржи для монеты) или stake; при grow растёт пропорционально балансу (bal/start, не меньше 1)."""
    bal = float(start); opn = []; nn = {}; risks = []; taken = skipped = wins = maxc = skip_rule = 0; rsum = 0.0; ids = []; tl = []
    for tr in sorted(trades, key=lambda x: x["t_in"]):
        ex = sorted([o for o in opn if o["t_out"] is not None and o["t_out"] <= tr["t_in"]], key=lambda o: o["t_out"])
        for o in ex:
            bal += nn[id(o)] * o["net_pct"] / 100.0; wins += 1 if o["net_pct"] > 0 else 0; rsum += o.get("r") or 0.0; opn.remove(o)
        slots = max(min_slots, int(bal // slot_eq))
        if (one_sym and any(o.get("sym") == tr.get("sym") for o in opn)) or (max_side and sum(1 for o in opn if o.get("side") == tr.get("side")) >= max_side):
            skipped += 1; skip_rule += 1; continue        # правила: одна позиция на монету, не больше max_side в одну сторону
        n0 = tr.get("n0") or stake; n = n0 * (max(1.0, bal / start) if grow and start > 0 else 1.0)
        if rcap and tr.get("n0") and tr.get("rp"): n = max(n0, min(n, rcap * bal / (tr["rp"] + 0.12)))      # потолок роста: потеря по стопу с комиссиями не больше rcap % баланса; ниже минимума биржи не опускаемся
        used = sum(nn[id(o)] for o in opn) / lev
        if len(opn) < slots and bal - used >= n / lev:
            rk = n * ((tr.get("rp") or 0) + 0.12) / bal; risks.append(rk)
            opn.append(tr); nn[id(tr)] = n; taken += 1; maxc = max(maxc, len(opn)); ids.append(tr.get("id")); tl.append([tr.get("id"), tr.get("sn"), tr.get("sym"), (tr.get("side") or "?")[0], tr.get("tf"), tr.get("kind"), tr.get("k"), tr.get("t_in"), tr.get("t_out"), tr.get("net_pct"), tr.get("r"), round(n, 3), round(rk, 3), tr.get("rp"), tr.get("tpe")])  # TPP_V1: [13] стоп % от входа, [14] цель движка % от входа (exit_cfg.levels)
        else: skipped += 1
    for o in sorted([o for o in opn if o["t_out"] is not None], key=lambda o: o["t_out"]):
        bal += nn[id(o)] * o["net_pct"] / 100.0; wins += 1 if o["net_pct"] > 0 else 0; rsum += o.get("r") or 0.0; opn.remove(o)
    closed = taken - len(opn)
    return {"bal": round(bal, 3), "pnl": round(bal - start, 3), "taken": taken, "closed": closed, "wins": wins, "open": len(opn),
            "skipped": skipped, "skip_rule": skip_rule, "skip_slots": skipped - skip_rule, "maxc": maxc, "slots": max(min_slots, int(bal // slot_eq)),
            "r": round(rsum, 3), "risk_avg": round(sum(risks) / len(risks), 3) if risks else None, "risk_max": round(max(risks), 3) if risks else None, "risk_over": sum(1 for x in risks if rcap and x > rcap * 1.0001) if risks else 0, "ids": ids, "tl": tl, "open_list": [{"sym": o.get("sym"), "side": o.get("side"), "entry": o.get("entry"), "rp": o.get("rp"), "n": round(nn[id(o)], 3)} for o in opn]}


def _full(trades, start, stake, lev, slot_eq, min_slots, one_sym=False, max_side=None, grow=False, rcap=None):
    """Какой стартовый баланс нужен, чтобы ни одна сделка линии не была пропущена (слоты и маржа), и что вышло бы при нём."""
    def run(s0): return _simulate(trades, s0, stake, lev, slot_eq, min_slots, one_sym, max_side, grow, rcap)
    lo = float(start); r = run(lo)
    if r["skip_slots"] == 0: need = lo
    else:
        hi = lo * 2.0; rh = run(hi)
        while rh["skip_slots"] and hi < 1e6: hi *= 2.0; rh = run(hi)
        for _ in range(45):
            mid = (lo + hi) / 2.0; rm = run(mid)
            if rm["skip_slots"] == 0: hi, rh = mid, rm
            else: lo = mid
        need = hi; r = rh
    need = round(need + 0.0005, 3); r = run(need)
    r["need"] = need; r.pop("ids", None); r.pop("tl", None)
    return r


def compute(pos_dir):
    cfgp = os.path.join(pos_dir, "shadow_bal.json"); shp = os.path.join(pos_dir, "shadow.json"); jd = os.environ.get("LEDGER_JOURNAL_DIR", "/opt/trading-bot/live/data")   # live-web пишет только в /opt/trading-bot/live (ProtectSystem=strict), сам каталог root, поэтому data/ у tbot
    trp = os.path.join(jd if os.access(jd, os.W_OK) else pos_dir, "shadow_bal_trades.json")
    cfg = _load(cfgp); scfg = _load(os.path.join(pos_dir, "shadow_cfg.json"), {}) or {}
    if not cfg or not cfg.get("on", True): return None
    scp = os.path.join(pos_dir, "shadow_cfg.json")
    try: mt = (os.path.getmtime(shp), os.path.getmtime(cfgp), os.path.getmtime(scp) if os.path.exists(scp) else 0, os.path.getmtime(os.path.join(jd, "shadow_shift.json")) if os.path.exists(os.path.join(jd, "shadow_shift.json")) else 0)
    except Exception: mt = None
    if mt is not None and _CACHE["mt"] == mt and _CACHE["out"] is not None: return _CACHE["out"]
    t0 = int(cfg["t0"]); start = float(cfg["start"]); stake = float(cfg.get("stake", 6.0)); lev = float(cfg.get("lev", 5))
    slot_eq = float(cfg.get("slot_eq", 2.0)); min_slots = int(cfg.get("min_slots", 3))
    mode = cfg.get("stake_mode", "fixed"); grow = bool(cfg.get("grow", False)); rcap = float(cfg["risk_cap_pct"]) if cfg.get("risk_cap_pct") else None; buf = float(cfg.get("min_buf", 1.1)); FM = _filters(jd if os.access(jd, os.W_OK) else pos_dir) if mode == "min" else {}
    items = (_load(shp, {}) or {}).get("items") or []
    saved = _load(trp, {}) or {}
    cur = {}; live = {}
    for x in items:
        if x.get("var") not in ("A", None): continue
        st = x.get("status"); p = x.get("p") or {}; cf = x.get("cf") or {}
        if p.get("legacy"): continue
        iid = str(x.get("id"))
        if st in ("closed", "open") and p.get("t_in"):
            src, k = p, "in"
        elif st == "filtered" and cf.get("t_in") and not x.get("knife"):      # KNIFE_V1: отфильтрованные «ножом на линии» не входят ни в один баланс
            src, k = cf, "cf"
        else: continue
        if src["t_in"] < t0: continue
        done = src.get("status") == "closed" and src.get("t_out") and src.get("net_pct") is not None
        rec = {"id": iid, "sn": x.get("sn"), "sym": x.get("sym"), "side": x.get("side"), "tf": x.get("tf"), "k": k, "t_in": int(src["t_in"]),
               "t_out": int(src["t_out"]) if done else None, "net_pct": float(src["net_pct"]) if done else None, "r": src.get("r_mult") if done else None,
               "rg": (x.get("rg") or {}).get("regime"), "entry": src.get("entry"), "rp": src.get("R_pct"), "tpe": _tpe(x, src), "kind": x.get("kind"), "n0": min_notional(x.get("sym"), src.get("entry"), FM, buf) if FM else None}
        key = iid + k
        if done: cur[key] = rec
        else: live[key] = rec
    changed = False
    for key, rec in cur.items():
        if saved.get(key) != rec: saved[key] = rec; changed = True
    if changed:
        try: _save(trp, saved)
        except Exception: pass
    allr = dict(live); allr.update(saved)          # закрытые из журнала, незакрытые из shadow.json
    if FM:
        for r_ in allr.values():
            if not r_.get("n0"): r_["n0"] = min_notional(r_.get("sym"), r_.get("entry"), FM, buf)     # записи журнала до перехода на минимальные ставки
    for key in list(allr):                           # запись, ушедшая из shadow.json и не закрытая, не учитывается
        if key not in saved and key not in live: allr.pop(key)
    for key in list(allr):                           # старт баланса t0: более ранние сделки журнала не считаются (остаются в файле)
        if (allr[key].get("t_in") or 0) < t0: allr.pop(key)
    PRE5 = [r for r in allr.values() if r.get("tf") == "5m"]      # 5m: свой раздел, в общий баланс не входит
    pred, (skip_tf, skip_rg, flat_tfs, brk_tfs) = skip_pred(cfg, scfg)
    for key in list(allr):                           # правила отбора баланса (как у фильтров бота) для всех линий
        r = allr[key]
        if pred(r.get("tf"), r.get("rg"), r.get("kind")): allr.pop(key)
    skip_syms = {str(x).upper().replace("USDT", "") for x in (cfg.get("skip_syms") or [])}
    for key in list(allr):                           # монеты-исключения (решение пользователя): не торгуются ни в одной линии
        if str(allr[key].get("sym") or "").upper().replace("USDT", "") in skip_syms: allr.pop(key)
    test_tfs = set(str(x) for x in (cfg.get("test_tfs") or []))      # тестовые таймфреймы: свой раздел, в общий баланс не входят
    TST = [r for r in allr.values() if r.get("tf") in test_tfs]
    for key in list(allr):
        if allr[key].get("tf") in test_tfs: allr.pop(key)
    F = [r for r in allr.values() if r["k"] == "in"]; N = list(allr.values())
    lines = [dict(k="f", name="с фильтрами", **_simulate(F, start, stake, lev, slot_eq, min_slots, False, None, grow, rcap)),
             dict(k="n", name="без фильтра", **_simulate(N, start, stake, lev, slot_eq, min_slots, False, None, grow, rcap))]
    one_sym = bool(cfg.get("one_per_sym", True)); sides = cfg.get("max_side", [3, 2, 1]); sides = sides if isinstance(sides, list) else [sides]
    lims = [(int(m), dict(k="l%d" % int(m), name="лимиты: 1 на монету, не больше %d в сторону" % int(m), **_simulate(N, start, stake, lev, slot_eq, min_slots, one_sym, int(m), grow, rcap))) for m in sides if m]
    lines += [x[1] for x in lims]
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
                lines.append(dict(k=gk, name=gn, num=("⑥" if gk == "g0" else "⑦"), col=("#9aa5b1" if gk == "g0" else "#00d1c1"), title=("1h/4h: база" if gk == "g0" else "1h/4h: цель и БУ ближе"), desc=("те же правила, что у ④ (1 на монету, не больше 2 в сторону), только 1h и 4h; цель и БУ обычные" if gk == "g0" else "те же сделки, что в ⑥; цель на доле пути до обычной цели, точка БУ на доле пути до обычной точки БУ (доли в названии: " + gn + "); стоп тот же; повтор по 1m свечам"), **_simulate(GG, start, stake, lev, slot_eq, min_slots, one_sym, gms, grow, rcap))); TR[gk] = (GG, one_sym, gms)
    except Exception: pass
    try:        # раздел баланса на каждый таймфрейм из shadow_cfg.tfs (после отбора баланса, правила как у ④: 1 на монету, не больше 2 в сторону)
        order = ["5m", "15m", "30m", "1h", "2h", "4h", "6h", "12h", "1d"]; tl_ = [str(x) for x in (scfg.get("tfs") or [])]
        ctf = [t for t in order if t in tl_ and (t not in skip_tf or t == "5m")] + [t for t in tl_ if t not in order and t not in skip_tf]
        nums = "⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"; cols = ["#4cc9f0", "#f72585", "#b8f2e6", "#ffd166", "#06d6a0", "#ef476f", "#8338ec", "#fb8500", "#90be6d", "#577590"]
        for i_, tf_ in enumerate(ctf[:len(nums)]):
            GT = ([r_ for r_ in PRE5 if str(r_.get("sym") or "").upper().replace("USDT", "") not in skip_syms and not (r_.get("kind") == "break" and "5m" in brk_tfs)] if tf_ == "5m" else [r_ for r_ in (N + TST) if r_.get("tf") == tf_])
            ex_ = []
            if tf_ in flat_tfs: ex_.append("без flat")
            if tf_ in brk_tfs: ex_.append("без пробоев")
            if tf_ in test_tfs: ex_.append("тестовый: в общий баланс ①-⑦ не входит")
            if tf_ == "5m": ex_.append("в общий баланс ①-⑦ не входит")
            lines.append(dict(k="t_" + tf_, num=nums[i_], col=cols[i_ % len(cols)], title="Таймфрейм " + tf_, desc="только сделки " + tf_ + (" (" + ", ".join(ex_) + ")" if ex_ else "") + "; правила как у ④: 1 на монету, не больше 2 в сторону", name="таймфрейм " + tf_, **_simulate(GT, start, stake, lev, slot_eq, min_slots, one_sym, 2, grow, rcap))); TR["t_" + tf_] = (GT, one_sym, 2)
    except Exception: pass
    for ln in lines:
        T, osy, ms = TR[ln["k"]]
        if ln.get("skip_slots"):
            try: ln["full"] = _full(T, start, stake, lev, slot_eq, min_slots, osy, ms, grow, rcap)
            except Exception: pass
    out = {"t0": t0, "start": start, "stake": stake, "lev": lev, "slot_eq": slot_eq, "min_slots": min_slots, "mode": mode, "grow": grow, "min_buf": buf, "risk_cap": rcap, "skip_syms": sorted(skip_syms), "lines": lines, "skip_tf": sorted(skip_tf), "skip_regime": sorted(skip_rg), "skip_flat_tfs": sorted(flat_tfs), "skip_break_tfs": sorted(brk_tfs), "now": int(time.time() * 1000)}
    out["now"] = 0   # не меняем подпись без изменения данных
    _CACHE["mt"] = mt; _CACHE["out"] = out
    return out
