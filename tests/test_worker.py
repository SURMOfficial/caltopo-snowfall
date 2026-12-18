import os
import shutil
import subprocess
import numpy as np
import pytest
from PIL import Image
from rasterio.transform import from_bounds
import tiles

pytestmark = pytest.mark.skipif(not shutil.which("node") and not os.environ.get("CI"), reason="needs Node; runs on GitHub")

TRANSFORM = from_bounds(-125, 20, -65, 50, 600, 300)

def run(site, out, *paths):
    out.mkdir(exist_ok=True)
    r = subprocess.run(["node", "tests/run_worker.mjs", str(site), str(out), *paths], capture_output=True, text=True, check=True)
    return [int(s) for s in r.stdout.split()]

@pytest.fixture(scope="module")
def snow():
    a = np.kron(np.random.default_rng(1).uniform(0, 45, (30, 60)), np.ones((10, 10)))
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
        want = tiles.classify(tiles._warp(snow.astype("float32"), "EPSG:4326", TRANSFORM, z, x * 256, y * 256, 256, 256))
        palette = np.array([(0, 0, 0, 0)] + [(*c, tiles.ALPHA) for c in tiles.COLORS])
        assert (got != palette[want]).any(axis=2).mean() < 0.05

def test_no_snow_is_transparent_and_bad_requests_are_refused(site, tmp_path):
    far = "/7day/14/1/1.png"
    assert run(site, tmp_path / "o", far, "/7day/3/9/1.png", "/9day/10/1/1.png", "/7day/30/1/1.png", "/") == [200, 404, 404, 404, 404]
    assert np.asarray(Image.open(tmp_path / "o" / "0.png").convert("RGBA"))[..., 3].max() == 0

def test_outage_is_an_error_not_a_snow_free_map(tmp_path):
    assert run("BROKEN", tmp_path / "o", "/7day/12/700/1500.png", "/7day/6/10/20.png") == [503, 503]
