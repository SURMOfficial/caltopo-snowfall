"""Snow that has already fallen: the 72 hours before the forecast starts, in 6-hour steps.

Lower 48: NOAA's National Snowfall Analysis, made from snowfall reports, gauges, radar and models, about 2.5 miles per cell.
Elsewhere, and for the last hours it does not cover yet: the first 6 hours of each NWS blend run, so a short-range forecast.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import numpy as np
from rasterio.io import MemoryFile
from rasterio.warp import Resampling, reproject

import models
import nbm
import resorts
import terrain

BASE = "https://www.nohrsc.noaa.gov/snowfall_v2/data"
STEPS = 12          # of 6 hours
DAYS = (1, 2, 3)


def _url(end, hours):
    return f"{BASE}/{end:%Y%m}/sfav2_CONUS_{hours}h_{end:%Y%m%d%H}.tif"


def read(raw):
    """(inches, crs, transform), NaN where there is no analysis"""
    with MemoryFile(raw) as mem, mem.open() as ds:
        a = ds.read(1).astype("float32")
        if ds.crs is None or ds.crs.to_epsg() != 4326 or abs(ds.res[0] - 0.04) > 1e-6:
            raise RuntimeError("the snowfall analysis has a new format")
        a[~(a >= 0)] = np.nan
        if not np.isfinite(a).any() or np.nanmax(a) > 200:
            raise RuntimeError("the snowfall analysis has odd amounts")
        return a, ds.crs, ds.transform


def analysis(end, hours, get=nbm._get):
    """One analysis, or None when it is not there (yet)"""
    try:
        return read(get(_url(end, hours)))
    except (LookupError, OSError, RuntimeError) as e:
        print(f"No {hours}-hour snowfall analysis to {end:%Y-%m-%d %H}Z: {e!r}")
        return None


def split(total, parts):
    """Spread a day's total over its 6-hour parts by how much each of them has; evenly where they have none."""
    whole = sum(parts)
    some = whole > 0.05
    return [total * np.where(some, p / np.where(some, whole, 1), 1 / len(parts)) for p in parts]


def combine(ends, guess, six, newest, days):
    """(inches of each step, time the analysis reaches): measured where it can be, the blend elsewhere.

    ends: when each step ends; guess: the blend's amounts; six: {end: 6-hour analysis}
    newest, days: the end of the daily analyses and their 24, 48 and 72-hour totals, or None. All on one grid."""
    best = {e: six.get(e) for e in ends}
    if days:
        one, two, three = days
        # Longer totals can be a little smaller than shorter ones, as each is worked out by itself
        for k, total in enumerate((one, np.maximum(two - one, 0), np.maximum(three - np.maximum(two, one), 0))):
            steps = [newest - timedelta(hours=24 * k + 6 * i) for i in range(4)]
            known = [six.get(e) for e in steps]
            if any(p is None for p in known):
                known = [np.ones_like(total)] * 4
            best |= dict(zip(steps, split(total, known)))
    reach = max((e for e in ends if best.get(e) is not None), default=None)
    return [g if best.get(e) is None else np.where(np.isfinite(best[e]), best[e], g) for e, g in zip(ends, guess)], reach


def blend(run, area="co"):
    """[(inches, crs, transform)] of the 12 steps before `run`, from the blend's own first hours."""
    def one(end):
        for hour in (6, 12, 18):   # a missing run: the one before it
            began = end - timedelta(hours=hour)
            try:
                grid, crs, transform = nbm.read_amount(began, hour, nbm.find_record(nbm.fetch_idx(began, hour, area), hour), area)
                return grid * nbm.INCHES_PER_METER, crs, transform
            except LookupError:
                continue
        raise LookupError(f"no blend for the 6 hours to {end:%Y-%m-%d %H}Z")
    with ThreadPoolExecutor(6) as pool:
        return list(pool.map(one, step_ends(run)))


def step_ends(run):
    return [run - timedelta(hours=6 * (STEPS - 1 - i)) for i in range(STEPS)]


