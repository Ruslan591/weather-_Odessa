# -*- coding: utf-8 -*-
"""market.py -- слой «рынок» для форекс-счёта (fx): свечи и цены в формате Binance klines.
Код канала (pos.py, chan_orders.py, acct_api.py, live_web.py) остаётся как у крипто-счёта «Регрессия» и ходит за свечами через pos.kl(sym, tf, limit, start).
Внутренний идентификатор пары остаётся «<ПАРА>USDT» (EURUSDUSDT): суффикс USDT здесь только метка формата, при запросе отбрасывается.
Источник: Yahoo Finance chart API (неофициальный, бесплатный), 1m/5m/15m/30m/1h/1d напрямую, 2h/4h/6h собираются из 1h.
Строка свечи как у Binance: [openTime_ms, o, h, l, c, volume, closeTime_ms, 0, 0, 0, 0, 0]; последняя может быть формирующейся (код сам отбрасывает незакрытые).
Объём у форекса Yahoo не даёт (0): отношения объёма в коде при нулевой сумме дают None, на решения не влияют.
BTC и ETH в теневых трендах крипто-кода подменяются парами EURUSD и GBPUSD (ALIAS): тени на решения не влияют.
Чистые функции без записи на диск; ошибки сети -> исключение (как у urllib в крипто-версии)."""
import json, os, threading, time, urllib.parse, urllib.request

PAIRS = os.environ.get("FX_PAIRS", "EURUSD GBPUSD USDJPY AUDUSD USDCAD USDCHF NZDUSD EURJPY GBPJPY EURGBP XAUUSD").split()
ALIAS = {"BTC": "EURUSD", "ETH": "GBPUSD"}
IVSEC = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "2h": 7200, "4h": 14400, "6h": 21600, "1d": 86400}
# (интервал Yahoo, range, TTL кэша с) для базовых рядов; агрегируемые берут 1h
SRC = {"1m": ("1m", "2d", 8), "5m": ("5m", "7d", 15), "15m": ("15m", "30d", 30), "30m": ("30m", "30d", 40), "1h": ("60m", "6mo", 120), "1d": ("1d", "5y", 600)}
MAXWIN = {"1m": 6.5 * 86400, "5m": 55 * 86400, "15m": 55 * 86400, "30m": 55 * 86400, "1h": 700 * 86400, "1d": 3000 * 86400}
HOSTS = ("query1.finance.yahoo.com", "query2.finance.yahoo.com")
UA = "Mozilla/5.0"      # с VPS Yahoo отдаёт 429 на длинный Chrome-UA и на пустой UA, на короткий Mozilla/5.0 отвечает (проверено 2026-12-14)
_lock = threading.Lock(); _cache = {}; _keylock = {}; _gap = [0.0]; _sem = threading.Semaphore(int(os.environ.get("FX_PAR", "4")))


def base(sym):
    """'EURUSDUSDT' / 'EURUSD' / 'BTCUSDT' -> 'EURUSD'."""
    s = str(sym).upper()
    if s.endswith("USDT") and len(s) > 4: s = s[:-4]
    return ALIAS.get(s, s)


YSPEC = {"XAUUSD": "GC=F"}      # у Yahoo нет спотового XAUUSD=X (404): золото берём фьючерсом COMEX GC=F (есть ежедневный перерыв около часа)


def ysym(sym):
    b = base(sym); return YSPEC.get(b, b + "=X")


def _http(url):
    last = None
    for a in range(3):
        try:
            with _lock:    # не чаще одного запроса к Yahoo в 0.1 с (общий предохранитель от 429)
                w = _gap[0] + 0.1 - time.time()
                if w > 0: time.sleep(w)
                _gap[0] = time.time()
            rq = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(rq, timeout=20) as r: return json.loads(r.read().decode("utf-8"))
        except Exception as e:
            last = e; time.sleep(0.6 * (a + 1))
    raise RuntimeError("yahoo: %s" % last)


def _yahoo(ys, iv, rng=None, p1=None, p2=None):
    q = {"interval": iv, "includePrePost": "false", "events": "div,splits"}
    if p1 is not None: q["period1"] = int(p1); q["period2"] = int(p2)
    else: q["range"] = rng
    d = None; err = None
    for h in HOSTS:
        try:
            d = _http("https://%s/v8/finance/chart/%s?%s" % (h, urllib.parse.quote(ys), urllib.parse.urlencode(q))); break
        except Exception as e: err = e
    if d is None: raise err
    res = ((d.get("chart") or {}).get("result") or [None])[0]
    if not res: raise RuntimeError("yahoo: нет данных %s %s (%s)" % (ys, iv, (d.get("chart") or {}).get("error")))
    ts = res.get("timestamp") or []; qt = ((res.get("indicators") or {}).get("quote") or [{}])[0]
    O, H, L, C, V = (qt.get(k) or [] for k in ("open", "high", "low", "close", "volume"))
    per = {"1m": 60, "2m": 120, "5m": 300, "15m": 900, "30m": 1800, "60m": 3600, "1d": 86400}[iv]; out = []
    for i, t in enumerate(ts):
        try: o, h, l, c = O[i], H[i], L[i], C[i]
        except IndexError: break
        if o is None or h is None or l is None or c is None: continue
        v = (V[i] if i < len(V) else 0) or 0
        out.append([int(t) * 1000, float(o), float(h), float(l), float(c), float(v), int(t) * 1000 + per * 1000 - 1, 0, 0, 0, 0, 0])
    return out


