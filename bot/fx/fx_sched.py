# -*- coding: utf-8 -*-
"""fx_sched.py -- расписание форекс-рынка (UTC) для остановки опроса котировок и закрытия позиций в плюсе перед выходными.
Недельное закрытие: пятница 22:00 UTC -> воскресенье 22:00 UTC. Праздники и сокращённые дни: файл holidays.json рядом, формат
{"closures": [{"from": "2026-12-24 22:00", "to": "2026-12-27 22:00"}]} (время UTC). Расписание - подсказка: сервис котировок дополнительно сам видит отсутствие тиков.
Закрытие в плюсе: окно FX_FLAT_MIN минут (по умолчанию 30) перед началом ближайшего закрытия; отключение: файл positions_fx/flatten_off."""
import calendar, datetime, json, os, time
from zoneinfo import ZoneInfo
HERE = os.path.dirname(os.path.abspath(__file__)); HOLF = os.path.join(HERE, "holidays.json")
FLAT_MIN = float(os.environ.get("FX_FLAT_MIN", "30")); POS = os.environ.get("POS_DIR", "/opt/trading-bot/positions_fx")
_c = [0.0, []]


def _ts(s): return calendar.timegm(time.strptime(s, "%Y-%m-%d %H:%M"))


HOLA = os.path.join(HERE, "holidays_auto.json")    # written by holiday_sync.py from the broker's announcements
_k = {}


def closures(key="closures"):
    """(from_ts, to_ts) from holidays.json (manual) and holidays_auto.json; key "us500" for the US500 index. 60 s cache."""
    c = _k.setdefault(key, [0.0, []])
    if time.time() - c[0] > 60:
        c[0] = time.time(); out = []
        for path, k in ((HOLF, "closures"), (HOLA, key)):
            try:
                for x in json.load(open(path)).get(k, []): out.append((_ts(x["from"]), _ts(x["to"])))
            except Exception: pass
        c[1] = sorted(out)
    return c[1]


def closed_by_schedule(ts=None):
    ts = ts or time.time(); t = time.gmtime(ts); wd = t.tm_wday; h = t.tm_hour + t.tm_min / 60.0
    if wd == 5 or (wd == 4 and h >= 22) or (wd == 6 and h < 22): return True
    return any(a <= ts < b for a, b in closures())


def next_close(ts=None):
    """Начало ближайшего закрытия после ts (эпоха, с) или None. Если рынок уже закрыт по расписанию - None."""
    ts = ts or time.time()
    if closed_by_schedule(ts): return None
    t = time.gmtime(ts); day0 = ts - (t.tm_hour * 3600 + t.tm_min * 60 + t.tm_sec)
    fri = day0 + ((4 - t.tm_wday) % 7) * 86400 + 22 * 3600
    if fri <= ts: fri += 7 * 86400
    c = [fri] + [a for a, b in closures() if a > ts]
    return min(c)


def flatten_window(ts=None):
    ts = ts or time.time()
    if os.path.exists(os.path.join(POS, "flatten_off")): return False
    nc = next_close(ts)
    return nc is not None and 0 < nc - ts <= FLAT_MIN * 60


EARLY = ("12-24", "12-31")          # брокер рано закрывает валютные пары


def rollover(entry=False, ts=None):
    """Правило пользователя (как runner.rollover у стратега). entry=False: пора закрывать; entry=True: новые не открывать.
    Обычный день: 16:40-17:00 / 15:00-18:00 по Нью-Йорку. 24.12 и 31.12: с 16:00 / с 15:00 UTC (18:00 / 17:00 по Одессе)."""
    d = datetime.datetime.fromtimestamp(ts or time.time(), datetime.timezone.utc)
    if d.strftime("%m-%d") in EARLY: return d.hour >= (15 if entry else 16)
    ny = d.astimezone(ZoneInfo("America/New_York")); m = ny.hour * 60 + ny.minute
    return 900 <= m < 1080 if entry else 1000 <= m < 1020


def close_mode(ts=None):
    """"all" - закрыть всё и снять заявки; "profit" - закрыть только плюсовые и снять заявки; None - ничего."""
    ts = ts or time.time(); d = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)
    if rollover(False, ts): return "profit" if d.strftime("%m-%d") in EARLY and d.hour == 16 else "all"
    return "profit" if flatten_window(ts) else None


if __name__ == "__main__":
    n = time.time(); print("closed", closed_by_schedule(n), "next_close", next_close(n), "flatten", flatten_window(n))
