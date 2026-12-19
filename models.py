"""Other snowfall forecasts: ECMWF, GFS and Canada's GDPS.

These give the water in the snow, not its depth. Depth comes from the NBM's
forecast snow-to-liquid ratio at the same place and time.
"""
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import eccodes
import numpy as np
from affine import Affine
from rasterio.io import MemoryFile
from rasterio.warp import Resampling, reproject

import nbm
import terrain
import timing

HOURS = nbm.HOURS
EXTRA = [174, 180, 186, 192]   # so a run older than the NBM's still covers its 7 days
STEP = {"ecmwf": 0.1, "gfs": 0.25, "gdps": 0.15}  # grid, degrees
AREA = terrain.AREA  # west, south, east, north: plenty around the map
NAMES = {"ecmwf": "ECMWF (Euro)", "gfs": "GFS", "gdps": "GDPS (Canada)"}


_DECODING = threading.Lock()   # eccodes crashes or hangs when threads decode at once


def snow_ratio(slr):
    """Inches of snow per inch of water. Where the NBM has no snow to go by, assume 10."""
    slr = np.nan_to_num(np.asarray(slr, dtype="float32"), nan=0.0)
    return np.where(slr <= 0, 10, np.clip(slr, 5, 25)).astype("float32")


def ratio_hour(valid, nbm_run, last=HOURS[-1]):
    """NBM forecast hour covering a 6-hour step that ends at `valid`."""
    return int(min(max((valid - nbm_run).total_seconds() // 3600, HOURS[0]), last))


def _crop(grid, west, north, step):
    """Cut a global lat/lon grid (first row north, cell centers at west/north) to AREA."""
    cols = round(360 / step)
    first = round(((AREA[0] - west) % 360) / step)
    take = (first + np.arange(round((AREA[2] - AREA[0]) / step))) % cols
    top, bottom = round((north - AREA[3]) / step), round((north - AREA[1]) / step)
    left = west + first * step
    left -= 360 * round((left - AREA[0]) / 360)
    return (grid[top:bottom][:, take].astype("float32"),
            Affine(step, 0, left - step / 2, 0, -step, north - top * step + step / 2))


def _read(blob, hour):
    if blob[:4] != b"GRIB" or blob[-4:] != b"7777":
        raise RuntimeError(f"damaged data for hour {hour}")
    with MemoryFile(blob) as mem, mem.open() as ds:
        a, t = ds.read(1), ds.transform
    return _crop(a, t.c + t.a / 2, t.f + t.e / 2, t.a)


def _record(idx, pattern):
    lines = idx.strip().splitlines()
    for i, line in enumerate(lines):
        if re.search(pattern, line):
            return int(line.split(":")[1]), int(lines[i + 1].split(":")[1]) - 1
    raise LookupError(f"no record matching {pattern}")


# Each of these returns {"snow", "precip": mm of water in the 6 hours, "temp": K at the end} and the grid.
# Hour 0 has only a temperature. With span=3 it is the water in the first 3 hours of a step, without a temperature.

def _gfs(run, hour, span=6):
    url = (f"https://noaa-gfs-bdp-pds.s3.amazonaws.com/gfs.{run:%Y%m%d}/{run:%H}/atmos/"
           f"gfs.t{run:%H}z.pgrb2.0p25.f{hour:03d}")
    idx = nbm._get(url + ".idx").decode()
    read = lambda pattern: _read(nbm._get(url, _record(idx, pattern)), hour)
    got = {}
    if span == 6:
        temp, transform = read(":TMP:2 m above ground:")
        got["temp"] = temp + 273.15 if temp.max() < 150 else temp   # the reader gives Celsius
    if hour:
        over = f"{hour - span}-{hour} hour"
        got["precip"], transform = read(f":APCP:surface:{over} acc fcst:")
        got["snow"] = got["precip"] * read(f":CSNOW:surface:{over} ave fcst:")[0]
    return got, transform


def _gdps(run, hour, span=6):
    url = (f"https://dd.weather.gc.ca/{run:%Y%m%d}/WXO-DD/model_gdps/15km/{run:%H}/{hour:03d}/"
           f"{run:%Y%m%dT%H}Z_MSC_GDPS_%s_LatLon0.15_PT{hour:03d}H.grib2")
    got = {}
    if span == 6:
        temp, transform = _read(nbm._get(url % "AirTemp_AGL-2m"), hour)
        got["temp"] = temp + 273.15 if temp.max() < 150 else temp
    if hour:
        got["precip"], transform = _read(nbm._get(url % f"Precip-Accum{span}h_Sfc"), hour)
        got["snow"] = _read(nbm._get(url % f"Snow-Accum{span}h_Sfc"), hour)[0]
    return got, transform


# The same files in two places, because the Amazon copy sometimes turns requests away
ECMWF = ("https://storage.googleapis.com/ecmwf-open-data", "https://ecmwf-forecasts.s3.eu-central-1.amazonaws.com")


def _ecmwf_total(run, hour):
    try:
        return _ecmwf_from(ECMWF[0], run, hour)
    except (OSError, LookupError) as e:   # OSError covers every network and HTTP error
        print(f"ECMWF hour {hour}: trying the second copy after {e!r}")
        return _ecmwf_from(ECMWF[1], run, hour)


def _ecmwf_from(root, run, hour):
    """Like the others, but water is the total since the start of the run."""
    url = (f"{root}/{run:%Y%m%d}/{run:%H}z/ifs/0p1/oper/"
           f"{run:%Y%m%d%H}0000-{hour}h-oper-fc-sfc")
    found = {}
    for line in nbm._get(url + ".index").decode().splitlines():
        rec = json.loads(line)
        if rec["levtype"] == "sfc":
            found[rec["param"]] = rec["_offset"], rec["_offset"] + rec["_length"] - 1
    got = {}
    for name, param in {"temp": "2t", "precip": "tp", "snow": "sf"}.items():
        if name != "temp" and not hour:
            continue
        if param not in found:
            raise LookupError(f"no {param} record for hour {hour}")
        blob = nbm._get(url + ".grib2", found[param])
        with _DECODING:
            got[name], transform = _decode_ecmwf(blob, hour, param)
    return got, transform


def _decode_ecmwf(blob, hour, param):
    msg = eccodes.codes_new_from_message(blob)   # rasterio cannot unpack this compression
    try:
        key = lambda k: eccodes.codes_get(msg, k)
        units, steps, scale = ("K", str(hour), 1) if param == "2t" else (
            {"sf": "m of water equivalent", "tp": "m"}[param], f"0-{hour}", 1000)
        if key("units") != units or str(key("stepRange")) != steps or key("jScansPositively"):
            raise RuntimeError(f"unexpected ECMWF {param} for hour {hour}: {key('units')}, {key('stepRange')}")
        grid = eccodes.codes_get_values(msg).reshape(key("Nj"), key("Ni")) * scale
        return _crop(grid, key("longitudeOfFirstGridPointInDegrees"), key("latitudeOfFirstGridPointInDegrees"),
                     key("iDirectionIncrementInDegrees"))
    finally:
        eccodes.codes_release(msg)


def _load(model, run):
    """({hour: fields}, grid) with 6-hour water amounts and the average temperature of each step.

    After the second day "half" is the timing inside the step, where the model has 3-hour amounts."""
    fetch = {"gfs": _gfs, "gdps": _gdps, "ecmwf": _ecmwf_total}[model]
    fetch(run, HOURS[-1])   # fail fast when the run is not finished

    def one(h):
        try:
            return fetch(run, h)
        except LookupError:
            if h in EXTRA:
                return None
            raise
    hours = [0] + HOURS + EXTRA

    def early(h):   # the first 3 hours of the step ending at h; worth having, not worth failing for
        if model == "ecmwf" and h > 144:   # 6-hour steps from here
            return None
        try:
            return _ecmwf_total(run, h - 3)[0] if model == "ecmwf" else fetch(run, h - 3, 3)[0]
        except (LookupError, OSError, RuntimeError) as e:
            print(f"No 3-hour {model} amounts for hour {h - 3}: {e!r}")
            return None
    split = [h for h in hours if h > 6 * timing.EARLY]
    with ThreadPoolExecutor(8) as pool:
        got, firsts = pool.map(one, hours), pool.map(early, split)
        got, firsts = dict(zip(hours, got)), dict(zip(split, firsts))
    steps = {}
    for h in hours[1:]:
        if got[h] is None:
            break
        now, before = got[h][0], got[h - 6][0]
        steps[h] = {"temp": (now["temp"] + before["temp"]) / 2}
        for name in ("snow", "precip"):
            steps[h][name] = now[name] - before[name] if model == "ecmwf" and h > 6 else now[name]
        if (first := firsts.get(h)) is not None:
            if model == "ecmwf":
                first = {name: first[name] - before[name] for name in ("snow", "precip")}
            steps[h]["half"] = timing.half(first, steps[h])
    return steps, got[0][1]


def newest(model, now, load=_load):
    """Newest complete run from the last day and a half."""
    every = 6 if model == "gfs" else 12
    latest = now.replace(hour=now.hour // every * every, minute=0, second=0, microsecond=0)
    broken = None
    for back in range(36 // every + 1):
        run = latest - timedelta(hours=every * back)
        try:
            return (run, *load(model, run))
        except LookupError as e:
            print(f"Skipping {model} run {run:%Y-%m-%d %H}Z: {e}")
        except OSError as e:   # the server failed; an older run may still load, but do not wait on a dead one for long
            if broken:
                raise
            broken = e
            print(f"Skipping {model} run {run:%Y-%m-%d %H}Z: {e!r}")
    raise RuntimeError(f"no complete {model} run")


def load_ratios(nbm_run, beyond=(), area="co"):
    """{hour: snow ratio} for a week, plus whichever hours in `beyond` the run has."""
    def one(h):
        url = nbm._url(nbm_run, h, area)
        try:
            rng = _record(nbm._get(url + ".idx").decode(), f":SNOWLR:surface:{h} hour fcst:$")
            blob = nbm._get(url, rng)
        except LookupError:
            if h in HOURS:
                raise
            return None
        with MemoryFile(blob) as mem, mem.open() as ds:
            return snow_ratio(ds.read(1, masked=True).filled(0))
    hours = HOURS + list(beyond)
    with ThreadPoolExecutor(8) as pool:
        return {h: r for h, r in zip(hours, pool.map(one, hours)) if r is not None}


def _place(field, source, shape, crs, transform):
    out = np.zeros(shape, "float32")
    reproject(field, out, src_transform=source, src_crs="EPSG:4326",
              dst_transform=transform, dst_crs=crs, resampling=Resampling.bilinear)
    return out


def skip(run, nbm_run, last):
    """Hours of an older run to leave out, so its totals start with the NBM's: over 1 day, 12 hours matter a lot."""
    late = round((nbm_run - run).total_seconds() / 3600)
    return max(0, min(late, last - HOURS[-1]))


def depth_totals(steps, ratios, place, wetter, higher, late=0):
    """Two {days: inches} from hour `late` of the run: as the model has it, and adjusted for terrain.

    steps: {hour: fields}; ratios: {hour: snow ratio}; place: puts a field on the output grid."""
    def one(h):
        snow, precip, temp = (place(steps[h][k]) for k in ("snow", "precip", "temp"))
        per_inch = ratios[h] / 25.4
        return np.maximum(snow, 0) * per_inch, terrain.adjust(np.maximum(snow, 0), precip, temp, wetter, higher) * per_inch

    plain, adjusted = ({d: 0 for d in nbm.DAYS} for _ in range(2))
    with ThreadPoolExecutor(4) as pool:
        hours = [h + late for h in HOURS]
        for i in range(0, len(hours), 4):   # a few at a time, to save memory
            for h, (a, b) in zip(hours[i:i + 4], pool.map(one, hours[i:i + 4])):
                for d in nbm.DAYS:
                    if h - late <= d * 24:
                        plain[d], adjusted[d] = plain[d] + a, adjusted[d] + b
    return plain, adjusted


def load_totals(model, now, nbm_run, ratios, land, crs, transform, loaded=None):
    """loaded: what `newest` gave, to use it for a second area. Returns (run, start of the totals, {days: inches}, {days: inches adjusted for terrain}, steps, their grid); inches on the NBM's grid."""
    run, steps, source = loaded or newest(model, now)
    shape = ratios[HOURS[0]].shape
    matched = {h: ratios[ratio_hour(run + timedelta(hours=h), nbm_run)] for h in steps}
    late = skip(run, nbm_run, max(steps))
    plain, adjusted = depth_totals(steps, matched, lambda f: _place(f, source, shape, crs, transform),
                                   *terrain.differences(*land, crs, transform, STEP[model]), late)
    return run, run + timedelta(hours=late), plain, adjusted, steps, source


def mix(blend, others):
    """Half NWS blend, half average of the terrain-adjusted models: (amount, lowest, highest).

    This split had the steadiest scores against measured snow; see the backtest branch."""
    every = np.stack([blend, *others])
    return (blend + np.mean(others, axis=0)) / 2, every.min(axis=0), every.max(axis=0)
