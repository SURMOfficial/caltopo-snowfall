import numpy as np
from PIL import Image
from rasterio.transform import from_bounds
import tiles

def test_classify_bands():
    v = np.array([0, .09, .1, .99, 1, 2, 4, 6, 8, 12, 18, 24, 36, 48, 72, 100, 200, np.nan])
    assert tiles.classify(v).tolist() == [0, 0, 1, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 13, 0]

def test_one_color_per_band():
    assert len(tiles.COLORS) == len(tiles.BANDS) == 13

def test_tile_range_matches_known_tile():
    xs, ys = tiles.tile_range(5)
    assert 5 in xs and 12 in ys          # Salt Lake City is 5/6/12
    assert 6 in xs

def test_render_puts_snow_in_the_right_place(tmp_path):
    # 10 inches between 112W-111W, 40N-41N; nothing elsewhere
    a = np.zeros((300, 600)); lons = -125 + (np.arange(600) + .5) * .1; lats = 50 - (np.arange(300) + .5) * .1
    a[np.ix_((lats > 40) & (lats < 41), (lons > -112) & (lons < -111))] = 10
    n = tiles.render(a, "EPSG:4326", from_bounds(-125, 20, -65, 50, 600, 300), tmp_path, zooms=[8])
    xs, ys = tiles.tile_range(8)
    assert n == len(xs) * len(ys) == len(list(tmp_path.rglob("*.png")))
    def pixel(lon, lat):
        x, y = tiles.lonlat_to_tile(lon, lat, 8)
        im = Image.open(tmp_path / "8" / str(int(x)) / f"{int(y)}.png").convert("RGBA")
        return im.getpixel((int(x % 1 * 256), int(y % 1 * 256)))
    hit = pixel(-111.5, 40.5)
    assert hit[:3] == tiles.COLORS[5] and hit[3] > 0    # 8-12 inch band
    assert pixel(-113, 40.5)[3] == 0 and pixel(-111.5, 42)[3] == 0