def load(run, get=nbm._get):
    """(12 grids of inches, crs, transform, where the analysis is used, time it reaches or None) on the blend's main grid"""
    got = blend(run)
    _, crs, transform = got[0]
    shape = got[0][0].shape

    def onto(a):
        if a is None:
            return None
        out = np.full(shape, np.nan, "float32")
        reproject(np.where(np.isfinite(a[0]), a[0], -9999), out, src_crs=a[1], src_transform=a[2], src_nodata=-9999,
                  dst_crs=crs, dst_transform=transform, dst_nodata=np.nan, resampling=Resampling.bilinear)
        return out
    newest = days = None
    at = run.replace(hour=run.hour // 12 * 12)
    for back in range(4):
        end = at - timedelta(hours=12 * back)
        found = []
        for h in (24, 48, 72):
            found.append(analysis(end, h, get))
            if found[-1] is None:
                break
        else:
            newest, days = end, [onto(a) for a in found]
            break
    ends = step_ends(run)
    wanted = ends if newest is None else [newest - timedelta(hours=6 * i) for i in range(STEPS)] + [e for e in ends if e > newest]
    with ThreadPoolExecutor(4) as pool:
        six = {e: onto(a) for e, a in zip(wanted, pool.map(lambda e: analysis(e, 6, get), wanted)) if a is not None}
    steps, reach = combine(ends, [g[0] for g in got], six, newest, days)
    some = days[0] if days else next(iter(six.values()), None)
    return steps, crs, transform, np.zeros(shape, bool) if some is None else np.isfinite(some), reach


def totals(steps):
    """{days: inches in the last so many days}"""
    return {d: sum(steps[-4 * d:]) for d in DAYS}


def weather(run, get=models._gfs):
    """([{"snow", "precip", "temp"} of each step], grid): what the GFS had for those hours, from runs just before them"""
    def one(end):
        for hour in (6, 12):   # a missing run: the one before it
            began = end - timedelta(hours=hour)
            try:
                (now, grid), (before, _) = get(began, hour), get(began, hour - 6)
                return {"snow": now["snow"], "precip": now["precip"], "temp": (now["temp"] + before["temp"]) / 2}, grid
            except LookupError:
                continue
        raise LookupError(f"no GFS for the 6 hours to {end:%Y-%m-%d %H}Z")
    with ThreadPoolExecutor(6) as pool:
        got = list(pool.map(one, step_ends(run)))
    return [g for g, _ in got], got[0][1]


def lift(places, weather, land, crs, transform):
    """{level: steps x places}: how many times the snow of a place's cell falls at each of its elevations.

    The same method as for the NWS blend in resorts.py: more precipitation higher up, and less of it as rain."""
    steps, grid = weather
    precip, height = land
    row, col = resorts.cells(places, crs, transform, height.shape)
    sample, cell = resorts.sampler(places), height[row, col]
    growth = resorts.wetter_with_height(precip, height, row, col)
    wetter, higher = (f[row, col] for f in terrain.differences(precip, height, crs, transform, models.STEP["gfs"]))
    fields = [[sample(s[k], grid) for k in ("snow", "precip", "temp")] for s in steps]

    def water(rise):
        more = wetter * np.clip(np.exp(growth * rise), 0.5, 2)
        return np.stack([terrain.adjust(np.maximum(s, 0), np.maximum(p, 0), t, more, higher + rise) for s, p, t in fields]) / 25.4
    here = water(0 * cell)
    base, top = (np.array([p[k] for p in places]) for k in ("base", "top"))
    return {level: np.clip((water(m - cell) + 0.005) / (here + 0.005), 0.25, 4)
            for level, m in (("base", base), ("middle", (base + top) / 2), ("upper", top))}


def at(places, steps, seen, reach, cells, lifts=None):
    """{id: {"in": {level: inches in each step}, "to": time the measurements reach, or None}}

    Without lifts, "in" is one list for all elevations."""
    row, col = cells
    amounts = np.nan_to_num(np.stack([s[row, col] for s in steps]))
    short = lambda a, i: [round(float(v), 2) for v in a[:, i]]
    levels = {k: amounts * f for k, f in lifts.items()} if lifts else None
    return {p["id"]: {"in": {k: short(a, i) for k, a in levels.items()} if levels else short(amounts, i),
                      "to": reach.isoformat() if reach and seen[row[i], col[i]] else None}
            for i, p in enumerate(places)}
