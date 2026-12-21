"""ranking.py: the 0-100 score, the ranked list, the five-day outlook, powder alerts and busy days."""
import datetime as dt

import pytest

import drive
import ha
import ranking
from conftest import TUESDAY, at, day, resort

D = dt.timedelta(days=1)


# ---------------------------------------------------------------- the score's parts
def test_the_weights_add_up_to_100():
    assert ranking.W_SNOW + ranking.W_WIND + ranking.W_TEMP + ranking.W_CROWD + ranking.W_DRIVE == 100


@pytest.mark.parametrize("inches, pts", [(0, 0), (6, 20), (12, 40), (30, 40)])
def test_a_foot_of_fresh_snow_is_a_full_powder_day(inches, pts):
    assert ranking._snow_pts(inches) == pytest.approx(pts)


@pytest.mark.parametrize("gust, pts", [(5, 15), (15, 15), (32.5, 7.5), (50, 0), (70, 0)])
def test_wind_costs_points_from_15_mph_gusts_to_nothing_at_50(gust, pts):
    assert ranking._wind_pts(gust) == pytest.approx(pts)


@pytest.mark.parametrize("tmax, tmin, pts", [(28, 12, 10), (35, 25, 10), (45, 35, 5), (0, -20, 0), (60, 50, 0)])
def test_temperature_is_best_between_15_and_30(tmax, tmin, pts):
    assert ranking._temp_pts(tmax, tmin) == pytest.approx(pts)


@pytest.mark.parametrize("date, pts", [
    (dt.date(2026, 12, 8), 15),      # Tuesday
    (dt.date(2026, 12, 11), 9),      # Friday
    (dt.date(2026, 12, 12), 0),      # Saturday
    (dt.date(2026, 12, 13), 2.25),   # Sunday
    (dt.date(2026, 12, 22), 0),      # a Tuesday in the Christmas weeks
    (dt.date(2026, 11, 26), 0),      # Thanksgiving
    (dt.date(2027, 1, 18), 0),       # MLK Day
    (dt.date(2027, 2, 15), 0),       # Presidents Day
])
def test_crowds_weekends_and_ski_holidays(date, pts):
    assert ranking._crowd_pts(date) == pytest.approx(pts)


def test_ski_holidays_end_after_new_year():
    assert drive.holiday(dt.date(2027, 1, 3)) and not drive.holiday(dt.date(2027, 1, 4))
    assert drive.holiday(dt.date(2026, 11, 29)) and not drive.holiday(dt.date(2026, 11, 30))


@pytest.mark.parametrize("mins, pts", [(45, 20), (75, 20), (142.5, 10), (210, 0), (300, 0)])
def test_drive_is_free_to_75_minutes_and_worth_nothing_from_3h30(mins, pts):
    assert ranking._drive_pts(mins) == pytest.approx(pts)


def test_a_perfect_day_scores_100_and_the_parts_are_returned():
    score, parts = ranking.score_day({}, day(TUESDAY, gust_mph=10), 14, 60)
    assert score == 100
    assert parts == {"snow": 40, "wind": 15, "temp": 10, "crowd": 15, "drive": 20}


# ---------------------------------------------------------------- best_days
def test_fresh_snow_is_last_nights_total_plus_what_falls_while_you_ride(feed):
    feed.days["copper"] = [day(TUESDAY - D, snow_in=4), day(TUESDAY, snow_in=9, snow_day_in=3)]
    row, = ranking.best_days([resort("copper")])
    assert row["fresh_in"] == 7.0   # the 9 in that day's 6am-6am total belongs to tomorrow
    assert row["parts"]["snow"] == pytest.approx(23.3, abs=0.05)


def test_resorts_are_ranked_by_score(feed):
    feed.days["near"] = [day(TUESDAY - D), day(TUESDAY)]
    feed.days["far"] = [day(TUESDAY - D, snow_in=10), day(TUESDAY, snow_day_in=2)]
    feed.drive_min.update(near=60, far=200)
    rows = ranking.best_days([resort("near"), resort("far")])
    assert [r["id"] for r in rows] == ["far", "near"]
    assert rows[0]["score"] == pytest.approx(40 + 15 + 10 + 15 + 1.5, abs=0.1)
    assert rows[1]["score"] == 60


