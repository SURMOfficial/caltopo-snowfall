from datetime import datetime, timedelta, timezone
import json
import pytest
import resorts
import status

NOW = datetime(2026, 12, 18, 20, tzinfo=timezone.utc)

def feed(acres="50", operating="Open"):
    trail = lambda n, s: {"Name": n, "StatusEnglish": s}
    return json.dumps({"OperatingStatus": operating, "LastUpdate": "x", "SnowReport": {
        "OpenTerrainAcres": acres, "TotalTerrainAcres": "1,000", "TotalOpenTrails": 2, "TotalTrails": 4, "TotalOpenLifts": 1, "TotalLifts": 3},
        "MountainAreas": [
            {"Name": "Front", "LastUpdate": "a", "OpenTrailsCount": 2, "TotalTrailsCount": 3, "Trails": [trail("A", "open"), trail("B", "lower_open"), trail("C", "closed_race_in_progress")]},
            {"Name": "Snowshoe", "LastUpdate": "b", "OpenTrailsCount": 0, "TotalTrailsCount": 4, "Trails": [trail(x, "closed") for x in "DEFG"]},
            {"Name": "Snowshoe Trails", "LastUpdate": "b", "OpenTrailsCount": 1, "TotalTrailsCount": 1, "Trails": [trail("Walk", "open")]}]})

def test_percent_is_by_area_when_given():
    r = status.mountain_powder(feed())
    assert (r["percent"], r["by"], r["acres"], r["runs"], r["lifts"], r["open"]) == (5, "area", [50, 1000], [2, 4], [1, 3], True)
    assert r["groups"][0]["runs"] == [("A", "open"), ("B", "part"), ("C", "closed")]
    assert [g["name"] for g in r["groups"]] == ["Front", "Snowshoe"]

@pytest.mark.parametrize("acres", ["0", "--"])
def test_unused_acres_are_ignored(acres):
    r = status.mountain_powder(feed(acres, "Closed"))
    assert (r["percent"], r["by"], r["acres"], r["open"]) == (50, "runs", None, False)

def test_snow_the_resort_reports():
    place = lambda base, day, two="--", three="--": {"BaseIn": base, "Last24HoursIn": day, "Last48HoursIn": two, "Last72HoursIn": three}
    r = {"LastUpdate": "2026-12-19T09:22:52-0700", "BaseArea": place("42", "2", "0", "5"), "MidMountainArea": place("0", "--"), "SummitArea": place("--", "4"), "SeasonTotalIn": "5"}
    # More on the ground than fell: snowmaking. 0 stands for not given
    assert status.powder_snow(r) == {"depth": {"base": 42}, "fell": {"base": {"24": 2, "72": 5}, "upper": {"24": 4}}, "season": 5, "reported": "2026-12-19T09:22:52-07:00"}
    assert status.powder_snow({"BaseArea": place("0", "0"), "SeasonTotalIn": "--"}) is None
    assert status.mountain_powder(feed())["snow"] is None


def test_one_side_of_a_resort():
    assert status.mountain_powder(feed(), {"Snowshoe"})["runs"] == [0, 4]

def test_plain_text_tables():
    trails = "Intro\n\n| Name | Sector | Status |\n|---|---|---|\n| A | East | open |\n| B | East | closed |\n| C | West | expected |\n| N | Nordic | open |\n"
    r = status.powdr(trails, "| Name | Sector | Status |\n|---|---|---|\n| L | East | closed |\n")
    assert (r["percent"], r["runs"], r["lifts"], r["open"]) == (33, [1, 3], [0, 1], True)

def test_loveland_sides():
    row = lambda i, name, icon, side: (f'<tr class="row-{i}"> <td class="column-1">x</td><td class="column-2"><img src="/icon_{icon}.png" /></td>'
                                       f'<td class="column-3">{name}</td><td class="column-4"></td><td class="column-5">{side}</td> </tr>')
    page = ('<h2 id="t" class="tablepress-table-name">Lift 2 - OPEN</h2> <table id="a">' + row(2, "Tango &amp; Road", "open", "Basin") + row(3, "B", "closed", "Basin")
            + row(4, "C", "closed", "Basin") + '</table><h2 class="tablepress-table-name">Lift 3 - CLOSED</h2><table>' + "".join(row(i, f"V{i}", "closed", "Valley") for i in range(2, 6)) + "</table>")
    basin, valley = status.loveland(page, "Basin"), status.loveland(page, "Valley")
    assert (basin["runs"], basin["lifts"], basin["groups"][0]["runs"][0]) == ([1, 3], [1, 1], ("Tango & Road", "open"))
    assert (valley["runs"], valley["open"]) == ([0, 4], False)

def test_homewood():
    run = lambda n, s: f'<div data-level="beginner" data-status="{s}"><span>x</span><span style="display: block; a">{n}</span><span style="display: block; b">Beginner</span></div>'
    page = "Open lifts 1/2 Open runs 2/3" + "".join(f'<a class="elementor-toggle-title" tabindex="0">{t}</a>{b}' for t, b in
        [("Ellis Chair | Chairlift | Open", run("A", "open") + run("B", "closed")), ("Quail | Closed", run("C", "open")), ("Other", "")])
    r = status.homewood(page)
    assert (r["runs"], r["lifts"], r["percent"]) == ([2, 3], [1, 2], 67) and r["groups"][1] == {"name": "Quail", "runs": [("C", "open")]} and r["snow"] is None
    snow = "<p>Base Depth 12 Hr 24 Hr Current Depth Season Total</p><p>Summit 0″ 1″ 39″ 45″</p><p>Base 0″ 0″ 14″ 18″</p>"
    assert status.homewood(page + snow)["snow"] == {"depth": {"upper": 39, "base": 14}, "fell": {"upper": {"24": 1}, "base": {"24": 0}}, "season": 45, "reported": None}

def test_a_changed_page_is_an_error_not_a_closed_resort():
    for reader in (status.homewood, lambda t: status.loveland(t, "Basin"), lambda t: status.powdr(t, t)):
        with pytest.raises(ValueError):
            reader("<html>new design</html>")

def test_failed_source_keeps_its_last_report_for_a_day():
    def down(url):
        raise OSError("down")
    old = lambda hours: {"runs": [1, 5], "checked": (NOW - timedelta(hours=hours)).isoformat(), "page": "p"}
    got = status.collect(NOW, {"a2909bf21b": old(5), "0bab310285": old(30)}, down)
    assert got["a2909bf21b"] == old(5) and list(got["0bab310285"]) == ["page"]

def test_every_source_is_a_listed_ski_area():
    assert set(status.SOURCES) <= {a["id"] for a in resorts.load_list()}
