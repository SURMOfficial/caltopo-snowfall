"""Temperature, wind and sky for any point, in small files like those of spots.py. ski/point.js turns them
into values at a height: the page asks for the base, middle and upper elevation of a place.

Near the ground it is the NBM, every 3 hours for 8 days and then every 6 to day 11, averaged over 3x3 of its cells.
The GFS gives the temperature and wind of the open air at fixed heights, for how both change with elevation,
and carries the graphs on to day 15."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import numpy as np
from rasterio.io import MemoryFile
from rasterio.warp import transform_bounds

import models
import nbm
import spots

HOURS = [*range(3, 193, 3), *range(198, 265, 6)]
SKY = 48                                     # hours ahead with cloud cover, which is only shown for the present
FREE = list(range(0, 385, 6))
HEIGHTS = [0, 1000, 2000, 3000, 4000]        # m
PRESSURES = [1000, 900, 800, 700, 600]       # hPa, about those heights
COARSE, TILE = 3, 24                         # NBM cells in one of ours, and ours along each side of a file
WARM, WIND, CLOUD, WAY = 0.25, 0.25, 1, 0.5  # what one step of the stored whole numbers is worth: C, m/s, percent, m/s
RECORDS = {"temp": "TMP:2 m above ground", "wind": "WIND:10 m above ground", "gust": "GUST:10 m above ground", "sky": "TCDC:surface", "from": "WDIR:10 m above ground"}
FIELDS = ("temp", "wind", "gust", "sky", "east", "north")   # east and north: the wind as two parts, which can be averaged


def coarsen(a):
    """Average of each 3x3 cells; a part at the far edges is averaged too."""
    rows, cols = (-(-n // COARSE) * COARSE for n in a.shape)
    a = np.pad(a, ((0, rows - a.shape[0]), (0, cols - a.shape[1])), mode="edge")
    return a.reshape(rows // COARSE, COARSE, cols // COARSE, COARSE).mean(axis=(1, 3))


def celsius(a):
    return a - 273.15 if np.nanmax(a) > 150 else a


def surface(run, hour, area="co"):
    """{field: whole numbers on the coarse grid} from the NBM"""
    lines, raw, got = nbm.fetch_idx(run, hour, area).strip().splitlines(), {}, {}
    for name, record in RECORDS.items():
        if name == "sky" and hour > SKY:
            continue
        at = next((i for i, l in enumerate(lines) if l.strip().endswith(f":{record}:{hour} hour fcst:")), None)
        if at is None:
            raise LookupError(f"no {record} for hour {hour}")
        end = int(lines[at + 1].split(":")[1]) - 1 if at + 1 < len(lines) else None
        with MemoryFile(nbm._get(nbm._url(run, hour, area), (int(lines[at].split(":")[1]), end))) as mem, mem.open() as ds:
            a = ds.read(1, masked=True).astype("float32")
        if np.ma.getmaskarray(a).any():
            a = a.filled(a.mean())
        raw[name] = a = np.asarray(a)
        if name == "from":
            continue
        a = coarsen(a)
        got[name] = spots.whole(celsius(a), "int16", WARM) if name == "temp" else spots.whole(a, "uint8", CLOUD if name == "sky" else WIND)
    way = np.radians(raw["from"])   # where it comes from, so the parts are minus
    for name, part in (("east", np.sin), ("north", np.cos)):
        got[name] = spots.whole(coarsen(-raw["wind"] * part(way)), "int8", WAY)
    return got


def at_heights(values, heights):
    """Levels x grid to HEIGHTS x grid, straight lines in between; the nearest level's value beyond them."""
    out = []
    for z in HEIGHTS:
        v = values[0].copy()
        for lo in range(len(values) - 1):
            f = np.clip((z - heights[lo]) / np.maximum(heights[lo + 1] - heights[lo], 1), 0, 1)
            v = np.where(z > heights[lo], values[lo] + f * (values[lo + 1] - values[lo]), v)
        out.append(v)
    return np.stack(out)


