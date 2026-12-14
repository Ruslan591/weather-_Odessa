# -*- coding: utf-8 -*-
"""fx_live.py -- страница форекса (копия live_web.py, порты 18120 чтение / 18121 управление, только localhost, доступ через туннель SSH).
Подмена: цены и свечи Binance -> market.py (Yahoo); шапка «BTC» показывает EURUSD; теневой баланс (shadow_ledger) выключен."""
import asyncio, json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); FXD = os.environ.get("FX_DIR", "/opt/trading-bot/fx")
sys.path.insert(0, FXD); sys.path.insert(0, HERE)
os.environ.setdefault("POS_DIR", "/opt/trading-bot/positions_fx")
import market
sys.modules["shadow_ledger"] = None      # теневой баланс крипты не нужен (import в live_web упадёт и SL станет None)
import live_web as W
W.SL = None


def _ser(rows): return [[int(r[0]), r[1], r[2], r[3], r[4], r[5]] for r in rows]


class _Resp:
    def __init__(s, d): s.d = d
    async def json(s, *a, **k): return s.d


class _Ctx:
    def __init__(s, coro): s.c = coro
    async def __aenter__(s): return _Resp(await s.c)
    async def __aexit__(s, *a): return False


class FxSession:
    """Обёртка над aiohttp.ClientSession: запросы к REST-ценам и свечам Binance обслуживает market.py, остальное (acct-api) идёт как есть."""
    def __init__(s, *a, **k): s.real = W.RealSession(*a, **k)
    def get(s, url, **kw):
        if url == W.REST: return _Ctx(s._rest(kw))
        if url == W.KL: return _Ctx(s._kl(kw))
        return s.real.get(url, **kw)
    async def close(s): await s.real.close()
    async def _rest(s, kw):
        syms = json.loads((kw.get("params") or {}).get("symbols") or "[]"); loop = asyncio.get_running_loop(); out = []
        for sy in syms:
            try: out.append({"symbol": sy, "price": str(await loop.run_in_executor(None, market.quote, sy))})
            except Exception: pass
        return out
    async def _kl(s, kw):
        p = kw.get("params") or {}; loop = asyncio.get_running_loop(); lim = int(p.get("limit") or 500)
        rows = await loop.run_in_executor(None, market.kl, p["symbol"], p["interval"], 100000)
        if p.get("endTime"): rows = [r for r in rows if r[0] <= int(p["endTime"])]
        return _ser(rows[-lim:])


W.RealSession = W.ClientSession; W.ClientSession = FxSession


async def fx_loop(app):
    loop = asyncio.get_running_loop()
    while True:
        try:
            now = time.time(); want = set(W.ST["syms"]) | {s for s, t in W.ST["extra"].items() if t > now}
            for s in sorted(want):
                try: W.PX[s] = await loop.run_in_executor(None, market.quote, s); W.DIRTY.add(s)
                except Exception as e: W.log("fx px %s: %s" % (s, e))
            k = (await loop.run_in_executor(None, market.kl, "EURUSD", "1m", 1))[-1]
            W.BTCK.update(o=k[1], c=k[4], h=k[2], l=k[3], t=int(k[0])); W.PX["BTCUSDT"] = float(k[4]); W.DIRTY.add("BTCUSDT")
        except Exception as e: W.log("fx loop: %s" % e)
        await asyncio.sleep(2.0)


W.binance_loop = fx_loop
if __name__ == "__main__":
    asyncio.run(W.main())
