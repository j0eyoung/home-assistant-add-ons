"""weekly.py: the weekly look (each part from a faked add-on), its sensors, the weekly phone summary and /api/week."""
import datetime
import re
import urllib.error

import pytest

import config
import ha
import sections_ha
import weekly
from addons import Off
from conftest import TZ

SUNDAY = datetime.date(2026, 10, 25)          # the conftest clock is Monday 2026-10-19, 8 AM


def at(day, hour, minute=0):
    return datetime.datetime(day.year, day.month, day.day, hour, minute, tzinfo=TZ)


def sensor(fake_ha, entity, state, **attrs):
    fake_ha.states[entity] = {"state": state, "attributes": attrs}


def stub_week(monkeypatch, **results):
    """Replace the weekly builders: key -> dict to return, an exception to raise, or missing -> a trivial ok part."""
    def make(key):
        def fn():
            v = results.get(key, {"headline": f"{key} ok", "lines": [f"{key} ok"]})
            if isinstance(v, Exception):
                raise v
            return v
        return fn
    monkeypatch.setattr(weekly, "SECTIONS", [(k, t, i, make(k)) for k, t, i, _ in weekly.SECTIONS])


# ---------------------------------------------------------------- workouts (Workout Tracker /api/week)
def day(date, focus, status, label=None):
    wd = datetime.date.fromisoformat(date).strftime("%a")
    return {"date": date, "weekday": wd, "focus": focus, "status": status, "label": label or focus.capitalize()}


WEEK = [day("2026-10-19", "strength", "done"), day("2026-10-20", "cardio", "missed"),
        day("2026-10-21", "rest", "past"), day("2026-10-22", "strength", "today"),
        day("2026-10-23", "recovery", "upcoming"), day("2026-10-24", "cardio", "upcoming", "Snow day: skiing"),
        day("2026-10-25", "rest", "upcoming")]


def test_workouts_against_the_plan(fake_ha, fake_addons):
    sensor(fake_ha, "sensor.workout_today", "Strength: Legs")
    sensor(fake_ha, "sensor.workout_streak", "3")
    fake_addons.data[("workout", "/api/week?offset=0")] = {"days": WEEK}
    s = weekly.workouts()
    assert s["headline"] == "1 of 5 workouts done"
    assert s["lines"] == ["1 of 5 workouts done", "Missed: Tue cardio",
                          "Still to do: Thu strength, Fri recovery, Sat snow day: skiing", "Streak: 3 days"]
    assert s["phone"] == "1 of 5 workouts done · missed Tue"
    assert ("workout", "/api/week?offset=1", "") not in fake_addons.calls     # next week only on the weekly day


def test_workouts_on_the_weekly_day_add_next_week(fake_ha, fake_addons, monkeypatch):
    monkeypatch.setattr(sections_ha, "now", lambda: at(SUNDAY, 18))
    sensor(fake_ha, "sensor.workout_today", "Rest day")
    done = [dict(d, status="done") if d["focus"] != "rest" else d for d in WEEK]
    fake_addons.data[("workout", "/api/week?offset=0")] = {"days": done}
    fake_addons.data[("workout", "/api/week?offset=1")] = {"days": [
        day("2026-10-26", "strength", "upcoming"), day("2026-10-27", "cardio", "upcoming"),
        day("2026-10-28", "strength", "upcoming"), day("2026-10-29", "rest", "upcoming")]}
    s = weekly.workouts()
    assert s["lines"][:2] == ["5 of 5 workouts done", "Every planned workout done"]
    assert s["lines"][-1] == "Next week: 2 strength, 1 cardio"
    assert s["phone"] == "5 of 5 workouts done · next week 2 strength, 1 cardio"


def test_workouts_next_week_failing_still_shows_this_week(fake_ha, fake_addons, monkeypatch):
    monkeypatch.setattr(sections_ha, "now", lambda: at(SUNDAY, 18))
    sensor(fake_ha, "sensor.workout_today", "Rest day")
    fake_addons.data[("workout", "/api/week?offset=0")] = {"days": WEEK}
    fake_addons.data[("workout", "/api/week?offset=1")] = urllib.error.URLError("down")
    assert weekly.workouts()["headline"] == "1 of 5 workouts done"


def test_workouts_without_the_workout_tracker_is_off(fake_ha, fake_addons):
    with pytest.raises(Off):
        weekly.workouts()
    assert fake_addons.calls == []


