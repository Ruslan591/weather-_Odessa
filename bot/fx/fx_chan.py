# -*- coding: utf-8 -*-
"""fx_chan.py -- сервис chan-orders-fx: цикл chan_orders на форексе (как «chan_orders.py loop», но с подменой рынка из fx_boot)."""
import time, json, os
import fx_boot, fx_sched
mod = fx_boot.boot()
_pr, _ev = mod.propose, mod.eval_events
mod.propose = lambda *a, **k: [] if fx_sched.rollover(True) else _pr(*a, **k)       # перед ролловером новых заявок нет
mod.eval_events = lambda *a, **k: [] if fx_sched.rollover(True) else _ev(*a, **k)
if __name__ == "__main__":
    mod.log("fx: старт, пар %d, счёт %s" % (len(mod.PAIRS0), mod.D)); _last = [0.0]
    while True:
        try:
            mode = fx_sched.close_mode()
            if mode:      # перед ролловером / ранним закрытием: снимаем бумажные заявки и закрываем позиции ("all" - все, "profit" - плюсовые)
                with mod.pos.lock():
                    _o = mod.load_orders(); _w = [x for x in _o if x.get("status") == "pending"]
                    for x in _w: x.update(status="cancelled", reason="перед перерывом рынка", t_end=int(time.time() * 1000))
                    if _w: mod.save_orders(_o); mod.log("перед перерывом: снято заявок %d" % len(_w))
                for _p in json.load(open(os.environ.get("POS_DIR", "/opt/trading-bot/positions_fx") + "/positions.json")):
                    if _p.get("status") != "open": continue
                    _sd = 1 if _p["side"] == "long" else -1; _px = mod.pos.price(_p["sym"])
                    if mode == "profit" and _sd * (_px / _p["entry"] - 1) * 100 - mod.pos.fees(_p) - mod.pos.SLIP <= 0: continue
                    mod.log("перед перерывом (%s): закрываю #%s %s: %s" % (mode, _p["id"], _p["sym"], mod.pos.api_action({"action": "close", "id": _p["id"]}) and "ok"))
        except Exception as e: mod.log("flatten error: %s" % e)
        _c0 = time.time()
        try: mod.cycle()
        except Exception as e: mod.log("cycle error: %s" % e)
        _dt = time.time() - _c0
        if _dt > 15 or time.time() - mod._tm_log[0] > 600: mod._tm_log[0] = time.time(); mod.log("cycle %.1fs %s open=%s" % (_dt, json.dumps(mod._TM), fx_boot.market.is_open()))
        time.sleep(5)
