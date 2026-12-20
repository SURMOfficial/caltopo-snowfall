"""Snowfall between any two times, for the map on the ski page: the running total of the best estimate at every forecast step.

Worked out from the files spots.py makes, with the same sums as point.js at each cell's own height. The page (snow.js)
subtracts one time from another. Two kinds of files, both packed by tiles.pack:
  all-<step>.bin   the whole grid at one step, 2 x 2 cells averaged, for the far zooms
  <row>-<col>.bin  one map square with every step, at full detail, for the close ones
Each model gets files like all-<step>.bin, named <model>-<step>.bin, at fewer steps and only for the first week: after it
the page adds what the best estimate adds. Close up, the page works a model out itself, with totals() of point.js."""
import gzip
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from affine import Affine
from rasterio.warp import transform as project

import tiles
import timing

UNIT = 0.05   # inches
COARSE = 2


def read(path):
    """A file of spots.py: (what it says about its grids, {name: values})"""
    raw = gzip.decompress(Path(path).read_bytes())
    n = int.from_bytes(raw[:4], "little")
    head = json.loads(raw[4:4 + n])
    pick = lambda a: np.frombuffer(raw, np.dtype(a["type"]).newbyteorder("<"), int(np.prod(a["shape"])), 4 + n + a["at"]).reshape(a["shape"])
    return head.get("grids"), {k: pick(a).astype("float32") * np.float32(a["scale"]) for k, a in head["arrays"].items()}


def projection(p):
    end = f"+lon_0={p['lon0']} +R={p['r']} +x_0={p['x0']} +y_0={p['y0']} +units=m +no_defs"
    return (f"+proj=stere +lat_0=90 +lat_ts={p['polar']} " if "polar" in p else
            f"+proj=lcc +lat_1={p['lat']} +lat_2={p['lat']} +lat_0={p['lat0']} ") + end


def _share(kelvin):   # as in terrain.py
    return 1 / (1 + np.exp((kelvin - 274.15) / 0.8))


def _water(snow, rain, temp, wetter, higher):
    """Inches of water falling as snow: terrain.adjust"""
    share = np.where(rain > 0.0025, np.clip(snow / np.maximum(rain, 0.0025), 0, 1), 0)
    return rain * wetter * np.clip(share + _share(temp - 0.0065 * higher) - _share(temp), 0, 1) / 25.4


def _between(a, x, y):
    """The last two axes of `a` interpolated at x, y"""
    i, j = np.floor(x).astype(int), np.floor(y).astype(int)
    f, g = (x - i).astype("float32"), (y - j).astype("float32")
    return (a[..., j, i] * (1 - f) + a[..., j, i + 1] * f) * (1 - g) + (a[..., j + 1, i] * (1 - f) + a[..., j + 1, i + 1] * f) * g


def steps(index):
    """Hours after the start of the forecast that get a running total"""
    last = 6 * index["gefs"]["steps"] if index.get("gefs") else 6 * index["week"]
    early = 6 * timing.EARLY
    return [*range(early + 1), *range(early + 3, 6 * index["week"] + 1, 3), *range(6 * index["week"] + 6, last + 1, 6)]


def model_steps(index):
    """{model: hours with a file}: every 6, and every 3 after the hourly part for the models that know the halves"""
    six, early = range(0, 6 * index["week"] + 1, 6), 6 * timing.EARLY
    return {m: [*six] for m in ("nbm", *(["gefs"] if index.get("gefs") else []))} | {
        m: [*range(0, early, 6), *range(early, 6 * index["week"] + 1, 3)] for m in index["models"]}


def square(folder, name):
    """Running totals in units of UNIT for one map square: steps x rows x columns"""
    return _square(folder, name)[0]


