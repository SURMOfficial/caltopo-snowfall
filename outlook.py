"""15-day outlook: the average of the 31 runs of NOAA's GEFS ensemble."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import numpy as np

import models
import nbm
import terrain

DAYS = 15
HOURS = list(range(6, DAYS * 24 + 1, 6))
LONG = HOURS + [366, 372, 378, 384]   # the ski area graphs run 15 days from the present
MEMBERS = ["gec00"] + [f"gep{i:02d}" for i in range(1, 31)]
STEP = 0.5


def _url(run, member, hour):
    return (f"https://noaa-gefs-pds.s3.amazonaws.com/gefs.{run:%Y%m%d}/{run:%H}/atmos/pgrb2ap5/"
            f"{member}.t{run:%H}z.pgrb2a.0p50.f{hour:03d}")


def _water(run, member, hour):
    """mm of water in the 6 hours: (as snow, in all), and the grid."""
    url = _url(run, member, hour)
    idx = nbm._get(url + ".idx").decode()
    span = f"{hour - 6}-{hour} hour"
    grids = []
    for pattern in (f":APCP:surface:{span} acc fcst:", f":CSNOW:surface:{span} ave fcst:"):
        blob = nbm._get(url, models._record(idx + f"end:{10 ** 12}:", pattern))
        grid, transform = models._read(blob, hour)
        grids.append(grid)
    precip = np.maximum(grids[0], 0)
    return precip * np.clip(grids[1], 0, 1), precip, transform


def temperatures(run, sample):
    """{hour: average K of the runs over the 6 hours before it, at the sampled places}"""
    def one(h):
        url = _url(run, "geavg", h)
        blob = nbm._get(url, models._record(nbm._get(url + ".idx").decode() + f"end:{10 ** 12}:", ":TMP:2 m above ground:"))
        grid, transform = models._read(blob, h)
        return sample(grid if grid.max() > 150 else grid + 273.15, transform)
    with ThreadPoolExecutor(8) as pool:
        at = dict(zip([0] + LONG, pool.map(one, [0] + LONG)))
    return {h: (at[h] + at[h - 6]) / 2 for h in LONG}


def load_runs(run, water=_water, sample=None):
    """(totals for each of the 31 runs, average for each step, grid, places). All in mm of water.

    places: {hour: (snow, precip)}, each run by place, from `sample(grid, transform)`."""
    with ThreadPoolExecutor(4) as pool:   # fail fast when the run is not finished
        list(pool.map(lambda m: water(run, m, LONG[-1]), MEMBERS[::10]))
    totals, steps = [0] * len(MEMBERS), {h: 0 for h in HOURS}
    places = {h: ([], []) for h in LONG}
    with ThreadPoolExecutor(16) as pool:
        for i, m in enumerate(MEMBERS):
            for h, (grid, precip, transform) in zip(LONG, pool.map(lambda h: water(run, m, h), LONG)):
                if sample:
                    places[h][0].append(sample(grid, transform))
                    places[h][1].append(sample(precip, transform))
                if h not in steps:
                    continue
                totals[i] = totals[i] + grid
                steps[h] = steps[h] + grid / len(MEMBERS)
    return np.stack(totals), steps, transform, places


def newest(now, load=load_runs):
    latest = now.replace(hour=now.hour // 6 * 6, minute=0, second=0, microsecond=0)
    for back in range(7):
        run = latest - timedelta(hours=6 * back)
        try:
            return (run, *load(run))
        except LookupError as e:
            print(f"Skipping gefs run {run:%Y-%m-%d %H}Z: {e}")
    raise RuntimeError("no complete GEFS run")


def outlook(totals, steps, ratio_at, place, wetter):
    """(average, 10th, 90th percentile) inches.

    ratio_at: snow ratio for an hour on the output grid; place: puts a field on that grid."""
    water = depth = 0
    for h in HOURS:
        w = place(steps[h])
        water, depth = water + w, depth + w * ratio_at(h)
    ratio = np.where(water > 0.001, depth / np.maximum(water, 0.001), 10)
    low, high = np.percentile(totals, [10, 90], axis=0).astype("float32")
    return [place(a) * wetter * ratio / 25.4 for a in (totals.mean(axis=0).astype("float32"), low, high)]


def load_totals(nbm_run, loaded, ratios, land, crs, transform):
    """loaded: from `newest`. Returns the [average, 10th, 90th percentile] in inches."""
    run, totals, steps, source, _ = loaded
    shape, last = ratios[6].shape, max(ratios)
    at = lambda h: ratios[models.ratio_hour(run + timedelta(hours=h), nbm_run, last)]
    wetter, _ = terrain.differences(*land, crs, transform, STEP)
    return outlook(totals, steps, at, lambda f: models._place(f, source, shape, crs, transform), wetter)
