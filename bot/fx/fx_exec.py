# -*- coding: utf-8 -*-
"""fx_exec.py -- исполнитель: повторяет сигналы бумажного счёта «Форекс» на демо-счёте R StocksTrader (минимальный объём, лимитные ордера со стопом и целью).
БУМАГА ГЛАВНАЯ: исполнитель только читает orders.json и positions.json бумажного счёта и зеркалит их; в бумажный учёт он ничего не пишет.
Режимы: FX_EXEC_MODE=dry (по умолчанию: читает API, пишет в лог что сделал бы) или live (шлёт ордера). Рубильник: файл exec_off в каталоге счёта останавливает любые записи в API.
Защиты: работает только со счётом, имя которого начинается с FX_ACC (92233851) и type=demo; не больше FX_EXEC_MAX (3) ордеров+позиций одновременно; объём = min_volume инструмента;
ордер на брокера уходит только в формате form-urlencoded (JSON даёт 400 с пустым телом, но ордер всё равно проходит); после любой ошибки POST сначала сверяем список ордеров и усыновляем найденный, слепых повторов нет.
Состояние: exec_state.json (связь бумажный ордер -> ордер/сделка брокера, журнал сверки exec_ledger.json). Токен в логи не попадает."""
import json, os, sys, time, urllib.error, urllib.parse, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import fx_sched
HERE = os.path.dirname(os.path.abspath(__file__)); E = os.environ.get
D = E("POS_DIR", "/opt/trading-bot/positions_fx"); TOKF = E("FX_TOKEN_FILE", os.path.join(HERE, "rst_token.txt")); ACC = E("FX_ACC", "92233851")
MODE = E("FX_EXEC_MODE", "dry"); MAXN = int(E("FX_EXEC_MAX", "3")); CLOSE_BY_PAPER = E("FX_CLOSE_BY_PAPER", "0") == "1"; COPY_PAPER = E("FX_COPY_PAPER_STOP", "0") == "1"; BASE = "https://api.stockstrader.com"; ST = os.path.join(D, "exec_state.json"); LED = os.path.join(D, "exec_ledger.json")


def log(m): print(time.strftime("%m-%d %H:%M:%S", time.gmtime()), "[%s]" % MODE, m, flush=True)


