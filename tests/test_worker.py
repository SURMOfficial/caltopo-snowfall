import json
import os
import shutil
import subprocess
from pathlib import Path
import numpy as np
import pytest
from PIL import Image
from rasterio.transform import from_bounds
import runs
import tiles

pytestmark = pytest.mark.skipif(not shutil.which("node") and not os.environ.get("CI"), reason="needs Node; runs on GitHub")

INK = [(20, 24, 40, 255), (62, 70, 96, 255)]   # the amount; the name and range beside it
TRANSFORM = from_bounds(-125, 20, -65, 50, 600, 300)

def run(site, out, *paths):
    out.mkdir(exist_ok=True)
    r = subprocess.run(["node", "tests/run_worker.mjs", str(site), str(out), *paths], capture_output=True, text=True, check=True)
    return [int(s) for s in r.stdout.split()]

@pytest.fixture(scope="module")
def snow():
    a = np.kron(np.random.default_rng(1).uniform(0, 130, (30, 60)), np.ones((10, 10)))
    a[:80] = a[120:] = 0; a[:, :120] = a[:, 160:] = 0
    return a

@pytest.fixture(scope="module")
def site(snow, tmp_path_factory):
    d = tmp_path_factory.mktemp("site")
    assert tiles.write_values(snow, "EPSG:4326", TRANSFORM, d / "values" / "7day") > 0
    return d

@pytest.mark.parametrize("z", [10, 12, 13, 16, 21])
def test_matches_drawing_directly_from_the_data(z, snow, site, tmp_path):
    spots = [tuple(int(v) for v in tiles.lonlat_to_tile(lon, lat, z)) for lon, lat in [(-111.05, 40.05), (-110.3, 39.4), (-112.5, 41.2)]]
    assert run(site, tmp_path / "o", *[f"/7day/{z}/{x}/{y}.png" for x, y in spots]) == [200] * 3
    for i, (x, y) in enumerate(spots):
        got = np.asarray(Image.open(tmp_path / "o" / f"{i}.png").convert("RGBA"))
        want = tiles.classify(tiles._warp([(snow.astype("float32"), "EPSG:4326", TRANSFORM)], z, x * 256, y * 256, 256, 256))
        palette = np.array([(0, 0, 0, 0)] + [(*c, tiles.ALPHA) for c in tiles.COLORS])
        label = np.zeros((256, 256), bool); label[81:110, 80:176] = True
        assert ((got != palette[want]).any(axis=2) & ~label).mean() < 0.05

def test_no_snow_is_transparent_and_bad_requests_are_refused(site, tmp_path):
    far = "/7day/14/1/1.png"
    assert run(site, tmp_path / "o", far, "/7day/3/9/1.png", "/9day/10/1/1.png", "/7day/30/1/1.png", "/") == [200, 404, 404, 404, 404]
    assert np.asarray(Image.open(tmp_path / "o" / "0.png").convert("RGBA"))[..., 3].max() == 0

def test_outage_is_an_error_not_a_snow_free_map(tmp_path):
    assert run("BROKEN", tmp_path / "o", "/7day/12/700/1500.png", "/7day/6/10/20.png") == [503, 503]

def ink(path):
    got = np.asarray(Image.open(path).convert("RGBA"))
    return np.any([(got == c).all(axis=2) for c in INK], axis=0)

def label_rows(path):
    return np.flatnonzero(ink(path).any(axis=1))

def test_labels_only_where_there_is_snow_and_layers_do_not_overlap(tmp_path):
    flat = np.zeros((300, 600)); flat[90:110, 130:150] = 14
    for d in ("7day", "3day"):
        tiles.write_values(flat, "EPSG:4326", TRANSFORM, tmp_path / "s" / "values" / d)
    x, y = (int(v) for v in tiles.lonlat_to_tile(-111, 40, 13))
    dry = tuple(int(v) for v in tiles.lonlat_to_tile(-100, 40, 13))
    assert run(tmp_path / "s", tmp_path / "o", f"/7day/13/{x}/{y}.png", f"/3day/13/{x}/{y}.png", "/7day/13/%d/%d.png" % dry) == [200] * 3
    seven, three, none = (label_rows(tmp_path / "o" / f"{i}.png") for i in range(3))
    assert len(seven) and len(three) and len(none) == 0
    assert seven.max() + 4 < three.min()

