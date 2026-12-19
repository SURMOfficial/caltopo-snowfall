"""Draw a snowfall grid as transparent web map tiles."""
import io
from concurrent.futures import ThreadPoolExecutor
from math import asinh, floor, pi, radians, tan
from pathlib import Path

import numpy as np
from PIL import Image
from rasterio.transform import from_bounds
from rasterio.warp import Resampling, reproject

BANDS = [0.1, 1, 2, 4, 6, 8, 12, 18, 24, 36, 48, 72, 100, 150]  # inches, lower edge of each color; a 16-color tile can hold 15 and the transparent one
COLORS = [(190, 225, 250), (135, 195, 240), (80, 155, 225), (35, 110, 200), (15, 65, 160),
          (95, 45, 160), (145, 45, 175), (195, 45, 160), (225, 60, 110), (250, 130, 70),
          (255, 190, 60), (255, 242, 140), (205, 232, 120), (120, 205, 130)]
ALPHA = 165
ZOOMS = range(3, 10)  # worker/worker.js draws closer zooms from write_values
WEST, SOUTH, EAST, NORTH = -138.5, 24, -59, 57.2
ALASKA = -179.99, 50, -120, 72   # with the Yukon and northwestern Canada; the same four sides
EDGE = 20037508.342789244
BLOCK = 8  # tiles per side drawn together
VALUES_ZOOM = 7  # detail of the number grids the Cloudflare Worker draws from
RANGE_ZOOM = 5  # detail of the low and high numbers, which are only printed


def classify(inches):
    """0 = transparent, 1..14 = color band."""
    v = np.nan_to_num(np.asarray(inches, dtype="float64"), nan=0.0)
    return np.digitize(v, BANDS).astype("uint8")


def lonlat_to_tile(lon, lat, z):
    n = 2 ** z
    return (lon + 180) / 360 * n, (1 - asinh(tan(radians(lat))) / pi) / 2 * n


def tile_range(z, box=(WEST, SOUTH, EAST, NORTH)):
    west, south, east, north = box
    x0, y0 = lonlat_to_tile(west, north, z)
    x1, y1 = lonlat_to_tile(east, south, z)
    return range(floor(x0), floor(x1) + 1), range(floor(y0), floor(y1) + 1)


def ranges(z, alaska):
    """[(columns, rows)] that cover the map without covering any tile twice"""
    xs, ys = tile_range(z)
    if not alaska:
        return [(xs, ys)]
    ax, ay = tile_range(z, ALASKA)
    return [(xs, ys), (ax, range(ay.start, min(ay.stop, ys.start))),
            (range(ax.start, min(ax.stop, xs.start)), range(max(ay.start, ys.start), ay.stop))]


def _encode(bands):
    im = Image.fromarray(bands)
    im.putpalette([0, 0, 0] + [c for rgb in COLORS for c in rgb])
    out = io.BytesIO()
    im.save(out, "PNG", transparency=bytes([0] + [ALPHA] * len(COLORS)), bits=4)
    return out.getvalue()


# Many tiles are a single color, so draw those once
SOLID = [_encode(np.full((256, 256), i, "uint8")) for i in range(len(COLORS) + 1)]


def _warp(sources, z, left, top, w, h):
    """Inches for a w x h pixel window of the zoom-z world map. Later sources only fill where earlier ones have nothing."""
    res = 2 * EDGE / 2 ** z / 256
    area = from_bounds(left * res - EDGE, EDGE - (top + h) * res,
                       (left + w) * res - EDGE, EDGE - top * res, w, h)
    got = None
    for src, crs, transform in sources:
        dst = np.full((h, w), np.nan, "float32")
        reproject(src, dst, src_transform=transform, src_crs=crs, src_nodata=-9999,
                  dst_transform=area, dst_crs="EPSG:3857", dst_nodata=np.nan,
                  resampling=Resampling.bilinear)
        got = dst if got is None else np.where(np.isnan(got), dst, got)
        if not np.isnan(got).any():
            break
    return np.nan_to_num(got, nan=0.0)


def _sources(inches, crs, transform, more):
    return [(np.where(np.isfinite(a), a, -9999).astype("float32"), c, t) for a, c, t in [(inches, crs, transform), *([more] if more else [])]]


def _draw_tile(bands):
    low, high = bands.min(), bands.max()
    return SOLID[low] if low == high else _encode(bands.copy())


def render(inches, crs, transform, out, zooms=ZOOMS, alaska=None):
    """alaska: the same three things for the Alaska grid. Tiles without snow are not written: the Worker
    answers with an empty one, as long as write_values has left its "ok"."""
    out = Path(out)
    src = _sources(inches, crs, transform, alaska)

    def blocks(z):
        return [(z, xs[i:i + BLOCK], ys[j:j + BLOCK]) for xs, ys in ranges(z, alaska)
                for i in range(0, len(xs), BLOCK) for j in range(0, len(ys), BLOCK)]

    def save(z, x, y, data):
        (out / str(z) / str(x)).mkdir(parents=True, exist_ok=True)
        (out / str(z) / str(x) / f"{y}.png").write_bytes(data)

    def draw(job):
        z, xs, ys = job
        bands = classify(_warp(src, z, xs[0] * 256, ys[0] * 256,
                               len(xs) * 256, len(ys) * 256))
        count = 0
        for i, x in enumerate(xs):
            for j, y in enumerate(ys):
                tile = bands[j * 256:(j + 1) * 256, i * 256:(i + 1) * 256]
                if tile.any():
                    save(z, x, y, _draw_tile(tile))
                    count += 1
        return count

    with ThreadPoolExecutor(4) as pool:
        return sum(pool.map(draw, [job for z in zooms for job in blocks(z)]))


def write_values(inches, crs, transform, out, zoom=VALUES_ZOOM, alaska=None):
    """Forecast numbers for worker/worker.js: 258 x 258 little-endian uint16, hundredths of an inch."""
    out = Path(out)
    src = _sources(inches, crs, transform, alaska)
    count = 0
    for x, y in [(x, y) for xs, ys in ranges(zoom, alaska) for x in xs for y in ys]:
        v = _warp(src, zoom, x * 256 - 1, y * 256 - 1, 258, 258)
        if v.max() >= BANDS[0]:
            (out / str(x)).mkdir(parents=True, exist_ok=True)
            (out / str(x) / f"{y}.bin").write_bytes(np.clip(np.rint(v * 100), 0, 65535).astype("<u2").tobytes())
            count += 1
    out.mkdir(parents=True, exist_ok=True)
    (out / "ok").write_text("1")   # tells the Worker that a missing grid means no snow
    return count
