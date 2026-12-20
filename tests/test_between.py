import gzip
import json
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from rasterio.warp import transform as project

import between
import tiles
import timing
from test_spots import CRS, RUN, TRANSFORM, outlook, resorts, spots
from datetime import timedelta
from affine import Affine

node = pytest.mark.skipif(not shutil.which("node") and not os.environ.get("CI"), reason="needs Node; runs on GitHub")


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """Smooth made-up weather, published the way build.py does"""
    from rasterio.crs import CRS as Crs
    crs = Crs.from_string(CRS)
    out, rng, shape = tmp_path_factory.mktemp("any"), np.random.default_rng(4), (128, 128)
    r, c = np.mgrid[:128, :128] / 128
    height = (1500 + 800 * np.sin(5 * c)).astype("float32")
    land = (height * .03 + 20).astype("float32"), height
    blend = {h: (.4 + .3 * np.sin(h + 6 * r) + .2 * c) * (h % 24 != 0) for h in range(6, 169, 6)}
    ratios = {h: (12 + 3 * c).astype("float32") for h in range(6, 265, 6)}

    def fields(step, late):
        n = round(25 / step)
        y, x = np.mgrid[:n, :n] / n

        def one(h):
            rain = (1 + np.sin(h + 4 * x)).astype("float32")
            return {"precip": rain, "snow": rain * .7, "temp": (271 + 3 * y).astype("float32"), "half": np.full((n, n), 10 + h % 30, "uint8")}
        return RUN - timedelta(hours=late), {h: one(h) for h in range(6, 193, 6)}, Affine(step, 0, -125, 0, -step, 48)
    weather = {"gfs": fields(.25, 0), "ecmwf": fields(.1, 6)}
    weather["ecmwf"][1][90].pop("half")
    at = {h: (list(a := rng.gamma(.5, 1, (31, 1, 1)).astype("float32") * np.ones((31, 50, 50), "float32")), list(a)) for h in outlook.LONG}
    ensemble = RUN, at, {h: np.full((50, 50), 268, "float32") for h in outlook.LONG}, Affine(.5, 0, -125.25, 0, -.5, 48.25)
    clock = {h: np.sort(rng.integers(0, 51, (5, 1, 1)), axis=0).astype("uint8") * np.ones((1, *shape), "uint8") for h in range(6, 49, 6) if h != 12}
    assert spots.publish(out, RUN, blend, ratios, land, crs, TRANSFORM, weather, ensemble, clock) == 4
    assert between.publish(out, out / "between", 2) == 4
    return out


def lat_lon(r, c):
    x, y = TRANSFORM * (c + .5, r + .5)
    return [round(v[0], 5) for v in project(CRS, "EPSG:4326", [x], [y])][::-1]


def unpack(path, wide):
    b = np.frombuffer(gzip.decompress(path.read_bytes()), "uint8").reshape(2, -1)
    return (b[0] | b[1].astype("uint16") << 8).reshape(-1, wide)


@node
def test_totals_match_the_forecast_for_a_spot(made):
    index, cells = json.loads((made / "between" / "index.json").read_text()), [(20, 30), (70, 90), (100, 10)]
    assert index["hours"] == [*range(49), *range(51, 169, 3), *range(174, 385, 6)]
    heights = [between.read(made / f"{r // 64}-{c // 64}.bin")[1]["height"].reshape(64, 64)[r % 64, c % 64] for r, c in cells]
    out = subprocess.run(["node", "tests/run_point.mjs", str(made), *("%s,%s,%s" % (*lat_lon(*p), h) for p, h in zip(cells, heights))],
                         capture_output=True, text=True, check=True).stdout.splitlines()
    for (r, c), line in zip(cells, out):
        want = json.loads(line)
        got = between.square(made, f"{r // 64}-{c // 64}")[:, r % 64, c % 64] * between.UNIT
        six = [index["hours"].index(h) for h in range(0, 385, 6)]
        assert np.allclose(got[six], want["best"], atol=.06, rtol=.01)
        for s in range(28):   # inside the steps too
            curve, (a, b) = want["timing"]["best"][s], np.array(want["best"])[[s, s + 1]]
            n = 6 if s < timing.EARLY else 2
            curve = [100 * i / n for i in range(1, n)] if not curve else curve
            inner = got[six[s] + 1:six[s + 1]]
            assert len(inner) == len(curve) and np.allclose(inner, a + (b - a) * np.array(curve) / 100, atol=.12), s


