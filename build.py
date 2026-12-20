"""Build the whole site: python build.py"""
import base64
import hashlib
import json
import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

import air
import between
import gauges
import models
import nbm
import outlook
import past
import resorts
import runs
import snodas
import spots
import terrain
import tiles
import timing

SITE = Path("site")


NORTHWEST = {"AK", "YT", "NT"}   # ski areas forecast from the Alaska grid


class Area:
    """One of the NWS blend's grids, with what is worked out on it."""
    def __init__(self, code, run, ranges=None):
        self.code = code
        self.land = terrain.load(*([Path("terrain-ak.npz")] if code == "ak" else []))
        self.blend, self.crs, self.transform = nbm.load_totals(run, ranges, code)
        self.ratios = models.load_ratios(run, range(174, 265, 6), code)
        self.adjusted = []

    def on(self, inches):
        return inches, self.crs, self.transform

    @property
    def grid(self):
        return self.land, self.crs, self.transform


def publish(layer, main, low_high=(), alaska=None, alaska_low_high=()):
    """main, alaska: (inches, crs, transform)"""
    main = tiles.fade(main, alaska) if alaska else main
    grids = tiles.write_values(*main, SITE / "values" / layer, alaska=alaska)
    count = tiles.render(*main, SITE / "tiles" / layer, alaska=alaska)
    for i, name in enumerate(("low", "high")[:len(low_high)]):
        more = alaska and (alaska_low_high[i], *alaska[1:])
        edge = tiles.fade((low_high[i], *main[1:]), more) if more else (low_high[i], *main[1:])
        tiles.write_values(*edge, SITE / "values" / f"{layer}-{name}", tiles.RANGE_ZOOM, more)
    print(f"{layer}: {count} tiles, {grids} grids, most snow {np.nanmax(main[0]):.1f} in"
          + (f", Alaska {np.nanmax(alaska[0]):.1f} in" if alaska else ""), flush=True)


def entry(prefix, name, run, days=nbm.DAYS):
    return {"prefix": prefix, "name": name, "start": run.isoformat(),
            "end": {str(d): (run + timedelta(days=d)).isoformat() for d in days}}


def secure(html, scripts="", workers="'none'"):
    """Adds the rule that only the page's own scripts may run, so text that got in from elsewhere never can.

    scripts: addresses of other scripts it loads; workers: where it may start background scripts from"""
    html = html.replace("\r\n", "\n")   # browsers hash the script this way
    own = " ".join("'sha256-" + base64.b64encode(hashlib.sha256(s.encode()).digest()).decode() + "'"
                   for s in re.findall(r"<script>(.*?)</script>", html, re.S))
    rules = (f"default-src 'self'; script-src 'self' {own} {scripts}; worker-src 'self' {workers}; style-src 'self' 'unsafe-inline' https:; "
             "img-src 'self' https: data: blob:; font-src https:; connect-src 'self' https:; frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'")
    tag = '<meta charset="utf-8">\n'
    if html.count(tag) != 1:
        raise ValueError("no place for the script rules")
    return html.replace(tag, tag + f'<meta http-equiv="Content-Security-Policy" content="{rules}">\n')


# The map drawing library of features.js, which also checks that the files are the expected ones
MAP_SCRIPTS = "https://cdn.jsdelivr.net/npm/maplibre-gl@5.24.2/ https://cdn.jsdelivr.net/npm/@maplibre/maplibre-gl-leaflet@0.1.4/ https://cdn.jsdelivr.net/npm/maplibre-contour@0.2.0/"


def write_page(source, target, *rules):
    target.write_bytes(secure(Path(source).read_text("utf8"), *rules).encode())


def missing(name, error):
    print(f"::warning::{name} is missing from this update: {error!r}")