def _square(folder, name):
    """The same, and {model: running totals in inches at its model_steps}"""
    folder = Path(folder)
    index = json.loads((folder / "index.json").read_text())
    grids, data = read(folder / f"{name}.bin")
    side, week, t = index["tile"], index["week"], Affine(*index["transform"])
    row, col = (int(v) * side for v in name.split("-"))
    x, y = np.meshgrid(t.c + (col + np.arange(side) + .5) * t.a, t.f + (row + np.arange(side) + .5) * t.e)
    lon, lat = (np.reshape(v, (side, side)) for v in project(projection(index["projection"]), "EPSG:4326", x.ravel(), y.ravel()))
    lon = np.where(lon > 0, lon - 360, lon)
    here = lambda k: data[k].reshape(-1, side, side)
    hours = index["hours"]
    ratio = lambda s: here("ratio")[hours.index(min(6 * s, hours[-1]))]

    blend, own = here("nbm"), {}
    for m in index["models"]:
        g = grids[m]
        at = (lon - g[0]) / g[2] - .5, (lat - g[1]) / g[3] - .5
        water = _water(*(_between(data[f"{m}-{f}"], *at) for f in ("snow", "precip", "temp")), here(f"{m}-wetter"), here(f"{m}-higher"))
        own[m] = water * np.stack([ratio(s + 1) for s in range(week)]), at
    best = (blend + np.mean([v for v, _ in own.values()], axis=0)) / 2 if own else blend

    totals = [np.zeros((side, side), "float32")]
    early = data["early"].reshape(timing.EARLY, 5, side, side) if "early" in data else None
    even = np.arange(1, 6)[:, None, None] / 6
    for s in range(timing.EARLY):
        part = even if early is None else np.where(early[s] > 100, even, early[s] / 100)
        totals += [totals[-1] + best[s] * p for p in part] + [totals[-1] + best[s]]
    for s in range(timing.EARLY, week):   # the first half of each step, by the models that know it
        part = weight = 0
        for m, (inches, at) in own.items():
            half = data.get(f"{m}-half")
            if half is None or half[s - timing.EARLY].max() > 100:
                continue
            w = inches[s] / len(own) + .001
            part, weight = part + w * _between(half[s - timing.EARLY], *at) / 100, weight + w
        totals += [totals[-1] + best[s] * (part / weight if np.ndim(weight) else .5), totals[-1] + best[s]]
    alone = {"nbm": np.cumsum([np.zeros((side, side), "float32"), *blend], axis=0)}
    for m, (inches, at) in own.items():
        half, sums = data.get(f"{m}-half"), [np.zeros((side, side), "float32")]
        for s in range(week):
            if s >= timing.EARLY:
                known = half is not None and half[s - timing.EARLY].max() <= 100
                sums.append(sums[-1] + inches[s] * (_between(half[s - timing.EARLY], *at) / 100 if known else .5))
                sums.append(sums[-2] + inches[s])
            else:
                sums.append(sums[-1] + inches[s])
        alone[m] = np.stack(sums)
    if index.get("gefs"):
        g, block, last = index["gefs"]["grid"], index["block"], index["gefs"]["steps"]
        gx, gy = (lon - g[0]) / g[2] - .5, (lat - g[1]) / g[3] - .5
        column, line = np.floor(gx / block).astype(int), np.floor(gy / block).astype(int)
        later = np.zeros((last, side, side), "float32")
        ratios = np.stack([ratio(s) for s in range(1, last + 1)])
        for j, i in {*zip(line.ravel().tolist(), column.ravel().tolist())}:
            mask = (line == j) & (column == i)
            part = read(folder / f"gefs-{j}-{i}.bin")[1]
            at = gx[mask] - i * block, gy[mask] - j * block
            snow, rain = (_between(part[f], *at) for f in ("snow", "precip"))
            water = _water(snow, rain, _between(part["temp"], *at)[:, None], here("gefs-wetter")[0][mask], here("gefs-higher")[0][mask])
            later[:, mask] = water.mean(axis=1) * ratios[:, mask]
        alone["gefs"] = np.cumsum([np.zeros((side, side), "float32"), *later[:week]], axis=0)
        for inches in later[week:]:
            totals.append(totals[-1] + inches)
    whole = np.rint(np.maximum.accumulate(np.stack(totals), axis=0) / UNIT)
    return np.clip(whole, 0, 65535).astype("uint16"), alone


def _far(totals):
    h, w = (n // COARSE for n in totals.shape[1:])
    return np.rint(totals.reshape(len(totals), h, COARSE, w, COARSE).mean(axis=(2, 4))).astype("uint16")


def _job(args):
    folder, out, name = args
    totals, alone = _square(folder, name)
    if totals[-1].any():
        (Path(out) / f"{name}.bin").write_bytes(tiles.pack(np.diff(totals.astype("int32"), axis=0)))
    return _far(totals), {m: _far(np.clip(a / UNIT, 0, 65535)) for m, a in alone.items()}


def publish(folder, out, workers=4):
    """folder: what spots.publish made. Returns the number of map squares with snow."""
    folder, out = Path(folder), Path(out)
    index = json.loads((folder / "index.json").read_text())
    out.mkdir(parents=True, exist_ok=True)
    hours, side = steps(index), index["tile"] // COARSE
    high, wide = (-(-n // index["tile"]) * side for n in index["shape"])
    whole, kept, models = np.zeros((len(hours), high, wide), "uint16"), [], model_steps(index)
    each = {m: np.zeros((len(h), high, wide), "uint16") for m, h in models.items()}
    with ProcessPoolExecutor(workers) as pool:
        for name, (part, alone) in zip(index["tiles"], pool.map(_job, [(str(folder), str(out), n) for n in index["tiles"]], chunksize=4)):
            r, c = (int(v) * side for v in name.split("-"))
            whole[:, r:r + side, c:c + side] = part
            for m, a in alone.items():
                each[m][:, r:r + side, c:c + side] = a
            if (out / f"{name}.bin").exists():
                kept.append(name)
    for m, totals in [("all", whole), *each.items()]:
        for i, total in enumerate(totals):
            (out / f"{m}-{i}.bin").write_bytes(tiles.pack(tiles.corners(total)))
    (out / "index.json").write_text(json.dumps({k: index[k] for k in ("start", "tile", "projection", "transform", "shape")}
                                               | {"hours": hours, "unit": UNIT, "coarse": COARSE, "wide": [high, wide], "tiles": kept, "models": models}, separators=(",", ":")))
    return len(kept)