def free_air(run, hour):
    """(C, m/s, m/s to the east, to the north) at HEIGHTS from the GFS, and the grid"""
    url = f"https://noaa-gfs-bdp-pds.s3.amazonaws.com/gfs.{run:%Y%m%d}/{run:%H}/atmos/gfs.t{run:%H}z.pgrb2.0p50.f{hour:03d}"
    idx = nbm._get(url + ".idx").decode()
    read = lambda name, mb: models._read(nbm._get(url, models._record(idx, rf":{name}:{mb} mb:")), hour)
    temp, height, east, north = ([read(name, mb) for mb in PRESSURES] for name in ("TMP", "HGT", "UGRD", "VGRD"))
    grid, (temp, height, east, north) = temp[0][1], (np.stack([a for a, _ in v]) for v in (temp, height, east, north))
    return (spots.whole(at_heights(celsius(temp), height), "int16", WARM),
            spots.whole(at_heights(np.hypot(east, north), height), "uint8", WIND),
            spots.whole(at_heights(east, height), "int8", WAY), spots.whole(at_heights(north, height), "int8", WAY), grid)


def load_free(run, read=free_air):
    """(hours after the NBM run, C, m/s, east, north, grid) from the newest GFS run that is complete"""
    for late in (0, 6, 12, 18):
        began = run - timedelta(hours=late)
        try:
            read(began, FREE[-1])
        except LookupError as e:
            print(f"Skipping GFS winds from {began:%Y-%m-%d %H}Z: {e}")
            continue
        hours = [h for h in FREE if h >= late]
        with ThreadPoolExecutor(8) as pool:
            got = list(pool.map(lambda h: read(began, h), hours))
        return [h - late for h in hours], *(np.stack([g[i] for g in got]) for i in range(4)), got[0][4]
    raise RuntimeError("no complete GFS run")


def load_surface(run, read=surface):
    """(hours, {field: hours x grid}); ends at the first hour after a week that is missing"""
    def one(h):
        try:
            return read(run, h)
        except LookupError:
            if h <= 168:
                raise
            return None
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(one, HOURS))
    count = next((i for i, g in enumerate(got) if g is None), len(got))
    return HOURS[:count], {f: np.stack([g[f] for g in got[:count] if f in g]) for f in FIELDS}


def publish(out, run, height, crs, transform, near, free):
    """near: from load_surface; free: from load_free. Returns the number of files."""
    out.mkdir(parents=True, exist_ok=True)
    (hours, fields), (later, warm, wind, east, north, grid) = near, free
    low = coarsen(height)
    scales = {"temp": WARM, "wind": WIND, "gust": WIND, "sky": CLOUD, "east": WAY, "north": WAY}
    arrays = {k: (a, scales[k]) for k, a in fields.items()} | {"height": (spots.whole(low, "int16", 1), 1)}
    size = TILE * COARSE

    def cut(a, r, c):
        got = a[..., r:r + TILE, c:c + TILE]
        return np.pad(got, [(0, 0)] * (a.ndim - 2) + [(0, TILE - got.shape[-2]), (0, TILE - got.shape[-1])])

    def tile(at):
        r, c = at
        if cut(low, r, c).max() <= 0:   # all sea
            return None
        x, y = transform.c + c * COARSE * transform.a, transform.f + r * COARSE * transform.e
        bounds = transform_bounds(crs, "EPSG:4326", x, y + size * transform.e, x + size * transform.a, y, densify_pts=64)
        if spots.outside(bounds):
            return None
        part, corner = spots.patch(grid, bounds)
        parts = {k: (cut(a, r, c), scale) for k, (a, scale) in arrays.items()}
        # time by height by place, as one leading axis for the page
        parts |= {k: (a[(..., *part)].reshape(-1, *a[(0, 0, *part)].shape), scale) for k, a, scale in (("warm", warm, WARM), ("blow", wind, WIND), ("to-east", east, WAY), ("to-north", north, WAY))}
        name = f"{r // TILE}-{c // TILE}"
        (out / f"{name}.bin").write_bytes(spots.pack(parts, {"grids": {"free": corner}}))
        return name
    corners = [(r, c) for r in range(0, low.shape[0], TILE) for c in range(0, low.shape[1], TILE)]
    with ThreadPoolExecutor(4) as pool:
        names = [n for n in pool.map(tile, corners) if n]
    (out / "index.json").write_text(json.dumps({
        "start": run.isoformat(), "hours": hours, "free": later, "heights": HEIGHTS, "tile": size, "coarse": COARSE,
        "projection": spots.projection(crs), "transform": list(transform)[:6], "shape": height.shape, "tiles": names}, separators=(",", ":")), encoding="utf8")
    return len(names)
