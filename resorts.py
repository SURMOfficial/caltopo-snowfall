"""Forecasts for ski areas at base, middle and upper elevation.

resorts.json comes from OpenSkiMap / OpenStreetMap (ODbL): operating downhill areas
in the US and Canada with known elevations, inside the forecast area.
"""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import numpy as np
from rasterio.warp import transform as project

import models
import nbm
import outlook
import terrain
import timing

LEVELS = ("base", "middle", "upper")
WEEK = 28   # six-hour steps the models are mixed for; the 31-run ensemble carries on from there


def load_list(path=Path(__file__).with_name("resorts.json")):
    return json.loads(path.read_text(encoding="utf8"))


def sampler(places):
    """A function giving a lat/lon grid's values, interpolated, at the ski areas."""
    lat, lon = (np.array([p[k] for p in places]) for k in ("lat", "lon"))

    def sample(grid, t):
        x, y = (lon - t.c) / t.a - 0.5, (lat - t.f) / t.e - 0.5
        i, j = np.floor(x).astype(int), np.floor(y).astype(int)
        f, g = x - i, y - j
        return ((grid[j, i] * (1 - f) + grid[j, i + 1] * f) * (1 - g)
                + (grid[j + 1, i] * (1 - f) + grid[j + 1, i + 1] * f) * g).astype("float32")
    return sample


def cells(places, crs, transform, shape):
    xs, ys = project("EPSG:4326", crs, [p["lon"] for p in places], [p["lat"] for p in places])
    col = ((np.array(xs) - transform.c) / transform.a).astype(int)
    row = ((np.array(ys) - transform.f) / transform.e).astype(int)
    if row.min() < 0 or col.min() < 0 or row.max() >= shape[0] or col.max() >= shape[1]:
        raise RuntimeError("a ski area is outside the forecast grid")
    return row, col


def wetter_with_height(precip, height, row, col, reach=7):
    """How fast normal precipitation grows with height around each place: log per m, 0 to 0.001."""
    out = []
    for r, c in zip(row, col):
        near = np.s_[max(r - reach, 0):r + reach + 1, max(c - reach, 0):c + reach + 1]
        h, p = height[near].ravel(), np.log(np.maximum(precip[near].ravel(), 1))
        out.append(((h - h.mean()) * (p - p.mean())).mean() / max(h.var(), 2500))
    return np.clip(out, 0, 0.001)


def blend_steps(run, area="co"):
    """{hour: inches} from the NBM for the first week, on its own grid."""
    def one(h):
        grid, _, _ = nbm.read_amount(run, h, nbm.find_record(nbm.fetch_idx(run, h, area), h), area)
        return np.nan_to_num(grid) * nbm.INCHES_PER_METER
    with ThreadPoolExecutor(8) as pool:
        return dict(zip(nbm.HOURS, pool.map(one, nbm.HOURS)))


def week(blend, water_here, water_there, ratio):
    """Six-hour inches at one level for the mixed days: (best, {source: inches}).

    blend: steps x places inches from the NBM at its own cell height
    water_here, water_there: {model: steps x places} inches of water at that cell's height and at the level's
    ratio: steps x places snow ratio"""
    if not water_there:
        return blend, {"nbm": blend}
    here, there = (np.mean(list(w.values()), axis=0) for w in (water_here, water_there))
    lifted = blend * np.clip((there + 0.005) / (here + 0.005), 0.25, 4)   # the NBM, moved to the level
    return (lifted + there * ratio) / 2, {"nbm": lifted} | {m: w * ratio for m, w in water_there.items()}


