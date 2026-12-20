"""Draw a snowfall grid as transparent web map tiles."""
import gzip
import io
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from math import asinh, floor, pi, radians, tan
from pathlib import Path

import numpy as np
from PIL import Image
from rasterio.transform import from_bounds
from rasterio.errors import RasterioError
from rasterio.warp import Resampling, reproject, transform as project, transform_bounds

BANDS = [0.1, 1, 2, 4, 6, 8, 12, 18, 24, 36, 48, 72, 100, 150]  # inches, lower edge of each color; a 16-color tile can hold 15 and the transparent one
COLORS = [(190, 225, 250), (135, 195, 240), (80, 155, 225), (35, 110, 200), (15, 65, 160),
          (95, 45, 160), (145, 45, 175), (195, 45, 160), (225, 60, 110), (250, 130, 70),
          (255, 190, 60), (255, 242, 140), (205, 232, 120), (120, 205, 130)]
ALPHA = 165
ZOOMS = range(3, 8)  # worker/worker.js draws closer zooms from write_values
WEST, SOUTH, EAST, NORTH = -138.5, 24, -59, 57.2
ALASKA = -179.99, 50, -120, 72   # with the Yukon and northwestern Canada; the same four sides
EDGE = 20037508.342789244
BLOCK = 8  # tiles per side drawn together
VALUES_ZOOM = 7  # detail of the number grids the Cloudflare Worker draws from
FADE = 64  # cells, about 100 miles, over which the main grid gives way to the Alaska grid at its edge; the same in snow.js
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


@lru_cache(maxsize=4)
def _overlap(shape, crs, transform, other_shape, other_crs, other_transform):
    """The cells near the main grid's edges that the Alaska grid covers: their rows and columns, where they are on that
    grid, and how much it counts there: all at the main grid's edge, nothing FADE cells in or at its own edge,
    which is crossed in a quarter of that so that little of the line is left where the two edges meet."""
    r, c = np.mgrid[:shape[0], :shape[1]]
    inside = np.minimum(np.minimum(r, shape[0] - 1 - r), np.minimum(c, shape[1] - 1 - c))
    r, c = np.nonzero(inside < FADE)
    main = inside[r, c] / FADE
    x, y = (np.array(v) for v in project(crs, other_crs, transform.c + (c + .5) * transform.a, transform.f + (r + .5) * transform.e))
    i, j = (x - other_transform.c) / other_transform.a - .5, (y - other_transform.f) / other_transform.e - .5
    with np.errstate(invalid="ignore"):
        ok = (i >= 0) & (j >= 0) & (i < other_shape[1] - 1) & (j < other_shape[0] - 1)
    r, c, i, j, main = (v[ok] for v in (r, c, i, j, main))
    own = np.minimum(np.minimum(j, other_shape[0] - 1 - j), np.minimum(i, other_shape[1] - 1 - i)) / FADE
    own = (1 - main) * np.minimum(own * 4, 1)
    return r, c, i, j, own / np.maximum(own + main, 1e-9)


def fade(main, alaska):
    """main's amounts, turning into the Alaska grid's toward the edge, so that the map has no step there.
    main, alaska: (inches, crs, transform)"""
    (inches, crs, transform), (other, other_crs, other_transform) = main, alaska
    r, c, i, j, share = _overlap(inches.shape, crs, transform, other.shape, other_crs, other_transform)
    p, q = i.astype(int), j.astype(int)
    f, g = i - p, j - q
    there = (other[q, p] * (1 - f) + other[q, p + 1] * f) * (1 - g) + (other[q + 1, p] * (1 - f) + other[q + 1, p + 1] * f) * g
    here, out = inches[r, c], np.array(inches, "float32")
    out[r, c] = np.where(np.isfinite(there) & np.isfinite(here), here * (1 - share) + there * share, here)
    return out, crs, transform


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


