import numpy as np
from PIL import Image
from rasterio.transform import from_bounds
import tiles

def test_classify_bands():
    v = np.array([0, .09, .1, .99, 1, 2, 4, 6, 8, 12, 18, 24, 36, 48, 72, 100, 149, 150, 200, np.nan])
    assert tiles.classify(v).tolist() == [0, 0, 1, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 13, 14, 14, 0]

def test_one_color_per_band():
    assert len(tiles.COLORS) == len(tiles.BANDS) == 14

def test_tile_range_matches_known_tile():
    xs, ys = tiles.tile_range(5)
    assert 5 in xs and 12 in ys          # Salt Lake City is 5/6/12
    assert 6 in xs

def test_render_puts_snow_in_the_right_place(tmp_path):
    # 10 inches between 112W-111W, 40N-41N; nothing elsewhere
    a = np.zeros((300, 600)); lons = -125 + (np.arange(600) + .5) * .1; lats = 50 - (np.arange(300) + .5) * .1
    a[np.ix_((lats > 40) & (lats < 41), (lons > -112) & (lons < -111))] = 10
    n = tiles.render(a, "EPSG:4326", from_bounds(-125, 20, -65, 50, 600, 300), tmp_path, zooms=[8])
    assert 0 < n == len(list(tmp_path.rglob("*.png"))) < 10    # tiles without snow are left out
    def pixel(lon, lat):
        x, y = tiles.lonlat_to_tile(lon, lat, 8)
        im = Image.open(tmp_path / "8" / str(int(x)) / f"{int(y)}.png").convert("RGBA")
        return im.getpixel((int(x % 1 * 256), int(y % 1 * 256)))
    hit = pixel(-111.5, 40.5)
    assert hit[:3] == tiles.COLORS[5] and hit[3] > 0    # 8-12 inch band
    assert pixel(-111.1, 40.95)[3] > 0 and pixel(-110.9, 40.5)[3] == 0

def test_ranges_cover_alaska_without_repeating_a_tile():
    for z in tiles.ZOOMS:
        every = [(x, y) for xs, ys in tiles.ranges(z, True) for x in xs for y in ys]
        assert len(every) == len(set(every))
        for lon, lat in [(-149.1, 61), (-134.5, 58.3), (-135, 60.6), (-166.5, 53.9), (-120.2, 39.3), (-130.3, 54.4)]:
            x, y = tiles.lonlat_to_tile(lon, lat, z)
            assert (int(x), int(y)) in every

def test_alaska_fills_only_where_the_main_grid_has_nothing():
    main = np.full((300, 600), 5.); main[:150] = np.nan       # nothing north of 50
    both = [(main, "EPSG:4326", from_bounds(-150, 40, -90, 60, 600, 300)), (np.full((300, 600), 20.), "EPSG:4326", from_bounds(-150, 40, -90, 60, 600, 300))]
    x, y = tiles.lonlat_to_tile(-120, 50, 5)
    got = tiles._warp(tiles._sources(*both[0], both[1]), 5, int(x) * 256, int(y) * 256, 256, 512)
    assert got[0, 0] == 20 and got[-1, 0] == 5

def test_the_main_grid_turns_into_the_alaska_grid_at_its_edge():
    main = np.full((200, 300), 4.), "EPSG:4326", from_bounds(-150, 40, -120, 60, 300, 200)   # to 60 north
    far = np.full((200, 600), 10.), "EPSG:4326", from_bounds(-160, 52, -100, 72, 600, 200)   # from 52 north
    got = tiles.fade(main, far)[0]
    middle = got[:, 150]
    assert middle[0] == 10 and (middle[80:] == 4).all()
    steps = np.diff(middle)
    assert (steps <= 1e-5).all() and -steps.min() < .2          # no jump, neither here nor where the other grid ends
    assert (got[150:] == 4).all() and main[0].max() == 4        # where there is only one grid; and the grid passed in is left alone
    hole = np.full((200, 600), 10.); hole[:] = np.nan
    assert (tiles.fade(main, (hole, *far[1:]))[0] == 4).all()


def test_the_worker_and_the_dashboard_use_the_same_colors():
    import re
    from pathlib import Path
    root = Path(__file__).parent.parent
    worker, page = ((root / f).read_text(encoding="utf8") for f in ("worker/worker.js", "ski.html"))
    numbers = lambda text: [float(v) for v in re.findall(r"[\d.]+", text)]
    assert numbers(re.search(r"const BANDS = \[(.*?)\]", worker)[1]) == tiles.BANDS
    assert numbers(re.search(r"const COLORS = \[(.*?)\]\]", worker, re.S)[1]) == [v for c in tiles.COLORS for v in c]
    assert numbers(re.search(r"const BANDS=\[(.*?)\]", page)[1]) == tiles.BANDS
    assert re.findall(r"#\w{6}", re.search(r"COLORS=\[(.*?)\]", page)[1]) == ["#%02x%02x%02x" % c for c in tiles.COLORS]


def test_places_without_snow_are_skipped_but_never_one_with_snow(tmp_path, monkeypatch):
    a = np.zeros((300, 600)); lons = -125 + (np.arange(600) + .5) * .1; lats = 50 - (np.arange(300) + .5) * .1
    a[100, 140] = a[40, 500] = 5; a[200:203, 300:303] = .11; a[10, 10] = np.nan
    grid = a, "EPSG:4326", from_bounds(-125, 20, -65, 50, 600, 300)
    files = lambda d: {p.relative_to(d): p.read_bytes() for p in d.rglob("*") if p.is_file()}
    tiles.render(*grid, tmp_path / "a", zooms=[4, 7, 9]); tiles.write_values(*grid, tmp_path / "b")
    monkeypatch.setattr(tiles, "_maybe_snow", lambda *_: True)
    tiles.render(*grid, tmp_path / "c", zooms=[4, 7, 9]); tiles.write_values(*grid, tmp_path / "d")
    assert files(tmp_path / "a") == files(tmp_path / "c") and files(tmp_path / "b") == files(tmp_path / "d")
    assert len(files(tmp_path / "b")) > 3
