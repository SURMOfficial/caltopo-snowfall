from datetime import datetime, timezone
import gauges

NOW = datetime(2026, 12, 18, 20, tzinfo=timezone.utc)   # noon at UTC-8
PLACE = {"id": "a", "lat": 39, "lon": -120, "base": 2000, "top": 2500}

def station(name, lat, ft):
    return {"stationTriplet": name, "name": name, "latitude": lat, "longitude": -120, "elevation": ft, "dataTimeZone": -8}

def hours(*values):
    return [{"date": f"2026-12-18 {6 + i:02d}:00", "value": v} for i, v in enumerate(values)]

def test_latest_ignores_a_jump_and_gaps():
    depth, time = gauges.latest(hours(40, 41, None, 250, 41, 42, 41), -8, NOW)
    assert depth == 41 and time == "2026-12-18T12:00:00-08:00"

def test_old_or_sparse_readings_are_not_used():
    assert gauges.latest(hours(40, 41), -8, NOW) is None
    assert gauges.latest([{"date": f"2026-12-10 {h:02d}:00", "value": 9} for h in range(8)], -8, NOW) is None

def test_only_gauges_at_a_useful_height_and_distance(monkeypatch):
    found = [station("far", 39.5, 7000), station("valley", 39.01, 4000), station("second", 39.1, 8000), station("first", 39.02, 7000), station("silent", 39.01, 7000)]
    monkeypatch.setattr(gauges, "stations", lambda: found)
    monkeypatch.setattr(gauges, "readings", lambda wanted, now: {t: (30, "x") for t in wanted if t != "silent"})
    got = gauges.depths([PLACE, PLACE | {"id": "b", "lat": 45}], NOW)
    assert [g["name"] for g in got["a"]] == ["first", "second"] and got["b"] == []
    assert got["a"][0]["miles"] == 1.4