def _agg(rows, tf):
    """Сборка из часовых: 2h/4h/6h с выравниванием по 00:00 UTC."""
    ms = IVSEC[tf] * 1000; out = []
    for r in rows:
        b = (r[0] // ms) * ms
        if out and out[-1][0] == b:
            o = out[-1]; o[2] = max(o[2], r[2]); o[3] = min(o[3], r[3]); o[4] = r[4]; o[5] += r[5]
        else: out.append([b, r[1], r[2], r[3], r[4], r[5], b + ms - 1, 0, 0, 0, 0, 0])
    return out


def _series(ys, tf):
    """Кэшированный ряд свечей (по возрастанию, с формирующейся), TTL по таймфрейму."""
    src = tf if tf in SRC else "1h"; iv, rng, ttl = SRC[src]; key = (ys, src)
    kl_ = _keylock.setdefault(key, threading.Lock())
    with kl_:
        c = _cache.get(key); now = time.time()
        if c and now - c[0] < ttl: rows = c[1]
        else:
            with _sem: rows = _yahoo(ys, iv, rng)
            rows.sort(key=lambda r: r[0]); dd = []
            for r in rows:
                if dd and dd[-1][0] == r[0]: dd[-1] = r
                else: dd.append(r)
            rows = dd; _cache[key] = (now, rows)
    return rows if src == tf else _agg(rows, tf)


def kl(sym, tf, limit=1000, start=None):
    """Как pos.kl (Binance): с start - первые limit свечей с openTime >= start; без start - последние limit."""
    if tf not in IVSEC: raise ValueError("interval %s" % tf)
    ys = ysym(sym); rows = _series(ys, tf); limit = int(limit)
    if start is not None:
        start = int(start); src = tf if tf in SRC else "1h"
        if rows and start < rows[0][0] and src in MAXWIN:      # начало раньше кэшированного ряда: прямой запрос окна
            iv = SRC[src][0]; now = time.time(); p1 = max(start / 1000.0, now - MAXWIN[src]); p2 = now + 60
            if iv == "1m": p2 = min(p2, p1 + MAXWIN["1m"])
            with _sem: deep = _yahoo(ys, iv, p1=p1, p2=p2)
            if src != tf: deep = _agg(deep, tf)
            have = {r[0] for r in deep}; rows = sorted(deep + [r for r in rows if r[0] not in have], key=lambda r: r[0])
        rows = [r for r in rows if r[0] >= start]; return rows[:limit]
    return rows[-limit:]


def price(sym): return float(kl(sym, "1m", 1)[-1][4])


_q = {}


def quote(sym, ttl=3.0):
    """Живая цена пары лёгким запросом (meta.regularMarketPrice, ~1 КБ), кэш ttl с. Для страницы; расчёты позиций идут по свечам."""
    ys = ysym(sym); now = time.time(); c = _q.get(ys)
    if c and now - c[0] < ttl: return c[1]
    with _sem:
        d = None
        for h in HOSTS:
            try: d = _http("https://%s/v8/finance/chart/%s?interval=1d&range=1d" % (h, urllib.parse.quote(ys))); break
            except Exception: continue
    if d is None: raise RuntimeError("yahoo quote %s" % ys)
    p = float((((d.get("chart") or {}).get("result") or [{}])[0].get("meta") or {})["regularMarketPrice"]); _q[ys] = (now, p); return p


def live_candle(sym):
    """(open, last) текущей 1m свечи пары или None."""
    try: k = kl(sym, "1m", 1)[-1]; return float(k[1]), float(k[4])
    except Exception: return None


def is_open(now=None):
    """Рынок форекса открыт: по времени (пт 22:00 - вс 22:00 UTC закрыт) и по свежести последней 1m свечи EURUSD (до 20 мин)."""
    t = time.gmtime(now or time.time()); wd = t.tm_wday; h = t.tm_hour + t.tm_min / 60.0
    if wd == 5 or (wd == 4 and h >= 22) or (wd == 6 and h < 22): return False
    try: rows = kl("EURUSD", "1m", 40)
    except Exception: return False
    if not rows: return False
    tm = (now or time.time()) * 1000
    if tm - rows[-1][0] >= 20 * 60000: return False                 # последняя свеча старая: рынок стоит
    return any(9 * 60000 <= tm - r[0] <= 40 * 60000 for r in rows)  # после открытия прошло не меньше 9 минут: решения не по старым пятничным свечам


if __name__ == "__main__":
    import sys
    s = sys.argv[1] if len(sys.argv) > 1 else "EURUSD"; tf = sys.argv[2] if len(sys.argv) > 2 else "5m"
    r = kl(s + "USDT", tf, 5); print(len(kl(s + "USDT", tf, 1000)), "bars; last 5:", r)
