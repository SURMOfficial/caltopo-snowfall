from datetime import datetime, timedelta, timezone
import json
import os
import shutil
import subprocess
import numpy as np
import pytest
from affine import Affine
import outlook
import resorts
import spots
import timing

RUN = datetime(2026, 12, 18, 18, tzinfo=timezone.utc)
CRS = "+proj=lcc +lat_0=25 +lon_0=-95 +lat_1=25 +lat_2=25 +x_0=0 +y_0=0 +R=6371200 +units=m +no_defs"
TRANSFORM = Affine(2539.7, 0, -1900000, 0, -2539.7, 2100000)

def test_growth_matches_the_one_place_version():
    rng = np.random.default_rng(0)
    height = rng.uniform(0, 3000, (40, 50)); precip = rng.uniform(5, 100, (40, 50)) + height * .03
    all_cells = spots.growth(precip, height)
    for r, c in ((0, 0), (20, 20), (39, 49), (3, 45)):
        assert all_cells[r, c] == pytest.approx(resorts.wetter_with_height(precip, height, [r], [c])[0], abs=1e-9)

@pytest.mark.skipif(not shutil.which("node") and not os.environ.get("CI"), reason="needs Node; runs on GitHub")
@pytest.mark.parametrize("ensemble_on, models_on", [(True, True), (False, True), (True, False)])
def test_browser_and_python_agree(ensemble_on, models_on, tmp_path):
    from rasterio.crs import CRS as Crs
    rng, crs, shape = np.random.default_rng(1), Crs.from_string(CRS), (150, 170)
    height = np.kron(rng.uniform(800, 3200, (15, 17)), np.ones((10, 10))).astype("float32")
    land = (height * .03 + 20).astype("float32"), height
    blend = {h: rng.gamma(.5, 1, shape) for h in range(6, 169, 6)}
    ratios = {h: rng.uniform(6, 20, shape).astype("float32") for h in range(6, 265, 6)}
    def fields(step, late, hours):
        grid = Affine(step, 0, -125, 0, -step, 48); n = round(25 / step)
        def one():
            precip = rng.gamma(.5, 3, (n, n)).astype("float32")
            return {"precip": precip, "snow": precip * rng.uniform(0, 1, (n, n)).astype("float32"), "temp": rng.uniform(265, 280, (n, n)).astype("float32"), "half": rng.integers(0, 51, (n, n)).astype("uint8")}
        return RUN - timedelta(hours=late), {h: one() for h in hours}, grid
    weather = {"gfs": fields(.25, 0, range(6, 193, 6)), "ecmwf": fields(.1, 6, range(6, 193, 6)), "gdps": fields(.15, 36, range(6, 193, 6))} if models_on else {}
    ensemble = None
    if ensemble_on:
        n, grid = 50, Affine(.5, 0, -125.25, 0, -.5, 48.25)
        at = {}
        for h in outlook.LONG:
            rain = rng.gamma(.3, 2, (31, n, n)).astype("float32"); at[h] = list(rain * rng.uniform(0, 1, (31, n, n))), list(rain)
        ensemble = RUN - timedelta(hours=6), at, {h: rng.uniform(265, 280, (n, n)).astype("float32") for h in outlook.LONG}, grid
    for h in (90, 144):
        weather and weather["ecmwf"][1][h].pop("half")   # some steps without 3-hour amounts
    clock = {h: np.sort(rng.integers(0, 51, (5, *shape)), axis=0).astype("uint8") for h in range(6, 49, 6) if h != 12}
    places = [{"id": str(i), "lat": a, "lon": o, "base": b, "top": t} for i, (a, o, b, t) in enumerate(
        [(41.1, -112.3, 1200, 2600), (40.2, -115.9, 1800, 1900), (42.4, -113.7, 900, 3600)])]
    result = resorts.forecast(places, RUN, blend, ratios, land, crs, TRANSFORM, weather, ensemble, clock)
    assert spots.publish(tmp_path, RUN, blend, ratios, land, crs, TRANSFORM, weather, ensemble, clock) == 9
    wanted = [(p, level, {"base": p["base"], "upper": p["top"], "middle": (p["base"] + p["top"]) / 2}[level]) for p in places for level in resorts.LEVELS]
    out = subprocess.run(["node", "tests/run_point.mjs", str(tmp_path), *(f"{p['lat']},{p['lon']},{m}" for p, _, m in wanted), "20,-140,100"],
                         capture_output=True, text=True, check=True).stdout.splitlines()
    assert "outside" in json.loads(out[-1])["error"]
    for line, (p, level, _) in zip(out, wanted):
        got, want = json.loads(line), result[int(p["id"])][level]
        assert set(got) == set(want)
        for k in set(want) - {"m", "timing", "rain"}:
            assert np.allclose(got[k], want[k], rtol=.02, atol=.15), (p["id"], level, k)
        assert len(got["rain"]) == len(want["rain"]) and any(want["rain"][-30:])
        pairs = list(zip(got["rain"], want["rain"]))   # rounding in the files can move a block that is just about rain
        assert all((a is None) == (b is None) for a, b in pairs) and np.mean([a is None or abs(a - b) <= 7 for a, b in pairs]) > .9
        full = lambda c, s: c or list(2 * timing.even(6 if s < 8 else 2))
        assert set(got["timing"]) == set(want["timing"]) == set(want) - {"m", "low", "high", "gefs", "timing", "rain"}   # a model that is too old is in neither
        for k, curves in want["timing"].items():
            assert len(curves) == len(got["timing"][k]) == 28
            for s, (a, b) in enumerate(zip(got["timing"][k], curves)):
                assert np.allclose(full(a, s), full(b, s), atol=4), (p["id"], level, k, s)

def test_alaska_map_square_matches_the_grid(tmp_path):
    from rasterio.warp import transform as project
    from rasterio.crs import CRS as Crs
    crs = Crs.from_proj4("+proj=stere +lat_0=90 +lat_ts=60 +lon_0=210 +R=6371200 +units=m")
    t = Affine(2976.56, 0, -2620872.33, 0, -2976.56, -1522470.84)
    script = "const fs=require('fs');(0,eval)(fs.readFileSync('point.js','utf8'));const ix=JSON.parse(process.argv[1]);" \
             "const p=createPoint(async()=>new TextEncoder().encode(JSON.stringify(ix)).buffer);" \
             "(async()=>{for(const a of process.argv.slice(2))console.log(await p.square(...a.split(',').map(Number)))})()"
    index = {"projection": spots.projection(crs), "transform": list(t)[:6], "shape": [1105, 1649], "tile": 64, "tiles": []}
    places = [(61, -149.1), (58.27, -134.51), (64.05, -139.4), (53.9, -166.5), (69.5, -125)]
    out = subprocess.run(["node", "-e", script, json.dumps(index), *(f"{a},{o}" for a, o in places)], capture_output=True, text=True, check=True).stdout.split()
    xs, ys = project("EPSG:4326", crs, [o for _, o in places], [a for a, _ in places])
    assert out == [f"{int((y - t.f) / t.e)},{int((x - t.c) / t.a)}" for x, y in zip(xs, ys)]

def test_squares_past_the_date_line_are_left_out():
    assert spots.outside((175, 51, -178, 53)) and spots.outside((-180.5, 51, -178, 53)) and not spots.outside((-150, 60, -147, 62))
