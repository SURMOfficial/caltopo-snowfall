"""Build the whole site: python build.py"""
import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

import nbm
import tiles

SITE = Path("site")


def main():
    now = datetime.now(timezone.utc)
    run, ranges = nbm.pick_run(now)
    print(f"Using NBM run {run:%Y-%m-%d %H}Z")
    totals, crs, transform = nbm.load_totals(run, ranges)
    shutil.rmtree(SITE, ignore_errors=True)
    SITE.mkdir()
    for days, inches in totals.items():
        count = tiles.render(inches, crs, transform, SITE / "tiles" / f"{days}day")
        tiles.write_values(inches, crs, transform, SITE / "values" / f"{days}day")
        print(f"{days}-day: {count} tiles, most snow {np.nanmax(inches):.1f} in")
    info = {
        "start": run.isoformat(),
        "end": {str(d): (run + timedelta(days=d)).isoformat() for d in nbm.DAYS},
        "updated": now.isoformat(timespec="seconds"),
        "maxZoom": max(tiles.ZOOMS),
        "bands": tiles.BANDS,
        "colors": ["#%02x%02x%02x" % c for c in tiles.COLORS],
    }
    (SITE / "info.json").write_text(json.dumps(info, indent=1))
    shutil.copy("page.html", SITE / "index.html")
    (SITE / ".nojekyll").touch()


if __name__ == "__main__":
    main()
