"""The data behind the forecasts, cut into small files, so the page can make one for any point.

ski/point.js does the same sums in the browser as resorts.py does here; tests/test_spots.py compares them.
Each file is gzip: a 4-byte length, a JSON header, then the arrays it describes (little-endian).
"""
import gzip
import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from rasterio.warp import transform_bounds

import models
import outlook
import resorts
import terrain
import timing

TILE = 64    # NBM cells along each side of a file
BLOCK = 8    # ensemble cells along each side of a file
FIELDS = ("snow", "precip", "temp")
MM, KELVIN, INCH, RATIO = 0.01, 0.02, 0.01, 0.2   # what one step of the stored whole numbers is worth


def whole(a, kind, scale):
    info = np.iinfo(kind)
    return np.clip(np.rint(np.nan_to_num(a) / scale), info.min, info.max).astype(kind)


def pack(arrays, extra=None):
    """arrays: {name: (whole numbers, scale)}"""
    header, parts, at = {"arrays": {}} | (extra or {}), [], 0
    for name, (a, scale) in arrays.items():
        raw = a.astype(a.dtype.newbyteorder("<")).tobytes()
        raw += b"\0" * (len(raw) % 2)
        header["arrays"][name] = {"type": a.dtype.name, "shape": a.shape, "scale": scale, "at": at}
        parts.append(raw)
        at += len(raw)
    head = json.dumps(header, separators=(",", ":")).encode()
    head += b" " * (len(head) % 2)
    return gzip.compress(len(head).to_bytes(4, "little") + head + b"".join(parts), 6, mtime=0)


