"""Draw a snowfall grid as transparent web map tiles."""
from concurrent.futures import ThreadPoolExecutor
from math import asinh, floor, pi, radians, tan
from pathlib import Path

import numpy as np
from PIL import Image
from rasterio.transform import from_bounds
from rasterio.warp import Resampling, reproject

BANDS = [0.1, 1, 2, 4, 6, 8, 12, 18, 24, 36]  # inches, lower edge of each color
COLORS = [(190, 225, 250), (135, 195, 240), (80, 155, 225), (35, 110, 200), (15, 65, 160),
          (95, 45, 160), (145, 45, 175), (195, 45, 160), (225, 60, 110), (250, 130, 70)]
ALPHA = 165
ZOOMS = range(3, 10)
WEST, SOUTH, EAST, NORTH = -125.5, 24, -66, 50
EDGE = 20037508.342789244
BLOCK = 8  # tiles per side drawn together


def classify(inches):
    """0 = transparent, 1..10 = color band."""
    v = np.nan_to_num(np.asarray(inches, dtype="float64"), nan=0.0)
    return np.digitize(v, BANDS).astype("uint8")


def lonlat_to_tile(lon, lat, z):
    n = 2 ** z
    return (lon + 180) / 360 * n, (1 - asinh(tan(radians(lat))) / pi) / 2 * n


def tile_range(z):
    x0, y0 = lonlat_to_tile(WEST, NORTH, z)
    x1, y1 = lonlat_to_tile(EAST, SOUTH, z)
    return range(floor(x0), floor(x1) + 1), range(floor(y0), floor(y1) + 1)


def _save(bands, path):
    im = Image.fromarray(bands)
    im.putpalette([0, 0, 0] + [c for rgb in COLORS for c in rgb])
    im.save(path, transparency=bytes([0] + [ALPHA] * len(COLORS)), bits=4)


def render(inches, crs, transform, out, zooms=ZOOMS):
    out = Path(out)
    src = np.where(np.isfinite(inches), inches, -9999).astype("float32")
    jobs = []
    for z in zooms:
        xs, ys = tile_range(z)
        for x in xs:
            (out / str(z) / str(x)).mkdir(parents=True, exist_ok=True)
        jobs += [(z, xs[i:i + BLOCK], ys[j:j + BLOCK])
                 for i in range(0, len(xs), BLOCK) for j in range(0, len(ys), BLOCK)]

    def draw(job):
        z, xs, ys = job
        size = 2 * EDGE / 2 ** z
        w, h = len(xs) * 256, len(ys) * 256
        area = from_bounds(xs[0] * size - EDGE, EDGE - (ys[-1] + 1) * size,
                           (xs[-1] + 1) * size - EDGE, EDGE - ys[0] * size, w, h)
        dst = np.full((h, w), np.nan, "float32")
        reproject(src, dst, src_transform=transform, src_crs=crs, src_nodata=-9999,
                  dst_transform=area, dst_crs="EPSG:3857", dst_nodata=np.nan,
                  resampling=Resampling.bilinear)
        bands = classify(dst)
        for i, x in enumerate(xs):
            for j, y in enumerate(ys):
                _save(bands[j * 256:(j + 1) * 256, i * 256:(i + 1) * 256].copy(),
                      out / str(z) / str(x) / f"{y}.png")
        return len(xs) * len(ys)

    with ThreadPoolExecutor(4) as pool:
        return sum(pool.map(draw, jobs))