LAYERS = [m + d for m in ("", "ecmwf-", "gfs-", "gdps-") for d in ("7day", "3day")] + ["mix-7day", "mix-3day", "gefs-15day", "depth"]

def test_every_layer_has_its_own_label_line(tmp_path):
    flat = np.zeros((300, 600)); flat[90:110, 130:150] = 108
    for d in LAYERS:
        tiles.write_values(flat, "EPSG:4326", TRANSFORM, tmp_path / "s" / "values" / d)
    x, y = (int(v) for v in tiles.lonlat_to_tile(-111, 40, 13))
    assert run(tmp_path / "s", tmp_path / "o", *[f"/{d}/13/{x}/{y}.png" for d in LAYERS]) == [200] * len(LAYERS)
    rows = sorted((r.min(), r.max()) for r in (label_rows(tmp_path / "o" / f"{i}.png") for i in range(len(LAYERS))))
    assert rows[0][0] >= 2 and rows[-1][1] <= 253
    assert all(a[1] + 4 < b[0] for a, b in zip(rows, rows[1:]))

def test_one_and_two_day_layers_are_drawn(tmp_path):
    flat = np.zeros((300, 600)); flat[90:110, 130:150] = 108
    short = [m + d for m in ("", "ecmwf-", "gfs-", "gdps-", "mix-", "past-") for d in ("1day", "2day")] + ["past-3day"]
    for d in short:
        tiles.write_values(flat, "EPSG:4326", TRANSFORM, tmp_path / "s" / "values" / d)
    x, y = (int(v) for v in tiles.lonlat_to_tile(-111, 40, 13))
    assert run(tmp_path / "s", tmp_path / "o", *[f"/{d}/13/{x}/{y}.png" for d in short]) == [200] * len(short)
    assert all(len(label_rows(tmp_path / "o" / f"{i}.png")) for i in range(len(short)))

def test_plain_tiles_have_no_label(site, tmp_path):
    x, y = (int(v) for v in tiles.lonlat_to_tile(-111.05, 40.05, 13))
    assert run(site, tmp_path / "o", f"/7day/13/{x}/{y}.png", f"/7day/13/{x}/{y}.png?plain=1") == [200, 200]
    assert len(label_rows(tmp_path / "o" / "0.png")) and not len(label_rows(tmp_path / "o" / "1.png"))

def test_a_model_missing_from_the_update_is_an_error_not_a_snow_free_map(site, tmp_path):
    assert run(site, tmp_path / "o", "/gfs-7day/13/1570/3099.png", "/gfs-7day/6/12/24.png") == [503, 503]

def test_mix_labels_include_the_range(tmp_path):
    def build(name, low, high):
        for layer, v, zoom in (("", 59, 7), ("-low", low, 5), ("-high", high, 5)):
            if v is not None:
                a = np.zeros((300, 600)); a[60:140, 100:180] = v
                tiles.write_values(a, "EPSG:4326", TRANSFORM, tmp_path / name / "values" / f"mix-7day{layer}", zoom)
        x, y = (int(v) for v in tiles.lonlat_to_tile(-111, 40, 13))
        assert run(tmp_path / name, tmp_path / "o", f"/mix-7day/13/{x}/{y}.png") == [200]
        cols = np.flatnonzero(ink(tmp_path / "o" / "0.png").any(axis=0))
        assert cols.min() >= 2 and cols.max() <= 253
        return cols.max() - cols.min()
    plain = build("same", 59, 59)
    assert build("wide", 32, 81) > plain + 35
    assert build("huge", 100, 136) > plain + 45

def test_depth_label_is_the_number_alone(tmp_path):
    flat = np.zeros((300, 600)); flat[90:110, 130:150] = 45
    for d in ("depth", "7day"):
        tiles.write_values(flat, "EPSG:4326", TRANSFORM, tmp_path / "s" / "values" / d)
    x, y = (int(v) for v in tiles.lonlat_to_tile(-111, 40, 13))
    assert run(tmp_path / "s", tmp_path / "o", f"/depth/13/{x}/{y}.png", f"/7day/13/{x}/{y}.png") == [200, 200]
    depth, week = (np.flatnonzero(ink(tmp_path / "o" / f"{i}.png").any(axis=0)) for i in range(2))
    assert 0 < np.ptp(depth) < np.ptp(week) - 12   # "7d " takes more room than that
    assert abs(depth.min() + depth.max() - week.min() - week.max()) <= 2 * 2

