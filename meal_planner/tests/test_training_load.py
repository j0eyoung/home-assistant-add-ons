"""The training-day link: Workout Tracker's sensor -> a soft hint in Claude's prompt and a note on the Plan tab.
Home Assistant is the mock from conftest (fake_ha); nothing here reaches a real one."""
import datetime
import json
import pathlib
import time
import types

import pytest
import yaml

import ai
import api
import db
import ha
import training_load as tl
from conftest import wait_generation

SENSOR = "sensor.workout_today"
TODAY = datetime.date.today().isoformat()
HEAVY_TEXT = "Meals Claude writes for today get bigger portions, with more protein at dinner."


# ---------------------------------------------------------------- the prompts as 0.3.2 built them
def old_meal_prompt(date, slot="dinner", hint="none"):
    return (ai.SYSTEM + "\n\n" + f"Suggest ONE {slot} for {date} for 1 people, different from ''. "
            f"Pantry: []. Hint: {hint}.\nReturn JSON: {ai.RECIPE_SHAPE}")


def old_week_prompt(dates, avoid=()):
    days = [{"date": d, "people": {"breakfast": 1, "lunch": 1, "dinner": 1}} for d in dates]
    return (ai.SYSTEM + "\n\n"
            "Plan breakfast, lunch and dinner for these days. `people` gives the number of people eating each meal; "
            f"write each recipe for that many servings: {json.dumps(days)}.\n"
            "Pantry on hand: [].\n"
            f"Avoid repeating recent meals: {json.dumps(list(avoid))}.\n"
            "Extra notes: none.\n"
            f'Return JSON: a list of {{"date":"YYYY-MM-DD","slot":"breakfast|lunch|dinner","recipe":{ai.RECIPE_SHAPE}}}.')


def swap(client, date=TODAY, slot="dinner"):
    r = client.post("/api/plan/meal", json={"date": date, "slot": slot})
    assert r.status_code == 200, r.text


def training(client, start=None):
    days = client.get("/api/plan" + (f"?start={start}" if start else "")).json()
    return {d["date"]: d["training"] for d in days}


@pytest.fixture
def link_on(set_options):
    set_options(training_load_sync=True)


# ---------------------------------------------------------------- sensor state -> load (pure)
@pytest.mark.parametrize("state, load, label", [
    ("Strength: Legs and glutes", "heavy", "Strength day"),
    ("Strength: strength", "heavy", "Strength day"),
    ("Cardio: 60 min bike", "heavy", "Long cardio day"),
    ("Cardio: 45 min run", "heavy", "Long cardio day"),
    ("Cardio: 44 min walk", "moderate", "Cardio day"),
    ("Cardio: 20 min swim", "moderate", "Cardio day"),
    ("Cardio: None min walk", "moderate", "Cardio day"),        # the workout add-on had no minutes
    ("Rest day", "rest", "Rest day"),
    ("Recovery day", "rest", "Recovery day"),
    ("  rest   DAY ", "rest", "Rest day"),
])
def test_every_workout_state_maps_to_a_load(state, load, label):
    got = tl.classify(state)
    assert (got["load"], got["label"]) == (load, label)
    assert got["reason"].startswith(label + ": ") and got["detail"].endswith(".")


@pytest.mark.parametrize("state", ["Done", "unknown", "unavailable", "", None, "42", "Yoga", "Stretching: 60 min"])
def test_states_that_say_nothing_give_no_load(state):
    assert tl.classify(state) is None


def test_done_keeps_the_load_read_before_the_workout():
    earlier = {"load": "heavy", "label": "Strength day"}
    assert tl.classify("Done", earlier)["reason"] == "Strength day: bigger portions, more protein"
    assert tl.classify("Done", {"load": "nonsense"}) is None


def test_reason_and_detail_texts():
    assert tl.classify("Strength: Legs") == {"load": "heavy", "label": "Strength day",
                                             "reason": "Strength day: bigger portions, more protein", "detail": HEAVY_TEXT}
    assert tl.classify("Rest day")["reason"] == "Rest day: lighter meals"
    assert tl.classify("Cardio: 20 min walk")["reason"] == "Cardio day: usual portions"


