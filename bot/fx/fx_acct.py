# -*- coding: utf-8 -*-
"""fx_acct.py -- сервис acct-api-fx: микро-API счёта форекса (GET/POST /api/claude) поверх acct_api.py с подменой рынка."""
import os
import fx_boot
fx_boot.boot()
import acct_api, pos
pos.kl = fx_boot.market.kl      # acct_api подменил kl на быстрый Binance-клиент: возвращаем рынок форекса
from aiohttp import web
if __name__ == "__main__":
    web.run_app(acct_api.app, host="127.0.0.1", port=int(os.environ.get("ACCT_PORT", "18122")), print=None)
