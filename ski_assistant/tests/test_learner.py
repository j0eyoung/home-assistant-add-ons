"""learner.py: open greens and blues, and a skis day's learning points."""
import pytest

import learner
from conftest import TUESDAY, at, day

R = {"id": "copper"}


def trails(open_groomed=0, open_rough=0, closed=0, level="green"):
    return ([{"level": level, "status": "open", "groomed": True}] * open_groomed
            + [{"level": level, "status": "open", "groomed": False}] * open_rough
            + [{"level": level, "status": "closed", "groomed": False}] * closed)


def test_learning_is_worth_25_points():
    assert learner.LEARN == 25


@pytest.mark.parametrize("t, value", [
    ({"open": 12, "groomed": 12}, 1.0),
    ({"open": 30, "groomed": 30}, 1.0),
    ({"open": 8, "groomed": 4}, 0.5),       # an ungroomed run counts half
    ({"open": 8, "groomed": None}, 0.5),    # unknown grooming: three in four taken as groomed
    ({"open": 0, "groomed": 0}, 0.0),
])
def test_open_runs(t, value):
    assert learner.runs(t) == pytest.approx(value)


def test_terrain_counts_open_greens_and_blues_only(clock):
    clock(at(TUESDAY, 11))
    live = {"trails": trails(3, 2, 4) + trails(2, level="blue") + trails(5, level="black")}
    assert learner.terrain(R, live) == {"open": 7, "green": 5, "groomed": 5, "of": 11}


def test_terrain_estimates_from_counts_when_the_report_has_no_list(clock):
    t = learner.terrain(R, {"trails_open": 40}, pct=55)
    assert t == {"open": 22, "green": None, "groomed": None, "of": None, "estimated": True}
    assert learner.terrain(R, {"trails_open": 40}) is None
    assert learner.terrain(R, None) is None


def test_the_midday_count_is_kept_overnight_when_the_feed_shows_fewer_open(clock):
    clock(at(TUESDAY, 11))
    learner.terrain(R, {"trails": trails(10)})
    clock(at(TUESDAY, 19))
    assert learner.terrain(R, {"trails": trails(2, closed=8)})["remembered"]
    assert learner.terrain(R, {"trails": trails(2, closed=8)})["open"] == 10
    clock(at(TUESDAY.replace(day=10), 7))      # two days later the old count is too stale
    assert learner.terrain(R, {"trails": trails(2, closed=8)})["open"] == 2


def test_a_perfect_learning_day_gets_all_25():
    total, parts = learner.score(0, day(TUESDAY, gust_mph=15, cloud_day=50), {"open": 12, "groomed": 12}, 100)
    assert total == 25 and parts == {"runs": 10, "share": 5, "surface": 5, "wind": 2.5, "light": 2.5}


def test_firm_snow_wind_and_flat_light_take_learning_points_away():
    _, firm = learner.score(0, day(TUESDAY, surface="firm", gust_mph=40, cloud_day=90), None, None)
    assert firm["surface"] == 0 and firm["wind"] == 0 and firm["light"] == 0
    _, soft = learner.score(0, day(TUESDAY, surface="softens", gust_mph=30, cloud_day=75), None, None)
    assert soft["surface"] == 2.5 and soft["wind"] == 1.2 and soft["light"] == 1.2


def test_without_a_count_the_runs_part_uses_the_fill_or_the_mountains_share():
    _, filled = learner.score(0, day(TUESDAY), None, 40, fill=0.8)
    _, share = learner.score(0, day(TUESDAY), None, 40)
    _, unknown = learner.score(0, day(TUESDAY), None, None)
    assert filled["runs"] == 8 and share["runs"] == 4 and unknown["runs"] == 5


def test_the_usual_score_keeps_three_quarters():
    total, parts = learner.score(80, day(TUESDAY, surface="firm", gust_mph=40, cloud_day=90), {"open": 0}, 0)
    assert total == 60 and sum(parts.values()) == 0