@node
def test_the_map_shows_the_snow_between_two_times(made):
    asks = [(r, c, *span, z) for r, c in ((20, 30), (63, 64), (100, 100)) for span in ((0, 24), (5.5, 31), (60, 200), (0, 360)) for z in (5, 7, 8, 11)]
    out = subprocess.run(["node", "tests/run_between.mjs", str(made / "between"), *(",".join(map(str, (*lat_lon(r, c), *rest))) for r, c, *rest in asks)],
                         capture_output=True, text=True, check=True).stdout.split()
    hours, seen = between.steps(json.loads((made / "index.json").read_text())), set()
    for (r, c, a, b, z), band in zip(asks, map(int, out)):
        line = between.square(made, f"{r // 64}-{c // 64}")[:, r % 64, c % 64] * between.UNIT
        inches = np.interp(b, hours, line) - np.interp(a, hours, line)
        slack = .15 + .03 * inches
        assert tiles.classify(inches - slack) <= band <= tiles.classify(inches + slack), (r, c, a, b, z, inches, band)
        seen.add(band)
    assert len(seen) > 3


@node
def test_the_map_shows_a_single_model(made):
    """Near and far, against the forecast for the spot; after the model's last hour it grows as the best estimate does"""
    index = json.loads((made / "between" / "index.json").read_text())
    assert {m: len(h) for m, h in index["models"].items()} == {"nbm": 29, "gefs": 29, "gfs": 49, "ecmwf": 49}
    cells, spans = [(20, 30), (100, 100), (70, 90)], ((0, 24), (5.5, 31), (60, 135), (40, 168), (60, 200), (200, 300))
    asks = [(i, m, *span, z) for i in range(3) for m in index["models"] for span in spans for z in (6, 10)]
    out = subprocess.run(["node", "tests/run_between.mjs", str(made / "between"), *(",".join(map(str, (*lat_lon(*cells[i]), a, b, z, m))) for i, m, a, b, z in asks)],
                         capture_output=True, text=True, check=True).stdout.split()
    tall = [between.read(made / f"{r // 64}-{c // 64}.bin")[1]["height"].reshape(64, 64)[r % 64, c % 64] for r, c in cells]
    spots_ = [json.loads(v) for v in subprocess.run(["node", "tests/run_point.mjs", str(made), *("%s,%s,%s" % (*lat_lon(*p), h) for p, h in zip(cells, tall))],
                                                    capture_output=True, text=True, check=True).stdout.splitlines()]

    def line(d, k):
        x, y = [0], [0]
        for s, (a, b) in enumerate(zip(d[k], d[k][1:])):
            curve = d["timing"].get(k, [0] * 28)[s] if k != "gefs" and s < 28 else d["timing"]["nbm"][s] if s < timing.EARLY else [50]
            curve = curve or [100 * i / 6 for i in range(1, 6)] if s < timing.EARLY else curve or [50]
            x += [6 * s + 6 * (i + 1) / (len(curve) + 1) for i in range(len(curve))] + [6 * s + 6]
            y += [a + (b - a) * v / 100 for v in curve] + [b]
        return lambda h: np.interp(h, x, y)
    seen = set()
    for (i, m, a, b, z), band in zip(asks, map(int, out)):
        own, best = line(spots_[i], m), line(spots_[i], "best")
        total = lambda h: own(min(h, 168)) + best(max(h, 168)) - best(168)
        inches, slack = total(b) - total(a), .15
        slack += .04 * inches
        assert tiles.classify(inches - slack) <= band <= tiles.classify(inches + slack), (cells[i], m, a, b, z, inches, band)
        seen.add(band)
    assert len(seen) > 3


