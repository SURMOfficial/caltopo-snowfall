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
