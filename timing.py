"""When the snow falls inside each 6-hour step of the first week.

The 6-hour amounts stay as they are. A curve says how much of one has fallen by each point inside it:
hourly for the first 48 hours, from the NBM's hourly snowfall, then halfway through, from each model's own 3-hour amounts.
The NBM has none of those, so from there its own snow counts as falling evenly and the best estimate goes by the models.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import numpy as np
from rasterio.io import MemoryFile

import nbm

EARLY = 8       # six-hour steps with hourly detail
UNIT = 2        # percent in one step of the stored whole numbers
HALVES = nbm.HOURS[EARLY:]
NONE = 255      # stored where a model has no 3-hour amounts


def even(n):
    """The curve of a step whose snow falls evenly over its n parts."""
    return np.rint(100 / UNIT * np.arange(1, n) / n).astype("uint8")


def curve(parts, total, floor):
    """Share of `total` fallen by the end of each part but the last; even where there is too little to tell."""
    n = len(parts) if len(parts) > 2 else 2
    run = np.cumsum(np.stack(parts[:n - 1]), axis=0)
    share = np.rint(np.clip(run / np.maximum(total, floor), 0, 1) * 100 / UNIT).astype("uint8")
    return np.where(total >= floor, share, even(n)[:, None, None])


def half(first, whole):
    """The same for one model step, from its water in the first 3 hours and in all 6. Rain counts a little,
    so places colder than the model's ground still get a timing."""
    amount = lambda f: np.maximum(f["snow"], 0) + 0.05 * np.maximum(f["precip"], 0)
    return curve([amount(first)], amount(whole), 0.1)[0]


def _amount(run, hour):
    """Snowfall (m) in the hour ending at `hour`, missing as 0."""
    lines = nbm.fetch_idx(run, hour).strip().splitlines()
    at = next((i for i, l in enumerate(lines) if l.strip().endswith(f":ASNOW:surface:{hour - 1}-{hour} hour acc fcst:")), None)
    if at is None:
        raise LookupError(f"no hourly snowfall for hour {hour}")
    end = int(lines[at + 1].split(":")[1]) - 1 if at + 1 < len(lines) else None
    with MemoryFile(nbm._get(nbm._url(run, hour), (int(lines[at].split(":")[1]), end))) as mem, mem.open() as ds:
        tags = ds.tags(1)
        if (tags["GRIB_ELEMENT"], tags["GRIB_UNIT"]) != ("SnowAmt01", "[m]") \
                or int(tags["GRIB_VALID_TIME"].split()[0]) != int((run + timedelta(hours=hour)).timestamp()):
            raise RuntimeError(f"unexpected data for hour {hour}: {tags}")
        return ds.read(1, masked=True).astype("float32").filled(0)


def load(run, amount=_amount):
    """{hour a step ends: curve on the NBM grid}. A step that cannot be read is left out and counts as even."""
    def one(h):
        try:
            parts = [amount(run, k) for k in range(h - 5, h + 1)]
            return curve(parts, sum(parts), 0.0005)
        except (LookupError, OSError, RuntimeError) as e:
            print(f"No timing for hour {h}: {e!r}")
            return None
    hours = nbm.HOURS[:EARLY]
    with ThreadPoolExecutor(8) as pool:
        return {h: c for h, c in zip(hours, pool.map(one, hours)) if c is not None}


def combine(inches, curves):
    """One curve for the best estimate: half the NBM, half the average of the models, each by its own amount.
    Sources without a curve for a step leave it to the others.

    inches: {source: steps x places}; curves: {source: [parts x places percent or None, per step]}"""
    others = [k for k in inches if k != "nbm"]
    weight = {k: 1 if k == "nbm" else 1 / len(others) for k in inches}
    out = []
    for s in range(len(inches["nbm"])):
        known = [k for k in inches if curves[k][s] is not None]
        if not known:
            out.append(None)
            continue
        total = sum(weight[k] * inches[k][s] for k in known)
        flat = np.mean([curves[k][s] for k in known], axis=0)
        mixed = sum(weight[k] * inches[k][s] * curves[k][s] for k in known) / np.maximum(total, 0.005)
        out.append(np.where(total >= 0.005, mixed, flat))
    return out


def short(steps, place):
    """One place's curve for the page: whole percents for each step, or 0 for an even one."""
    out = []
    for c in steps:
        if c is None:
            out.append(0)
            continue
        p = np.rint(c[:, place]).astype(int)
        out.append(0 if (np.abs(p - even(len(p) + 1) * float(UNIT)) <= UNIT).all() else p.tolist())
    return out
