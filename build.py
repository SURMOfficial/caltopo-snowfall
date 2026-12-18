"""Build the whole site: python build.py"""
import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

import models
import nbm
import tiles

SITE = Path("site")


def publish(prefix, totals, crs, transform):
    for days, inches in totals.items():
        layer = f"{prefix}{days}day"
        count = tiles.render(inches, crs, transform, SITE / "tiles" / layer)
        grids = tiles.write_values(inches, crs, transform, SITE / "values" / layer)
        print(f"{layer}: {count} tiles, {grids} grids, most snow {np.nanmax(inches):.1f} in", flush=True)


def entry(prefix, name, run):
    return {"prefix": prefix, "name": name, "start": run.isoformat(),
            "end": {str(d): (run + timedelta(days=d)).isoformat() for d in nbm.DAYS}}


def main():
    now = datetime.now(timezone.utc)
    run, ranges = nbm.pick_run(now)
    print(f"Using NBM run {run:%Y-%m-%d %H}Z")
    totals, crs, transform = nbm.load_totals(run, ranges)
    shutil.rmtree(SITE, ignore_errors=True)
    SITE.mkdir()
    publish("", totals, crs, transform)
    listed = [entry("", "NWS blend (NBM)", run)]

    ratios = models.load_ratios(run)
    for model, name in models.NAMES.items():
        # One model being down must not stop the others. Its layers then return
        # an error rather than a map that looks snow-free.
        try:
            model_run, totals = models.load_totals(model, now, run, ratios, crs, transform)
        except Exception as e:
            print(f"::warning::{name} is missing from this update: {e!r}")
            continue
        print(f"Using {model} run {model_run:%Y-%m-%d %H}Z")
        publish(f"{model}-", totals, crs, transform)
        listed.append(entry(f"{model}-", name, model_run))

    info = {
        "updated": now.isoformat(timespec="seconds"),
        "models": listed,
        "bands": tiles.BANDS,
        "colors": ["#%02x%02x%02x" % c for c in tiles.COLORS],
    }
    (SITE / "info.json").write_text(json.dumps(info, indent=1))
    shutil.copy("page.html", SITE / "index.html")
    (SITE / ".nojekyll").touch()


if __name__ == "__main__":
    main()
