# -*- coding: utf-8 -*-
"""SK: стратегия пользователя (эскиз USDJPY 5m от 2026-12-17). Один движок для всех таймфреймов (стоп и цель в ATR рабочего ТФ).
Линии = через два соседних значимых минимума (для шортов максимумов); горизонтальные уровни = кластеры >=3 пивотов; 4 сценария:
A лонг отскок от восходящей линии/поддержки, C шорт отскок от нисходящей линии/сопротивления,
B шорт пробой поддержки + ретест снизу, D лонг пробой сопротивления + ретест сверху.
Цена в сигнале реальная (зеркало x=-price только внутри). Возвращает сигналы + данные для отрисовки линий на графике."""
import bisect
import numpy as np

K = 5            # окно пивота (свечей с каждой стороны), подтверждается через K свечей
MIN_STOP_PIPS = 6.0
PLAN_R = (1.5, 4.0)   # допустимое отношение цель(структурная)/риск для сигнала
CD = 6           # пауза между сигналами одной пары и сценария, свечей


def pip_of(sym): return 0.01 if "JPY" in sym else 0.0001


def atr14(h, l, c, n=14):
    m = len(c); out = np.zeros(m)
    if m <= n + 1: return out
    tr = np.zeros(m); tr[1:] = np.maximum(h[1:] - l[1:], np.maximum(abs(h[1:] - c[:-1]), abs(l[1:] - c[:-1])))
    out[n] = tr[1:n + 1].mean()
    for i in range(n + 1, m): out[i] = (out[i - 1] * (n - 1) + tr[i]) / n
    return out


def pivots(x, k, low=True, lo_i=None):
    res = []; n = len(x)
    for j in range(max(k, lo_i or 0), n - k):
        w = x[j - k:j + k + 1]
        if (low and x[j] <= w.min()) or ((not low) and x[j] >= w.max()): res.append(j)
    return res


def clusters(prices, tol, minc, a):
    p = np.sort(prices); out = []; s = 0
    for e in range(1, len(p) + 1):
        if e == len(p) or p[e] - p[e - 1] > tol:
            g = p[s:e]
            if len(g) >= minc and g[-1] - g[0] <= 0.8 * a: out.append((float(g.mean()), float(g[0]), float(g[-1]), int(len(g))))
            s = e
    return out


class Series:
    """Одна сторона зеркала: s=+1 обычная, s=-1 зеркальная (x = -price)."""
    def __init__(self, t, o, h, l, c, s):
        self.s = s; self.t = t
        if s < 0: self.op, self.cl, self.hi, self.lo = -o, -c, -l, -h
        else: self.op, self.cl, self.hi, self.lo = o, c, h, l
        self.pl = pivots(self.lo, K, True); self.ph = pivots(self.hi, K, False)


def _line_pts(S, j1, j2):
    """Реальные координаты линии через минимумы (в зеркале - максимумы): (t1,p1,t2,p2)."""
    s = S.s
    return (int(S.t[j1]), float(s * S.lo[j1]), int(S.t[j2]), float(s * S.lo[j2]))