@node
def test_the_two_grids_fade_into_each_other(tmp_path):
    """The page blends two grids as tiles.fade does"""
    from rasterio.transform import Affine as A
    lcc = {"lat": 25, "lat0": 25, "lon0": -95, "r": 6371200, "x0": 0, "y0": 0}
    main, other = A(*TRANSFORM)[:6], (A(*TRANSFORM) * A.translation(20, -80))[:6]
    shape, grids = (256, 256), []
    for folder, transform, inches in (("a", main, 4.), ("b", other, 30.)):
        d = tmp_path / folder
        d.mkdir()
        for i in range(2):
            (d / f"all-{i}.bin").write_bytes(tiles.pack(tiles.corners(np.full((128, 128), inches * i / between.UNIT))))
        (d / "index.json").write_text(json.dumps({"start": RUN.isoformat(), "tile": 64, "projection": lcc, "transform": transform, "shape": shape,
                                                  "hours": [0, 24], "unit": between.UNIT, "coarse": 2, "wide": [128, 128], "tiles": []}))
        grids.append((np.full(shape, inches), between.projection(lcc), A(*transform)))
    want = tiles.fade(*grids)[0]
    asks = [(r, 128) for r in (2, 10, 20, 30, 40, 50, 60, 70, 100)]
    out = subprocess.run(["node", "tests/run_between.mjs", f"{tmp_path.as_posix()}/a,b", *(",".join(map(str, (*lat_lon(r, c), 0, 24, 7))) for r, c in asks)],
                         capture_output=True, text=True, check=True).stdout.split()
    for (r, c), band in zip(asks, map(int, out)):
        assert tiles.classify(want[r, c] - .6) <= band <= tiles.classify(want[r, c] + .6), (r, want[r, c], band)
    assert len(set(out)) > 4


def test_the_far_view_is_the_average_of_the_close_one(made):
    index = json.loads((made / "between" / "index.json").read_text())
    high, wide = index["wide"]
    whole = np.cumsum(np.cumsum(unpack(made / "between" / "all-60.bin", wide), axis=0, dtype="uint16"), axis=1, dtype="uint16")
    assert whole.shape == (high, wide) == (64, 64)
    assert np.allclose(whole[:32, :32], between.square(made, "0-0")[60].reshape(32, 2, 32, 2).mean(axis=(1, 3)), atol=.51)


@node
def test_files_that_fail_once_are_asked_for_again():
    code = """require('./snow.js');let asked;const run=async answers=>{asked=0;
      globalThis.fetch=async()=>{const a=answers[Math.min(asked++,answers.length-1)];if(a==='cut')throw TypeError('cut');return {status:a,ok:a<400}};
      const got=await snowMap.load('x',{},[1,1]).then(r=>r.status,e=>e.message);return [got,asked]};
      (async()=>console.log(JSON.stringify([await run([200]),await run([503,200]),await run(['cut',429,200]),await run([503]),await run([404]),await run(['cut'])])))()"""
    out = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [[200, 1], [200, 2], [200, 3], [503, 3], [404, 1], ["cut", 3]]


def test_packing_survives_any_numbers():
    a = np.random.default_rng(0).integers(0, 65536, (258, 258))
    raw = np.frombuffer(gzip.decompress(tiles.pack(tiles.corners(a))), "uint8").reshape(2, -1)
    v = (raw[0] | raw[1].astype("uint16") << 8).reshape(258, 258)
    assert (np.cumsum(np.cumsum(v, axis=0, dtype="uint16"), axis=1, dtype="uint16") == a).all()


def test_the_page_reads_the_number_files(tmp_path):
    """The page reads the snow depth and recent snow of a spot from these files"""
    a = np.random.default_rng(1).integers(0, 65536, (258, 258))
    (tmp_path / "a.bin").write_bytes(tiles.pack(tiles.corners(a)))
    code = "require('./snow.js');snowMap.grid(require('fs').readFileSync(process.argv[1])).then(v=>console.log(JSON.stringify([...v])))"
    out = subprocess.run(["node", "-e", code, str(tmp_path / "a.bin")], capture_output=True, text=True, check=True).stdout
    assert (np.array(json.loads(out)).reshape(258, 258) == a).all()
    page = Path("ski.html").read_text("utf8")
    assert page.count("snowMap.grid(") == 2 and "new Uint16Array(b)" not in page
