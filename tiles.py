"""Draw a snowfall grid as transparent web map tiles."""
import io
from concurrent.futures import ThreadPoolExecutor
from math import asinh, floor, pi, radians, tan
from pathlib import Path

import numpy as np
from affine import Affine
from PIL import Image
from rasterio.features import rasterize
from rasterio.transform import from_bounds
from rasterio.warp import Resampling, reproject

BANDS = [0.1, 1, 2, 4, 6, 8, 12, 18, 24, 36]  # inches, lower edge of each color
COLORS = [(190, 225, 250), (135, 195, 240), (80, 155, 225), (35, 110, 200), (15, 65, 160),
          (95, 45, 160), (145, 45, 175), (195, 45, 160), (225, 60, 110), (250, 130, 70)]
ALPHA = 165
ZOOMS = range(3, 13)  # CalTopo's Max Zoom menu starts at 12; it enlarges tiles past that
CLOSE = 10  # from here on, only draw tiles that have snow and touch the outline below
WEST, SOUTH, EAST, NORTH = -138.5, 24, -59, 57.2
EDGE = 20037508.342789244
BLOCK = 8  # tiles per side drawn together
VALUES_ZOOM = 7  # detail of the number grids the Cloudflare Worker draws from
# Rough outline of the lower 48 and southern Canada, slightly outside the coast.
# The forecast data itself ends between about 53N and 57N.
OUTLINE = [(-125.3, 48.3), (-128.8, 50.4), (-131.2, 51.6), (-133.6, 53.4), (-133.6, 57.3), (-92.0, 57.3),
           (-87.5, 56.3), (-82.0, 55.3), (-82.0, 53.0), (-80.0, 51.0), (-78.5, 51.6), (-79.3, 54.5),
           (-76.5, 57.3), (-59.0, 57.3), (-55.0, 52.0), (-59.5, 49.9), (-63.8, 49.9), (-63.8, 48.2),
           (-61.5, 47.9), (-59.4, 46.2), (-60.5, 45.0), (-65.5, 43.2), (-69.5, 43.0), (-69.6, 41.0),
           (-73.5, 40.2), (-75.2, 35.0), (-80.5, 31.0),
           (-79.7, 26.5), (-80.0, 24.9), (-82.3, 24.2), (-83.2, 28.5), (-88.5, 28.6), (-94.5, 28.9),
           (-96.9, 27.6), (-96.9, 25.7), (-99.3, 26.2), (-101.0, 29.3), (-102.4, 29.5), (-103.2, 28.7),
           (-104.7, 29.3), (-106.5, 31.5), (-108.4, 31.1), (-111.1, 31.1), (-114.9, 32.3), (-117.4, 32.4),
           (-120.8, 33.2), (-122.8, 36.5), (-124.9, 40.3), (-125.0, 43.0), (-125.3, 48.3)]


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


def _area_mask():
    n = 2 ** 12
    ring = [lonlat_to_tile(lon, lat, 12) for lon, lat in OUTLINE]
    return rasterize([{"type": "Polygon", "coordinates": [ring]}], out_shape=(n, n),
                     transform=Affine.identity(), all_touched=True, dtype="uint8")


_MASK = _area_mask()


def in_area(z, x, y):
    k = 2 ** (12 - z)
    return bool(_MASK[y * k:(y + 1) * k, x * k:(x + 1) * k].any())


def _encode(bands):
    im = Image.fromarray(bands)
    im.putpalette([0, 0, 0] + [c for rgb in COLORS for c in rgb])
    out = io.BytesIO()
    im.save(out, "PNG", transparency=bytes([0] + [ALPHA] * len(COLORS)), bits=4)
    return out.getvalue()


# Most close-up tiles are a single color, so draw those once
SOLID = [_encode(np.full((256, 256), i, "uint8")) for i in range(len(COLORS) + 1)]


def _warp(src, crs, transform, z, left, top, w, h):
    """Inches for a w x h pixel window of the zoom-z world map."""
    res = 2 * EDGE / 2 ** z / 256
    area = from_bounds(left * res - EDGE, EDGE - (top + h) * res,
                       (left + w) * res - EDGE, EDGE - top * res, w, h)
    dst = np.full((h, w), np.nan, "float32")
    reproject(src, dst, src_transform=transform, src_crs=crs, src_nodata=-9999,
              dst_transform=area, dst_crs="EPSG:3857", dst_nodata=np.nan,
              resampling=Resampling.bilinear)
    return np.nan_to_num(dst, nan=0.0)


