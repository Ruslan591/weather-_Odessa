# -*- coding: utf-8 -*-
"""fx_chan.py -- сервис chan-orders-fx: цикл chan_orders на форексе (как «chan_orders.py loop», но с подменой рынка из fx_boot)."""
import time, json, os
import fx_boot, fx_sched
mod = fx_boot.boot()
if __name__ == "__main__":
    mod.log("fx: старт, пар %d, счёт %s" % (len(mod.PAIRS0), mod.D)); _last = [0.0]
    while True:
        try:
            if fx_sched.flatten_window():      # перед выходными: бумажные позиции в плюсе (после комиссии и проскальзывания) закрываем как кнопкой «закрыть»
                for _p in json.load(open(os.environ.get("POS_DIR", "/opt/trading-bot/positions_fx") + "/positions.json")):
                    if _p.get("status") != "open": continue
                    _sd = 1 if _p["side"] == "long" else -1; _px = mod.pos.price(_p["sym"])
                    if _sd * (_px / _p["entry"] - 1) * 100 - mod.pos.fees(_p) - mod.pos.SLIP > 0: mod.log("выходные: закрываю #%s %s в плюсе: %s" % (_p["id"], _p["sym"], mod.pos.api_action({"action": "close", "id": _p["id"]}) and "ok"))
        except Exception as e: mod.log("flatten error: %s" % e)
        _c0 = time.time()
        try: mod.cycle()
        except Exception as e: mod.log("cycle error: %s" % e)
        _dt = time.time() - _c0
        if _dt > 15 or time.time() - mod._tm_log[0] > 600: mod._tm_log[0] = time.time(); mod.log("cycle %.1fs %s open=%s" % (_dt, json.dumps(mod._TM), fx_boot.market.is_open()))
        time.sleep(5)