def sig_at(sym, S, at, i, tfms, W):
    """Сигналы на закрытой свече i в одном зеркале. Возвращает список dict."""
    out = []; a = float(at[i]); pip = pip_of(sym)
    op, cl, hi, lo, s = S.op, S.cl, S.hi, S.lo, S.s
    if a <= 0 or i < 60: return out
    up = cl[i] > op[i] and cl[i] - cl[i - 1] >= 0.2 * a
    dn = cl[i] < op[i] and cl[i - 1] - cl[i] >= 0.2 * a
    if not (up or dn): return out
    pl, ph = S.pl, S.ph
    ml = bisect.bisect_right(pl, i - K); mh = bisect.bisect_right(ph, i - K)
    if ml < 2 or mh < 1: return out
    plw = [j for j in pl[max(0, ml - 60):ml] if j >= i - W]; phw = [j for j in ph[max(0, mh - 60):mh] if j >= i - W]
    if len(plw) < 2 or len(phw) < 1: return out
    lev = clusters(np.concatenate([lo[plw], hi[phw]]), 0.3 * a, 3, a)
    j1, j2 = pl[ml - 2], pl[ml - 1]; line = None
    if lo[j2] > lo[j1] and j2 - j1 >= 12 and i - j2 <= W:
        line = (j1, j2, (lo[j2] - lo[j1]) / (j2 - j1))
    Lval = (lambda k: lo[line[0]] + line[2] * (k - line[0])) if line else None
    sig = None
    if up:                                                   # A / (зеркало C): отскок
        cands = []
        if line and np.all(cl[line[1]:i + 1] >= np.array([Lval(k) for k in range(line[1], i + 1)]) - 0.3 * a): cands.append(("line", None))
        for v in lev:
            if v[0] < cl[i]: cands.append(("lev", v[0]))
        best = None
        for kind, v in cands:
            Sv = Lval if kind == "line" else (lambda k, v=v: v)
            if abs(cl[i] - Sv(i)) > 3 * a: continue
            tj = [j for j in range(i - 3, i + 1) if lo[j] <= Sv(j) + 0.2 * a]
            if not tj: continue
            j0 = tj[0]
            if any(cl[k] < Sv(k) - 0.3 * a for k in range(j0, i + 1)) or cl[i] <= Sv(i): continue
            d = cl[i] - Sv(i)
            if best is None or d < best[0]: best = (d, j0, kind, Sv(i))
        if best:
            _, j0, kind, Si = best
            entry = cl[i] + 0.1 * a; stop = float(lo[j0:i + 1].min()) - 0.5 * a; risk = entry - stop
            tg = [hi[j] for j in phw if hi[j] > entry + 0.5 * a]
            if 0.6 * a <= risk <= 3 * a and tg:
                sig = ("A", 1, entry, stop, min(tg), j0, kind, Si, None)
    if sig is None and dn:                                   # B / (зеркало D): пробой + ретест
        cands = []
        if line: cands.append(("line", None))
        for v in lev:
            if cl[i] <= v[0] <= cl[i] + 3 * a: cands.append(("lev", v[0]))
        for kind, v in cands:
            Sv = Lval if kind == "line" else (lambda k, v=v: v)
            jb = None
            for k in range(max(i - 30, (line[1] + 2) if kind == "line" else i - 30), i - 1):
                if cl[k] < Sv(k) - 0.3 * a and cl[k + 1] < Sv(k + 1) - 0.1 * a and cl[k - 1] >= Sv(k - 1) - 0.1 * a: jb = k; break
            if jb is None: continue
            if kind == "line" and not np.all(cl[line[1]:jb] >= np.array([Lval(k) for k in range(line[1], jb)]) - 0.3 * a): continue
            if any(cl[k] > Sv(k) + 0.3 * a for k in range(jb, i + 1)) or cl[i] >= Sv(i): continue
            rt = [k for k in range(jb + 2, i + 1) if hi[k] >= Sv(k) - 0.2 * a]
            if not rt: continue
            entry = cl[i] - 0.1 * a; stop = float(hi[rt[0]:i + 1].max()) + 0.5 * a; risk = stop - entry
            tg = [lo[j] for j in plw if lo[j] < entry - 0.5 * a]
            if 0.6 * a <= risk <= 3 * a and tg:
                sig = ("B", -1, entry, stop, max(tg), jb, kind, Sv(i), rt[0]); break
    if sig is None: return out
    sc, dr, entry, stop, target, j0, kind, Si, jrt = sig
    risk = abs(entry - stop); reward = abs(target - entry)
    if risk < MIN_STOP_PIPS * pip or reward / risk < PLAN_R[0] or reward / risk > PLAN_R[1]: return out
    real_sc = {("A", 1): "A", ("A", -1): "C", ("B", 1): "B", ("B", -1): "D"}[(sc, int(s))]
    side = int(dr * s)                                       # реальное направление: +1 лонг, -1 шорт
    e_r, st_r, tg_r = s * entry, s * stop, s * target
    tp_r = e_r + side * 2 * risk
    info = {"sc": real_sc, "dir": side, "entry": float(e_r), "stop": float(st_r), "tp": float(tp_r), "tgt": float(tg_r), "risk": float(risk), "planR": float(reward / risk),
            "t_sig": int(S.t[i]), "t_ev": int(S.t[j0]), "atr": a, "kind": kind, "lvl": float(s * Si), "ext": float(s * (lo[j0:i + 1].min() if sc == "A" else hi[(jrt or j0):i + 1].max()))}
    d = {"sc": real_sc, "dir": side, "kind": kind, "t_ev": int(S.t[j0]), "lvl": float(s * Si), "tgt": float(tg_r)}
    if kind == "line" and line:
        t1, p1, t2, p2 = _line_pts(S, line[0], line[1]); d["line"] = {"t1": t1, "p1": p1, "t2": t2, "p2": p2, "s": (p2 - p1) / max(t2 - t1, 1)}
    info["draw"] = d
    out.append(info)
    return out


