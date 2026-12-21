"""season.py (the season log, pass days, stats, wax and tune upkeep) and settings.py."""
import datetime as dt
import json

import pytest

import db
import season
import settings


# ---------------------------------------------------------------- season log
@pytest.mark.parametrize("today, start", [
    (dt.date(2026, 8, 31), "2025-09-01"),
    (dt.date(2026, 9, 1), "2026-09-01"),
    (dt.date(2026, 10, 15), "2026-09-01"),
    (dt.date(2027, 4, 20), "2026-09-01"),
])
def test_the_season_starts_on_september_1(today, start):
    assert season.season_start(today) == start


def test_pass_summary_counts_days_by_resort_and_pass(clock):
    for date, rid in [("2026-11-20", "copper"), ("2026-12-01", "copper"), ("2026-12-05", "keystone"),
                      ("2026-12-06", "aspen_snowmass"), ("2026-03-01", "copper")]:   # the last is last season
        season.add_day(date, rid, "board", 20000)
    p = season.pass_summary()
    assert p["total_days"] == 4 and p["vertical_ft"] == 80000
    assert p["per_resort"][0] == {"resort": "Copper Mountain", "days": 2}
    assert p["passes"] == {"ikon": 3, "keystone": 1}
    assert p["limited_days"] == [{"resort": "Aspen Snowmass", "used": 1, "limit": 7}]


def test_stats_compare_this_season_with_last_season_to_the_same_date(clock):
    db.x("INSERT INTO days(date, resort_id, equipment, vertical_ft, top_speed_mph, hours) VALUES (?,?,?,?,?,?)",
         ("2026-12-01", "copper", "ski", 15000, 31.5, 5.5))
    season.add_day("2026-11-25", "abasin", "board")
    season.add_day("2025-12-01", "copper", "board", 10000)    # last season, before Dec 8
    season.add_day("2026-01-05", "copper", "board", 10000)    # last season, after Dec 8
    s = season.stats()
    assert s["this_season"] == {"days": 2, "board_days": 1, "ski_days": 1, "vertical_ft": 15000,
                                "top_speed_mph": 31.5, "distance_mi": 0, "hours": 5.5}
    assert s["last_season_to_date"]["days"] == 1 and s["last_season"]["days"] == 2
    assert s["last_season"]["top_speed_mph"] is None
    assert s["ski_progress"] == [{"date": "2026-12-01", "vertical_ft": 15000, "top_speed_mph": 31.5}]
    assert season.recap()["season"] == "2026/27"


def test_a_deleted_garmin_day_is_not_imported_again():
    day_id = db.x("INSERT INTO days(date, resort_id, equipment, garmin_ids) VALUES ('2026-12-01','copper','ski','11,12')")
    season.delete_day(day_id)
    assert season.list_days("2026-01-01") == []
    assert not db.once("garmin_skip:11") and not db.once("garmin_skip:12")


def test_wax_comes_due_after_the_set_number_of_days(clock):
    settings.save({"wax_every_days": {"board": 3, "ski": 5}})
    season.add_service("2026-11-01", "board", "wax")
    for d in ("2026-11-01", "2026-11-10", "2026-11-11"):      # a day on the wax day itself doesn't count
        season.add_day(d, "copper", "board")
    u = season.upkeep()
    assert u["board"]["wax"] == {"last": "2026-11-01", "days_since": 2, "every": 3, "due": False}
    season.add_day("2026-11-12", "copper", "board")
    assert season.upkeep()["board"]["wax"]["due"]
    assert season.upkeep()["ski"]["tune"] == {"last": None, "days_since": 0, "every": 15, "due": False}


def test_once_is_true_only_the_first_time():
    assert db.once("powder:Copper:2026-12-08")
    assert not db.once("powder:Copper:2026-12-08")


# ---------------------------------------------------------------- settings
@pytest.mark.parametrize("raw, out", [("6:30", "06:30"), (" 07:05 ", "07:05"), ("23:59", "23:59"),
                                      ("24:00", None), ("6:3", None), ("abc", None), (None, None)])
def test_times_are_written_as_hh_mm(raw, out):
    assert settings._hhmm(raw, None) == out


def test_hand_typed_settings_fall_back_to_defaults(tmp_path):
    with open(settings.PATH, "w") as f:
        json.dump({"wake_time": "5:45", "arrive_by": "soon", "departures": [{"name": "Cabin"}],
                   "buffer_min": None, "wax_every_days": {"board": "x", "ski": 7}, "normal_temp_f": True}, f)
    s = settings.load()
    assert s["wake_time"] == "05:45" and s["arrive_by"] == "08:30"
    assert s["departures"] == settings.DEFAULTS["departures"]
    assert s["buffer_min"] == 20 and s["normal_temp_f"] == 68
    assert s["wax_every_days"] == {"board": 5, "ski": 7}


def test_a_settings_file_that_isnt_an_object_is_ignored():
    with open(settings.PATH, "w") as f:
        f.write("[1, 2]")
    assert settings.load()["arrive_by"] == "08:30"


def test_save_keeps_only_known_settings_and_departure_falls_back_to_the_first():
    settings.save({"departures": [{"name": "Home", "lat": 39.7, "lon": -105.0},
                                  {"name": "Work", "lat": 39.6, "lon": -104.9}], "nonsense": 1})
    assert "nonsense" not in json.load(open(settings.PATH))
    assert settings.departure("Work")["lat"] == 39.6
    assert settings.departure("Nowhere")["name"] == "Home"
