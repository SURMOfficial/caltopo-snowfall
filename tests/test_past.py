from datetime import datetime, timedelta, timezone
import numpy as np
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
import past

RUN = datetime(2026, 12, 19, 6, tzinfo=timezone.utc)
MEASURED = RUN - timedelta(hours=6)
ENDS = past.step_ends(RUN)
full = lambda v: np.full((2, 2), float(v))


def tif(a, res=0.04):
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", height=a.shape[0], width=a.shape[1], count=1, dtype="float32", crs="EPSG:4326",
                      transform=from_origin(-112, 41, res, res)) as ds:
            ds.write(a.astype("float32"), 1)
        return mem.read()


def test_steps_are_the_72_hours_before_the_forecast():
    assert len(ENDS) == 12 and ENDS[-1] == RUN and ENDS[0] - timedelta(hours=6) == RUN - timedelta(hours=72)


def test_daily_totals_win_and_six_hour_maps_only_say_when():
    six = {MEASURED - timedelta(hours=6 * i): full(v) for i, v in enumerate([0, 1, 3, 0] + [0] * 4 + [1] * 4)}
    steps, reach = past.combine(ENDS, [full(9)] * 12, six, MEASURED, [full(8), full(12), full(16)])
    assert reach == MEASURED
    got = [s[0, 0] for s in steps]
    assert got[-1] == 9                         # not measured yet: the blend
    assert got[-5:-1] == [0, 6, 2, 0]           # 8 inches, spread like the 6-hour maps
    assert got[-9:-5] == [1, 1, 1, 1]           # 4 more the day before, but the 6-hour maps had none: evenly
    assert past.totals(steps)[1][0, 0] == 17


def test_places_the_analysis_does_not_cover_use_the_blend():
    day = np.array([[4, np.nan], [0, np.nan]])
    steps, _ = past.combine(ENDS, [full(1)] * 12, {}, MEASURED, [day, day, day])
    total = past.totals(steps)
    assert total[1].tolist() == [[4, 4], [1, 4]]
    assert np.isfinite(total[3]).all()
    steps, reach = past.combine(ENDS, [full(1)] * 12, {}, None, None)
    assert reach is None and past.totals(steps)[3][0, 0] == 12


def test_a_longer_total_below_a_shorter_one_is_not_negative_snow():
    steps, _ = past.combine(ENDS, [full(0)] * 12, {}, MEASURED, [full(5), full(4), full(4.5)])
    assert min(s.min() for s in steps) >= 0


def test_reads_the_analysis_and_refuses_a_changed_one():
    a = np.array([[1.5, -99999], [0, 3]])
    got, _, _ = past.read(tif(a))
    assert got[0, 0] == 1.5 and np.isnan(got[0, 1]) and got[1, 0] == 0
    with pytest.raises(RuntimeError):
        past.read(tif(a, 0.1))
    with pytest.raises(RuntimeError):
        past.read(tif(a * 1000))
    def gone(url):
        raise LookupError(url)
    assert past.analysis(RUN, 24, gone) is None


def test_amounts_at_places():
    steps = [full(0.1)] * 12
    seen = np.array([[True, False], [True, True]])
    got = past.at([{"id": "a"}, {"id": "b"}], steps, seen, MEASURED, (np.array([0, 0]), np.array([0, 1])))
    assert got["a"] == {"in": [0.1] * 12, "to": MEASURED.isoformat()} and got["b"]["to"] is None


def test_more_snow_higher_up_and_rain_at_the_base():
    # One mild and one cold step, on flat ground at 1000 m that gets wetter with height
    land = np.full((60, 60), 100.0), np.full((60, 60), 1000.0)
    grid = from_origin(-112, 41, 0.25, 0.25)
    field = lambda v: np.full((20, 20), float(v), "float32")
    steps = [{"snow": field(5), "precip": field(10), "temp": field(274.15)}, {"snow": field(10), "precip": field(10), "temp": field(260)}]
    places = [{"id": "a", "lat": 40.5, "lon": -111.5, "base": 400, "top": 1600}]
    got = past.lift(places, (steps, grid), land, "EPSG:4326", from_origin(-112, 41, 0.025, 0.025))
    mild, cold = ([got[k][s, 0] for k in ("base", "middle", "upper")] for s in (0, 1))
    assert mild[0] < 0.3 and mild[1] == pytest.approx(1) and mild[2] > 1.7
    assert cold == pytest.approx([1, 1, 1], abs=0.01)
    amounts = [np.array([[4.0]]), np.array([[2.0]])]
    out = past.at(places, amounts, np.array([[True]]), MEASURED, (np.array([0]), np.array([0])), got)["a"]["in"]
    assert out["middle"] == [4, 2] and out["base"][0] < 1.2 and out["upper"][1] == 2


def test_the_weather_of_past_steps_comes_from_the_run_before_each():
    asked = []

    def gfs(run, hour):
        asked.append((run, hour))
        if run == RUN - timedelta(hours=6):
            raise LookupError("late")
        return {"temp": np.array([270.0 + hour]), "snow": np.array([1.0]), "precip": np.array([2.0])}, "grid"
    steps, grid = past.weather(RUN, gfs)
    assert len(steps) == 12 and grid == "grid"
    assert steps[0]["temp"][0] == 273 and (ENDS[0] - timedelta(hours=6), 0) in asked
    assert steps[-1]["temp"][0] == 279 and (RUN - timedelta(hours=12), 12) in asked   # its own run is missing
