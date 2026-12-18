"""Read snowfall forecasts from the NWS National Blend of Models (NBM)."""
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import numpy as np
from rasterio.io import MemoryFile

BASE = "https://noaa-nbm-grib2-pds.s3.amazonaws.com"
HOURS = list(range(6, 169, 6))
DAYS = (3, 7)
INCHES_PER_METER = 1 / 0.0254


def _url(run, hour):
    return f"{BASE}/blend.{run:%Y%m%d}/{run:%H}/core/blend.t{run:%H}z.core.f{hour:03d}.co.grib2"


def _get(url, byte_range=None):
    headers = {}
    if byte_range:
        start, end = byte_range
        headers["Range"] = f"bytes={start}-{'' if end is None else end}"
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
                if byte_range and r.status != 206:
                    raise RuntimeError(f"server ignored the byte range for {url}")
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                raise LookupError(f"not available: {url}") from e
            if attempt == 3:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == 3:
                raise
        time.sleep(2 ** attempt)


def fetch_idx(run, hour):
    return _get(_url(run, hour) + ".idx").decode()


def find_record(idx, hour):
    """Byte range of the plain 6-hour snowfall amount (not a percentile or probability)."""
    lines = idx.strip().splitlines()
    want = re.compile(rf":ASNOW:surface:{hour - 6}-{hour} hour acc fcst:$")
    for i, line in enumerate(lines):
        if want.search(line.strip()):
            end = int(lines[i + 1].split(":")[1]) - 1 if i + 1 < len(lines) else None
            return int(line.split(":")[1]), end
    raise LookupError(f"no 6-hour snowfall record for hour {hour}")


def pick_run(now, fetch_idx=fetch_idx):
    """Newest 00/06/12/18Z run that has all 28 six-hour amounts."""
    newest = now.replace(hour=now.hour // 6 * 6, minute=0, second=0, microsecond=0)
    for back in range(5):
        run = newest - timedelta(hours=6 * back)
        try:
            with ThreadPoolExecutor(8) as pool:
                found = list(pool.map(lambda h: find_record(fetch_idx(run, h), h), HOURS))
            return run, dict(zip(HOURS, found))
        except LookupError as e:
            print(f"Skipping run {run:%Y-%m-%d %H}Z: {e}")
    raise RuntimeError("no complete NBM run in the last 24 hours")


def sum_inches(grids):
    """Total each period. A cell missing at any step stays missing."""
    return {d: sum(grids[h] for h in HOURS if h <= d * 24) * INCHES_PER_METER for d in DAYS}


def load_totals(run, ranges):
    with ThreadPoolExecutor(8) as pool:
        blobs = dict(zip(HOURS, pool.map(lambda h: _get(_url(run, h), ranges[h]), HOURS)))
    grids = {}
    for hour, blob in blobs.items():
        if blob[:4] != b"GRIB" or blob[-4:] != b"7777":
            raise RuntimeError(f"damaged data for hour {hour}")
        with MemoryFile(blob) as mem, mem.open() as ds:
            tags = ds.tags(1)
            valid = int(tags["GRIB_VALID_TIME"].split()[0])
            if (tags["GRIB_ELEMENT"], tags["GRIB_UNIT"]) != ("SnowAmt06", "[m]") \
                    or valid != int((run + timedelta(hours=hour)).timestamp()):
                raise RuntimeError(f"unexpected data for hour {hour}: {tags}")
            grids[hour] = ds.read(1, masked=True).astype("float32").filled(np.nan)
            crs, transform = ds.crs, ds.transform
    return sum_inches(grids), crs, transform