def test_a_resort_not_open_yet_goes_last_however_good_its_snow(feed):
    feed.days["closed"] = [day(TUESDAY - D, snow_in=20), day(TUESDAY)]
    feed.days["open"] = [day(TUESDAY - D), day(TUESDAY)]
    feed.not_open.add("closed")
    rows = ranking.best_days([resort("closed"), resort("open")])
    assert [r["id"] for r in rows] == ["open", "closed"]
    assert rows[1]["not_open"] and rows[1]["score"] > rows[0]["score"]


def test_a_broken_forecast_is_reported_and_the_others_still_rank(feed):
    feed.days["ok"] = [day(TUESDAY - D), day(TUESDAY)]
    feed.days["bad"] = RuntimeError("Open-Meteo down")
    feed.days["old"] = [day(TUESDAY - 5 * D)]
    rows = ranking.best_days([resort("bad"), resort("ok"), resort("old")])
    assert rows[0]["id"] == "ok"
    errors = {r["resort"]: r["error"] for r in rows if "error" in r}
    assert errors == {"Bad": "forecast failed: Open-Meteo down", "Old": f"no forecast for {TUESDAY}"}


def test_a_ranking_for_a_later_day_uses_that_days_forecast(feed):
    later = TUESDAY + 3 * D
    feed.days["copper"] = [day(TUESDAY), day(later - D, snow_in=5), day(later, snow_day_in=1, gust_mph=50)]
    row, = ranking.best_days([resort("copper")], later.isoformat())
    assert row["fresh_in"] == 6 and row["parts"]["wind"] == 0


def test_a_skis_day_gives_a_quarter_of_the_score_to_learning(feed):
    trails = [{"level": "green", "status": "open", "groomed": True} for _ in range(12)]
    feed.days["learn"] = [day(TUESDAY - D), day(TUESDAY, gust_mph=10, cloud_day=30)]
    feed.live["learn"] = {"trails": trails}
    feed.pct["learn"] = 60
    plain, = ranking.best_days([resort("learn")])
    skis, = ranking.best_days([resort("learn")], skis=True)
    assert "learning" not in plain["parts"]
    # 75% of the usual score, plus 10 (runs) + 3 (60% green/blue) + 5 (soft snow) + 2.5 (calm) + 2.5 (light)
    assert skis["score"] == pytest.approx(plain["score"] * 0.75 + 23, abs=0.1)
    assert skis["parts"]["learning"]["runs"] == 10


def test_a_resort_with_no_trail_list_gets_the_middle_of_the_others_on_a_skis_day(feed):
    many = [{"level": "blue", "status": "open", "groomed": True} for _ in range(12)]
    few = [{"level": "blue", "status": "open", "groomed": True} for _ in range(3)]
    for rid in ("many", "few", "unknown"):
        feed.days[rid] = [day(TUESDAY - D), day(TUESDAY)]
    feed.live.update(many={"trails": many}, few={"trails": few})
    rows = {r["id"]: r for r in ranking.best_days([resort("many"), resort("few"), resort("unknown")], skis=True)}
    # sorted run values [0.25, 1.0]: the middle one (index 1) fills in
    assert rows["unknown"]["parts"]["learning"]["runs"] == 10


# ---------------------------------------------------------------- outlook
def _stub_best_days(monkeypatch, by_date):
    monkeypatch.setattr(ranking, "best_days", lambda resorts, date, **kw: by_date.get(date, []))


def _row(rid, score, **kw):
    return {"id": rid, "resort": rid.title(), "score": score, "fresh_in": 0, "tmax_f": 25, "gust_mph": 10,
            "leave": {"leave_at": "06:30", "drive_min": 80}, **kw}


