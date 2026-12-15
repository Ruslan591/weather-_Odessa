# -*- coding: utf-8 -*-
"""fx_exec.py -- исполнитель: повторяет сигналы бумажного счёта «Форекс» на демо-счёте R StocksTrader (минимальный объём, лимитные ордера со стопом и целью).
БУМАГА ГЛАВНАЯ: исполнитель только читает orders.json и positions.json бумажного счёта и зеркалит их; в бумажный учёт он ничего не пишет.
Режимы: FX_EXEC_MODE=dry (по умолчанию: читает API, пишет в лог что сделал бы) или live (шлёт ордера). Рубильник: файл exec_off в каталоге счёта останавливает любые записи в API.
Защиты: работает только со счётом, имя которого начинается с FX_ACC (92233851) и type=demo; не больше FX_EXEC_MAX (3) ордеров+позиций одновременно; объём = min_volume инструмента;
ордер на брокера уходит только в формате form-urlencoded (JSON даёт 400 с пустым телом, но ордер всё равно проходит); после любой ошибки POST сначала сверяем список ордеров и усыновляем найденный, слепых повторов нет.
Состояние: exec_state.json (связь бумажный ордер -> ордер/сделка брокера, журнал сверки exec_ledger.json). Токен в логи не попадает."""
import json, os, sys, time, urllib.error, urllib.parse, urllib.request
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
        try:
            orders_p = jload(os.path.join(D, "orders.json"), []); pos_p = jload(os.path.join(D, "positions.json"), [])
            st1, ro = api.call("GET", "/api/v1/accounts/%s/orders" % acc); st2, rd = api.call("GET", "/api/v1/accounts/%s/deals" % acc); st3, ra = api.call("GET", "/api/v1/accounts/%s" % acc)
            if st1 != 200 or st2 != 200: log("API чтение %s/%s: пропуск цикла" % (st1, st2)); time.sleep(10); continue
            R_ord = {o["id"]: o for o in ro.get("data") or []}; R_deal = {x["id"]: x for x in rd.get("data") or []}; free = ((ra.get("data") or {}).get("margin") or {}).get("free_margin", 0) if st3 == 200 else 0
            n_real = sum(1 for m in M.values() if m.get("state") in ("pending", "open"))
            for o in orders_p:                                                    # 1. новые бумажные ордера -> лимитные ордера брокера
                k = str(o["id"]); m = M.get(k)
                if o.get("status") == "pending" and not m:
                    if n_real >= MAXN or free < 2.6: continue
                    t = o["sym"].replace("USDT", ""); sp = inst(t); side = "buy" if o["side"] == "long" else "sell"
                    form = {"ticker": t, "side": side, "type": "limit", "volume": int(sp["vol"]), "price": rnd(o["price"], sp["tick"]), "stop_loss": rnd(o["stop"], sp["tick"]), "take_profit": rnd(o["tp"], sp["tick"]), "expiration": int(o["expire_t"] / 1000)}
                    if not live_ok(): log("DRY: поставил бы %s" % json.dumps(form)); M[k] = {"state": "dry", "t": time.time()}; continue
                    M[k] = {"state": "placing", "t": time.time(), "form": form}; jsave(ST, S)
                    stp, r = api.call("POST", "/api/v1/accounts/%s/orders" % acc, form); rid = ((r.get("data") or {}).get("order_id")) if isinstance(r, dict) else None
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
            jsave(ST, S); jsave(LED, led[-500:])
        except Exception as e: log("ошибка цикла: %s" % str(e)[:200])
        time.sleep(5)


if __name__ == "__main__": main()
