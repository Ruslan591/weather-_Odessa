"""Is the forex market open now, since when, until when and why not. Same hours as runner.sym_open."""
import datetime as dt, json, sys, time
from zoneinfo import ZoneInfo
sys.path.append("/opt/trading-bot/fx")
import fx_sched

SRV = ZoneInfo("Europe/Athens")                      # broker server time, equals Odessa time
ITEMS = (("Валютные пары", "closures", (15, 23 * 60 + 55)), ("US500", "us500", (3 * 60, 23 * 60 + 15)))
_c = [0, []]


def is_open(t, hours, cl):
    d = dt.datetime.fromtimestamp(t, SRV); m = d.hour * 60 + d.minute
    return d.weekday() < 5 and hours[0] <= m < hours[1] and not any(a <= t < b for a, b in cl)


def holidays():
    """(from, to, reason) from the broker's announcements."""
    out = []
    try:
        j = json.load(open(fx_sched.HOLA))
        for k in ("closures", "us500"):
            out += [(fx_sched._ts(x["from"]), fx_sched._ts(x["to"]), x.get("reason", "")) for x in j.get(k, [])]
    except Exception:
        pass
    return out


def why(a, b, hol):
    names = [r for x, y, r in hol if x < b and y > a and r]
    if names: return names[0]
    if any(x < b and y > a for x, y, _ in hol): return "праздник"
    return "ночной перерыв" if b - a < 6 * 3600 else "выходные"


def edge(t, state, hours, cl, step):
    """First minute from t (going by step) where the state differs."""
    for i in range(1, 14 * 1440):
        x = t + i * step
        if is_open(x, hours, cl) != state: return x
    return None


def status(now=None):
    now = int(now or time.time()) // 60 * 60
    if now == _c[0]: return _c[1]
    hol = holidays(); out = []
    for name, key, hours in ITEMS:
        cl = fx_sched.closures(key); op = is_open(now, hours, cl)
        back, fwd = edge(now, op, hours, cl, -60), edge(now, op, hours, cl, 60)
        x = {"name": name, "open": op, "since": back + 60 if back else None, "until": fwd}
        if op and fwd:                                   # the coming break
            end = edge(fwd, False, hours, cl, 60); x["next_open"] = end; x["reason"] = why(fwd, end or fwd, hol)
        elif fwd:
            x["reason"] = why(x["since"] or now, fwd, hol)
        out.append(x)
    ahead = sorted((h for h in hol if h[1] > now), key=lambda h: h[0])
    nxt = None
    if ahead:
        a, b, r = ahead[0]; cl = fx_sched.closures("closures"); hours = ITEMS[0][2]
        end = b if is_open(b, hours, cl) else edge(b, False, hours, cl, 60)
        nxt = {"from": a, "hol_to": b, "to": end, "reason": r or "праздник"}
    _c[0], _c[1] = now, {"items": out, "holiday": nxt}
    return _c[1]
