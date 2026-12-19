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

HOURS = nbm.HOURS
AREA = (-145, 15, -50, 62)  # west, south, east, north: plenty around the map
NAMES = {"ecmwf": "ECMWF (Euro)", "gfs": "GFS", "gdps": "GDPS (Canada)"}


_DECODING = threading.Lock()   # eccodes crashes or hangs when threads decode at once


def snow_ratio(slr):
    """Inches of snow per inch of water. Where the NBM has no snow to go by, assume 10."""
    slr = np.nan_to_num(np.asarray(slr, dtype="float32"), nan=0.0)
    return np.where(slr <= 0, 10, np.clip(slr, 5, 25)).astype("float32")


def ratio_hour(valid, nbm_run):
    """NBM forecast hour covering a 6-hour step that ends at `valid`."""
    return int(min(max((valid - nbm_run).total_seconds() // 3600, HOURS[0]), HOURS[-1]))


def total_inches(steps, ratios):
    """steps: {hour: mm of water in that 6 hours}; ratios: {hour: snow ratio}."""
    totals = {d: 0 for d in nbm.DAYS}
    for h in HOURS:
        depth = np.maximum(steps[h], 0) * ratios[h] / 25.4
        for d in nbm.DAYS:
            if h <= d * 24:
                totals[d] = totals[d] + depth
    return totals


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


def _gfs(run, hour):
    url = (f"https://noaa-gfs-bdp-pds.s3.amazonaws.com/gfs.{run:%Y%m%d}/{run:%H}/atmos/"
           f"gfs.t{run:%H}z.pgrb2.0p25.f{hour:03d}")
    idx = nbm._get(url + ".idx").decode()
    span = f"{hour - 6}-{hour} hour"
    rain, transform = _read(nbm._get(url, _record(idx, f":APCP:surface:{span} acc fcst:")), hour)
    share, _ = _read(nbm._get(url, _record(idx, f":CSNOW:surface:{span} ave fcst:")), hour)
    return rain * share, transform


def _gdps(run, hour):
    url = (f"https://dd.weather.gc.ca/{run:%Y%m%d}/WXO-DD/model_gdps/15km/{run:%H}/{hour:03d}/"
           f"{run:%Y%m%dT%H}Z_MSC_GDPS_Snow-Accum6h_Sfc_LatLon0.15_PT{hour:03d}H.grib2")
    return _read(nbm._get(url), hour)


def _ecmwf_total(run, hour):
    """Snowfall since the start of the run, in mm of water."""
    url = (f"https://ecmwf-forecasts.s3.eu-central-1.amazonaws.com/{run:%Y%m%d}/{run:%H}z/ifs/0p1/oper/"
           f"{run:%Y%m%d%H}0000-{hour}h-oper-fc-sfc")
    for line in nbm._get(url + ".index").decode().splitlines():
        rec = json.loads(line)
        if rec["param"] == "sf":
            break
    else:
        raise LookupError(f"no snowfall record for hour {hour}")
    blob = nbm._get(url + ".grib2", (rec["_offset"], rec["_offset"] + rec["_length"] - 1))
    with _DECODING:
        return _decode_ecmwf(blob, hour)


def _decode_ecmwf(blob, hour):
    msg = eccodes.codes_new_from_message(blob)   # rasterio cannot unpack this compression
    try:
        key = lambda k: eccodes.codes_get(msg, k)
        if key("units") != "m of water equivalent" or key("stepRange") != f"0-{hour}" or key("jScansPositively"):
            raise RuntimeError(f"unexpected ECMWF data for hour {hour}")
        grid = eccodes.codes_get_values(msg).reshape(key("Nj"), key("Ni")) * 1000
        return _crop(grid, key("longitudeOfFirstGridPointInDegrees"), key("latitudeOfFirstGridPointInDegrees"),
                     key("iDirectionIncrementInDegrees"))
    finally:
        eccodes.codes_release(msg)


def _each(fetch, run):
    fetch(run, HOURS[-1])   # fail fast when the run is not finished
    with ThreadPoolExecutor(8) as pool:
        got = dict(zip(HOURS, pool.map(lambda h: fetch(run, h), HOURS)))
    return {h: g for h, (g, _) in got.items()}, got[HOURS[0]][1]


def _load(model, run):
    if model != "ecmwf":
        return _each({"gfs": _gfs, "gdps": _gdps}[model], run)
    totals, transform = _each(_ecmwf_total, run)
    return {h: totals[h] - totals.get(h - 6, 0) for h in HOURS}, transform


def newest(model, now, load=_load):
    """Newest complete run from the last day and a half."""
    every = 6 if model == "gfs" else 12
    latest = now.replace(hour=now.hour // every * every, minute=0, second=0, microsecond=0)
    for back in range(36 // every + 1):
        run = latest - timedelta(hours=every * back)
        try:
            return (run, *load(model, run))
        except LookupError as e:
            print(f"Skipping {model} run {run:%Y-%m-%d %H}Z: {e}")
    raise RuntimeError(f"no complete {model} run")


def load_ratios(nbm_run):
    def one(h):
        url = nbm._url(nbm_run, h)
        rng = _record(nbm._get(url + ".idx").decode(), f":SNOWLR:surface:{h} hour fcst:$")
        with MemoryFile(nbm._get(url, rng)) as mem, mem.open() as ds:
            return snow_ratio(ds.read(1, masked=True).filled(0))
    with ThreadPoolExecutor(8) as pool:
        return dict(zip(HOURS, pool.map(one, HOURS)))


def load_totals(model, now, nbm_run, ratios, crs, transform):
    """(run, {days: inches}) on the NBM's grid."""
    run, steps, source = newest(model, now)

    def place(h):
        out = np.zeros(ratios[HOURS[0]].shape, "float32")
        reproject(steps[h], out, src_transform=source, src_crs="EPSG:4326",
                  dst_transform=transform, dst_crs=crs, resampling=Resampling.bilinear)
        return out

    with ThreadPoolExecutor(4) as pool:
        placed = dict(zip(HOURS, pool.map(place, HOURS)))
    matched = {h: ratios[ratio_hour(run + timedelta(hours=h), nbm_run)] for h in HOURS}
    return run, total_inches(placed, matched)
