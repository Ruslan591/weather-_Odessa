"""
scripts/dwd_front_advect.py

Почасовой «перенос» линий фронтов DWD между их анализами (00/06/12/18Z) по движению облачности на ИК-снимках EUMETSAT.
Идея Ruslan 11.12: в срок анализа DWD фронты привязаны к облачности, дальше каждый час сдвигаем их вместе с облачностью
(плотный оптический поток TV-L1 по mtg_fd:ir105_hrfi) до следующего анализа DWD.

Режимы:
  validate [--step N] [--out путь.json]  — проверка на прошлых случаях: сдвигаем анализ DWD в T0 до T0+6 и сравниваем с реальным
                                            анализом DWD в T0+6 против варианта «не двигать»; подбор alpha (доля потока) и sigma (сглаживание).
Запуск из корня репо (на VPS, нужен доступ к EUMETView WMS):  python3 scripts/dwd_front_advect.py validate --step 4
"""
import json
import math
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import field_motion_common as fc  # noqa: E402

BBOX = (-10.0, 35.0, 32.0, 60.0)   # very_far
W, H = 800, 700
DS = 2                              # во сколько раз уменьшаем кадр перед потоком
LAYER = "mtg_fd:ir105_hrfi"
STYLE = "mtg_fd:mtg_fd_ir105_hrfi_grayscale"
R_E = 6371.0
CACHE = os.environ.get("ADV_IR_CACHE", "/tmp/adv_ir_cache")
PROD_CACHE = "/opt/weather-pipeline/adv_ir_cache"   # боевой кэш ИК-кадров (чистится: >3 суток удаляем)
DWD_DIR = "data/dwd_fronts"
STEP_KM = 20.0


def xyz(lon, lat):
    lo, la = np.radians(lon), np.radians(lat)
    return R_E * np.stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)], -1)