def test_outlook_picks_the_best_free_day(monkeypatch, clock):
    d = [(TUESDAY + i * D).isoformat() for i in range(3)]
    _stub_best_days(monkeypatch, {d[0]: [_row("a", 50), _row("b", 40)],
                                  d[1]: [_row("a", 90)],
                                  d[2]: [_row("c", 99, not_open=True), _row("b", 70), _row("a", 60)]})
    monkeypatch.setattr(ranking, "busy_days", lambda cal, dates: {d[1]: "Dentist"})
    o = ranking.outlook([], days=3)
    assert [x["resort"] for x in o["days"]] == ["A", "A", "B"]
    assert o["days"][1]["busy"] == "Dentist"
    assert o["best_date"] == d[2]                     # day 2 scores more but you're busy
    assert o["days"][2]["next_best"] == "A"           # the closed resort is skipped for next best too
    assert o["days"][0]["next_best"] == "B"


def test_outlook_falls_back_to_busy_days_when_every_day_is_busy(monkeypatch, clock):
    d = [(TUESDAY + i * D).isoformat() for i in range(2)]
    _stub_best_days(monkeypatch, {d[0]: [_row("a", 40)], d[1]: [_row("a", 80)]})
    monkeypatch.setattr(ranking, "busy_days", lambda cal, dates: {x: "Work" for x in dates})
    assert ranking.outlook([], days=2)["best_date"] == d[1]


def test_outlook_is_kept_to_one_to_seven_days(monkeypatch, clock):
    _stub_best_days(monkeypatch, {})
    seen = []
    monkeypatch.setattr(ranking, "busy_days", lambda cal, dates: seen.append(dates) or {})
    ranking.outlook([], days=30)
    ranking.outlook([], days=0)
    assert [len(x) for x in seen] == [7, 1]


# ---------------------------------------------------------------- busy days
def test_timed_events_during_ski_hours_make_a_day_busy(monkeypatch, clock):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "t")
    dates = [(TUESDAY + i * D).isoformat() for i in range(5)]
    events = [
        {"summary": "Standup", "start": {"dateTime": f"{dates[0]}T09:00:00-07:00"},
         "end": {"dateTime": f"{dates[0]}T09:15:00-07:00"}},
        {"summary": "Holiday", "start": {"date": dates[1]}, "end": {"date": dates[2]}},
        {"summary": "Dinner", "start": {"dateTime": f"{dates[2]}T18:00:00-07:00"},
         "end": {"dateTime": f"{dates[2]}T20:00:00-07:00"}},
        {"summary": "Call in UTC", "start": {"dateTime": f"{dates[3]}T16:00:00+00:00"},
         "end": {"dateTime": f"{dates[3]}T16:30:00+00:00"}},
        {"summary": "Early flight", "start": {"dateTime": f"{dates[4]}T05:00:00-07:00"},
         "end": {"dateTime": f"{dates[4]}T08:00:00-07:00"}},
    ]
    monkeypatch.setattr(ha, "calendar_events", lambda ent, a, b: events)
    assert ranking.busy_days("calendar.me", dates) == {dates[0]: "Standup", dates[3]: "Call in UTC"}


def test_no_calendar_or_a_broken_one_means_every_day_is_free(monkeypatch, clock):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "t")
    dates = [TUESDAY.isoformat()]
    assert ranking.busy_days("", dates) == {}

    def broken(*a):
        raise OSError("calendar gone")
    monkeypatch.setattr(ha, "calendar_events", broken)
    assert ranking.busy_days("calendar.me", dates) == {}


# ---------------------------------------------------------------- powder alerts
def test_powder_alerts_add_up_today_and_tomorrow(feed):
    feed.days["deep"] = [day(TUESDAY - D, snow_in=20), day(TUESDAY, snow_in=4), day(TUESDAY + D, snow_in=3),
                         day(TUESDAY + 2 * D, snow_in=30)]
    feed.days["thin"] = [day(TUESDAY - D, snow_in=20), day(TUESDAY, snow_in=2), day(TUESDAY + D, snow_in=2)]
    feed.days["more"] = [day(TUESDAY, snow_in=10), day(TUESDAY + D, snow_in=5)]
    feed.days["down"] = RuntimeError("no forecast")
    hits = ranking.powder_alerts([resort("deep"), resort("thin"), resort("more"), resort("down")], threshold_in=6)
    assert hits == [{"resort": "More", "snow_in": 15, "first_day": TUESDAY.isoformat()},
                    {"resort": "Deep", "snow_in": 7, "first_day": TUESDAY.isoformat()}]