def test_workouts_nothing_planned(fake_ha, fake_addons):
    sensor(fake_ha, "sensor.workout_today", "Rest day")
    fake_addons.data[("workout", "/api/week?offset=0")] = {"days": [day("2026-10-19", "rest", "past")]}
    assert weekly.workouts()["headline"] == "No workouts planned"


# ---------------------------------------------------------------- money (Budget /api/summary)
SUMMARY = {
    "spent": 1200, "budgeted": 3000,
    "safeToSpend": {"weekly": 400, "spent": 150, "left": 250, "daysLeft": 6},
    "upcoming": [{"merchant": "Netflix", "amount": 15.49, "due": "2026-10-23"},
                 {"merchant": "Xcel Energy", "amount": 92.1, "due": "2026-10-20"},
                 {"merchant": "Gym", "amount": 40, "due": "2026-10-21"},
                 {"merchant": "Phone", "amount": 60, "due": "2026-10-22"},
                 {"merchant": "Water", "amount": 30, "due": "2026-10-24"}],
    "cardsDue": [{"name": "Visa", "message": "Visa payment due Oct 22"}],
    "yearlyBills": {"dueSoon": [{"name": "Car insurance", "due": "2026-11-10", "amount": 640, "short": 120},
                                {"name": "No date"}]},
}


def test_money_for_the_week(fake_addons, set_options):
    set_options(api_token="tok")
    fake_addons.data[("money", "/api/summary")] = SUMMARY
    s = weekly.money()
    assert s["headline"] == "$250 left of $400 this week"
    assert s["lines"] == ["$250 left of $400 this week", "Spent $150 of $400 this week", "Month so far: $1,200 of $3,000",
                          "Bills in the next 7 days: $238", "Oct 20: Xcel Energy $92", "Oct 21: Gym $40",
                          "Oct 22: Phone $60", "Oct 23: Netflix $15", "+ 1 more", "Visa payment due Oct 22",
                          "Car insurance $640 due Nov 10 ($120 short)"]
    assert s["phone"] == "$250 left of $400 this week · bills in the next 7 days $238"
    assert fake_addons.calls == [("money", "/api/summary", "tok")]


def test_money_over_the_allowance_and_no_bills(fake_addons, set_options):
    set_options(api_token="tok")
    fake_addons.data[("money", "/api/summary")] = {"safeToSpend": {"weekly": 400, "left": -35}, "upcoming": []}
    s = weekly.money()
    assert s["headline"] == "$35 over the $400 weekly allowance"
    assert s["lines"][-1] == "No bills in the next 7 days"


def test_money_without_a_weekly_allowance(fake_addons, set_options):
    set_options(api_token="tok")
    fake_addons.data[("money", "/api/summary")] = {"spent": 500, "budgeted": 2000, "safeToSpend": None}
    assert weekly.money()["headline"] == "$500 of $2,000 spent this month"


def test_money_not_set_up_is_off(fake_addons):
    with pytest.raises(Off, match="Not set up"):
        weekly.money()
    assert fake_addons.calls == []


# ---------------------------------------------------------------- meals (Meal Planner /meals/week, /meals/pantry)
def plan_day(date, dinner=None):
    return {"date": date, "meals": {"breakfast": None, "lunch": None, "dinner": {"name": dinner} if dinner else None}}


def test_meals_next_seven_dinners_and_use_up(fake_addons):
    fake_addons.data[("meals", "/meals/week?start=2026-10-19")] = [
        plan_day("2026-10-19", "Tacos"), plan_day("2026-10-20", "Chili"), plan_day("2026-10-21"),
        plan_day("2026-10-22", "Soup"), plan_day("2026-10-23"), plan_day("2026-10-24", "Pizza"), plan_day("2026-10-25")]
    fake_addons.data[("meals", "/meals/pantry")] = {"use_soon": [
        {"name": "Spinach", "expires": "2026-10-18"}, {"name": "Milk", "expires": "2026-10-21"}, {"name": "Bread"}]}
    s = weekly.meals()
    assert s["headline"] == "4 of 7 dinners planned"
    assert s["lines"] == ["4 of 7 dinners planned", "Mon: Tacos", "Tue: Chili", "Thu: Soup", "Sat: Pizza",
                          "No dinner yet: Wed, Fri, Sun", "Use up: Spinach (expired), Milk (Wed), Bread"]
    assert s["phone"] == "4 of 7 dinners planned · use up Spinach, Milk, Bread"