def signals(sym, t, o, h, l, c, tfms, i=None, W=900):
    """Сигналы на закрытой свече i (по умолчанию последняя). t,o,h,l,c: массивы закрытых свечей."""
    t = np.asarray(t); o = np.asarray(o, float); h = np.asarray(h, float); l = np.asarray(l, float); c = np.asarray(c, float)
    i = len(c) - 1 if i is None else i
    at = atr14(h, l, c); res = []
    for s in (1, -1):
        res += sig_at(sym, Series(t, o, h, l, c, s), at, i, tfms, W)
    seen = set(); uniq = []
    for r in sorted(res, key=lambda x: x["sc"]):          # одно направление на свече = один сигнал (A и D, B и C бывают одним и тем же входом)
        if r["dir"] in seen: continue
        seen.add(r["dir"]); uniq.append(r)
    res = uniq
    for r in res:
        r["key"] = "%s|%s|%d|%d" % (sym, r["sc"], r["t_ev"], r["dir"])
    return res


def draw_state(sym, t, o, h, l, c, tfms, W=900):
    """Данные для отрисовки на графике: линии через соседние минимумы/максимумы, горизонтальные уровни, пивоты."""
    t = np.asarray(t); h = np.asarray(h, float); l = np.asarray(l, float); c = np.asarray(c, float); M = len(c)
    at = atr14(h, l, c); a = float(at[-1]) if M else 0.0
    lo_i = max(0, M - W)
    pl = [j for j in pivots(l, K, True, lo_i)]; ph = [j for j in pivots(h, K, False, lo_i)]
    lines = []
    for pv, arr, kind in ((pl, l, "supp"), (ph, h, "res")):
        last = pv[-4:]
        for q in range(len(last) - 1):
            j1, j2 = last[q], last[q + 1]
            if j2 - j1 < 4: continue
            t1, t2 = int(t[j1]), int(t[j2]); p1, p2 = float(arr[j1]), float(arr[j2])
            lines.append({"t1": t1, "p1": p1, "t2": t2, "p2": p2, "s": (p2 - p1) / max(t2 - t1, 1), "k": kind, "new": q == len(last) - 2})
    levs = []
    if a > 0 and len(pl) >= 2:
        allp = np.concatenate([l[[j for j in pl if j >= M - W]], h[[j for j in ph if j >= M - W]]]) if ph else l[pl]
        for v in clusters(allp, 0.3 * a, 3, a): levs.append({"p": v[0], "lo": v[1], "hi": v[2], "n": v[3]})
    piv = [[int(t[j]), float(l[j]), "L"] for j in pl[-6:]] + [[int(t[j]), float(h[j]), "H"] for j in ph[-6:]]
    return {"t": int(t[-1]) if M else 0, "lines": lines, "levels": levs, "piv": piv, "atr": a}