def _maybe_snow(sources, z, left, top, w, h):
    """False when no cell in or next to the window has enough snow to show, so drawing it would be wasted work."""
    res = 2 * EDGE / 2 ** z / 256
    box = left * res - EDGE, EDGE - (top + h) * res, (left + w) * res - EDGE, EDGE - top * res
    for src, crs, t in sources:
        try:
            west, south, east, north = transform_bounds("EPSG:3857", crs, *box, densify_pts=64)
        except RasterioError:
            return True
        if not np.isfinite([west, south, east, north]).all() or west > east:
            return True
        c0, c1 = floor((west - t.c) / t.a) - 4, floor((east - t.c) / t.a) + 5
        r0, r1 = floor((north - t.f) / t.e) - 4, floor((south - t.f) / t.e) + 5
        part = src[max(r0, 0):max(r1, 0), max(c0, 0):max(c1, 0)]
        if part.size and part.max() >= BANDS[0]:
            return True
    return False


def _sources(inches, crs, transform, more):
    return [(np.where(np.isfinite(a), a, -9999).astype("float32"), c, t) for a, c, t in [(inches, crs, transform), *([more] if more else [])]]


def _blocks(z, alaska):
    return [(xs[i:i + BLOCK], ys[j:j + BLOCK]) for xs, ys in ranges(z, alaska)
            for i in range(0, len(xs), BLOCK) for j in range(0, len(ys), BLOCK)]


def _draw_tile(bands):
    low, high = bands.min(), bands.max()
    return SOLID[low] if low == high else _encode(bands.copy())


def render(inches, crs, transform, out, zooms=ZOOMS, alaska=None):
    """alaska: the same three things for the Alaska grid. Tiles without snow are not written: the Worker
    answers with an empty one, as long as write_values has left its "ok"."""
    out = Path(out)
    src = _sources(inches, crs, transform, alaska)

    def save(z, x, y, data):
        (out / str(z) / str(x)).mkdir(parents=True, exist_ok=True)
        (out / str(z) / str(x) / f"{y}.png").write_bytes(data)

    def draw(job):
        z, xs, ys = job
        window = z, xs[0] * 256, ys[0] * 256, len(xs) * 256, len(ys) * 256
        if not _maybe_snow(src, *window):
            return 0
        bands = classify(_warp(src, *window))
        count = 0
        for i, x in enumerate(xs):
            for j, y in enumerate(ys):
                tile = bands[j * 256:(j + 1) * 256, i * 256:(i + 1) * 256]
                if tile.any():
                    save(z, x, y, _draw_tile(tile))
                    count += 1
        return count

    with ThreadPoolExecutor(4) as pool:
        return sum(pool.map(draw, [(z, *job) for z in zooms for job in _blocks(z, alaska)]))


def corners(values):
    """What is left of each number after its neighbors to the left and above predicted it: packs much smaller. snow.js and worker.js undo it."""
    return np.diff(np.diff(np.asarray(values, "int32"), axis=0, prepend=0), axis=1, prepend=0)


def pack(numbers):
    """Whole numbers as 16 bits, all the low bytes and then all the high ones, zipped"""
    pairs = np.asarray(numbers).astype("<u2").reshape(-1).view("uint8").reshape(-1, 2)
    return gzip.compress(pairs.T.tobytes(), 6, mtime=0)


def write_values(inches, crs, transform, out, zoom=VALUES_ZOOM, alaska=None):
    """Forecast numbers for worker/worker.js: 258 x 258 in hundredths of an inch, through corners and pack."""
    out = Path(out)
    src = _sources(inches, crs, transform, alaska)

    def draw(job):   # neighbors share their outermost pixels
        xs, ys = job
        window = zoom, xs[0] * 256 - 1, ys[0] * 256 - 1, len(xs) * 256 + 2, len(ys) * 256 + 2
        if not _maybe_snow(src, *window):
            return 0
        block, count = _warp(src, *window), 0
        for i, x in enumerate(xs):
            for j, y in enumerate(ys):
                v = block[j * 256:j * 256 + 258, i * 256:i * 256 + 258]
                if v.max() >= BANDS[0]:
                    (out / str(x)).mkdir(parents=True, exist_ok=True)
                    (out / str(x) / f"{y}.bin").write_bytes(pack(corners(np.clip(np.rint(v * 100), 0, 65535))))
                    count += 1
        return count

    with ThreadPoolExecutor(4) as pool:
        count = sum(pool.map(draw, _blocks(zoom, alaska)))
    out.mkdir(parents=True, exist_ok=True)
    (out / "ok").write_text("1")   # tells the Worker that a missing grid means no snow
    return count