def test_meals_pantry_failing_still_shows_the_dinners(fake_addons):
    fake_addons.data[("meals", "/meals/week?start=2026-10-19")] = [plan_day("2026-10-19")]
    fake_addons.data[("meals", "/meals/pantry")] = urllib.error.URLError("down")
    s = weekly.meals()
    assert s == {"headline": "No dinners planned", "lines": ["No dinners planned for the next 7 days"],
                 "phone": "No dinners planned"}


# ---------------------------------------------------------------- ski (Ski Assistant /api/outlook, /api/live)
def test_ski_off_season_without_lifts(fake_addons, monkeypatch):
    monkeypatch.setattr(sections_ha, "now", lambda: datetime.datetime(2026, 7, 13, 8, tzinfo=TZ))
    fake_addons.data[("ski", "/api/live")] = {"abasin": {"lifts_open": 0, "lifts_total": 9}}
    with pytest.raises(Off, match="Off season"):
        weekly.ski()


def test_ski_best_day_powder_and_lifts(fake_addons):
    fake_addons.data[("ski", "/api/live")] = {"abasin": {"lifts_open": 3, "lifts_total": 9},
                                              "copper": {"lifts_open": 0, "lifts_total": 24}}
    fake_addons.data[("ski", "/api/outlook?days=7")] = {
        "best_date": "2026-10-24",
        "days": [{"date": "2026-10-19", "resort": "A-Basin", "fresh_in": 0},
                 {"date": "2026-10-24", "resort": "A-Basin", "fresh_in": 4.5, "tmax_f": 28.4, "gust_mph": 31}],
        "alerts": [{"resort": "Copper", "snow_in": 8, "first_day": "2026-10-23"}]}
    fake_addons.data[("ski", "/api/best-days")] = [{"id": "abasin", "resort": "A-Basin"},
                                                   {"id": "copper", "resort": "Copper", "not_open": True}]
    s = weekly.ski()
    assert s["headline"] == "Best day: Sat at A-Basin"
    assert s["lines"] == ["Best day: Sat at A-Basin", "Sat Oct 24: 4.5 in fresh, high 28°F, gusts 31 mph",
                          "Powder: Copper 8 in from Fri", "A-Basin: 3 of 9 lifts", "Copper: not open"]
    assert s["phone"] == "Best day: Sat at A-Basin · 4.5 in fresh"


def test_ski_without_an_outlook(fake_addons, monkeypatch):
    monkeypatch.setattr(sections_ha, "now", lambda: datetime.datetime(2026, 12, 7, 8, tzinfo=TZ))
    fake_addons.data[("ski", "/api/live")] = {}
    fake_addons.data[("ski", "/api/outlook?days=7")] = {"days": [], "best_date": None}
    assert weekly.ski()["headline"] == "No ski data"


# ---------------------------------------------------------------- build, sensors, summary text
def test_a_failing_part_is_unavailable_and_the_rest_still_show(monkeypatch):
    stub_week(monkeypatch, money=urllib.error.URLError("down"), ski=Off("Off season"))
    data = weekly.build()
    by = {s["key"]: s for s in data["sections"]}
    assert [s["key"] for s in data["sections"]] == ["workouts", "money", "meals", "ski"]
    assert by["money"]["status"] == "unavailable" and by["money"]["lines"] == ["Unavailable"]
    assert by["ski"]["status"] == "off" and by["ski"]["headline"] == "Off season"
    assert by["meals"]["status"] == "ok"
    assert data["label"] == "Oct 19 – Oct 25"


def test_parts_left_out_are_turned_off_and_not_read(monkeypatch, set_options):
    read = []
    monkeypatch.setattr(weekly, "SECTIONS", [(k, t, i, (lambda k=k: read.append(k) or {"headline": k, "lines": [k]}))
                                             for k, t, i, _ in weekly.SECTIONS])
    set_options(weekly_sections=["meals", "nonsense"])
    by = {s["key"]: s for s in weekly.build()["sections"]}
    assert read == ["meals"]
    assert by["meals"]["status"] == "ok"
    assert all(by[k]["status"] == "off" and by[k]["headline"] == "Turned off" for k in ("workouts", "money", "ski"))


def test_empty_weekly_sections_means_all(set_options):
    set_options(weekly_sections=[])
    assert config.options()["weekly_sections"] == ["workouts", "money", "meals", "ski"]


def test_weekly_options_fall_back_to_the_defaults(set_options):
    set_options(weekly_day="Friday", weekly_time="25:00")
    o = config.options()
    assert o["weekly_day"] == "fri" and o["weekly_time"] == "18:00" and o["weekly_notification"] is True
    set_options(weekly_day="someday")
    assert config.options()["weekly_day"] == "sun"


