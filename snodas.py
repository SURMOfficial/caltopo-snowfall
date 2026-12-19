"""Snow on the ground now: NOAA's daily SNODAS analysis, about 1 km cells, lower 48 and southern Canada."""
import gzip
import io
import re
import tarfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from rasterio.fill import fillnodata
from rasterio.transform import from_origin

import nbm

BASE = "https://noaadata.apps.nsidc.org/NOAA/G02158/unmasked"
DEPTH = "ssmv11036"   # product code of snow depth
OLDEST = 4            # days; after that no map is better than an old one


def _url(day):
    return f"{BASE}/{day:%Y}/{day:%m}_{day:%b}/SNODAS_unmasked_{day:%Y%m%d}.tar"


def read(raw):
    """(inches, transform, time) from one day's archive. NaN where there is no estimate, such as the sea."""
    with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
        parts = {n.rsplit(".", 2)[1]: gzip.decompress(tar.extractfile(n).read()) for n in tar.getnames() if DEPTH in n}
    head = dict(re.findall(r"^(.+?): +(.+?)\s*$", parts["txt"].decode("latin-1"), re.M))
    if head["Data units"].split() != ["Meters", "/", "1000.000000"] or head["Data bytes per pixel"] != "2":
        raise RuntimeError("the snow depth file has a new format")
    rows, cols = int(head["Number of rows"]), int(head["Number of columns"])
    mm = np.frombuffer(parts["dat"], ">i2").reshape(rows, cols).astype("float32")
    mm[mm < 0] = np.nan
    transform = from_origin(float(head["Minimum x-axis coordinate"]), float(head["Maximum y-axis coordinate"]),
                            float(head["X-axis resolution"]), float(head["Y-axis resolution"]))
    at = datetime(*(int(head[f"Start {p}"]) for p in ("year", "month", "day", "hour")), tzinfo=timezone.utc)
    return mm / 25.4, transform, at


def newest(now, get):
    for back in range(OLDEST + 1):
        try:
            raw = get(_url(now - timedelta(days=back)))
        except LookupError:
            continue
        return read(raw)
    raise LookupError(f"no snow depth in the {OLDEST} days before {now:%Y-%m-%d}")


def without_glaciers(inches, summer):
    """On glaciers the analysis piles up snow year after year, up to 1290 inches, the most the file can hold.
    Estimate cells that still had snow in late summer from the cells around them."""
    old = np.nan_to_num(summer) >= 1
    good = np.isfinite(inches) & ~old
    around = fillnodata(np.where(good, inches, 0).astype("float32"), mask=good.astype("uint8"), max_search_distance=40)
    return np.where(old, around, inches)


def heights(path=Path(__file__).with_name("depth-heights.npz")):
    """{id: ground height in meters of the cells around each ski area, the middle one being its own}. Made from the
    Terrain Tiles on AWS. It has to be made again when resorts.json or the analysis's grid changes."""
    with np.load(path) as f:
        return dict(zip(f["ids"].tolist(), f["height"].astype("float32")))


def at_heights(inches, ground, lat, wanted):
    """Inches at each wanted height, from a line through the depths of the cells nearby: closer cells count more.

    inches, ground: the same block of cells, with the place in the middle one. The line is drawn toward level where
    the heights hardly differ, and followed for at most 150 m beyond the cells."""
    good = np.isfinite(inches)
    r, c = inches.shape[0] // 2, inches.shape[1] // 2
    y, x = np.mgrid[-r:r + 1, -c:c + 1] * 0.926   # km
    weight = np.exp(-(y ** 2 + (x * np.cos(np.radians(lat))) ** 2) / 9) * good
    deep, total = np.where(good, inches, 0), weight.sum()
    height, depth = (weight * ground).sum() / total, (weight * deep).sum() / total
    slope = (weight * (ground - height) * (deep - depth)).sum() / ((weight * (ground - height) ** 2).sum() + total * 50 ** 2)
    reach = np.clip(wanted, ground[good].min() - 150, ground[good].max() + 150)
    return np.clip(depth + slope * (reach - height), 0, deep.max() * 1.25)


def at(places, inches, transform, ground=None):
    """{id: {"base", "middle", "upper": inches}} at each place the map covers, which leaves out Alaska."""
    out, ground = {}, heights() if ground is None else ground
    for p in places:
        row, col = int((p["lat"] - transform.f) // transform.e), int((p["lon"] - transform.c) // transform.a)
        if not (0 <= row < inches.shape[0] and 0 <= col < inches.shape[1] and np.isfinite(inches[row, col])):
            continue
        deep, near = [inches[row, col]] * 3, ground.get(p["id"])
        if near is not None:
            r, c = near.shape[0] // 2, near.shape[1] // 2
            block = inches[max(row - r, 0):row + r + 1, max(col - c, 0):col + c + 1]
            if block.shape == near.shape:
                deep = at_heights(block, near, p["lat"], [p["base"], (p["base"] + p["top"]) / 2, p["top"]])
        out[p["id"]] = {k: round(float(v), 1) for k, v in zip(("base", "middle", "upper"), deep)}
    return out


def load(now, get=nbm._get):
    """(inches, transform, time) for the newest day available."""
    inches, transform, at = newest(now, get)
    summer = datetime(now.year, 8, 25, tzinfo=timezone.utc)
    if now < summer + timedelta(days=1):
        summer = summer.replace(year=now.year - 1)
    return without_glaciers(inches, newest(summer, get)[0]), transform, at
