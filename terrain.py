"""Adjust a coarse model for mountains it cannot see.

terrain.npz, on the NBM's grid: normal December-February precipitation (CHELSA V2.1,
0.1 mm a month) and height (NOAA ETOPO 2022, m). Made by backtest/static.py on the
"backtest" branch, which also holds the test against measured snow.
terrain-ak.npz is the same for the NBM's Alaska grid, between 180 and 115 degrees west.
"""
from pathlib import Path

import numpy as np
from affine import Affine
from rasterio.warp import Resampling, reproject

AREA = (-180, 15, -50, 78)   # west, south, east, north


def _as_model_sees(field, crs, transform, step):
    """Average onto a lat/lon grid this coarse, then back."""
    coarse = np.full((round((AREA[3] - AREA[1]) / step), round((AREA[2] - AREA[0]) / step)), np.nan, "float32")
    grid = Affine(step, 0, AREA[0] - step / 2, 0, -step, AREA[3] + step / 2)
    out = np.full(field.shape, np.nan, "float32")
    gaps = dict(src_nodata=np.nan, dst_nodata=np.nan)
    reproject(field, coarse, src_transform=transform, src_crs=crs, dst_transform=grid, dst_crs="EPSG:4326",
              resampling=Resampling.average, **gaps)
    reproject(coarse, out, src_transform=grid, src_crs="EPSG:4326", dst_transform=transform, dst_crs=crs,
              resampling=Resampling.bilinear, **gaps)
    return out


def load(path=Path(__file__).with_name("terrain.npz")):
    with np.load(path) as f:
        return f["precip"].astype("float32"), f["height"].astype("float32")


def differences(precip, height, crs, transform, step):
    """How much wetter (a factor) and higher (m) each place is than a model with this grid thinks."""
    wetter = np.clip(precip / _as_model_sees(precip, crs, transform, step), 0.4, 2.5)
    return np.nan_to_num(wetter, nan=1), np.nan_to_num(height - _as_model_sees(height, crs, transform, step))


def _snow_share(kelvin):
    return 1 / (1 + np.exp((kelvin - 274.15) / 0.8))


def adjust(snow, precip, kelvin, wetter, higher):
    """Water falling as snow, given the model's own snow, precipitation and 2 m temperature."""
    share = np.where(precip > 0.0025, np.clip(snow / np.maximum(precip, 0.0025), 0, 1), 0)
    change = _snow_share(kelvin - 0.0065 * higher) - _snow_share(kelvin)
    return np.maximum(precip, 0) * wetter * np.clip(share + change, 0, 1)


def rainy(snow, precip, wetter):
    """Whether 6 hours bring real rain: at least 0.02 inches, and a fifth of all the water.

    snow: mm of water falling as snow, from `adjust`; precip, wetter: as given to it"""
    water = np.maximum(precip, 0) * wetter
    return (water - snow >= 0.5) & (water - snow >= 0.2 * water)
