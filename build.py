"""Build the whole site: python build.py"""
import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

import air
import gauges
import models
import nbm
import outlook
import resorts
import snodas
import spots
import terrain
import tiles
import timing

SITE = Path("site")


def publish(layer, inches, crs, transform, low_high=()):
    count = tiles.render(inches, crs, transform, SITE / "tiles" / layer)
    grids = tiles.write_values(inches, crs, transform, SITE / "values" / layer)
    for name, v in zip(("low", "high"), low_high):
        tiles.write_values(v, crs, transform, SITE / "values" / f"{layer}-{name}", tiles.RANGE_ZOOM)
    print(f"{layer}: {count} tiles, {grids} grids, most snow {np.nanmax(inches):.1f} in", flush=True)


def entry(prefix, name, run, days=nbm.DAYS):
    return {"prefix": prefix, "name": name, "start": run.isoformat(),
            "end": {str(d): (run + timedelta(days=d)).isoformat() for d in days}}


def missing(name, error):
    print(f"::warning::{name} is missing from this update: {error!r}")


def main():
    now = datetime.now(timezone.utc)
    run, ranges = nbm.pick_run(now)
    print(f"Using NBM run {run:%Y-%m-%d %H}Z")
    blend, crs, transform = nbm.load_totals(run, ranges)
    shutil.rmtree(SITE, ignore_errors=True)
    SITE.mkdir()
    for d in nbm.DAYS:
        publish(f"{d}day", blend[d], crs, transform)
    listed = [entry("", "NWS blend (NBM)", run)]

    ratios = models.load_ratios(run, range(174, 265, 6))
    land = terrain.load()
    places = resorts.load_list()
    adjusted, used, weather, ensemble = [], [], {}, None
    for model, name in models.NAMES.items():
        # One model being down must not stop the others. Its layers then return
        # an error rather than a map that looks snow-free.
        try:
            model_run, start, plain, better, steps, grid = models.load_totals(model, now, run, ratios, land, crs, transform)
        except Exception as e:
            missing(name, e)
            continue
        print(f"Using {model} run {model_run:%Y-%m-%d %H}Z")
        for d in nbm.DAYS:
            publish(f"{model}-{d}day", plain[d], crs, transform)
        listed.append(entry(f"{model}-", name, start))
        adjusted.append(better)
        weather[model] = model_run, steps, grid
        used.append(name)

    if len(adjusted) >= 2:
        for d in nbm.DAYS:
            amount, *low_high = models.mix(blend[d], [a[d] for a in adjusted])
            publish(f"mix-{d}day", amount, crs, transform, low_high)
        listed.insert(1, entry("mix-", "Model mix", run) | {"uses": ["NWS blend (NBM)"] + used})
    else:
        missing("Model mix", RuntimeError("fewer than two models"))

    try:
        grids = {}

        def keep(values, grid):
            grids["gefs"] = grid
            return values
        long_run, (amount, *low_high), at = outlook.load_totals(now, run, ratios, land, crs, transform, keep)
        ensemble = long_run, at, outlook.temperatures(long_run, keep), grids["gefs"]
        print(f"Using gefs run {long_run:%Y-%m-%d %H}Z")
        publish("gefs-15day", amount, crs, transform, low_high)
        listed.append(entry("gefs-", "15-day outlook (GEFS)", long_run, (outlook.DAYS,)))
    except Exception as e:
        missing("15-day outlook", e)

    ground = None
    try:
        depth, at, measured = snodas.load(now)
        publish("depth", depth, "EPSG:4326", at)
        ground = measured.isoformat()
        print(f"Using snow depth of {measured:%Y-%m-%d %H}Z")
    except Exception as e:
        missing("Snow depth map", e)

    depths = None
    try:
        readings = gauges.current(now)
        depths = {p["id"]: gauges.near(p, readings) for p in places}
        print(f"Snow depth near {sum(map(bool, depths.values()))} ski areas")
    except Exception as e:
        missing("Snow depth now", e)
    try:
        steps = resorts.blend_steps(run)
        clock = timing.load(run)
        print(f"Hour-by-hour timing for {len(clock)} of 8 steps, 3-hour from "
              + (", ".join(f"{m} ({sum('half' in s for s in steps_.values())} steps)" for m, (_, steps_, _) in weather.items()) or "no model"))
        resorts.publish(SITE / "ski" / "data", places, run, now,
                        resorts.forecast(places, run, steps, ratios, land, crs, transform, weather, ensemble, clock), depths)
        shutil.copy("ski.html", SITE / "ski" / "index.html")
        shutil.copy("sync.js", SITE / "ski")
        shutil.copy("features.js", SITE / "ski")
        shutil.copy("regions.json", SITE / "ski")
        print(f"{len(places)} ski areas")
    except Exception as e:
        missing("Ski area dashboard", e)
    else:
        try:
            count = spots.publish(SITE / "ski" / "data" / "any", run, steps, ratios, land, crs, transform, weather, ensemble, clock)
            (SITE / "ski" / "data" / "gauges.json").write_text(json.dumps(depths and readings), encoding="utf8")
            shutil.copy("point.js", SITE / "ski")
            shutil.copytree("leaflet", SITE / "ski" / "leaflet")
            print(f"{count} map squares for custom locations")
        except Exception as e:
            missing("Custom locations", e)
        try:
            count = air.publish(SITE / "ski" / "data" / "any" / "air", run, land[1], crs, transform, air.load_surface(run), air.load_free(run))
            print(f"{count} map squares with temperature and wind")
        except Exception as e:
            missing("Temperature and wind", e)

    info = {
        "updated": now.isoformat(timespec="seconds"),
        "models": listed,
        "depth": ground,   # time of the snow depth map, or null
        "bands": tiles.BANDS,
        "colors": ["#%02x%02x%02x" % c for c in tiles.COLORS],
    }
    (SITE / "info.json").write_text(json.dumps(info, indent=1))
    shutil.copy("page.html", SITE / "index.html")
    (SITE / ".nojekyll").touch()


if __name__ == "__main__":
    main()