def test_notification_text_uses_the_short_phone_lines(monkeypatch):
    stub_week(monkeypatch, workouts={"headline": "3 of 4 workouts done", "lines": [], "phone": "3 of 4 workouts done · missed Tue"},
              money=RuntimeError("x"), ski=Off("Off season"))
    text = weekly.notification_text(weekly.build())
    assert text == "Workouts: 3 of 4 workouts done · missed Tue\nMeals: meals ok"


def test_publish_writes_one_sensor_per_part_plus_summary(fake_ha, monkeypatch):
    stub_week(monkeypatch, ski=Off("Off season"))
    data = weekly.build()
    assert weekly.publish(data) == 5
    names = [w[0] for w in fake_ha.writes]
    assert names == ["sensor.daily_briefing_week_workouts", "sensor.daily_briefing_week_money",
                     "sensor.daily_briefing_week_meals", "sensor.daily_briefing_week_ski",
                     "sensor.daily_briefing_week_summary"]
    summary = fake_ha.writes[-1]
    assert summary[1] == "Oct 19 – Oct 25" and summary[2]["sections_ok"] == 3 and "Ski" not in summary[2]["markdown"]
    assert weekly.publish(data) == 0                         # nothing changed: nothing written
    stub_week(monkeypatch, ski=Off("Off season"), meals={"headline": "7 of 7 dinners planned", "lines": ["x"]})
    assert weekly.publish(weekly.build()) == 2               # meals + the summary that quotes it


def test_daily_sensors_are_not_touched_by_the_weekly_look(fake_ha, monkeypatch):
    stub_week(monkeypatch)
    weekly.publish(weekly.build())
    assert all(w[0].startswith("sensor.daily_briefing_week_") for w in fake_ha.writes)


# ---------------------------------------------------------------- the weekly loop
def test_weekly_summary_sent_once_on_the_day_after_the_time(fake_ha, monkeypatch):
    stub_week(monkeypatch)
    fake_ha.phones = ["mobile_app_pixel_9"]
    monkeypatch.setattr(sections_ha, "now", lambda: at(SUNDAY, 17, 59))
    weekly._tick(first=True)
    assert fake_ha.notifications == []
    monkeypatch.setattr(sections_ha, "now", lambda: at(SUNDAY, 18, 0))
    weekly._tick(first=False)
    weekly._tick(first=False)
    assert len(fake_ha.notifications) == 1
    svc, body = fake_ha.notifications[0]
    assert svc == "mobile_app_pixel_9" and body["title"] == "Your week · Oct 19 – Oct 25"
    assert body["data"]["tag"] == "daily-briefing-week" and body["message"].startswith("Workouts: workouts ok")
    # The next Sunday is a new week: sent again
    monkeypatch.setattr(sections_ha, "now", lambda: at(SUNDAY + datetime.timedelta(days=7), 18, 5))
    weekly._tick(first=False)
    assert len(fake_ha.notifications) == 2


def test_not_sent_on_other_days(fake_ha, monkeypatch):
    stub_week(monkeypatch)
    fake_ha.phones = ["mobile_app_pixel_9"]
    for d in range(6):                                       # Monday to Saturday, evening
        monkeypatch.setattr(sections_ha, "now", lambda d=d: at(datetime.date(2026, 10, 19 + d), 20))
        weekly._tick(first=(d == 0))
    assert fake_ha.notifications == []


def test_started_after_the_weekly_time_does_not_send_late(fake_ha, monkeypatch):
    stub_week(monkeypatch)
    fake_ha.phones = ["mobile_app_pixel_9"]
    monkeypatch.setattr(sections_ha, "now", lambda: at(SUNDAY, 19, 30))
    weekly._tick(first=True)
    weekly._tick(first=False)
    assert fake_ha.notifications == []
    assert weekly.latest()["sections"]                       # the week is still built and published
    assert any(w[0] == "sensor.daily_briefing_week_summary" for w in fake_ha.writes)


def test_weekly_day_and_time_are_options(fake_ha, monkeypatch, set_options):
    set_options(weekly_day="fri", weekly_time="07:30")
    stub_week(monkeypatch)
    fake_ha.phones = ["mobile_app_pixel_9"]
    friday = datetime.date(2026, 10, 23)
    monkeypatch.setattr(sections_ha, "now", lambda: at(friday, 7, 0))
    weekly._tick(first=True)
    monkeypatch.setattr(sections_ha, "now", lambda: at(friday, 7, 30))
    weekly._tick(first=False)
    assert len(fake_ha.notifications) == 1


