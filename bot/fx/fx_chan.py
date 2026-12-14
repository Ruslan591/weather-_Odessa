# -*- coding: utf-8 -*-
"""fx_chan.py -- сервис chan-orders-fx: цикл chan_orders на форексе (как «chan_orders.py loop», но с подменой рынка из fx_boot)."""
import time, json
import fx_boot
mod = fx_boot.boot()
if __name__ == "__main__":
    mod.log("fx: старт, пар %d, счёт %s" % (len(mod.PAIRS0), mod.D)); _last = [0.0]
    while True:
        _c0 = time.time()
        try: mod.cycle()
        except Exception as e: mod.log("cycle error: %s" % e)
        _dt = time.time() - _c0
        if _dt > 15 or time.time() - mod._tm_log[0] > 600: mod._tm_log[0] = time.time(); mod.log("cycle %.1fs %s open=%s" % (_dt, json.dumps(mod._TM), fx_boot.market.is_open()))
        time.sleep(5)