def _draw_tile(bands):
    low, high = bands.min(), bands.max()
    return SOLID[low] if low == high else _encode(bands.copy())


def render(inches, crs, transform, out, zooms=ZOOMS):
    out = Path(out)
    src = np.where(np.isfinite(inches), inches, -9999).astype("float32")
    close = [z for z in zooms if z >= CLOSE]
    for z in zooms:
        for x in tile_range(z)[0]:
            (out / str(z) / str(x)).mkdir(parents=True, exist_ok=True)

    def blocks(z):
        xs, ys = tile_range(z)
        return [(z, xs[i:i + BLOCK], ys[j:j + BLOCK])
                for i in range(0, len(xs), BLOCK) for j in range(0, len(ys), BLOCK)]

    def save(z, x, y, data):
        (out / str(z) / str(x) / f"{y}.png").write_bytes(data)

    def draw(job):
        z, xs, ys = job
        bands = classify(_warp(src, crs, transform, z, xs[0] * 256, ys[0] * 256,
                               len(xs) * 256, len(ys) * 256))
        for i, x in enumerate(xs):
            for j, y in enumerate(ys):
                save(z, x, y, _draw_tile(bands[j * 256:(j + 1) * 256, i * 256:(i + 1) * 256]))
        return len(xs) * len(ys)

    def draw_close(job):
        """Enlarge one block of the zoom below CLOSE. Its pixels are already far finer than the data."""
        base, xs, ys = job
        pad = 2
        values = _warp(src, crs, transform, base, xs[0] * 256 - pad, ys[0] * 256 - pad,
                       len(xs) * 256 + 2 * pad, len(ys) * 256 + 2 * pad)
        bands = classify(values)
        if not bands.any():
            return 0
        count = 0
        for z in close:
            k = 2 ** (z - base)
            step = 256 // k
            all_x, all_y = tile_range(z)
            for x in range(max(xs[0] * k, all_x[0]), min((xs[-1] + 1) * k, all_x[-1] + 1)):
                for y in range(max(ys[0] * k, all_y[0]), min((ys[-1] + 1) * k, all_y[-1] + 1)):
                    left, top = (x - xs[0] * k) * step, (y - ys[0] * k) * step
                    window = np.s_[top:top + step + 2 * pad, left:left + step + 2 * pad]
                    low, high = bands[window].min(), bands[window].max()
                    if high == 0 or not in_area(z, x, y):
                        continue
                    if low == high:
                        data = SOLID[low]
                    else:
                        big = Image.fromarray(values[window]).resize(
                            (256, 256), Image.Resampling.BILINEAR, box=(pad, pad, pad + step, pad + step))
                        tile = classify(np.asarray(big))
                        if not tile.any():
                            continue
                        data = _draw_tile(tile)
                    save(z, x, y, data)
                    count += 1
        return count

    with ThreadPoolExecutor(4) as pool:
        far = [pool.submit(draw, job) for z in zooms if z < CLOSE for job in blocks(z)]
        near = [pool.submit(draw_close, job) for job in (blocks(CLOSE - 1) if close else [])]
        return sum(f.result() for f in far + near)


def write_values(inches, crs, transform, out):
    """Forecast numbers for worker/worker.js: 258 x 258 little-endian uint16, hundredths of an inch."""
    out = Path(out)
    src = np.where(np.isfinite(inches), inches, -9999).astype("float32")
    xs, ys = tile_range(VALUES_ZOOM)
    count = 0
    for x in xs:
        for y in ys:
            v = _warp(src, crs, transform, VALUES_ZOOM, x * 256 - 1, y * 256 - 1, 258, 258)
            if v.max() >= BANDS[0]:
                (out / str(x)).mkdir(parents=True, exist_ok=True)
                (out / str(x) / f"{y}.bin").write_bytes(np.clip(np.rint(v * 100), 0, 65535).astype("<u2").tobytes())
                count += 1
    return count