def test_weekly_summary_can_be_turned_off(fake_ha, monkeypatch, set_options):
    set_options(weekly_notification=False)
    stub_week(monkeypatch)
    fake_ha.phones = ["mobile_app_pixel_9"]
    monkeypatch.setattr(sections_ha, "now", lambda: at(SUNDAY, 12))
    weekly._tick(first=True)
    monkeypatch.setattr(sections_ha, "now", lambda: at(SUNDAY, 18, 30))
    weekly._tick(first=False)
    assert fake_ha.notifications == []


def test_weekly_summary_waits_for_a_phone(fake_ha, monkeypatch):
    stub_week(monkeypatch)
    monkeypatch.setattr(sections_ha, "now", lambda: at(SUNDAY, 12))
    weekly._tick(first=True)
    monkeypatch.setattr(sections_ha, "now", lambda: at(SUNDAY, 18, 1))
    weekly._tick(first=False)
    assert fake_ha.notifications == [] and weekly._sent["week"] is None
    fake_ha.phones = ["mobile_app_pixel_9"]
    ha._phone["at"] = 0.0
    weekly._tick(first=False)
    assert len(fake_ha.notifications) == 1


def test_failed_weekly_send_is_not_repeated(fake_ha, monkeypatch):
    stub_week(monkeypatch)
    fake_ha.phones = ["mobile_app_pixel_9"]
    monkeypatch.setattr(sections_ha, "now", lambda: at(SUNDAY, 12))
    weekly._tick(first=True)
    monkeypatch.setattr(sections_ha, "now", lambda: at(SUNDAY, 18, 1))
    calls = []

    def fail(*a, **k):
        calls.append(1)
        raise RuntimeError("phone offline")
    monkeypatch.setattr(ha, "send_summary", fail)
    weekly._tick(first=False)
    weekly._tick(first=False)
    assert len(calls) == 1


def test_the_week_is_rebuilt_only_now_and_then(fake_ha, monkeypatch):
    built = []
    monkeypatch.setattr(weekly, "SECTIONS", [(k, t, i, (lambda k=k: built.append(k) or {"headline": k, "lines": [k]}))
                                             for k, t, i, _ in weekly.SECTIONS])
    weekly._tick(first=True)
    weekly._tick(first=False)
    assert built == ["workouts", "money", "meals", "ski"]    # once, not every minute
    weekly._latest["at"] -= weekly.REBUILD_SECONDS
    weekly._tick(first=False)
    assert len(built) == 8


def test_weekly_tick_outside_home_assistant_does_not_publish(monkeypatch):
    stub_week(monkeypatch)
    monkeypatch.setattr(ha, "_call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Home Assistant call expected")))
    monkeypatch.setattr(sections_ha, "now", lambda: at(SUNDAY, 18, 30))
    weekly._tick(first=False)
    assert weekly.latest()["sections"]


def test_the_morning_summary_keeps_its_own_tag(fake_ha):
    ha.send_summary("mobile_app_pixel_9", "Good morning", "text")
    assert fake_ha.notifications[0][1]["data"]["tag"] == "daily-briefing"


# ---------------------------------------------------------------- web and dashboard
def test_week_json(client, monkeypatch):
    stub_week(monkeypatch)
    d = client.get("/api/week").json()
    assert d["label"] == "Oct 19 – Oct 25" and [s["key"] for s in d["sections"]] == ["workouts", "money", "meals", "ski"]
    assert d["version"]


def test_page_has_today_and_week(client):
    r = client.get("/")
    assert 'data-view="today"' in r.text and 'data-view="week"' in r.text


def test_week_view_matches_the_weekly_sensors(client):
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load(client.get("/api/dashboard.yaml").text)
    week = next(v for v in doc["views"] if v["path"] == "week")
    text = str(week)
    keys = set(re.findall(r"sensor\.daily_briefing_week_(\w+)", text))
    assert keys == {k for k, *_ in weekly.SECTIONS} | {"summary"}
    assert week["type"] == "panel" and len(week["cards"]) == 1
    grid = week["cards"][0]["cards"][1]
    assert grid["type"] == "grid" and len(grid["cards"]) == 4
    assert [v["path"] for v in doc["views"]] == ["briefing", "week"]