def growth(precip, height, reach=7):
    """resorts.wetter_with_height for every cell at once."""
    h, p = height.astype("float64"), np.log(np.maximum(precip, 1)).astype("float64")
    rows, cols = h.shape
    r, c = np.arange(rows), np.arange(cols)
    top, bottom = np.maximum(r - reach, 0), np.minimum(r + reach + 1, rows)
    left, right = np.maximum(c - reach, 0), np.minimum(c + reach + 1, cols)
    count = (bottom - top)[:, None] * (right - left)[None, :]

    def mean(a):
        s = np.pad(a.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
        return (s[bottom][:, right] - s[top][:, right] - s[bottom][:, left] + s[top][:, left]) / count
    mh, mp = mean(h), mean(p)
    return np.clip((mean(h * p) - mh * mp) / np.maximum(mean(h * h) - mh * mh, 2500), 0, 0.001)


def projection(crs):
    d = crs.to_dict()
    if d.get("proj") == "stere" and d["lat_0"] == 90 and "R" in d and "lat_ts" in d:   # Alaska
        return {"polar": d["lat_ts"], "lon0": d["lon_0"], "r": d["R"], "x0": d.get("x_0", 0), "y0": d.get("y_0", 0)}
    if d.get("proj") != "lcc" or d["lat_1"] != d.get("lat_2", d["lat_1"]) or "R" not in d:
        raise RuntimeError(f"unexpected map projection: {d}")
    return {"lat": d["lat_1"], "lat0": d["lat_0"], "lon0": d["lon_0"], "r": d["R"], "x0": d.get("x_0", 0), "y0": d.get("y_0", 0)}


def square(a, r, c):
    """One file's part of an array on the NBM grid; zeros past the edge."""
    got = a[..., r:r + TILE, c:c + TILE]
    short = [(0, 0)] * (a.ndim - 2) + [(0, TILE - got.shape[-2]), (0, TILE - got.shape[-1])]
    return np.pad(got, short) if any(s[1] for s in short) else got


def outside(bounds):
    """Whether a file would reach past 180 degrees west, where the models' grids are cut, or past their other edges."""
    west, south, east, north = bounds
    return west > east or west < terrain.AREA[0] + 1 or south < terrain.AREA[1] + 1 or east > terrain.AREA[2] - 1 or north > terrain.AREA[3] - 1


def patch(grid, bounds):
    """Rows and columns of a lat/lon grid needed to interpolate anywhere inside the bounds."""
    west, south, east, north = bounds
    left, right = (int(np.floor((x - grid.c) / grid.a - 0.5)) for x in (west, east))
    top, bottom = (int(np.floor((y - grid.f) / grid.e - 0.5)) for y in (north, south))
    return np.s_[top:bottom + 2, left:right + 2], [grid.c + left * grid.a, grid.f + top * grid.e, grid.a, grid.e]


def publish(out, run, blend, ratios, land, crs, transform, weather, ensemble, clock=None):
    """blend: {hour: inches on the NBM grid}; weather as in resorts.forecast;
    ensemble: (run, {hour: (snow grids, precip grids)}, {hour: K grid}, grid) or None"""
    precip, height = land
    week = [6 * s for s in range(1, resorts.WEEK + 1)]
    out.mkdir(parents=True, exist_ok=True)
    aligned, halves = {}, {}
    for m, (began, steps, grid) in weather.items():
        late = int((run - began).total_seconds() // 3600)
        if all(h + late in steps for h in week):
            aligned[m] = grid, {f: np.stack([steps[h + late][f] for h in week]) for f in FIELDS}
            if clock is not None:
                plain = np.full(steps[week[0] + late]["snow"].shape, timing.NONE, "uint8")
                halves[m] = np.stack([steps[h + late].get("half", plain) for h in timing.HALVES]).astype("uint8")

    on_map = {"nbm": (np.stack([whole(blend[h], "uint16", INCH) for h in week]), INCH),
              "ratio": (np.stack([whole(ratios[h], "uint8", RATIO) for h in sorted(ratios)]), RATIO),
              "height": (whole(height, "int16", 1), 1),
              "growth": (whole(growth(precip, height), "uint16", 2e-8), 2e-8)}
    if clock is not None:   # as in resorts.forecast
        none = np.full((5, *height.shape), timing.NONE, "uint8")
        on_map["early"] = np.concatenate([clock.get(h, none) for h in week[:timing.EARLY]]), timing.UNIT
    for m in [*aligned, *(["gefs"] if ensemble else [])]:
        wetter, higher = terrain.differences(precip, height, crs, transform, outlook.STEP if m == "gefs" else models.STEP[m])
        on_map[f"{m}-wetter"] = whole(wetter, "uint16", 0.0001), 0.0001
        on_map[f"{m}-higher"] = whole(higher, "int16", 0.1), 0.1
    stored = {m: (grid, {"snow": whole(f["snow"], "uint16", MM), "precip": whole(f["precip"], "uint16", MM),
                         "temp": whole(f["temp"], "uint16", KELVIN)}) for m, (grid, f) in aligned.items()}

    def tile(at):
        r, c = at
        if square(height, r, c).max() <= 0:   # all sea
            return None
        x, y = transform.c + c * transform.a, transform.f + r * transform.e
        bounds = transform_bounds(crs, "EPSG:4326", x, y + TILE * transform.e, x + TILE * transform.a, y, densify_pts=64)
        if outside(bounds):
            return None
        arrays, grids = {k: (square(a, r, c), scale) for k, (a, scale) in on_map.items()}, {}
        for m, (grid, fields) in stored.items():
            part, grids[m] = patch(grid, bounds)
            for f, a in fields.items():
                arrays[f"{m}-{f}"] = a[:, part[0], part[1]], KELVIN if f == "temp" else MM
            if m in halves:
                arrays[f"{m}-half"] = halves[m][:, part[0], part[1]], timing.UNIT
        name = f"{r // TILE}-{c // TILE}"
        (out / f"{name}.bin").write_bytes(pack(arrays, {"grids": grids}))
        return name
    with ThreadPoolExecutor(4) as pool:
        corners = [(r, c) for r in range(0, height.shape[0], TILE) for c in range(0, height.shape[1], TILE)]
        names = [n for n in pool.map(tile, corners) if n]

    index = {"start": run.isoformat(), "tile": TILE, "block": BLOCK, "week": resorts.WEEK, "hours": sorted(ratios),
             "models": list(stored), "projection": projection(crs), "transform": list(transform)[:6],
             "shape": height.shape, "tiles": names}
    if ensemble:
        began, at, temps, grid = ensemble
        late = int((run - began).total_seconds() // 3600)
        hours = [6 * s + late for s in range(1, (outlook.LONG[-1] - late) // 6 + 1)]
        snow, rain = (np.stack([whole(np.stack(at[h][i]), "uint16", MM) for h in hours]) for i in (0, 1))
        warm = np.stack([whole(temps[h], "uint16", KELVIN) for h in hours])
        wanted = {tuple(v) for v in _blocks(index, crs, grid)}

        def block(at):
            j, i = at
            part = np.s_[..., j * BLOCK:(j + 1) * BLOCK + 1, i * BLOCK:(i + 1) * BLOCK + 1]
            (out / f"gefs-{j}-{i}.bin").write_bytes(pack({"snow": (snow[part], MM), "precip": (rain[part], MM), "temp": (warm[part], KELVIN)}))
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(block, wanted))
        index["gefs"] = {"steps": len(hours), "grid": [grid.c, grid.f, grid.a, grid.e]}
    (out / "index.json").write_text(json.dumps(index, separators=(",", ":")), encoding="utf8")
    return len(names)


def _blocks(index, crs, grid):
    """The ensemble files that the published map files can need."""
    t = index["transform"]
    for name in index["tiles"]:
        r, c = (int(v) * TILE for v in name.split("-"))
        x, y = t[2] + c * t[0], t[5] + r * t[4]
        (rows, cols), _ = patch(grid, transform_bounds(crs, "EPSG:4326", x, y + TILE * t[4], x + TILE * t[0], y, densify_pts=64))
        for j in range(rows.start // BLOCK, (rows.stop - 2) // BLOCK + 1):
            for i in range(cols.start // BLOCK, (cols.stop - 2) // BLOCK + 1):
                yield j, i
