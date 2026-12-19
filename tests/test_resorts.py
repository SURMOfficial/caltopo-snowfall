import re
from datetime import datetime, timedelta, timezone
import json
import numpy as np
import pytest
from rasterio.transform import from_bounds
import outlook
import resorts

RUN = datetime(2026, 12, 18, 18, tzinfo=timezone.utc)
GRID = from_bounds(-115, 40, -110, 45, 200, 200)

def test_list_is_usable():
    areas = resorts.load_list()
    assert len(areas) > 700 and len({a["id"] for a in areas}) == len(areas)
    north = [a for a in areas if a["region"] in ("AK", "YT", "NT")]
    assert len(north) > 10 and all(50 < a["lat"] < 72 and -179 < a["lon"] < -120 for a in north)
    assert all(a["top"] >= a["base"] for a in areas)
    assert all(24 < a["lat"] < 57 and -139 < a["lon"] < -59 for a in areas if a not in north)

def test_sampler_reads_the_right_place():
    lon = np.linspace(-114.9875, -110.0125, 200); lat = np.linspace(44.9875, 40.0125, 200)
    grid = lon[None, :] + lat[:, None] * 1000
    got = resorts.sampler([{"lat": 43.21, "lon": -112.34}])(grid, GRID)
    assert got[0] == pytest.approx(43210 - 112.34, abs=.02)

def test_normal_precipitation_growth():
    height = np.tile(np.linspace(1000, 2000, 40), (40, 1))
    got = resorts.wetter_with_height(100 * np.exp(height * .0005), height, [20], [20])
    assert got[0] == pytest.approx(.0005, rel=.05)
    assert resorts.wetter_with_height(100 * np.exp(-height * .0005), height, [20], [20])[0] == 0

def test_without_other_models_the_blend_is_used_alone():
    best, sources = resorts.week(np.ones((28, 1)), {}, {}, np.full((28, 1), 10))
    assert best.sum() == 28 and list(sources) == ["nbm"]

def test_extend_is_continuous_and_never_decreases():
    runs = np.random.default_rng(0).gamma(.4, 1, (31, 63, 2))
    best, low, high = resorts.extend(np.full((28, 2), .5), {"a": np.full((28, 2), .3), "b": np.full((28, 2), .9)}, runs)
    assert best.shape == (64, 2) and best[0, 0] == 0 and best[28, 0] == pytest.approx(14)
    assert best[-1, 0] == pytest.approx(14 + runs[:, 28:, 0].mean(axis=0).sum())
    for a in (best, low, high):
        assert (np.diff(a, axis=0) >= -1e-9).all()
    assert (low <= best + 1e-9).all() and (best <= high + 1e-9).all()

def upper_timing(result):
    best = result[0]["upper"]["timing"]["best"]
    return best[0], best[8:]

@pytest.mark.parametrize("late", [0, 6])
def test_forecast_gives_more_snow_higher_up_when_the_base_is_rainy(late, tmp_path):
    ones = np.ones((200, 200), "float32")
    land = ones * 80, ones * 1500
    places = [{"id": "x", "name": "X", "region": "UT", "lat": 42.5, "lon": -112.5, "base": 1000, "top": 2500}]
    step = {"snow": ones * 1.27, "precip": ones * 2.54, "temp": ones * 274.15, "half": np.full((200, 200), 20, "uint8")}
    weather = {m: (RUN - timedelta(hours=late), {h: step for h in range(6, 193, 6)}, GRID) for m in ("gfs", "ecmwf")}
    at = {h: ([ones * 1.27] * 31, [ones * 2.54] * 31) for h in outlook.LONG}
    ensemble = RUN - timedelta(hours=late), at, {h: ones * 274.15 for h in outlook.LONG}, GRID
    result = resorts.forecast(places, RUN, {h: ones * .5 for h in range(6, 169, 6)}, {h: ones * 10 for h in range(6, 265, 6)}, land, "EPSG:4326", GRID, weather, ensemble,
                              {h: np.full((5, 200, 200), 10, "uint8") for h in range(6, 49, 6)})
    assert upper_timing(result) == ([20] * 5, [[40]] * 20)
    base, middle, upper = (result[0][k] for k in resorts.LEVELS)
    assert base["best"][28] < middle["best"][28] < upper["best"][28]
    assert upper["best"][28] == pytest.approx(28, rel=.05)    # all of it falls as snow: 1 inch each step
    assert len(base["rain"]) == len(base["best"]) - 1 and set(base["rain"]) == {100} and set(upper["rain"]) == {0}   # rain at the base, snow on top
    assert len(upper["best"]) == 65 - late // 6 and len(upper["gfs"]) == 29
    assert upper["best"][60] == pytest.approx(60, rel=.05)
    resorts.publish(tmp_path, places, RUN, RUN, result)
    assert json.loads((tmp_path / "x.json").read_text())["levels"]["base"]["m"] == 1000
    short = json.loads((tmp_path / "table.json").read_text())["areas"]["x"]["upper"]
    assert short["best"] == upper["best"] and len(short["best"]) > 60   # 15 days
    gfs = json.loads((tmp_path / "lines-gfs.json").read_text())
    assert short["timing"] == {"best": upper["timing"]["best"]} and gfs["timing"]["x"] == upper["timing"]["gfs"]
    assert gfs["areas"]["x"]["middle"] == middle["gfs"] and gfs["start"] == RUN.isoformat()
    assert not (tmp_path / "lines-best.json").exists()
    assert not (tmp_path / "lines-rain.json").exists()

def test_the_areas_the_page_opens_with_are_listed():
    page = open("ski.html", encoding="utf8").read()
    ids = re.search(r"const STARTERS='([^']+)'", page).group(1).split()
    assert len(set(ids)) == len(ids) == 20
    assert set(ids) <= {a["id"] for a in resorts.load_list()}