def extend(best, sources, runs):
    """Carry the first week on with the ensemble. Cumulative (best, low, high), starting at 0.

    best: week steps x places; sources: {name: same}; runs: 31 x all steps x places"""
    total = lambda a, axis=0: np.cumsum(a, axis=axis)
    first = total(best)
    spread = np.stack([total(s) for s in sources.values()])
    low, high = np.minimum(spread.min(axis=0), first), np.maximum(spread.max(axis=0), first)
    if runs is not None and runs.shape[1] > len(best):
        later = total(runs[:, len(best):], axis=1)
        mean = later.mean(axis=0)
        p10, p90 = np.percentile(later, [10, 90], axis=0)
        line = first[-1] + mean
        down = np.hypot(first[-1] - low[-1], np.maximum(mean - p10, 0))
        up = np.hypot(high[-1] - first[-1], np.maximum(p90 - mean, 0))
        first, low, high = (np.concatenate(p) for p in ((first, line), (low, np.maximum(line - down, 0)), (high, line + up)))
    low = np.maximum.accumulate(low, axis=0)
    zero = np.zeros((1, first.shape[1]))
    return [np.concatenate([zero, a]) for a in (first, np.minimum(low, first), np.maximum.accumulate(high, axis=0))]


def forecast(places, run, blend, ratios, land, crs, transform, weather, ensemble, clock=None):
    """[{level: series}] for each ski area.

    weather: {model: (run, steps, grid)}; ensemble: (run, {hour: (snow grids, precip grids)},
    {hour: K grid}, grid) or None; clock: from timing.load, adds a "timing" to each series"""
    precip, height = land
    row, col = cells(places, crs, transform, height.shape)
    sample, cell = sampler(places), height[row, col]
    growth = wetter_with_height(precip, height, row, col)
    last = max(ratios)
    ratio = lambda s: ratios[models.ratio_hour(run + timedelta(hours=6 * s), run, last)][row, col]
    week_ratio = np.stack([ratio(s) for s in range(1, WEEK + 1)])
    lands = {m: [f[row, col] for f in terrain.differences(precip, height, crs, transform, step)]
             for m, step in {**{m: models.STEP[m] for m in weather}, **({"gefs": outlook.STEP} if ensemble else {})}.items()}

    samples = {}
    for m, (began, steps, grid) in weather.items():
        late = int((run - began).total_seconds() // 3600)
        hours = [6 * s + late for s in range(1, WEEK + 1)]
        if all(h in steps for h in hours):   # a run too old to cover the week is left out
            samples[m] = [[sample(steps[h][k], grid) for k in ("snow", "precip", "temp")] for h in hours]

    def falling(m, snow, rain, temp, rise):
        """(inches of water falling as snow, whether it rains)"""
        wetter, higher = lands[m]
        wetter, rain = wetter * np.clip(np.exp(growth * rise), 0.5, 2), np.maximum(rain, 0)
        frozen = terrain.adjust(np.maximum(snow, 0), rain, temp, wetter, higher + rise)
        return frozen / 25.4, terrain.rainy(frozen, rain, wetter)

    water = lambda *a: falling(*a)[0]

    here = {m: np.stack([water(m, *f, 0 * cell) for f in steps]) for m, steps in samples.items()}
    tops = {"base": [p["base"] for p in places], "upper": [p["top"] for p in places]}
    tops["middle"] = [(p["base"] + p["top"]) / 2 for p in places]
    amount = np.stack([blend[6 * s][row, col] for s in range(1, WEEK + 1)])
    result = [{} for _ in places]
    curves = None
    if clock is not None:
        percent = lambda a: timing.UNIT * a.astype("float32")
        curves = {"nbm": [percent(clock[6 * s][:, row, col]) if 6 * s in clock else None for s in range(1, WEEK + 1)]}
        for m in samples:
            began, steps, grid = weather[m]
            late = int((run - began).total_seconds() // 3600)
            own = [steps[6 * s + late].get("half") for s in range(timing.EARLY + 1, WEEK + 1)]
            curves[m] = curves["nbm"][:timing.EARLY] + [None if c is None else percent(sample(c, grid)[None]) for c in own]
    for level in LEVELS:
        rise = np.array(tops[level]) - cell
        both = {m: [falling(m, *f, rise) for f in steps] for m, steps in samples.items()}
        there = {m: np.stack([w for w, _ in v]) for m, v in both.items()}
        rain = [np.mean([v[s][1] for v in both.values()], axis=0) if both else None for s in range(WEEK)]   # share of the models with rain in each 6 hours
        best, sources = week(amount, here, there, week_ratio)
        runs = None
        if ensemble:
            began, at, temps, grid = ensemble
            pick = lambda grids: np.stack([sample(g, grid) for g in grids])
            late = int((run - began).total_seconds() // 3600)
            count = (outlook.LONG[-1] - late) // 6
            fell = [falling("gefs", pick(at[6 * s + late][0]), pick(at[6 * s + late][1]), sample(temps[6 * s + late], grid), rise) for s in range(1, count + 1)]
            runs = np.stack([w * ratio(s) for s, (w, _) in enumerate(fell, 1)], axis=1)
            rain += [wet.mean(axis=0) for _, wet in fell[WEEK:]]
        lines = dict(zip(("best", "low", "high"), extend(best, sources, runs)))
        for name, inches in sources.items():
            lines[name] = np.concatenate([np.zeros((1, len(places))), np.cumsum(inches, axis=0)])
        if runs is not None:
            lines["gefs"] = np.concatenate([np.zeros((1, len(places))), np.cumsum(runs.mean(axis=0), axis=0)])
        for i, r in enumerate(result):
            r[level] = {"m": round(tops[level][i])} | {k: [round(float(x), 1) for x in v[:, i]] for k, v in lines.items()}
        if both or runs is not None:
            for i, r in enumerate(result):
                r[level]["rain"] = [None if x is None else round(100 * float(x[i])) for x in rain]
        if curves:
            whole = curves | {"best": timing.combine(sources, curves)}
            for i, r in enumerate(result):
                r[level]["timing"] = {k: timing.short(c, i) for k, c in whole.items()}
    return result


def publish(out, places, run, now, result, depths=None, listed=None, fell=None, deep=None):
    """depths: {id: gauges} from gauges.py, or None when they could not be read
    listed: every ski area, if some have no forecast in this update
    fell: {id: snow before the start} from past.py
    deep: {id: {level: inches on the ground}} from snodas.py"""
    fell, deep = fell or {}, deep or {}
    out.mkdir(parents=True, exist_ok=True)
    for p, levels in zip(places, result):
        (out / f"{p['id']}.json").write_text(json.dumps(p | {"start": run.isoformat(), "gauges": depths and depths[p["id"]], "past": fell.get(p["id"]), "depth": deep.get(p["id"]), "levels": levels}, ensure_ascii=False,
                                                        separators=(",", ":")), encoding="utf8")
    # What the table of all ski areas needs: totals up to 15 days ahead
    when = lambda L, n: {"timing": {n: L["timing"][n]}} if "timing" in L else {}
    short = {p["id"]: {k: {n: L[n] for n in ("best", "low", "high")} | when(L, "best") for k, L in levels.items()} for p, levels in zip(places, result)}
    (out / "table.json").write_text(json.dumps({"start": run.isoformat(), "areas": short, "past": {i: v["in"] for i, v in fell.items() if i in short}, "depth": {i: v for i, v in deep.items() if i in short}}, separators=(",", ":")), encoding="utf8")
    # One file for each model's own line, for the map of all ski areas
    for n in sorted({n for levels in result for n in levels["base"]} - {"m", "best", "low", "high", "timing", "rain"}):
        lines = {p["id"]: {k: L[n] for k, L in levels.items()} for p, levels in zip(places, result) if n in levels["base"]}
        clocks = {p["id"]: levels["base"]["timing"][n] for p, levels in zip(places, result) if n in levels["base"].get("timing", {})}
        (out / f"lines-{n}.json").write_text(json.dumps({"start": run.isoformat(), "areas": lines, "timing": clocks}, separators=(",", ":")), encoding="utf8")
    (out / "list.json").write_text(json.dumps({"updated": now.isoformat(timespec="seconds"), "start": run.isoformat(), "areas": listed or places},
                                              ensure_ascii=False, separators=(",", ":")), encoding="utf8")