def main():
    now = datetime.now(timezone.utc)
    run, ranges = nbm.pick_run(now)
    print(f"Using NBM run {run:%Y-%m-%d %H}Z")
    south, north = Area("co", run, ranges), None
    try:   # Alaska being late must not hold up the rest
        north = Area("ak", run)
    except Exception as e:
        missing("Alaska", e)
    areas = [a for a in (south, north) if a]
    shutil.rmtree(SITE, ignore_errors=True)
    SITE.mkdir()
    for d in nbm.DAYS:
        publish(f"{d}day", south.on(south.blend[d]), alaska=north and north.on(north.blend[d]))
    listed = [entry("", "NWS blend (NBM)", run)]
    try:
        print(f"{runs.publish(SITE / 'runs')} map squares with ski runs")
    except Exception as e:
        missing("Ski runs", e)

    places = resorts.load_list()
    used, weather, ensemble = [], {}, None
    for model, name in models.NAMES.items():
        # One model being down must not stop the others. Its layers then return
        # an error rather than a map that looks snow-free.
        try:
            loaded = models.newest(model, now)
            got = [models.load_totals(model, now, run, a.ratios, *a.grid, loaded) for a in areas]
        except Exception as e:
            missing(name, e)
            continue
        model_run, start, _, _, steps, grid = got[0]
        print(f"Using {model} run {model_run:%Y-%m-%d %H}Z")
        plain = [g[2] for g in got]
        for d in nbm.DAYS:
            publish(f"{model}-{d}day", south.on(plain[0][d]), alaska=north and north.on(plain[1][d]))
        listed.append(entry(f"{model}-", name, start))
        for a, g in zip(areas, got):
            a.adjusted.append(g[3])
        weather[model] = model_run, steps, grid
        used.append(name)

    if len(used) >= 2:
        for d in nbm.DAYS:
            mixed = [models.mix(a.blend[d], [m[d] for m in a.adjusted]) for a in areas]
            publish(f"mix-{d}day", south.on(mixed[0][0]), mixed[0][1:], north and north.on(mixed[1][0]), north and mixed[1][1:])
        listed.insert(1, entry("mix-", "Model mix", run) | {"uses": ["NWS blend (NBM)"] + used})
    else:
        missing("Model mix", RuntimeError("fewer than two models"))

    try:
        grids = {}

        def keep(values, grid):
            grids["gefs"] = grid
            return values
        loaded = outlook.newest(now, lambda r: outlook.load_runs(r, sample=keep))
        long_run = loaded[0]
        got = [outlook.load_totals(run, loaded, a.ratios, *a.grid) for a in areas]
        ensemble = long_run, loaded[4], outlook.temperatures(long_run, keep), grids["gefs"]
        print(f"Using gefs run {long_run:%Y-%m-%d %H}Z")
        publish("gefs-15day", south.on(got[0][0]), got[0][1:], north and north.on(got[1][0]), north and got[1][1:])
        listed.append(entry("gefs-", "15-day outlook (GEFS)", long_run, (outlook.DAYS,)))
    except Exception as e:
        missing("15-day outlook", e)

    ground, deep = None, {}
    try:
        depth, at, measured = snodas.load(now)
        publish("depth", (depth, "EPSG:4326", at))
        deep = snodas.at(places, depth, at)
        ground = measured.isoformat()
        print(f"Using snow depth of {measured:%Y-%m-%d %H}Z")
    except Exception as e:
        missing("Snow depth map", e)

    fallen, fell = None, {}   # snow in the 72 hours before the forecast starts
    try:
        steps, crs, transform, seen, reach = past.load(run)
        parts = [(steps, crs, transform, seen)]
        if north:
            got = past.blend(run, "ak")
            parts.append(([g[0] for g in got], *got[0][1:], np.zeros(got[0][0].shape, bool)))
        sums = [past.totals(p[0]) for p in parts]
        for d in past.DAYS:
            publish(f"past-{d}day", (sums[0][d], crs, transform), alaska=(sums[1][d], *parts[1][1:3]) if north else None)
        try:
            skies = past.weather(run)
        except Exception as e:   # then every elevation gets the amount of the cell
            skies = None
            missing("Past snowfall by elevation", e)
        for code, (steps, crs, transform, seen) in zip(("co", "ak"), parts):
            here = [p for p in places if (p["region"] in NORTHWEST) == (code == "ak")]
            if here:
                lifts = skies and past.lift(here, skies, (north if code == "ak" else south).land, crs, transform)
                fell |= past.at(here, steps, seen, reach, resorts.cells(here, crs, transform, seen.shape), lifts)
        fallen = {"end": run.isoformat(), "measured": reach and reach.isoformat(), "days": list(past.DAYS)}
        print(f"Using snowfall measured to {reach:%Y-%m-%d %H}Z" if reach else "No measured snowfall")
    except Exception as e:
        missing("Past snowfall", e)

    readings = depths = None
    try:
        readings = gauges.current(now)
        depths = {p["id"]: gauges.near(p, readings) for p in places}
        print(f"Snow depth near {sum(map(bool, depths.values()))} ski areas")
    except Exception as e:
        missing("Snow depth now", e)
    data = SITE / "ski" / "data"
    ready = []   # areas whose ski area forecasts worked
    done = []
    for a in areas:
        try:
            a.steps = resorts.blend_steps(run, a.code)
            a.clock = timing.load(run, lambda r, h: timing._amount(r, h, a.code))
            print(f"Hour-by-hour timing for {len(a.clock)} of 8 steps, 3-hour from "
                  + (", ".join(f"{m} ({sum('half' in s for s in steps_.values())} steps)" for m, (_, steps_, _) in weather.items()) or "no model"))
            here = [p for p in places if (p["region"] in NORTHWEST) == (a.code == "ak")]
            done += zip(here, resorts.forecast(here, run, a.steps, a.ratios, *a.grid, weather, ensemble, a.clock)) if here else []
            ready.append(a)
        except Exception as e:
            missing("Ski area dashboard" if a is south else "Ski areas in Alaska", e)
    if south in ready:
        resorts.publish(data, [p for p, _ in done], run, now, [r for _, r in done], depths, places, fell, deep)
        for f in ("sync.js", "features.js", "snow.js", "regions.json", "passes.json"):
            shutil.copy(f, SITE / "ski")
        write_page("ski.html", SITE / "ski" / "index.html", MAP_SCRIPTS, "blob:")
        shutil.copy("point.js", SITE / "ski")
        shutil.copytree("leaflet", SITE / "ski" / "leaflet")
        shutil.copytree("app", SITE / "ski", dirs_exist_ok=True)   # icons and what makes the page installable
        for folder in ("landmarks", "runs"):
            shutil.copytree(folder, SITE / "ski" / folder)
        (data / "gauges.json").write_text(json.dumps(depths and readings), encoding="utf8")
        print(f"{len(done)} ski areas")
        free = None
        for a in ready:
            any_ = data / "any" / ("ak" if a is north else "")
            try:
                count = spots.publish(any_, run, a.steps, a.ratios, *a.grid, weather, ensemble, a.clock)
                print(f"{count} map squares for custom locations")
                count = between.publish(any_, any_ / "between")
                print(f"{count} map squares for any time range", flush=True)
            except Exception as e:
                missing(f"Custom locations ({a.code})", e)
            try:
                free = free or air.load_free(run)
                count = air.publish(any_ / "air", run, a.land[1], a.crs, a.transform,
                                    air.load_surface(run, lambda r, h: air.surface(r, h, a.code)), free)
                print(f"{count} map squares with temperature and wind")
            except Exception as e:
                missing(f"Temperature and wind ({a.code})", e)

    info = {
        "updated": now.isoformat(timespec="seconds"),
        "models": listed,
        "alaska": north is not None,
        "depth": ground,   # time of the snow depth map, or null
        "past": fallen,    # snow before the forecast starts: {end, measured (how far the analysis reaches), days}, or null
        "bands": tiles.BANDS,
        "colors": ["#%02x%02x%02x" % c for c in tiles.COLORS],
    }
    (SITE / "info.json").write_text(json.dumps(info, indent=1))
    write_page("page.html", SITE / "index.html", "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js")
    (SITE / ".nojekyll").touch()


if __name__ == "__main__":
    main()
