# -*- coding: utf-8 -*-
"""sk_exec.py: зеркало виртуальных SK-позиций 15m..4h на отдельные демо-счета R StocksTrader (по счёту на ТФ).
Источник: positions_fx/sk_state.json (sk_engine). Заявка pend -> лимит у брокера (объём min 1000, с поправкой FIXQ: сдвиг/рынок),
стоп/цель брокера копируют виртуальные (БУ/трейлинг), закрытие виртуальной позиции закрывает и реальную.
Состояние: sk_exec_state.json, сверка: sk_exec_ledger.json, для страницы: sk_exec_view.json. Пауза: файл positions_fx/sk_exec_off."""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fx_exec as F
import fx_sched
D = F.D; ST = os.path.join(D, "sk_exec_state.json"); LED = os.path.join(D, "sk_exec_ledger.json"); VIEW = os.path.join(D, "sk_exec_view.json"); SKS = os.path.join(D, "sk_state.json")
ACCS = {"4h": "92234295"}
DRAIN = {"30m": "92234292", "1h": "92234293"}      # cards removed 26.12: close what sk opened, once
TFMS = {"15m": 900000, "30m": 1800000, "1h": 3600000, "2h": 7200000, "4h": 14400000}
MAXN = int(os.environ.get("SK_EXEC_MAX", "4")); VOL = 1000


def log(m): print(time.strftime("%m-%d %H:%M:%S", time.gmtime()), "[sk_exec]", m, flush=True)
def live_ok(): return not os.path.exists(os.path.join(D, "sk_exec_off"))
def tick(t): return 0.001 if t.endswith("JPY") else 0.00001


def drain(call, S, M):
    """Cancel/close only the orders and deals recorded for a removed timeframe; then the account is never touched again."""
    for tf, acc in DRAIN.items():
        if tf in S.setdefault("drained", []) or time.time() - S.get("drain_t_" + tf, 0) < 300: continue
        S["drain_t_" + tf] = time.time()
        live = [m for m in M.get(tf, {}).values() if m.get("state") in ("pending", "open")]
        left = []
        for kind, key in (("orders", "real_order"), ("deals", "real_deal")):
            st, r = call("GET", "/api/v1/accounts/%s/%s" % (acc, kind))
            if st != 200 or not isinstance(r, dict): break
            mine = {m.get(key) for m in live} - {None}
            left += [(kind, x["id"]) for x in r.get("data") or [] if x["id"] in mine and x.get("status") not in ("closed", "canceled", "trade")]
        else:
            for kind, x in left: log("drain %s %s %s -> %s" % (tf, kind, x, call("DELETE", "/api/v1/accounts/%s/%s/%s" % (acc, kind, x))[0]))
            if not left: S["drained"].append(tf); log("drain %s: %s свободен" % (tf, acc))