def test_prompt_lines_use_the_named_constants(monkeypatch):
    heavy, rest, mod = tl.classify("Strength: Legs"), tl.classify("Rest day"), tl.classify("Cardio: 20 min walk")
    assert tl.prompt_line(heavy, TODAY, "dinner") == ("Today is a hard training day: make each serving about 12% larger "
                                                      "than a usual portion and make it protein-forward.\n")
    assert tl.prompt_line(heavy, TODAY, "lunch") == ("Today is a hard training day: make each serving about 12% larger "
                                                     "than a usual portion.\n")
    assert tl.prompt_line(rest, TODAY, "dinner") == ("Today is a rest day: keep this meal a little lighter, each serving "
                                                     "about 10% smaller than a usual portion.\n")
    assert tl.prompt_line(heavy, "2026-12-04") == ("2026-12-04 is a hard training day: make each serving of that day's "
                                                   "meals about 12% larger than a usual portion and make its dinner "
                                                   "protein-forward.\n")
    assert tl.prompt_line(mod, TODAY, "dinner") == "" and tl.prompt_line(mod, TODAY) == ""
    assert tl.prompt_line(None, TODAY, "dinner") == "" and tl.prompt_line(None, TODAY) == ""
    monkeypatch.setattr(tl, "HEAVY_PORTION_PERCENT", 20)
    monkeypatch.setattr(tl, "REST_PORTION_PERCENT", 5)
    assert "about 20% larger" in tl.prompt_line(heavy, TODAY, "dinner")
    assert "about 5% smaller" in tl.prompt_line(rest, TODAY)


def test_heavy_cardio_minutes_is_tunable(monkeypatch):
    monkeypatch.setattr(tl, "HEAVY_CARDIO_MINUTES", 30)
    assert tl.classify("Cardio: 30 min bike")["load"] == "heavy"
    assert tl.classify("Cardio: 29 min bike")["load"] == "moderate"


# ---------------------------------------------------------------- ha.get_state
def test_get_state_outside_home_assistant_is_none():
    assert ha.get_state(SENSOR) is None                      # no token: no call is even tried


def test_get_state_reads_one_entity_with_a_short_timeout(fake_ha, monkeypatch):
    seen = {}

    def urlopen(req, timeout=None):
        seen["timeout"] = timeout
        return fake_ha(req, timeout)
    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    fake_ha.states[SENSOR] = "Strength: Legs"
    assert ha.get_state(SENSOR) == {"entity_id": SENSOR, "state": "Strength: Legs"}
    assert fake_ha.calls == [("GET", "/states/" + SENSOR, None)]
    assert seen["timeout"] == 5 and fake_ha.token == "Bearer test-token"


@pytest.mark.parametrize("failure", [404, 500, 401, OSError("connection refused"), TimeoutError("timed out")])
def test_get_state_never_raises(fake_ha, failure):
    fake_ha.states[SENSOR] = "Strength: Legs"
    fake_ha.fail[("GET", "/states/" + SENSOR)] = failure
    assert ha.get_state(SENSOR) is None


def test_get_state_refuses_a_name_that_is_not_an_entity(fake_ha):
    for bad in ("", None, "workout today", "sensor.workout_today/../../config", "sensor.a?b=c"):
        assert ha.get_state(bad) is None
    assert fake_ha.calls == []


def test_get_state_missing_entity(fake_ha):
    assert ha.get_state("sensor.no_such_thing") is None


# ---------------------------------------------------------------- off by default: nothing changes
def test_off_by_default_nothing_is_read_and_prompts_are_unchanged(client, fake_ha, fake_claude):
    fake_ha.states[SENSOR] = "Strength: Legs"
    assert tl.today() is None
    assert set(training(client).values()) == {None}
    swap(client)
    assert fake_claude.calls[0][1] == old_meal_prompt(TODAY)
    assert client.post("/api/plan/generate", json={}).status_code == 200
    assert wait_generation()["status"] == "done"
    assert fake_claude.calls[1][1] == old_week_prompt(api.week_dates(), avoid=["Chicken rice bowl"])   # the swap above
    assert fake_ha.calls == []                               # Home Assistant was never asked


