"""
scripts/icon_eu_dwd_v1.py

Загрузка ICON-EU PMSL с НОВОГО opendata DWD (с декабря 2026): https://opendata.dwd.de/weather/nwp/v1/m/icon-eu/p/
Старый путь /weather/nwp/icon-eu/grib/ (regular-lat-lon, .bz2) отдаёт 404. В новом формате GRIB лежит на
нативной несетчатой сетке ICON (unstructured_grid, CCSDS, без bz2), координаты — отдельные параметры CLAT/CLON,
раны каждые 3 часа. Модуль переводит поле на регулярную сетку 0.0625° (Delaunay + линейная интерполяция) —
так же, как scripts/icon_front_very_far_snapshot.py. Используется экспериментами scripts/experiments/*.
"""
import math
import re
from datetime import datetime, timezone

import numpy as np
import requests

BASE = "https://opendata.dwd.de/weather/nwp/v1/m/icon-eu/p"
RES_DEG = 0.0625
RUN_HOURS = (0, 3, 6, 9, 12, 15, 18, 21)


def run_tag(run_dt):
    return run_dt.strftime("%Y-%m-%dT%H") + "%3A00"


def pmsl_url(run_dt, lead):
    return f"{BASE}/PMSL/r/{run_tag(run_dt)}/s/PT{int(lead):03d}H00M.grib2"


def static_url(name, run_dt):
    return f"{BASE}/{name}/r/{run_tag(run_dt)}/s/PT000H00M.grib2"


def list_runs(timeout=30):
    """Какие раны ICON-EU сейчас лежат на DWD (по листингу PMSL/r/), от старых к новым."""
    r = requests.get(f"{BASE}/PMSL/r/", timeout=timeout)
    r.raise_for_status()
    runs = []
    for name in re.findall(r'href="(\d{4}-\d{2}-\d{2}T\d{2})%3A00/"', r.text):
        runs.append(datetime.strptime(name, "%Y-%m-%dT%H").replace(tzinfo=timezone.utc))
    return sorted(runs)


def _values(content):
    import eccodes
    gid = eccodes.codes_new_from_message(content)
    try:
        meta = {
            "shortName": eccodes.codes_get(gid, "shortName"),
            "units": eccodes.codes_get(gid, "units"),
            "gridType": eccodes.codes_get(gid, "gridType"),
            "numberOfDataPoints": eccodes.codes_get(gid, "numberOfDataPoints"),
            "validityDate": eccodes.codes_get(gid, "validityDate"),
            "validityTime": eccodes.codes_get(gid, "validityTime"),
        }
        values = np.asarray(eccodes.codes_get_values(gid), dtype=np.float64)
    finally:
        eccodes.codes_release(gid)
    return values, meta


def load_clatlon(run_dt, timeout=60):
    """CLAT/CLON нативной сетки (градусы) из того же рана."""
    out = []
    for nm in ("CLAT", "CLON"):
        r = requests.get(static_url(nm, run_dt), timeout=timeout)
        if r.status_code != 200 or len(r.content) < 1000:
            raise RuntimeError(f"не скачал {nm}: http={r.status_code}")
        vals, _ = _values(r.content)
        if np.nanmax(np.abs(vals)) < 7.0:  # радианы -> градусы
            vals = np.degrees(vals)
        out.append(vals)
    return out[0], out[1]


def parse_pmsl_regular(raw_bytes, run_dt, bbox, pad_deg=1.0):
    """GRIB2 PMSL (нативная сетка) -> (grid_hpa 2D, lats_asc, lons_asc, meta) на регулярной сетке 0.0625° в bbox (west, south, east, north) + pad."""
    from scipy.interpolate import LinearNDInterpolator
    from scipy.spatial import Delaunay
    west, south, east, north = bbox
    values, meta = _values(raw_bytes)
    clat, clon = load_clatlon(run_dt)
    if len(clat) != len(values):
        raise RuntimeError(f"число точек поля {len(values)} != сетки CLAT/CLON {len(clat)}")
    m = 0.5 + pad_deg
    sel = (clat >= south - m) & (clat <= north + m) & (clon >= west - m) & (clon <= east + m)
    idx = np.where(sel)[0]
    tri = Delaunay(np.column_stack([clon[idx], clat[idx]]))
    lats = np.arange(math.ceil((south - pad_deg) / RES_DEG) * RES_DEG, north + pad_deg + 1e-9, RES_DEG)
    lons = np.arange(math.ceil((west - pad_deg) / RES_DEG) * RES_DEG, east + pad_deg + 1e-9, RES_DEG)
    LON, LAT = np.meshgrid(lons, lats)
    grid = LinearNDInterpolator(tri, values[idx])(LON, LAT)
    units = meta["units"].lower()
    if units in ("pa", "pascal", "pascals"):
        grid = grid / 100.0
        meta["converted_units"] = "Pa -> hPa (/100)"
    elif units == "hpa":
        meta["converted_units"] = "already hPa"
    else:
        raise RuntimeError(f"неожиданные единицы PMSL: {meta['units']}")
    meta.update({
        "source": "DWD opendata v1 (нативная сетка ICON-EU -> регулярная, Delaunay+linear)",
        "iDirectionIncrementInDegrees": RES_DEG,
        "jDirectionIncrementInDegrees": RES_DEG,
        "Ni": int(len(lons)), "Nj": int(len(lats)),
        "uniq_lat_count": int(len(lats)), "uniq_lon_count": int(len(lons)),
    })
    return grid, lats, lons, meta