def test_fewer_tiles_have_a_label_up_close(tmp_path):
    flat = np.zeros((300, 600)); flat[60:140, 100:180] = 14
    for d in ("7day", "depth"):
        tiles.write_values(flat, "EPSG:4326", TRANSFORM, tmp_path / "s" / "values" / d)
    for z, part in ((13, 1), (14, 1 / 4), (15, 1 / 8), (18, 1 / 8)):
        x, y = (int(v) // 8 * 8 for v in tiles.lonlat_to_tile(-111, 40, z))
        for layer in ("7day", "depth"):
            assert run(tmp_path / "s", tmp_path / "o", *[f"/{layer}/{z}/{x + i % 8}/{y + i // 8}.png" for i in range(64)]) == [200] * 64
            where = [i for i in range(64) if len(label_rows(tmp_path / "o" / f"{i}.png"))]
            assert len(where) == 64 * part
            places = where if layer == "7day" else places
            assert where == places   # stacked layers are labeled on the same tiles

def test_the_ski_page_draws_the_same_colors(site, tmp_path):
    spots = [(z, *(int(v) for v in tiles.lonlat_to_tile(-111.05, 40.05, z))) for z in (10, 12, 15, 17)]
    assert run(site, tmp_path / "o", *[f"/7day/{z}/{x}/{y}.png?plain=1" for z, x, y in spots]) == [200] * 4
    x, y = (int(v) for v in tiles.lonlat_to_tile(-111.05, 40.05, 7))
    subprocess.run(["node", "tests/run_snow.mjs", str(site / "values" / "7day" / str(x) / f"{y}.bin"), str(tmp_path / "bands"), *["/".join(map(str, s)) for s in spots]], check=True)
    palette = np.array([(0, 0, 0, 0)] + [(*c, tiles.ALPHA) for c in tiles.COLORS])
    for i, bands in enumerate(np.fromfile(tmp_path / "bands", "uint8").reshape(4, 256, 256)):
        assert (np.asarray(Image.open(tmp_path / "o" / f"{i}.png").convert("RGBA")) == palette[bands]).all()

def test_ski_runs(tmp_path):
    z, x, y = 14, 2730, 6270
    n = 2 ** z
    lon = lambda p: (x + p / 256) / n * 360 - 180
    lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * (y + .5) / n))))
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "0_0.json").write_text(json.dumps([["Été Run", 0, 0, runs.flat([[lon(-60), lat], [lon(300), lat]])]]))
    runs.publish(tmp_path / "site" / "runs", tmp_path / "in")
    tile = f"/runs/{z}/{x}/{y}.png"
    assert run(tmp_path / "site", tmp_path / "o", tile, f"/runs/{z}/{x}/{y + 40}.png", "/runs/5/5/12.png", f"/runs/11/{x // 8}/{y // 8}.png") == [200] * 4
    got = np.asarray(Image.open(tmp_path / "o" / "0.png").convert("RGBA")).astype(int)
    assert abs(got[128, 12] - (34, 180, 92, 255)).max() < 60 and got[130, 12, :3].min() > 100   # green, with a white edge
    assert got[:110, :, 3].max() == got[146:, :, 3].max() == 0
    middle = got[122:135, 80:176]
    assert (middle == (255, 255, 255, 255)).all(axis=2).sum() > 25 and (middle == (13, 92, 44, 255)).all(axis=2).sum() > 60   # the name
    for i, seen in ((1, 0), (2, 0), (3, 1)):
        assert (np.asarray(Image.open(tmp_path / "o" / f"{i}.png").convert("RGBA"))[..., 3].max() > 0) == seen
    (tmp_path / "site" / "runs" / "ok").unlink()
    assert run(tmp_path / "site", tmp_path / "o", f"/runs/{z}/{x}/{y + 40}.png") == [503] and run("BROKEN", tmp_path / "o", tile) == [503]

def test_every_run_name_can_be_written():
    signs = Path("worker/worker.js").read_text(encoding="utf8").split("const SIGNS = {")[1].split("\n};")[0]
    have = {line.strip()[1] for line in signs.splitlines() if line.strip()} | {"½"}
    assert {c for f in Path("runs").glob("*_*.json") for r in json.loads(f.read_text(encoding="utf8")) for c in r[0]} <= have