def lonlat_to_px(lon, lat):
    """CRS:84 линейно: колонка/строка в уменьшенном кадре."""
    x = (np.asarray(lon) - BBOX[0]) / (BBOX[2] - BBOX[0]) * (W // DS)
    y = (BBOX[3] - np.asarray(lat)) / (BBOX[3] - BBOX[1]) * (H // DS)
    return x, y


def px_to_lonlat(x, y):
    lon = BBOX[0] + np.asarray(x) / (W // DS) * (BBOX[2] - BBOX[0])
    lat = BBOX[3] - np.asarray(y) / (H // DS) * (BBOX[3] - BBOX[1])
    return lon, lat


def fetch_ir(t):
    """ИК-кадр very_far на момент t (UTC), яркость 0..1, уменьшенный в DS раз и слегка сглаженный. Кэш на диске."""
    os.makedirs(CACHE, exist_ok=True)
    fp = os.path.join(CACHE, t.strftime("%Y%m%dT%H%M") + ".npy")
    if os.path.exists(fp):
        return np.load(fp)
    if (datetime.now(timezone.utc) - t).total_seconds() < 25 * 60:
        raise RuntimeError("кадр ещё не опубликован на EUMETView (моложе 25 мин)")
    a = fc.fetch_map_custom(LAYER, BBOX, W, H, time_iso=t.strftime("%Y-%m-%dT%H:%M:%SZ"), retries=2, delay=3,
                            style=STYLE, crs="CRS:84")
    g = a[..., 0].astype(np.float32) / 255.0
    g = g.reshape(H // DS, DS, W // DS, DS).mean(axis=(1, 3))
    g = ndimage.gaussian_filter(g, 1.0).astype(np.float32)
    np.save(fp, g)
    return g


def flow_step(g0, g1):
    """Плотный поток (v_row, u_col) в пикселях уменьшенного кадра: куда сместились объекты g0 к g1."""
    from skimage.registration import optical_flow_tvl1
    v, u = optical_flow_tvl1(g0, g1, attachment=15, tightness=0.3, num_warp=5, num_iter=10, prefilter=False)
    return np.stack([v, u]).astype(np.float32)


def load_geojson_lines(path):
    d = json.load(open(path))
    out = []
    for f in d["features"]:
        if f["geometry"]["type"] != "LineString":
            continue
        out.append((f["properties"].get("kind", "cold"), np.array(f["geometry"]["coordinates"], dtype=float)))
    return out


def densify(line, step_km=STEP_KM):
    pts = [line[0]]
    for a, b in zip(line[:-1], line[1:]):
        n = max(1, int(np.linalg.norm(xyz(*a) - xyz(*b)) // step_km))
        for t in np.linspace(0, 1, n + 1)[1:]:
            pts.append(a + (b - a) * t)
    return np.array(pts)


def advect_points(pts_lonlat, flows, alpha=1.0, sigma=12.0):
    """Сдвигает точки (N,2: lon,lat) по цепочке часовых потоков. flows — список (2,h,w); sigma — сглаживание потока в пикселях сетки (~8 км/пикс)."""
    p = np.array(pts_lonlat, dtype=float)
    x, y = lonlat_to_px(p[:, 0], p[:, 1])
    for fl in flows:
        v = ndimage.gaussian_filter(fl[0], sigma) if sigma > 0 else fl[0]
        u = ndimage.gaussian_filter(fl[1], sigma) if sigma > 0 else fl[1]
        coords = np.vstack([y, x])
        dv = ndimage.map_coordinates(v, coords, order=1, mode="nearest")
        du = ndimage.map_coordinates(u, coords, order=1, mode="nearest")
        x = x + alpha * du
        y = y + alpha * dv
    lon, lat = px_to_lonlat(x, y)
    return np.column_stack([lon, lat])


def in_bbox(P):
    return (P[:, 0] >= BBOX[0]) & (P[:, 0] <= BBOX[2]) & (P[:, 1] >= BBOX[1]) & (P[:, 1] <= BBOX[3])


def score(moved, ref, Rs=(100, 200, 300)):
    """moved, ref — (N,2) lon/lat. Возвращает precision/recall в R км и медианные расстояния."""
    moved = moved[in_bbox(moved)]
    ref = ref[in_bbox(ref)]
    if len(moved) == 0 or len(ref) == 0:
        return None
    xm, xr = xyz(moved[:, 0], moved[:, 1]), xyz(ref[:, 0], ref[:, 1])
    d1, _ = cKDTree(xr).query(xm)
    d2, _ = cKDTree(xm).query(xr)
    r = {"med_m2r": float(np.median(d1)), "med_r2m": float(np.median(d2)), "n_m": len(moved), "n_r": len(ref)}
    for R in Rs:
        r[f"p{R}"] = float((d1 <= R).mean())
        r[f"r{R}"] = float((d2 <= R).mean())
    return r


def ana_times(dwd_dir=None):
    dwd_dir = dwd_dir or DWD_DIR
    out = {}
    for f in os.listdir(dwd_dir):
        if f.startswith("ana_") and f.endswith(".geojson"):
            s = f[4:-8]
            out[datetime.strptime(s, "%Y%m%d%H").replace(tzinfo=timezone.utc)] = os.path.join(dwd_dir, f)
    return out


def validate(step=4, out_path="/tmp/adv_validation.json", span_h=6):
    ana = ana_times()
    t0s = sorted(t for t in ana if t + timedelta(hours=span_h) in ana)[::step]
    alphas = (0.0, 0.5, 0.75, 1.0, 1.25, 1.5)
    sigmas = (0.0, 6.0, 12.0, 24.0)
    rows = []
    t_start = time.time()
    for ci, t0 in enumerate(t0s):
        try:
            frames = [fetch_ir(t0 + timedelta(hours=h)) for h in range(span_h + 1)]
            flows = [flow_step(frames[i], frames[i + 1]) for i in range(span_h)]
        except Exception as e:
            print(f"[{ci + 1}/{len(t0s)}] {t0:%Y-%m-%d %H}Z пропуск: {str(e)[:120]}", flush=True)
            continue
        lines0 = load_geojson_lines(ana[t0])
        ref_lines = load_geojson_lines(ana[t0 + timedelta(hours=span_h)])
        if not lines0 or not ref_lines:
            continue
        P0 = np.vstack([densify(l) for _, l in lines0])
        REF = np.vstack([densify(l) for _, l in ref_lines])
        row = {"t0": t0.isoformat(), "n0": len(P0), "nref": len(REF), "res": {}}
        s0 = score(P0, REF)  # базовый вариант: фронты DWD в T0 не двигаем
        if s0:
            row["res"]["a0.0_s0.0"] = s0
        for sg in sigmas:
            for al in alphas:
                if al == 0.0:
                    continue
                s = score(advect_points(P0, flows, alpha=al, sigma=sg), REF)
                if s:
                    row["res"][f"a{al}_s{sg}"] = s
        rows.append(row)
        print(f"[{ci + 1}/{len(t0s)}] {t0:%Y-%m-%d %H}Z ok, {time.time() - t_start:.0f} с", flush=True)
        json.dump(rows, open(out_path, "w"))
    return rows


def summarize(rows):
    keys = set()
    for r in rows:
        keys |= set(r["res"])
    base_key = [k for k in keys if k.startswith("a0.0_")]
    base_key = sorted(base_key)[0] if base_key else None
    print(f"случаев: {len(rows)}; базовый вариант (не двигать): {base_key}")
    table = []
    for k in sorted(keys):
        vals = [r["res"][k] for r in rows if k in r["res"] and (base_key in r["res"])]
        if not vals:
            continue
        agg = {m: float(np.mean([v[m] for v in vals])) for m in ("p100", "r100", "p200", "r200", "p300", "r300", "med_m2r", "med_r2m")}
        f1 = 2 * agg["p200"] * agg["r200"] / max(agg["p200"] + agg["r200"], 1e-9)
        table.append((f1, k, agg))
    table.sort(reverse=True)
    for f1, k, a in table[:12] + [t for t in table if t[1] == base_key]:
        print(f"{k:12s} F1@200={f1:.3f} p200={a['p200']:.3f} r200={a['r200']:.3f} p100={a['p100']:.3f} r100={a['r100']:.3f} med={a['med_m2r']:.0f}/{a['med_r2m']:.0f} км")
    return table


# ---------------------------------------------------------------------------
# Боевая часть: линии DWD, сдвинутые на нужный час (используется icon_front_very_far_snapshot.py)
# ---------------------------------------------------------------------------
ALPHA_DEFAULT = float(os.environ.get("ICON_DWD_ADV_ALPHA", "0.75"))   # доля скорости облачности, подобрана validate (11.12)
SIGMA_DEFAULT = float(os.environ.get("ICON_DWD_ADV_SIGMA", "24"))     # сглаживание потока, пикс (~8 км)
DWD_ANA_MAX_AGE_H = int(os.environ.get("ICON_DWD_ADV_MAX_AGE_H", "8"))


ANA_CACHE_DIR = os.environ.get("ICON_DWD_ADV_ANA_CACHE", "/opt/weather-pipeline/adv_ana_cache")
RAW_ANA_URL = "https://raw.githubusercontent.com/ruslan591/weather-_Odessa/main/data/dwd_fronts/ana_{ts}.geojson"


def _fetch_missing_ana(valid_dt, max_age_h, have):
    """Клон репо на VPS обновляется раз в час, а анализ DWD пишет другой cron через API — подтягиваем недостающие синоптические
    анализы (00/06/12/18Z) напрямую с GitHub в ОТДЕЛЬНУЮ папку-кэш (не в рабочее дерево репо: иначе конфликт при git pull)."""
    import requests as _rq
    os.makedirs(ANA_CACHE_DIR, exist_ok=True)
    t = valid_dt.replace(minute=0, second=0, microsecond=0)
    t -= timedelta(hours=t.hour % 6)
    out = {}
    while valid_dt - t <= timedelta(hours=max_age_h):
        if t not in have:
            fp = os.path.join(ANA_CACHE_DIR, "ana_" + t.strftime("%Y%m%d%H") + ".geojson")
            if not os.path.exists(fp):
                try:
                    r = _rq.get(RAW_ANA_URL.format(ts=t.strftime("%Y%m%d%H")), timeout=20)
                    if r.status_code == 200 and len(r.content) > 50:
                        open(fp, "wb").write(r.content)
                except Exception:
                    pass
            if os.path.exists(fp):
                out[t] = fp
        t -= timedelta(hours=6)
    return out


def latest_ana(valid_dt, dwd_dir=None, max_age_h=None):
    """Самый свежий анализ DWD не позже valid_dt и не старше max_age_h."""
    max_age_h = DWD_ANA_MAX_AGE_H if max_age_h is None else max_age_h
    have = dict(ana_times(dwd_dir))
    try:
        have.update(_fetch_missing_ana(valid_dt, max_age_h, have))
    except Exception:
        pass
    cand = [t for t in have if t <= valid_dt and (valid_dt - t) <= timedelta(hours=max_age_h)]
    if not cand:
        return None, None
    t0 = max(cand)
    return t0, have[t0]


def _moving_avg(a, k=5):
    if len(a) < k:
        return a
    pad = k // 2
    ap = np.pad(a, ((pad, pad), (0, 0)), mode="edge")
    ker = np.ones(k) / k
    return np.column_stack([np.convolve(ap[:, j], ker, mode="valid") for j in range(a.shape[1])])


def _sample_flow(flow, sigma, x, y):
    v = ndimage.gaussian_filter(flow[0], sigma) if sigma > 0 else flow[0]
    u = ndimage.gaussian_filter(flow[1], sigma) if sigma > 0 else flow[1]
    c = np.vstack([y, x])
    return (ndimage.map_coordinates(u, c, order=1, mode="nearest"),
            ndimage.map_coordinates(v, c, order=1, mode="nearest"))


def advected_segs(valid_dt, alpha=None, sigma=None, dwd_dir=None, step_km=15.0, log=print):
    """Линии анализа DWD, перенесённые на valid_dt по облачности. Возвращает (segs, info) в формате render_transparent_fronts
    (xy, kind[по точкам], nx, ny, km) или (None, info) если анализа/кадров нет. Виды: cold/warm/occl/stat."""
    alpha = ALPHA_DEFAULT if alpha is None else alpha
    sigma = SIGMA_DEFAULT if sigma is None else sigma
    t0, path = latest_ana(valid_dt, dwd_dir)
    if t0 is None:
        return None, {"error": "нет анализа DWD не старше %d ч" % DWD_ANA_MAX_AGE_H}
    hours = int(round((valid_dt - t0).total_seconds() / 3600.0))
    lines = load_geojson_lines(path)
    if not lines:
        return None, {"error": "анализ DWD без линий", "base_ana": t0.isoformat()}
    # кадры T0..valid (последние 25 мин ещё не опубликованы — недостающий хвост добираем «инерцией» последнего потока)
    frames, steps_real = [], 0
    for h in range(hours + 1):
        try:
            frames.append(fetch_ir(t0 + timedelta(hours=h)))
        except Exception as e:
            log(f"DWD-слой: ИК {t0 + timedelta(hours=h):%d.%m %H}Z недоступен ({str(e)[:80]})")
            break
    flows = [flow_step(frames[i], frames[i + 1]) for i in range(len(frames) - 1)]
    steps_real = len(flows)
    if not flows:  # срок анализа = текущий час: для направления движения берём поток за предыдущий час
        try:
            f0, f1 = fetch_ir(t0 - timedelta(hours=1)), fetch_ir(t0)
            motion_flow = flow_step(f0, f1)
        except Exception:
            motion_flow = None
    else:
        motion_flow = flows[-1]
    chain = list(flows)
    while len(chain) < hours and motion_flow is not None:   # хвост — инерция последнего потока
        chain.append(motion_flow)
    segs = []
    kx0 = 111.32
    for kind, line in lines:
        pts = densify(line, step_km)
        if len(pts) < 3:
            continue
        moved = advect_points(pts, chain, alpha=alpha, sigma=sigma) if chain else pts.copy()
        moved = _moving_avg(moved, 5)
        n = len(moved)
        # направление движения линии: сглаженный последний поток в точках линии (в долготно-широтных градусах)
        if motion_flow is not None:
            x, y = lonlat_to_px(moved[:, 0], moved[:, 1])
            du, dv = _sample_flow(motion_flow, sigma, x, y)
            mdx = du / (W // DS) * (BBOX[2] - BBOX[0])
            mdy = -dv / (H // DS) * (BBOX[3] - BBOX[1])
        else:
            mdx, mdy = np.ones(n), np.zeros(n)
        kxs = kx0 * np.cos(np.radians(moved[:, 1]))
        tx = np.gradient(moved[:, 0]) * kxs
        ty = np.gradient(moved[:, 1]) * kx0
        tn = np.hypot(tx, ty) + 1e-9
        nxk, nyk = -ty / tn, tx / tn                       # единичная нормаль (км-пространство)
        dot = nxk * (mdx * kxs) + nyk * (mdy * kx0)         # знак: на какой стороне движение
        sgn = np.where(dot >= 0, 1.0, -1.0)
        if kind == "warm":
            sgn = -sgn                                      # рендерер для warm рисует значки в сторону -n
        nxk, nyk = nxk * sgn, nyk * sgn
        nx_deg, ny_deg = nxk / np.maximum(kxs, 1e-6), nyk / kx0   # в градусы; рендерер сам учтёт пиксельные масштабы
        nm = np.hypot(nx_deg, ny_deg) + 1e-12
        seg_km = float(np.sum(np.hypot(np.diff(moved[:, 0]) * kxs[:-1], np.diff(moved[:, 1]) * kx0)))
        segs.append({"xy": moved, "kind": np.array([kind] * n), "nx": nx_deg / nm, "ny": ny_deg / nm, "km": seg_km})
    try:
        cutoff = time.time() - 3 * 86400
        for fn in os.listdir(CACHE):
            fp = os.path.join(CACHE, fn)
            if fn.endswith(".npy") and os.path.getmtime(fp) < cutoff:
                os.remove(fp)
    except Exception:
        pass
    info = {"base_ana": t0.isoformat(), "hours_from_ana": hours, "flow_steps_real": steps_real,
            "alpha": alpha, "sigma": sigma, "lines": len(segs)}
    return segs, info


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "validate":
        step = int(sys.argv[sys.argv.index("--step") + 1]) if "--step" in sys.argv else 4
        out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else "/tmp/adv_validation.json"
        rows = validate(step=step, out_path=out)
        summarize(rows)
    elif len(sys.argv) >= 3 and sys.argv[1] == "summary":
        summarize(json.load(open(sys.argv[2])))
    else:
        print(__doc__)