class Api:
    def __init__(s): s.tok = open(TOKF).read().strip()
    def call(s, method, path, form=None):
        data = urllib.parse.urlencode(form).encode() if form is not None else None
        h = {"Authorization": "Bearer " + s.tok, "Accept": "application/json", "User-Agent": "Mozilla/5.0"}
        if data is not None: h["Content-Type"] = "application/x-www-form-urlencoded"
        try:
            with urllib.request.urlopen(urllib.request.Request(BASE + path, data=data, method=method, headers=h), timeout=25) as r: return r.status, json.loads(r.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e: return e.code, e.read().decode("utf-8", "replace")[:300]
        except Exception as e: return 0, str(e)[:200]


def jload(p, default):
    try: return json.load(open(p))
    except Exception: return default


def jsave(p, d):
    tmp = p + ".tmp"; json.dump(d, open(tmp, "w"), indent=1); os.replace(tmp, p)


def rnd(x, tick): return round(round(x / tick) * tick, 8)


def close_before_break(call, acc, R_ord, R_deal, mode, marks, log):
    """Перед ролловером/ранним закрытием: снять все заявки счёта; закрыть все сделки ("all") или плюсовые по котировке брокера ("profit")."""
    def due(k):
        if time.time() - marks.get(k, 0) < 60: return False
        marks[k] = time.time(); return True
    for oid in list(R_ord):
        if due(oid): st, _ = call("DELETE", "/api/v1/accounts/%s/orders/%s" % (acc, oid)); log("перед перерывом: снята заявка %s: %s" % (oid, st))
    for did, x in list(R_deal.items()):
        if x.get("status") != "open" or not due(did): continue
        if mode == "profit":
            st, q = call("GET", "/api/v1/accounts/%s/instruments/%s/quote" % (acc, x["ticker"])); q = (q.get("data") if isinstance(q, dict) else None) or {}
            if st != 200 or not q.get("bid_price") or not q.get("ask_price"): continue
            sd = 1 if x.get("side") == "buy" else -1; px = float(q["bid_price"] if sd > 0 else q["ask_price"])
            if sd * (px - float(x["open_price"])) <= 0: continue
        st, _ = call("DELETE", "/api/v1/accounts/%s/deals/%s" % (acc, did)); log("перед перерывом (%s): сделка %s %s, закрытие: %s" % (mode, did, x.get("ticker"), st))


def main():
    api = Api(); st, d = api.call("GET", "/api/v1/accounts"); A = [a for a in (d.get("data") if isinstance(d, dict) else []) or [] if a.get("name", "").startswith(ACC) and a.get("type") == "demo"]
    if not A: log("демо-счёт %s не найден: выход" % ACC); sys.exit(1)
    acc = A[0]["id"]; spec = {}; S = jload(ST, {"map": {}}); M = S["map"]; led = jload(LED, [])
    log("старт: счёт найден (демо), режим %s" % MODE)
    def inst(t):
        if t not in spec:
            st, r = api.call("GET", "/api/v1/accounts/%s/instruments/%s" % (acc, t)); x = (r.get("data") if isinstance(r, dict) else None) or {}
            spec[t] = {"tick": float(x.get("min_tick") or (0.001 if t.endswith("JPY") else 0.00001)), "vol": float(x.get("min_volume") or 1000)}
        return spec[t]
    def live_ok(): return MODE == "live" and not os.path.exists(os.path.join(D, "exec_off"))
    def own_manage(p, m, rd_, sp):
        """Стоп брокера ведётся по ценам брокера (БУ с замком в R, трейл по ATR от экстремума), независимо от бумаги."""
        if rd_.get("status") != "open" or not live_ok(): return
        b = m.setdefault("b", {}); entry = float(rd_["open_price"]); side = 1 if rd_.get("side") == "buy" else -1
        if "R" not in b:
            s0 = float(m["form"]["stop_loss"]); b.update(R=abs(entry - s0), stop=float(m.get("sent_stop", s0)), armed=False, ext=None, tq=0)
        if b["R"] <= 0 or time.time() - b.get("tq", 0) < 5: return
        b["tq"] = time.time()
        cfg = jload(os.path.join(D, "exit_cfg.json"), {}); be = cfg.get("be") or {}; tr = cfg.get("trail") or {}
        be_r = float(be.get("val", 1.0)) if be.get("trig") == "r" else float(p.get("be_r", 1.0))
        lock_r = float(be.get("lock_val", 0.0)) if be.get("lock_unit") == "r" else 0.0
        dist = float(p.get("trail_dist") or 0) if tr.get("on") else 0.0
        stq, q = api.call("GET", "/api/v1/accounts/%s/instruments/%s/quote" % (acc, rd_["ticker"])); q = (q.get("data") if isinstance(q, dict) else None) or {}
        if stq != 200 or not q.get("ask_price") or not q.get("bid_price"): return
        px = float(q["bid_price"]) if side > 0 else float(q["ask_price"]); R = b["R"]           # цена закрытия: лонг по bid, шорт по ask
        b["ext"] = px if b["ext"] is None else (max(b["ext"], px) if side > 0 else min(b["ext"], px))
        if not b["armed"] and be.get("on") and side * (px - entry) >= be_r * R:
            b["armed"] = True; log("БУ брокера %s: цена %s достигла %s R от входа %s" % (m["real_deal"], px, be_r, entry))
        if not b["armed"]: return
        cand = [b["stop"], entry + side * lock_r * R]
        if dist > 0: cand.append(b["ext"] - side * dist)
        ns = rnd(max(cand) if side > 0 else min(cand), sp["tick"])
        if (side > 0 and ns >= px - sp["tick"]) or (side < 0 and ns <= px + sp["tick"]): return        # стоп уже за рынком: не трогаем
        if abs(ns - b["stop"]) < sp["tick"]: return
        stp, _ = api.call("PUT", "/api/v1/accounts/%s/deals/%s" % (acc, m["real_deal"]), {"stop_loss": ns, "take_profit": rnd(float(m["sent_tp"]), sp["tick"])})
        log("стоп брокера %s -> %s (цена %s, R %s): %s" % (m["real_deal"], ns, px, round(R, 6), stp))
        if stp == 200: b["stop"] = m["sent_stop"] = ns

    while True:
        if fx_sched.closed_by_schedule(): time.sleep(60); continue    # WK1226: rynok zakryt - k brokeru ne obrashchaemsya
        try:
            orders_p = jload(os.path.join(D, "orders.json"), []); pos_p = jload(os.path.join(D, "positions.json"), [])
            st1, ro = api.call("GET", "/api/v1/accounts/%s/orders" % acc); st2, rd = api.call("GET", "/api/v1/accounts/%s/deals" % acc); st3, ra = api.call("GET", "/api/v1/accounts/%s" % acc)
            if st1 != 200 or st2 != 200: log("API чтение %s/%s: пропуск цикла" % (st1, st2)); time.sleep(10); continue
            R_ord = {o["id"]: o for o in ro.get("data") or []}; R_deal = {x["id"]: x for x in rd.get("data") or []}; free = ((ra.get("data") or {}).get("margin") or {}).get("free_margin", 0) if st3 == 200 else 0
            OST = {str(o_.get("id")): o_.get("status") for o_ in orders_p}
            P_ids = {str(p.get("order_id")) for p in pos_p}                      # FIX1216: zavisshie pending (ordera net u brokera, bumagi net) ne dolzhny zanimat slot
            for k_, m_ in M.items():
                if m_.get("state") != "pending": continue
                if m_.get("real_order") in R_ord: m_.pop("miss_t", None); continue
                m_.setdefault("miss_t", time.time())
                if time.time() - m_["miss_t"] > 60 and k_ not in P_ids and OST.get(k_) != "pending": m_["state"] = "gone"; log("FIX: pending %s -> gone (net ordera i bumazhnoj pozicii)" % k_)
            mode_ = fx_sched.close_mode()
            if mode_ and live_ok(): close_before_break(api.call, acc, R_ord, R_deal, mode_, S.setdefault("brk", {}), log)
            n_real = sum(1 for m in M.values() if m.get("state") in ("pending", "open"))
            for o in orders_p:                                                    # 1. новые бумажные ордера -> лимитные ордера брокера
                k = str(o["id"]); m = M.get(k)
                if o.get("status") == "pending" and not m:
                    if n_real >= MAXN or free < 2.6 or fx_sched.rollover(True): continue
                    t = o["sym"].replace("USDT", ""); sp = inst(t); side = "buy" if o["side"] == "long" else "sell"
                    form = {"ticker": t, "side": side, "type": "limit", "volume": int(sp["vol"]), "price": rnd(o["price"], sp["tick"]), "stop_loss": rnd(o["stop"], sp["tick"]), "take_profit": rnd(o["tp"], sp["tick"]), "expiration": int(o["expire_t"] / 1000)}
                    try:
                        _sq = api.call("GET", "/api/v1/accounts/%s/instruments/%s/quote" % (acc, t))[1]; _q = (_sq.get("data") if isinstance(_sq, dict) else None) or {}
                        _bid, _ask = float(_q.get("bid_price") or 0), float(_q.get("ask_price") or 0)
                    except Exception: _bid = _ask = 0.0
                    if _bid and _ask and live_ok():                                  # FIXQ1218: лимит на рынке/вплотную: сдвиг на мин. дистанцию или рынок (если не хуже плана)
                        _pip = 0.01 if t.endswith("JPY") else 0.0001; _md = 0.5 * _pip + sp["tick"]; _px = form["price"]; _sl = form["stop_loss"]; _tpx = form["take_profit"]; _act = None
                        if side == "sell":
                            if _px <= _bid: _act = "mkt" if (_sl - _bid >= 2 * _pip and _bid - _tpx >= 2 * _pip) else "skip"
                            elif _px - _bid < _md: form["price"] = rnd(_bid + _md, sp["tick"]); _act = "shift"
                        else:
                            if _px >= _ask: _act = "mkt" if (_ask - _sl >= 2 * _pip and _tpx - _ask >= 2 * _pip) else "skip"
                            elif _ask - _px < _md: form["price"] = rnd(_ask - _md, sp["tick"]); _act = "shift"
                        if _act: log("QUOTE-FIX %s %s %s bid %s ask %s plan %s -> %s %s" % (k, t, side, _bid, _ask, _px, _act, form["price"]))
                        if _act == "skip": M[k] = {"state": "failed", "t": time.time(), "form": form, "err": "skip: market past stop or target"}; continue
                        if _act == "mkt": form["type"] = "market"
                    if not live_ok(): log("DRY: поставил бы %s" % json.dumps(form)); M[k] = {"state": "dry", "t": time.time()}; continue
                    M[k] = {"state": "placing", "t": time.time(), "form": form}; jsave(ST, S)
                    stp, r = api.call("POST", "/api/v1/accounts/%s/orders" % acc, {kk: vv for kk, vv in form.items() if not (form.get("type") == "market" and kk in ("price", "expiration"))}); rid = ((r.get("data") or {}).get("order_id")) if isinstance(r, dict) else None
                    if stp != 200 or not rid:                                      # ошибка: ордер мог пройти (так было с JSON); ищем среди активных
                        time.sleep(2); _, ro2 = api.call("GET", "/api/v1/accounts/%s/orders" % acc)
                        for x in (ro2.get("data") or []) if isinstance(ro2, dict) else []:
                            if x.get("ticker") == t and x.get("side") == side and abs(float(x.get("price", 0)) - form["price"]) < sp["tick"] / 2: rid = x["id"]; break
                    M[k] = {"state": "pending" if rid else "failed", "real_order": rid, "t": time.time(), "form": form, "err": None if rid else "%s %s" % (stp, str(r)[:120])}; n_real += 1 if rid else 0
                    log("ордер %s -> брокер %s %s" % (k, rid, "" if rid else "ОШИБКА " + M[k]["err"]))
                elif m and m.get("state") == "pending" and o.get("status") in ("cancelled", "expired") and m.get("real_order") in R_ord:   # 2. бумага отменила - отменяем и у брокера
                    if live_ok(): stp, _ = api.call("DELETE", "/api/v1/accounts/%s/orders/%s" % (acc, m["real_order"])); log("отмена ордера брокера %s: %s" % (m["real_order"], stp))
                    m["state"] = "canceled"
            for p in pos_p:                                                        # 3. позиции: связь, подтяжка стопа/цели, закрытие
                m = M.get(str(p.get("order_id")))
                if not m or m.get("state") in ("dry", "failed", "canceled", "closed"): continue
                if m["state"] == "pending" and m.get("real_order") not in R_ord:    # ордер брокера исчез: сработал или истёк
                    t = p["sym"].replace("USDT", ""); cand = [x for x in R_deal.values() if x.get("ticker") == t and x.get("status") == "open" and x["id"] not in {mm.get("real_deal") for mm in M.values()}]
                    if cand: m["state"] = "open"; m["real_deal"] = cand[0]["id"]; m["sent_stop"] = m["form"]["stop_loss"]; m["sent_tp"] = m["form"]["take_profit"]; log("позиция брокера %s открыта по %s (бумага %s)" % (m["real_deal"], cand[0].get("open_price"), round(p["entry"], 5)))
                    elif time.time() - m["t"] > 20: m["state"] = "expired"
                    continue
                rd_ = R_deal.get(m.get("real_deal"))
                if m["state"] == "open" and rd_ is not None:
                    sp = inst(rd_["ticker"])
                    try: own_manage(p, m, rd_, sp)
                    except Exception as e: log("ошибка own_manage: %s" % str(e)[:160])
                    if COPY_PAPER and p.get("status") == "open":
                        ns, nt = rnd(p["stop"], sp["tick"]), rnd(p["tp"], sp["tick"])
                        if rd_.get("status") == "open" and (abs(ns - m["sent_stop"]) >= sp["tick"] or abs(nt - m["sent_tp"]) >= sp["tick"]) and live_ok():
                            stp, _ = api.call("PUT", "/api/v1/accounts/%s/deals/%s" % (acc, m["real_deal"]), {"stop_loss": ns, "take_profit": nt}); log("стоп/цель брокера %s -> %s / %s: %s" % (m["real_deal"], ns, nt, stp))
                            if stp == 200: m["sent_stop"], m["sent_tp"] = ns, nt
                    elif CLOSE_BY_PAPER and rd_.get("status") == "open" and live_ok():                  # бумага закрыла, брокер ещё держит: закрываем по рынку
                        stp, _ = api.call("DELETE", "/api/v1/accounts/%s/deals/%s" % (acc, m["real_deal"])); log("закрытие сделки брокера %s по бумаге: %s" % (m["real_deal"], stp))
                    if rd_.get("status") == "closed" and p.get("status") != "open":
                        led.append({"paper_id": p["id"], "sym": p["sym"], "side": p["side"], "paper_in": p["entry"], "paper_out": p.get("exit"), "paper_pnl": p.get("pnl_usd"), "real_in": rd_.get("open_price"), "real_out": rd_.get("close_price"), "real_pnl": rd_.get("profit"), "reason": p.get("reason"), "t": int(time.time())})
                        m["state"] = "closed"; log("сверка #%s: бумага %s -> %s ($%s), брокер %s -> %s ($%s)" % (p["id"], round(p["entry"], 5), p.get("exit"), p.get("pnl_usd"), rd_.get("open_price"), rd_.get("close_price"), rd_.get("profit")))
            if time.time() - S.get("orph_t", 0) > 60 and live_ok():                  # FIX1216: sdelki brokera bez bumazhnoj pary (bumaga ne voshla, brokera zadelo) -> v ledger
                S["orph_t"] = time.time(); hf = max(1797326000, int(time.time()) - 3 * 86400)
                sth, rh = api.call("GET", "/api/v1/accounts/%s/deals?history_from=%d&history_to=%d&limit=500" % (acc, hf, int(time.time()) + 60))
                if sth == 200 and isinstance(rh, dict):
                    known = {mm.get("real_deal") for mm in M.values() if mm.get("real_deal")}; orph = S.setdefault("orph", [])
                    for x in sorted(rh.get("data") or [], key=lambda z: z.get("close_time") or 0):
                        if x["id"] in known or x["id"] in orph or x.get("status") in ("open", "closing"): continue
                        led.append({"paper_id": None, "sym": x["ticker"] + "USDT", "side": "long" if x.get("side") == "buy" else "short", "paper_in": None, "paper_out": None, "paper_pnl": None, "real_in": x.get("open_price"), "real_out": x.get("close_price"), "real_pnl": x.get("profit"), "reason": "broker_only", "t": int(x.get("close_time") or time.time()), "deal": x["id"], "dur_s": int((x.get("close_time") or 0) - (x.get("open_time") or 0))})
                        orph.append(x["id"]); log("broker_only %s %s %s -> %s pnl %s" % (x["id"], x["ticker"], x.get("open_price"), x.get("close_price"), x.get("profit")))
            jsave(ST, S); jsave(LED, led[-500:])
        except Exception as e: log("ошибка цикла: %s" % str(e)[:200])
        time.sleep(5)


if __name__ == "__main__": main()
