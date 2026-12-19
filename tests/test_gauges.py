from datetime import datetime, timezone
import gauges

NOW = datetime(2026, 12, 18, 20, tzinfo=timezone.utc)   # noon at UTC-8
PLACE = {"id": "a", "lat": 39, "lon": -120, "base": 2000, "top": 2500}

def hours(*values):
    return [{"date": f"2026-12-18 {6 + i:02d}:00", "value": v} for i, v in enumerate(values)]

def test_latest_ignores_a_jump_and_gaps():
    depth, time = gauges.latest(hours(40, 41, None, 250, 41, 42, 41), -8, NOW)
    assert depth == 41 and time == "2026-12-18T12:00:00-08:00"

def test_old_or_sparse_readings_are_not_used():
    assert gauges.latest(hours(40, 41), -8, NOW) is None
    assert gauges.latest([{"date": f"2026-12-10 {h:02d}:00", "value": 9} for h in range(8)], -8, NOW) is None

def test_only_gauges_at_a_useful_height_and_distance():
    gauge = lambda name, lat, ft: {"name": name, "lat": lat, "lon": -120, "ft": ft, "inches": 30, "time": "x"}
    found = [gauge("far", 39.5, 7000), gauge("valley", 39.01, 4000), gauge("second", 39.1, 8000), gauge("first", 39.02, 7000), gauge("third", 39.12, 7000)]
    got = gauges.near(PLACE, found)
    assert [g["name"] for g in got] == ["first", "second"] and got[0]["miles"] == 1.4
    assert gauges.near(PLACE | {"lat": 45}, found) == []

def test_current_skips_silent_gauges(monkeypatch):
    station = lambda t, state: {"stationTriplet": t, "name": t, "latitude": 39, "longitude": -120, "elevation": 7000.4, "stateCode": state}
    monkeypatch.setattr(gauges, "stations", lambda: [station("a", "CA"), station("b", "AK"), station("c", "CO")])
    monkeypatch.setattr(gauges, "readings", lambda wanted, now: {t: (30, "x") for t in wanted if t != "c"})
    assert gauges.current(NOW) == [{"name": t, "lat": 39, "lon": -120, "ft": 7000, "inches": 30, "time": "x"} for t in "ab"]

def test_one_failed_batch_does_not_lose_the_others(monkeypatch):
    def get(path):
        if "s0," in path:
            raise OSError("500")
        return [{"stationTriplet": "s60", "data": [{"stationElement": {"storedUnitCode": "in"}, "values": hours(5, 5, 5)}]}]
    monkeypatch.setattr(gauges, "_get", get)
    assert gauges.readings({f"s{i}": {"dataTimeZone": -8} for i in range(80)}, NOW)["s60"][0] == 5
