# -*- coding: utf-8 -*-
"""Страница SK Binance 30m (порт 18130, только localhost, доступ через туннель).
GET /            страница (index.html)
GET /api/state   карточка (skc_card.json), сделки (skc_trades.json), цены открытых и ждущих монет
GET /api/candles свечи Binance: sym, iv, lim, end
Только чтение: ничего не пишет, ордеров не ставит."""
import asyncio, json, os, re, time
from aiohttp import web, ClientSession, ClientTimeout

HERE = os.path.dirname(os.path.abspath(__file__))
D = os.environ.get("SKC_DIR", os.path.join(HERE, "data"))
PORT = int(os.environ.get("SKC_PORT", "18130"))
KL = "https://data-api.binance.vision/api/v3/klines"
TK = "https://data-api.binance.vision/api/v3/ticker/price"
IVS = {"1m", "5m", "15m", "30m", "1h", "4h", "1d"}
_PX = {"t": 0.0, "m": {}, "key": ""}


def jl(name):
    try:
        with open(os.path.join(D, name), encoding="utf-8") as f: return json.load(f)
    except Exception: return None


async def prices(sess, syms):
    key = ",".join(sorted(syms)); now = time.time()
    if not syms: return {}
    if _PX["key"] == key and now - _PX["t"] < 4: return _PX["m"]
    try:
        async with sess.get(TK, params={"symbols": json.dumps(sorted(syms), separators=(",", ":"))}) as r: rows = await r.json()
        m = {x["symbol"]: float(x["price"]) for x in rows}
        _PX.update(t=now, m=m, key=key); return m
    except Exception: return _PX["m"] if _PX["key"] == key else {}


async def state(req):
    tr = jl("skc_trades.json") or {}; card = jl("skc_card.json"); items = tr.get("items") or []
    syms = {x["sym"] + "USDT" for x in items if x.get("status") in ("open", "gate")}
    for o in ((card or {}).get("open_list") or []): syms.add(str(o.get("sym")) + "USDT")
    px = await prices(req.app["sess"], syms)
    return web.json_response({"items": items, "card": card, "px": px, "srv": int(time.time() * 1000), "eng": tr.get("t", 0)}, headers={"Cache-Control": "no-store"})


async def candles(req):
    q = req.query; sym = q.get("sym", ""); iv = q.get("iv", "30m")
    if not re.fullmatch(r"[A-Z0-9]{2,15}USDT", sym) or iv not in IVS: return web.json_response({"err": 1})
    try:
        pr = {"symbol": sym, "interval": iv, "limit": max(50, min(1000, int(q.get("lim") or 300)))}
        if q.get("end"): pr["endTime"] = int(q["end"])
        async with req.app["sess"].get(KL, params=pr) as r: rows = await r.json()
        c = [[int(x[0]), float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5])] for x in rows]
        return web.json_response({"c": c, "srv": int(time.time() * 1000)}, headers={"Cache-Control": "no-store"})
    except Exception as e:
        print("candles", sym, repr(e)[:100], flush=True); return web.json_response({"err": 1})


async def index(req):
    with open(os.path.join(HERE, "index.html"), encoding="utf-8") as f: body = f.read()
    return web.Response(text=body, content_type="text/html", headers={"Cache-Control": "no-store"})


async def on_start(app): app["sess"] = ClientSession(timeout=ClientTimeout(total=15))
async def on_stop(app): await app["sess"].close()


def make_app():
    app = web.Application(); app.router.add_get("/", index); app.router.add_get("/live", index); app.router.add_get("/live/", index); app.router.add_get("/api/state", state); app.router.add_get("/api/candles", candles)
    app.on_startup.append(on_start); app.on_cleanup.append(on_stop); return app


if __name__ == "__main__":
    web.run_app(make_app(), host="127.0.0.1", port=PORT, print=lambda *_: None)
