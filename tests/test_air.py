from datetime import datetime, timedelta, timezone
import json
import os
import shutil
import subprocess
import numpy as np
import pytest
from affine import Affine
import air
import spots

RUN = datetime(2026, 12, 18, 18, tzinfo=timezone.utc)
CRS = "+proj=lcc +lat_0=25 +lon_0=-95 +lat_1=25 +lat_2=25 +x_0=0 +y_0=0 +R=6371200 +units=m +no_defs"
TRANSFORM = Affine(2539.7, 0, -1900000, 0, -2539.7, 2100000)


def test_coarsen_averages_and_keeps_the_edges():
    a = np.arange(35.).reshape(5, 7)
    got = air.coarsen(a)
    assert got.shape == (2, 3)
    assert got[0, 0] == a[:3, :3].mean()


def test_at_heights():
    heights = np.array([500., 1500, 3500])[:, None, None] * np.ones((3, 1, 2))
    values = np.array([10., 0, -20])[:, None, None] * np.ones((3, 1, 2))
    assert air.at_heights(values, heights)[:, 0, 0] == pytest.approx([10, 5, -5, -15, -20])


def test_surface_may_end_early_but_not_in_the_first_week():
    got = {"temp": np.zeros((2, 2)), "wind": np.zeros((2, 2)), "gust": np.zeros((2, 2)), "east": np.zeros((2, 2)), "north": np.zeros((2, 2))}

    def until(last):
        def read(run, h):
            if h > last:
                raise LookupError(h)
            return got | ({"sky": np.zeros((2, 2))} if h <= air.SKY else {})
        return read
    hours, fields = air.load_surface(RUN, until(180))
    assert hours[-1] == 180 and fields["temp"].shape == (60, 2, 2) and fields["sky"].shape == (16, 2, 2)
    with pytest.raises(LookupError):
        air.load_surface(RUN, until(150))


def test_free_air_from_an_older_run_lines_up():
    grid = Affine(.5, 0, -130, 0, -.5, 60)

    def read(run, h):
        if run == RUN:
            raise LookupError("not there yet")
        return np.full((5, 2, 2), h), *[np.full((5, 2, 2), 1)] * 3, grid
    hours, warm, *_ = air.load_free(RUN, read)
    assert hours[0] == 0 and warm[0, 0, 0, 0] == 6 and hours[-1] == 378


@pytest.mark.skipif(not shutil.which("node") and not os.environ.get("CI"), reason="needs Node; runs on GitHub")
def test_page_reads_the_files(tmp_path):
    from rasterio.crs import CRS as Crs
    crs, shape = Crs.from_string(CRS), (150, 170)
    height = np.full(shape, 2000, "float32")
    low = (50, 57)
    hours = air.HOURS
    daily = np.array([5 * np.sin(h / 24 * 2 * np.pi) for h in hours])
    flat = lambda v: np.broadcast_to(np.asarray(v, dtype="float32").reshape(-1, 1, 1), (len(np.ravel(v)), *low))
    near = hours, {"temp": spots.whole(flat(daily - 3), "int16", air.WARM), "wind": spots.whole(flat(np.full(len(hours), 5)), "uint8", air.WIND),
                   "gust": spots.whole(flat(np.full(len(hours), 9)), "uint8", air.WIND), "sky": spots.whole(flat(np.arange(16) * 5), "uint8", 1),
                   "east": spots.whole(flat(np.full(len(hours), 5)), "int8", air.WAY), "north": spots.whole(flat(np.zeros(len(hours))), "int8", air.WAY)}   # from the west
    grid, n = Affine(.5, 0, -125.25, 0, -.5, 48.25), 50
    warm = np.array([10 - 6 * z / 1000 for z in air.HEIGHTS]).reshape(1, -1, 1, 1) * np.ones((len(air.FREE), 1, n, n))
    wind = np.array([4 + 4 * z / 1000 for z in air.HEIGHTS]).reshape(1, -1, 1, 1) * np.ones((len(air.FREE), 1, n, n))
    # The open air comes from the west at 2000 m and from the north-west at 3000 m
    east = np.array([4, 6, 8, 7.07, 7]).reshape(1, -1, 1, 1) * np.ones(warm.shape)
    north = np.array([0, 0, 0, -7.07, -7]).reshape(1, -1, 1, 1) * np.ones(warm.shape)
    free = air.FREE, spots.whole(warm, "int16", air.WARM), spots.whole(wind, "uint8", air.WIND), *(spots.whole(v, "int8", air.WAY) for v in (east, north)), grid
    assert air.publish(tmp_path / "air", RUN, height, crs, TRANSFORM, near, free) == 9
    points = ["41.1,-112.3,2000", "41.1,-112.3,3000", "20,-140,100"]
    same, higher, outside = map(json.loads, subprocess.run(["node", "tests/run_air.mjs", str(tmp_path), *points], capture_output=True, text=True, check=True).stdout.splitlines())
    assert "outside" in outside["error"]
    assert same["hours"] == higher["hours"] == hours + list(range(270, 385, 6))
    assert same["sky"] == [5 * i for i in range(16)]
    a, b = same["levels"]["here"], higher["levels"]["here"]
    assert np.allclose(a["temp"][:len(hours)], daily - 3, atol=.13)                                   # at the ground it is the NBM
    assert np.allclose(a["temp"][len(hours):], [5 * np.sin(h / 24 * 2 * np.pi) - 3 for h in range(270, 385, 6)], atol=.3)   # and its daily swing goes on
    assert a["wind"] == pytest.approx([5] * len(a["wind"]), abs=.2) and a["gust"] == pytest.approx([9] * len(a["gust"]), abs=.3)
    assert a["from"] == pytest.approx([270] * len(a["from"]), abs=1) and b["from"] == pytest.approx([315] * len(b["from"]), abs=2)
    assert np.mean(np.subtract(a["temp"], b["temp"])) > 3 and np.mean(b["wind"]) > 5                  # colder and windier higher up
