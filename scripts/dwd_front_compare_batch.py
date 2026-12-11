"""
scripts/dwd_front_compare_batch.py

Пакетная сверка НАШИХ фронтов (data/front_archive/YYYYMMDDTHHZ.geojson) с оцифрованными анализами DWD
(data/dwd_fronts/ana_YYYYMMDDHH.geojson) по всем совпадающим синоптическим срокам.
Метрики (R км): precision = доля нашей длины в пределах R от фронта DWD, recall = доля длины DWD в пределах R от нашей линии;
разрезы по типу, длине линии, широтным полосам; оценка правила «мин. длина линии по доминирующему типу».

Запуск (из корня репо):  python3 scripts/dwd_front_compare_batch.py [R_км=200] [мин_км_cold мин_км_warm мин_км_stat]
Первый результат (11.12.2026, 228 срезов 05.10–04.12): docs/topics/icon_eu_fronts.md, раздел «Сверка с DWD».
"""
import collections
import json
import os
import sys

import numpy as np
from scipy.spatial import cKDTree

BBOX = (-10.0, 35.0, 32.0, 60.0)
R_E = 6371.0
STEP = 20
OUR_DIR = "data/front_archive"
DWD_DIR = "data/dwd_fronts"


def xyz(lon, lat):
    lo, la = np.radians(lon), np.radians(lat)
    return R_E * np.stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)], -1)


def sample(path):
    d = json.load(open(path))
    P, K, S, L = [], [], [], []
    for i, f in enumerate(d["features"]):
        if f["geometry"]["type"] != "LineString":
            continue
        c = np.array(f["geometry"]["coordinates"])
        pts = []
        for a, b in zip(c[:-1], c[1:]):
            n = max(1, int(np.linalg.norm(xyz(*a) - xyz(*b)) // STEP))
            for t in np.linspace(0, 1, n, endpoint=False):
                pts.append(a + (b - a) * t)
        if not pts:
            continue
        seglen = f["properties"].get("km") or len(pts) * STEP
        sid = f["properties"].get("seg", i)
        for p in pts:
            P.append(p); K.append(f["properties"].get("kind")); S.append(sid); L.append(seglen)
    if not P:
        return np.zeros((0, 2)), np.array([]), np.array([]), np.array([])
    P = np.array(P); m = (P[:, 0] >= BBOX[0]) & (P[:, 0] <= BBOX[2]) & (P[:, 1] >= BBOX[1]) & (P[:, 1] <= BBOX[3])
    return P[m], np.array(K)[m], np.array(S)[m], np.array(L, float)[m]


def pairs():
    ours = {f[:-8]: f for f in os.listdir(OUR_DIR) if f.endswith(".geojson")}
    ana = {f[4:-8]: f for f in os.listdir(DWD_DIR) if f.startswith("ana_")}
    return sorted((k, os.path.join(OUR_DIR, f), os.path.join(DWD_DIR, ana[k[:8] + k[9:11]]))
                  for k, f in ours.items() if k[:8] + k[9:11] in ana)


def load_all():
    data = []
    for k, fo, fd in pairs():
        po, ko, so, lo = sample(fo)
        pd_, kd, _, _ = sample(fd)
        if len(po) == 0 or len(pd_) == 0:
            continue
        dom = np.empty(len(po), dtype=object)
        for s in np.unique(so):
            m = so == s
            dom[m] = collections.Counter(ko[m]).most_common(1)[0][0]
        xo, xd = xyz(po[:, 0], po[:, 1]), xyz(pd_[:, 0], pd_[:, 1])
        d1, _ = cKDTree(xd).query(xo)
        data.append(dict(k=k, po=po, ko=ko, dom=dom, lo=lo, pd=pd_, kd=kd, xo=xo, xd=xd, d1=d1))
    return data


def evaluate(data, R, thr=(0, 0, 0)):
    tp = nO = hit = tot = 0
    for e in data:
        t = np.where(e["dom"] == "cold", thr[0], np.where(e["dom"] == "warm", thr[1], thr[2])).astype(float)
        m = e["lo"] >= t
        tot += len(e["xd"])
        if m.sum() == 0:
            continue
        tp += (e["d1"][m] <= R).sum(); nO += m.sum()
        d2, _ = cKDTree(e["xo"][m]).query(e["xd"]); hit += (d2 <= R).sum()
    P = tp / max(nO, 1); Rc = hit / max(tot, 1); F = 2 * P * Rc / (P + Rc) if P + Rc else 0.0
    return dict(precision=round(P, 3), recall=round(Rc, 3), f1=round(F, 3), our_km_per_slice=round(nO * STEP / max(len(data), 1)))


if __name__ == "__main__":
    R = float(sys.argv[1]) if len(sys.argv) > 1 else 200.0
    thr = tuple(float(x) for x in sys.argv[2:5]) if len(sys.argv) >= 5 else (0, 0, 0)
    data = load_all()
    print(f"срезов: {len(data)}; R={R:.0f} км; пороги длины (cold, warm, stat) = {thr}")
    print("все линии:", evaluate(data, R))
    if thr != (0, 0, 0):
        print("с фильтром:", evaluate(data, R, thr))
    for k in ("cold", "warm", "stat"):
        n = tp = 0
        for e in data:
            m = e["dom"] == k; n += m.sum(); tp += (e["d1"][m] <= R).sum()
        print(f"  наш {k}: {n * STEP} км, precision {tp / max(n, 1):.2f}")
    print("по широте (наша длина: доля / precision):")
    LA = np.concatenate([e["po"][:, 1] for e in data]); D = np.concatenate([e["d1"] for e in data])
    for a in range(35, 60, 5):
        m = (LA >= a) & (LA < a + 5)
        print(f"  {a}-{a + 5}N: {m.mean():.2f} / {(D[m] <= R).mean():.2f}")