def test_config_yaml_ships_the_link_turned_off():
    root = pathlib.Path(tl.__file__).parent
    cfg = yaml.safe_load((root / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["options"]["training_load_sync"] is False
    assert cfg["options"]["training_load_entity"] == SENSOR
    assert cfg["schema"]["training_load_sync"] == "bool?" and cfg["schema"]["training_load_entity"] == "str?"
    assert set(cfg["options"]) == set(cfg["schema"])         # every option has a schema line, and the other way round
    names = yaml.safe_load((root / "translations" / "en.yaml").read_text(encoding="utf-8"))["configuration"]
    assert {"training_load_sync", "training_load_entity"} <= set(names)
    top = (root / "CHANGELOG.md").read_text(encoding="utf-8").split("## ", 2)[1]
    assert top.startswith(cfg["version"] + " - ")


# ---------------------------------------------------------------- on: today only
def test_heavy_day_shows_on_today_and_hints_todays_meals(client, fake_ha, fake_claude, link_on):
    fake_ha.states[SENSOR] = "Strength: Legs and glutes"
    got = training(client)
    assert got[TODAY] == {"load": "heavy", "label": "Strength day",
                          "reason": "Strength day: bigger portions, more protein", "detail": HEAVY_TEXT}
    assert [v for d, v in got.items() if d != TODAY] == [None] * 6

    swap(client, slot="dinner")
    line = tl.prompt_line(got[TODAY], TODAY, "dinner")
    assert "protein-forward" in line
    assert fake_claude.calls[0][1] == old_meal_prompt(TODAY).replace("Return JSON:", line + "Return JSON:")
    swap(client, slot="lunch")
    assert "12% larger" in fake_claude.calls[1][1] and "protein-forward" not in fake_claude.calls[1][1]

    tomorrow = api.week_dates()[1]
    swap(client, date=tomorrow)                              # tomorrow's workout isn't known: no hint, no guess
    assert fake_claude.calls[2][1] == old_meal_prompt(tomorrow)
    assert "Legs" not in "".join(c[1] for c in fake_claude.calls)     # the sensor's own text never goes to Claude


def test_week_plan_hints_today_and_no_other_day(client, fake_ha, fake_claude, link_on):
    fake_ha.states[SENSOR] = "Cardio: 60 min bike"
    assert client.post("/api/plan/generate", json={}).status_code == 200
    assert wait_generation()["status"] == "done"
    line = f"{TODAY} is a hard training day: make each serving of that day's meals about 12% larger than a usual " \
           "portion and make its dinner protein-forward.\n"
    assert fake_claude.calls[0][1] == old_week_prompt(api.week_dates()).replace("Avoid repeating", line + "Avoid repeating")

    next_week = api.week_dates((datetime.date.today() + datetime.timedelta(days=7)).isoformat())
    assert client.post("/api/plan/generate", json={"start": next_week[0]}).status_code == 200
    assert wait_generation()["status"] == "done"
    assert "training day" not in fake_claude.calls[1][1]             # a week without today: no hint
    assert set(training(client, next_week[0]).values()) == {None}


def test_rest_day_goes_lighter(client, fake_ha, fake_claude, link_on):
    fake_ha.states[SENSOR] = "Rest day"
    assert training(client)[TODAY]["reason"] == "Rest day: lighter meals"
    swap(client)
    assert "Today is a rest day: keep this meal a little lighter, each serving about 10% smaller" in fake_claude.calls[0][1]


def test_short_cardio_shows_but_changes_no_prompt(client, fake_ha, fake_claude, link_on):
    fake_ha.states[SENSOR] = "Cardio: 25 min walk"
    assert training(client)[TODAY]["reason"] == "Cardio day: usual portions"
    swap(client)
    assert fake_claude.calls[0][1] == old_meal_prompt(TODAY)


@pytest.mark.parametrize("failure", [None, 500, OSError("connection refused")])
def test_missing_or_broken_sensor_never_breaks_the_planner(client, fake_ha, fake_claude, link_on, failure):
    if failure:
        fake_ha.states[SENSOR] = "Strength: Legs"
        fake_ha.fail[("GET", "/states/" + SENSOR)] = failure
    r = client.get("/api/plan")                              # no such sensor (404) / HA error / HA down
    assert r.status_code == 200 and {d["training"] for d in r.json()} == {None}
    swap(client)
    assert fake_claude.calls[0][1] == old_meal_prompt(TODAY)


def test_unavailable_sensor_gives_no_load(client, fake_ha, link_on):
    fake_ha.states[SENSOR] = "unavailable"
    assert training(client)[TODAY] is None


def test_the_link_only_ever_reads(client, fake_ha, fake_claude, link_on):
    fake_ha.states[SENSOR] = "Strength: Legs"
    training(client)
    swap(client)
    client.post("/api/plan/generate", json={})
    wait_generation()
    assert fake_ha.calls and all(c == ("GET", "/states/" + SENSOR, None) for c in fake_ha.calls)


def test_home_assistant_is_asked_at_most_once_per_cache_window(client, fake_ha, link_on, monkeypatch):
    fake_ha.states[SENSOR] = "Strength: Legs"
    for _ in range(5):
        training(client)
    assert len(fake_ha.calls) == 1
    later = time.monotonic() + tl.CACHE_SECONDS + 1
    monkeypatch.setattr(tl, "time", types.SimpleNamespace(monotonic=lambda: later))    # only this module's clock
    training(client)
    assert len(fake_ha.calls) == 2


def test_another_sensor_can_be_named(client, fake_ha, set_options):
    set_options(training_load_sync=True, training_load_entity="sensor.gym_today")
    fake_ha.states["sensor.gym_today"] = "Rest day"
    assert training(client)[TODAY]["load"] == "rest"
    assert fake_ha.calls == [("GET", "/states/sensor.gym_today", None)]


# ---------------------------------------------------------------- "Done" and stale readings
def test_done_after_a_strength_day_is_still_a_strength_day(client, fake_ha, link_on):
    fake_ha.states[SENSOR] = "Strength: Legs"
    assert training(client)[TODAY]["load"] == "heavy"
    tl.reset()                                               # as after a restart: the day's load is kept in the database
    fake_ha.states[SENSOR] = "Done"
    assert training(client)[TODAY]["reason"] == "Strength day: bigger portions, more protein"


def test_done_with_nothing_read_earlier_today_gives_no_load(client, fake_ha, link_on):
    yesterday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    db.set_setting("training_load_seen", {"date": yesterday, "entity": SENSOR, "load": "heavy", "label": "Strength day"})
    fake_ha.states[SENSOR] = "Done"
    assert training(client)[TODAY] is None


def test_the_days_load_is_stored_only_when_it_changes(fake_ha, link_on, monkeypatch):
    writes = []
    real = db.set_setting
    monkeypatch.setattr(db, "set_setting", lambda k, v: (writes.append(k), real(k, v)))
    fake_ha.states[SENSOR] = "Strength: Legs"
    for _ in range(3):
        tl.reset()
        assert tl.today()["load"] == "heavy"
    assert writes == ["training_load_seen"]
    fake_ha.states[SENSOR] = "Done"
    tl.reset()
    assert tl.today()["load"] == "heavy" and len(writes) == 1


def _stamp(days_ago):
    return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days_ago)).isoformat()


def test_a_sensor_last_heard_from_before_today_is_ignored(client, fake_ha, link_on):
    fake_ha.states[SENSOR] = {"state": "Strength: Legs", "last_changed": _stamp(3), "last_updated": _stamp(3),
                              "last_reported": _stamp(2)}       # the workout add-on is stopped
    assert training(client)[TODAY] is None
    tl.reset()
    fake_ha.states[SENSOR]["last_reported"] = _stamp(0)           # unchanged since, but reported again today
    assert training(client)[TODAY]["load"] == "heavy"


def test_today_never_raises(link_on, monkeypatch):
    monkeypatch.setattr(ha, "get_state", lambda e: 1 / 0)
    assert tl.today() is None
