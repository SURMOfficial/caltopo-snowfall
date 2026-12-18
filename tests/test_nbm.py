from datetime import datetime, timezone
import numpy as np
import pytest
import nbm

def idx(h, extra=True):
    a = h - 6
    return "\n".join([
        f"1:0:d=2026121812:ASNOW:surface:{h-1}-{h} hour acc fcst:",
        f"2:100:d=2026121812:ASNOW:surface:{a}-{h} hour acc fcst:50% level",
        f"3:200:d=2026121812:ASNOW:surface:{a}-{h} hour acc fcst:prob >0.0254:prob fcst 255/255",
        f"4:300:d=2026121812:ASNOW:surface:{a}-{h} hour acc fcst:",
    ] + ([f"5:450:d=2026121812:SNOWLVL:0 m above mean sea level:{h} hour fcst:"] if extra else []))

def test_find_record_picks_the_plain_six_hour_amount():
    assert nbm.find_record(idx(24), 24) == (300, 449)

def test_find_record_last_record_is_open_ended():
    assert nbm.find_record(idx(24, False), 24) == (300, None)

def test_find_record_missing_raises():
    with pytest.raises(LookupError):
        nbm.find_record(idx(24), 30)

NOW = datetime(2026, 12, 18, 21, 30, tzinfo=timezone.utc)

def test_pick_run_uses_newest_complete_run():
    run, ranges = nbm.pick_run(NOW, lambda run, h: idx(h))
    assert run == datetime(2026, 12, 18, 18, tzinfo=timezone.utc)
    assert sorted(ranges) == list(range(6, 169, 6))

def test_pick_run_falls_back_when_newest_is_half_uploaded():
    def fetch(run, h):
        if run.hour == 18 and h > 100:
            raise LookupError("not there yet")
        return idx(h)
    assert nbm.pick_run(NOW, fetch)[0].hour == 12

def test_pick_run_gives_up_loudly():
    def fetch(run, h):
        raise LookupError("nope")
    with pytest.raises(RuntimeError):
        nbm.pick_run(NOW, fetch)

def test_total_converts_to_inches_and_keeps_missing_missing():
    g = {h: np.array([[0.0254, 0.0]]) for h in range(6, 169, 6)}
    g[12] = np.array([[0.0254, np.nan]])
    t = nbm.sum_inches(g)
    assert t[3][0, 0] == pytest.approx(12)
    assert t[7][0, 0] == pytest.approx(28)
    assert np.isnan(t[3][0, 1]) and np.isnan(t[7][0, 1])