def main():
    api = F.Api(); S = F.jload(ST, {"map": {}}); M = S["map"]; led = F.jload(LED, [])
    def call(*a):
        time.sleep(0.5); return api.call(*a)
    def quote(acc, t):
        st, q = call("GET", "/api/v1/accounts/%s/instruments/%s/quote" % (acc, t)); q = (q.get("data") if isinstance(q, dict) else None) or {}
        try: return float(q["bid_price"]), float(q["ask_price"])
        except Exception: return 0.0, 0.0
    def place(acc, tf, p):
        t = p["sym"]; side = "buy" if p["dir"] > 0 else "sell"; tk = tick(t); rnd = F.rnd
        form = {"ticker": t, "side": side, "type": "limit", "volume": VOL, "price": rnd(p["entry"], tk), "stop_loss": rnd(p["stop"], tk), "take_profit": rnd(p["tp"], tk), "expiration": int((p["t_sig"] + 4 * TFMS[tf]) / 1000)}
        if form["expiration"] < time.time() + 30: return {"state": "failed", "t": time.time(), "form": form, "err": "late"}
        bid, ask = quote(acc, t); act = None
        if bid and ask:
            pip = 0.01 if t.endswith("JPY") else 0.0001; md = 0.5 * pip + tk; px = form["price"]; sl = form["stop_loss"]; tpx = form["take_profit"]
            if side == "sell":
                if px <= bid: act = "mkt" if (sl - bid >= 2 * pip and bid - tpx >= 2 * pip) else "skip"
                elif px - bid < md: form["price"] = rnd(bid + md, tk); act = "shift"
            else:
                if px >= ask: act = "mkt" if (ask - sl >= 2 * pip and tpx - ask >= 2 * pip) else "skip"
                elif ask - px < md: form["price"] = rnd(ask - md, tk); act = "shift"
            if act: log("QUOTE-FIX %s %s %s %s bid %s ask %s plan %s -> %s %s" % (tf, p["id"], t, side, bid, ask, px, act, form["price"]))
        if act == "skip": return {"state": "failed", "t": time.time(), "form": form, "err": "skip: market past stop or target"}
        if act == "mkt": form["type"] = "market"
        post = {k: v for k, v in form.items() if not (form["type"] == "market" and k in ("price", "expiration"))}
        stp, r = call("POST", "/api/v1/accounts/%s/orders" % acc, post); rid = ((r.get("data") or {}).get("order_id")) if isinstance(r, dict) else None
        m = {"state": "pending" if rid else "failed", "real_order": rid, "t": time.time(), "form": form, "err": None if rid else "%s %s" % (stp, str(r)[:140]), "sent_stop": form["stop_loss"], "sent_tp": form["take_profit"]}
        log("%s #%s %s %s -> брокер %s %s" % (tf, p["id"], t, side, rid, "" if rid else "ОШИБКА " + m["err"])); return m
    def hist(acc, m):
        hf = int(m.get("t_open", time.time()) - 600); st, r = call("GET", "/api/v1/accounts/%s/deals?history_from=%d&history_to=%d&limit=500" % (acc, hf, int(time.time()) + 60))
        if st == 200 and isinstance(r, dict):
            for x in r.get("data") or []:
                if x["id"] == m.get("real_deal"): return x
        return None
    while True:
        if fx_sched.closed_by_schedule(): time.sleep(60); continue    # WK1226: rynok zakryt - k brokeru ne obrashchaemsya
        try:
            if live_ok(): drain(call, S, M)
            SK = F.jload(SKS, {}); view = {}
            for tf, acc in ACCS.items():
                T = (SK.get("tfs") or {}).get(tf)
                if not T: continue
                st1, ro = call("GET", "/api/v1/accounts/%s/orders" % acc); st2, rd = call("GET", "/api/v1/accounts/%s/deals" % acc); st3, ra = call("GET", "/api/v1/accounts/%s" % acc)
                mg = ((ra.get("data") or {}).get("margin") or {}) if st3 == 200 and isinstance(ra, dict) else {}
                MT = M.setdefault(tf, {})
                if st1 != 200 or st2 != 200:
                    log("%s API чтение %s/%s: пропуск" % (tf, st1, st2)); view[tf] = {"acc": acc, "err": 1, "bal": mg.get("balance"), "eq": mg.get("equity")}; continue
                R_ord = {o["id"]: o for o in ro.get("data") or []}; R_deal = {x["id"]: x for x in rd.get("data") or []}; free = mg.get("free_margin") or 0
                pend = {str(p["id"]): p for p in T["pend"]}; opn = {str(p["id"]): p for p in T["open"]}; cls = {str(x["id"]): x for x in T["closed"][-300:]}
                n_real = sum(1 for m in MT.values() if m.get("state") in ("pending", "open"))
                mode = fx_sched.close_mode()
                if mode and live_ok(): F.close_before_break(call, acc, R_ord, R_deal, mode, S.setdefault("brk", {}), log)
                if live_ok():
                    for k, p in pend.items():                                              # 1. новые виртуальные заявки -> брокеру
                        if k in MT or n_real >= MAXN or free < 3.0 or fx_sched.rollover(True): continue
                        MT[k] = place(acc, tf, p)
                        if MT[k]["state"] == "pending": n_real += 1
                    known = {mm.get("real_deal") for mm in MT.values() if mm.get("real_deal")}
                    for k, m in list(MT.items()):                                          # 2. сопровождение
                        if m["state"] == "pending":
                            if m["real_order"] in R_ord:
                                if k not in pend and k not in opn:
                                    stp, _ = call("DELETE", "/api/v1/accounts/%s/orders/%s" % (acc, m["real_order"])); m["state"] = "canceled"; log("%s #%s: виртуальная заявка снята, отмена у брокера: %s" % (tf, k, stp))
                                continue
                            cand = [x for x in R_deal.values() if x.get("ticker") == m["form"]["ticker"] and x.get("status") == "open" and x["id"] not in known]
                            if cand: m["state"] = "open"; m["real_deal"] = cand[0]["id"]; m["t_open"] = time.time(); known.add(cand[0]["id"]); log("%s #%s: позиция брокера %s по %s (виртуальная %s)" % (tf, k, m["real_deal"], cand[0].get("open_price"), (opn.get(k) or {}).get("fp")))
                            elif time.time() - m["t"] > 25: m["state"] = "expired"
                        elif m["state"] == "open":
                            rd_ = R_deal.get(m["real_deal"])
                            if rd_ is None: rd_ = hist(acc, m)
                            if rd_ is None:
                                if time.time() - m.get("t_open", 0) > 900: m["state"] = "lost"
                                continue
                            if rd_.get("status") == "closed":
                                v = cls.get(k) or {}
                                led.append({"tf": tf, "id": int(k), "sym": m["form"]["ticker"], "dir": 1 if m["form"]["side"] == "buy" else -1, "v_in": v.get("entry"), "v_out": v.get("exit"), "v_pnl": v.get("pnl"), "v_why": v.get("why"), "r_in": rd_.get("open_price"), "r_out": rd_.get("close_price"), "r_pnl": rd_.get("profit"), "t": int(time.time())})
                                m["state"] = "closed"; log("%s сверка #%s: виртуально %s -> %s ($%s), брокер %s -> %s ($%s)" % (tf, k, v.get("entry"), v.get("exit"), v.get("pnl"), rd_.get("open_price"), rd_.get("close_price"), rd_.get("profit"))); continue
                            p = opn.get(k); tk = tick(m["form"]["ticker"])
                            if p is not None:
                                ns = F.rnd(p["stop"], tk)
                                if abs(ns - m["sent_stop"]) >= tk:
                                    stp, _ = call("PUT", "/api/v1/accounts/%s/deals/%s" % (acc, m["real_deal"]), {"stop_loss": ns, "take_profit": m["sent_tp"]}); log("%s #%s: стоп брокера -> %s: %s" % (tf, k, ns, stp))
                                    if stp == 200: m["sent_stop"] = ns
                            elif time.time() - m.get("del_t", 0) <= 300: pass    # WK1226: povtor zakrytiya ne chashche raza v 5 min
                            elif k in cls:
                                m["del_t"] = time.time(); stp, _ = call("DELETE", "/api/v1/accounts/%s/deals/%s" % (acc, m["real_deal"])); log("%s #%s: виртуальная закрыта (%s), закрытие у брокера: %s" % (tf, k, cls[k].get("why"), stp))
                            elif k not in pend:
                                m["del_t"] = time.time(); stp, _ = call("DELETE", "/api/v1/accounts/%s/deals/%s" % (acc, m["real_deal"])); log("%s #%s: виртуальная позиция исчезла без закрытия, закрытие у брокера: %s" % (tf, k, stp))
                my = [x for x in led if x.get("tf") == tf]
                view[tf] = {"acc": acc, "bal": mg.get("balance"), "eq": mg.get("equity"), "free": mg.get("free_margin"), "np": sum(1 for m in MT.values() if m.get("state") == "pending"), "no": sum(1 for m in MT.values() if m.get("state") == "open"),
                            "nc": len(my), "pnl": round(sum(float(x.get("r_pnl") or 0) for x in my), 3), "nf": sum(1 for m in MT.values() if m.get("state") == "failed")}
            F.jsave(ST, S); F.jsave(LED, led[-2000:]); F.jsave(VIEW, view)
        except Exception as e: log("ошибка цикла: %s" % str(e)[:200])
        time.sleep(5)


if __name__ == "__main__": main()
