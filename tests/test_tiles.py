import numpy as np
from PIL import Image
from rasterio.transform import from_bounds
import tiles

def test_classify_bands():
    v = np.array([0, .09, .1, .99, 1, 2, 4, 6, 8, 12, 18, 24, 36, 200, np.nan])
    assert tiles.classify(v).tolist() == [0, 0, 1, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 10, 0]

def test_one_color_per_band():
    assert len(tiles.COLORS) == len(tiles.BANDS) == 10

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

def test_goes_to_zoom_12_because_that_is_caltopos_lowest_max_zoom():
    assert max(tiles.ZOOMS) == 12

def test_outline_covers_the_lower_48_and_southern_canada():
    inside = {"Seattle": (-122.3, 47.6), "Cape Flattery": (-124.7, 48.38), "Mt Baker": (-121.8, 48.8), "Northwest Angle": (-95.1, 49.35),
              "Isle Royale": (-88.8, 48.1), "Sault Ste Marie": (-84.35, 46.5), "Detroit": (-83.05, 42.33),
              "Buffalo": (-78.88, 42.89), "Fort Kent": (-68.6, 47.25), "Eastport": (-67.0, 44.9),
              "Cape Cod": (-69.95, 41.7), "Outer Banks": (-75.5, 35.25), "Key West": (-81.8, 24.55),
              "Brownsville": (-97.4, 25.9), "Big Bend": (-103.2, 29.0), "El Paso": (-106.5, 31.76),
              "Bootheel": (-108.3, 31.35), "San Diego": (-117.1, 32.6), "Point Conception": (-120.47, 34.45),
              "Cape Mendocino": (-124.4, 40.44),
              "Whistler": (-122.95, 50.1), "Tofino": (-125.9, 49.15), "Haida Gwaii": (-132.0, 53.3), "Smithers": (-127.2, 54.8),
              "Prince George": (-122.75, 53.9), "Jasper": (-118.1, 52.9), "Edmonton": (-113.5, 53.5),
              "Calgary": (-114.1, 51.0), "Winnipeg": (-97.1, 49.9), "Thunder Bay": (-89.25, 48.4),
              "Toronto": (-79.4, 43.7), "Ottawa": (-75.7, 45.6), "Quebec City": (-71.2, 46.8), "Gaspe": (-64.5, 48.8),
              "Halifax": (-63.6, 44.6), "Sydney NS": (-60.2, 46.1)}
    outside = {"Monterrey": (-100.3, 25.7), "Open Pacific": (-133.0, 45.0), "Open Atlantic": (-68.0, 35.0)}
    for name, (lon, lat) in inside.items():
        x, y = tiles.lonlat_to_tile(lon, lat, 12)
        assert tiles.in_area(12, int(x), int(y)), name
    for name, (lon, lat) in outside.items():
        x, y = tiles.lonlat_to_tile(lon, lat, 12)
        assert not tiles.in_area(12, int(x), int(y)), name

def test_close_zooms_draw_snow_and_skip_blank_tiles(tmp_path):
    a = np.zeros((300, 600)); a[90:100, 130:140] = 10   # 112-111W, 40-41N
    n = tiles.render(a, "EPSG:4326", from_bounds(-125, 20, -65, 50, 600, 300), tmp_path, zooms=[10])
    files = list(tmp_path.rglob("*.png"))
    assert n == len(files) and 9 <= n <= 30
    x, y = tiles.lonlat_to_tile(-111.5, 40.5, 10)
    im = Image.open(tmp_path / "10" / str(int(x)) / f"{int(y)}.png").convert("RGBA")
    assert im.getpixel((128, 128))[:3] == tiles.COLORS[5]

def test_enlarged_tiles_match_drawing_directly_from_the_data(tmp_path):
    rng = np.random.default_rng(1)
    a = np.kron(rng.uniform(0, 30, (30, 60)), np.ones((10, 10)))
    a[:80] = a[120:] = 0; a[:, :120] = a[:, 160:] = 0   # keep it quick: snow in one region only
    transform = from_bounds(-125, 20, -65, 50, 600, 300)
    tiles.render(a, "EPSG:4326", transform, tmp_path, zooms=[11])
    x, y = (int(v) for v in tiles.lonlat_to_tile(-111.05, 40.05, 11))
    for tx, ty in [(x, y), (x + 1, y), (x, y + 1), (x + 5, y + 3)]:
        direct = tiles.classify(tiles._warp(a.astype("float32"), "EPSG:4326", transform, 11, tx * 256, ty * 256, 256, 256))
        drawn = np.asarray(Image.open(tmp_path / "11" / str(tx) / f"{ty}.png"))
        assert (direct != drawn).mean() < 0.02
