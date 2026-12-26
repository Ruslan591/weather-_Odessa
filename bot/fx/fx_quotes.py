# -*- coding: utf-8 -*-
"""fx_quotes.py -- сервис fx-quotes: пишет живые котировки брокера (R StocksTrader, bid/ask) в 1-минутные свечи SQLite.
У API брокера есть только котировка (истории свечей нет), поэтому свечи собираем сами: цена свечи = середина (bid+ask)/2, момент = время котировки брокера ask_bid_price_time (рынок стоит - новых тиков нет - свечи не пишутся).
Таблицы (quotes.db, WAL): bars(sym, t, o, h, l, c, n, sp): t - начало минуты (epoch, с), n - число отсчётов, sp - сумма спредов (ask-bid); last(sym, t, bid, ask) - последняя котировка.
Токен берётся из rst_token.txt, в логи и вывод не попадает. Запросы по очереди с паузой FX_QGAP (0.25 с) между парами; на 429 пауза растёт.
env: FX_QDB, FX_ACC (имя счёта, по умолчанию 92233851), FX_PAIRS, FX_QGAP, FX_TOKEN_FILE."""
import json, os, sqlite3, sys, time, urllib.error, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import fx_sched
E = os.environ.get
DB = E("FX_QDB", "/opt/trading-bot/positions_fx/quotes.db"); TOKF = E("FX_TOKEN_FILE", os.path.join(HERE, "rst_token.txt")); ACC = E("FX_ACC", "92233851")
PAIRS = E("FX_PAIRS", "EURUSD GBPUSD USDJPY AUDUSD USDCAD USDCHF NZDUSD EURJPY GBPJPY EURGBP").split(); GAP = float(E("FX_QGAP", "0.25")); BASE = "https://api.stockstrader.com"


def log(m): print(time.strftime("%m-%d %H:%M:%S", time.gmtime()), m, flush=True)


def api(path, tok):
    rq = urllib.request.Request(BASE + path, headers={"Authorization": "Bearer " + tok, "Accept": "application/json", "User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(rq, timeout=20) as r: return json.loads(r.read().decode("utf-8"))


def db():
    con = sqlite3.connect(DB, timeout=30); con.execute("PRAGMA journal_mode=WAL"); con.execute("PRAGMA synchronous=NORMAL")
    con.execute("CREATE TABLE IF NOT EXISTS bars(sym TEXT, t INTEGER, o REAL, h REAL, l REAL, c REAL, n INTEGER, sp REAL, PRIMARY KEY(sym, t))")
    con.execute("CREATE TABLE IF NOT EXISTS last(sym TEXT PRIMARY KEY, t INTEGER, bid REAL, ask REAL)"); return con


def main():
    tok = open(TOKF).read().strip(); con = db(); quiet = [False]; last_fresh = [time.time()]; acc = None; cur = {}; seen = {}; gap = GAP; n_ok = 0; t_clean = 0; t_log = 0
    while True:
        if fx_sched.closed_by_schedule(): time.sleep(60); continue    # WK1226b: rynok zakryt - brokera ne oprashivaem
        try:
            if acc is None:
                L = api("/api/v1/accounts", tok)["data"]; acc = [a["id"] for a in L if a.get("name", "").startswith(ACC)][0]; log("fx-quotes: счёт найден, пар %d" % len(PAIRS))
            if quiet[0]:      # рынок стоит (выходные/праздник/нет тиков): один запрос в минуту, пока не пойдёт свежий тик
                try: q0 = api("/api/v1/accounts/%s/instruments/%s/quote" % (acc, PAIRS[0]), tok)["data"]; tq0 = int(q0.get("ask_bid_price_time") or 0)
                except Exception: tq0 = 0
                if tq0 and tq0 != seen.get(PAIRS[0]) and time.time() - tq0 < 300: quiet[0] = False; last_fresh[0] = time.time(); log("fx-quotes: рынок открылся, полный опрос")
                else: time.sleep(60); continue
            n_new = 0
            for p in PAIRS:
                try:
                    q = api("/api/v1/accounts/%s/instruments/%s/quote" % (acc, p), tok)["data"]; gap = max(GAP, gap * 0.9)
                except urllib.error.HTTPError as e:
                    if e.code == 429: gap = min(5.0, gap * 2 + 0.25); log("429, пауза между запросами %.2f" % gap)
                    elif e.code in (401, 403): log("нет доступа (%d): токен недействителен?" % e.code); time.sleep(60)
                    continue
                bid, ask, tq = q.get("bid_price"), q.get("ask_price"), int(q.get("ask_bid_price_time") or 0)
                if not bid or not ask or not tq or seen.get(p) == tq: time.sleep(gap); continue
                seen[p] = tq; n_new += 1; mid = (bid + ask) / 2.0; m = tq // 60 * 60; b = cur.get(p)
                if not b or b["t"] != m:
                    row = con.execute("SELECT o,h,l,c,n,sp FROM bars WHERE sym=? AND t=?", (p, m)).fetchone()    # перезапуск посреди минуты: продолжаем свечу
                    b = {"t": m, "o": row[0], "h": row[1], "l": row[2], "c": row[3], "n": row[4], "sp": row[5]} if row else {"t": m, "o": mid, "h": mid, "l": mid, "c": mid, "n": 0, "sp": 0.0}
                    cur[p] = b
                b["h"] = max(b["h"], mid); b["l"] = min(b["l"], mid); b["c"] = mid; b["n"] += 1; b["sp"] += ask - bid
                con.execute("INSERT OR REPLACE INTO bars VALUES(?,?,?,?,?,?,?,?)", (p, m, b["o"], b["h"], b["l"], b["c"], b["n"], b["sp"]))
                con.execute("INSERT OR REPLACE INTO last VALUES(?,?,?,?)", (p, tq, bid, ask)); n_ok += 1; time.sleep(gap)
            con.commit()
            if n_new: last_fresh[0] = time.time()
            elif time.time() - last_fresh[0] > (120 if fx_sched.closed_by_schedule() else 900): quiet[0] = True; log("fx-quotes: тиков нет, режим ожидания (опрос раз в минуту)")
            if time.time() - t_clean > 86400: t_clean = time.time(); con.execute("DELETE FROM bars WHERE t < ?", (int(time.time()) - 45 * 86400,)); con.commit()
            if time.time() - t_log > 600: t_log = time.time(); log("fx-quotes: отсчётов %d, пауза %.2f" % (n_ok, gap))
        except Exception as e:
            log("ошибка: %s" % str(e)[:200]); acc = None if "accounts" in str(e) else acc; time.sleep(5)


if __name__ == "__main__": main()
