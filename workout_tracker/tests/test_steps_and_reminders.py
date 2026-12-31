"""Core moves that keep to their dose, the reminders and their buttons, and timers that reach a locked phone."""
import datetime
import json
import pathlib
import re

import pytest

import api
import coach
import ha
import history
import library
import progression

TODAY = "2026-11-30"                 # conftest's clock: a Monday, 7:30 am
YESTERDAY = "2026-11-29"
PHONE = "mobile_app_sample_phone"
MOVE = "Supine Heel Slides"          # 2 x 10 each leg


def log(date, name, reps, rpe=5, one=1, two=1, weight=0):
    rows = [{"Exercise": name, "Set": i + 1, "Weight (lbs)": weight, "Reps": r, "Done": True} for i, r in enumerate(reps)]
    history.complete_workout(api.DB_PATH, rpe, two, one, "", {}, rows, date=date)


def card(name=MOVE, phase="Build"):
    return api.with_progress(api.how_to(name), api.current_log(), phase)


def test_every_version_stamp_matches():
    """index.html asks for the page's files by version: an old stamp there keeps phones on the old page."""
    root = pathlib.Path(api.__file__).parent
    assert f'version: "{api.VERSION}"' in (root / "config.yaml").read_text(encoding="utf-8")
    page = (root / "static" / "index.html").read_text(encoding="utf-8")
    assert re.findall(r"static/app\.(?:css|js)\?v=([\d.]+)", page) == [api.VERSION] * 2
    assert f"## {api.VERSION} " in (root / "CHANGELOG.md").read_text(encoding="utf-8")


# --- Core moves ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("done, target", [([7, 7], 9), ([9, 9], 10), ([10, 10], 10), ([30, 30], 10)])
def test_reps_stay_inside_the_dose(done, target):
    log("2026-11-27", MOVE, done)
    assert card()["progress"]["reps"] == target
    assert card(phase="Build+")["progress"]["reps"] == target


@pytest.mark.parametrize("dose, done, target", [("2 x 20-30 s hold", 55, 30), ("2 x 20-30 s hold", 20, 25), ("2 x 20-30 s hold", 28, 30),
                                                ("3 x 45 s, 60 s rest", 60, 45), ("2 x 10-12, light and slow", 40, 30)])
def test_a_hold_stays_inside_its_seconds(dose, done, target):
    sets = [{"weight": 0, "reps": done}] * 2
    p, _ = progression.suggest_core([("2026-11-27", sets)], dose, 2, 0, None, "Build", 5, 1, 1, hold=True, secs=30)
    assert p["secs"] == p["reps"] == target


def test_a_solid_hold_offers_one_more_hold():
    solid = [(d, [{"weight": 0, "reps": 30}] * 2) for d in ("2026-11-27", "2026-11-26")]
    _, offer = progression.suggest_core(solid, "2 x 20-30 s hold", 2, 0, None, "Build", 5, 1, 1, hold=True, secs=20)
    assert offer == {"step": 1, "text": "Add one more hold."}


def test_a_plank_keeps_its_own_seconds():
    log("2026-11-27", "Plank", [60, 60])
    assert card("Plank")["hold_secs"] == 30


def test_eight_good_weeks_never_pass_the_dose():
    d = datetime.date(2026, 9, 28)
    reps = 8
    for _ in range(40):
        log(d.isoformat(), MOVE, [reps, reps])
        reps = card()["progress"]["reps"]
        assert reps <= 10
        d += datetime.timedelta(days=1)


def test_lifts_still_add_reps_and_pt_exercises_still_do_not():
    log("2026-11-27", "Banded Lateral Walks", [12, 12])
    assert card("Banded Lateral Walks")["progress"]["reps"] == 14
    library.save_settings({"pt_exercises": [{"name": "Sample dead bug", "dose": "3 x 8", "cues": [], "days": [],
                                             "section": "strength", "sets": 3}]})
    log("2026-11-27", "Sample dead bug", [8, 8, 8])
    c = card("Sample dead bug")
    assert c["progress"]["reps"] == 8 and "core" not in c


def solid(name=MOVE, reps=(10, 10), **scores):
    log("2026-11-26", name, reps, **scores)
    log("2026-11-27", name, reps, **scores)


def test_a_harder_step_is_offered_after_two_solid_sessions():
    log("2026-11-26", MOVE, [10, 10])
    assert card()["core"]["offer"] is None
    log("2026-11-27", MOVE, [10, 10])
    assert card()["core"] == {"step": 0, "how": [], "offer": {"step": 1, "text": progression.REP_STEPS[0]["offer"]}}


@pytest.mark.parametrize("reps, scores", [((10, 9), {}), ((10,), {}), ((10, 10), {"two": 4}), ((10, 10), {"one": 4}),
                                          ((10, 10), {"rpe": 8})])
def test_no_step_when_it_was_not_solid_or_scores_are_up(reps, scores):
    solid(reps=reps, **scores)
    assert card()["core"]["offer"] is None


def test_no_step_in_an_easy_week():
    solid()
    c = card(phase="Easy week")
    assert c["core"]["offer"] is None and c["progress"]["sets_delta"] == -1


def step(client, n, name=MOVE):
    return client.post("/api/exercise/step", json={"name": name, "step": n})


def test_nothing_changes_until_the_step_is_tapped(client):
    solid()
    history.save_checkin(api.DB_PATH, 1, 1)
    assert card()["sets"] == 2 and api.core_step(MOVE) == (0, None)
    assert step(client, 2).status_code == 409          # no skipping ahead
    assert step(client, 1).json() == {"ok": True, "step": 1}
    c = card()
    assert c["core"] == {"step": 1, "how": [progression.REP_STEPS[0]["how"]], "offer": None}    # two more sessions first
    assert step(client, 0).status_code == 200          # going back is always allowed
    assert card()["core"]["how"] == []


def test_only_todays_core_moves_have_steps(client):
    assert step(client, 1, "Wall Sits (45s)").status_code == 404
    assert step(client, 1, "Nonsense").status_code == 404


def test_the_whole_ladder_ends_with_the_pt():
    d = datetime.date(2026, 11, 2)
    for n, sets in ((1, 2), (2, 3), (3, 3)):
        for _ in range(2):
            log(d.isoformat(), MOVE, [10] * card()["sets"])
            d += datetime.timedelta(days=1)
        assert card()["core"]["offer"]["step"] == n
        library.save_settings({"core_steps": {MOVE: {"step": n, "since": d.isoformat()}}})
        assert card()["sets"] == sets
    for _ in range(2):
        log(d.isoformat(), MOVE, [10, 10, 10])
        d += datetime.timedelta(days=1)
    assert card()["core"]["offer"] is None and "ask your PT" in card()["progress"]["note"]


def test_bothered_me_goes_back_one_step(client):
    library.save_settings({"core_steps": {MOVE: {"step": 2, "since": "2026-11-01"}}})
    client.post("/api/exercise/pause", json={"name": MOVE})
    assert api.core_step(MOVE) == (1, TODAY)


def test_a_weight_on_a_core_move_stays_put():
    log("2026-11-26", "Pallof Press", [12, 12], weight=15)
    log("2026-11-27", "Pallof Press", [12, 12], weight=15)
    c = card("Pallof Press")
    assert (c["progress"]["weight"], c["progress"]["reps"]) == (15, 12) and c["core"]["offer"]["step"] == 1


def test_the_coach_sees_the_steps():
    library.save_settings({"core_steps": {MOVE: {"step": 1, "since": "2026-11-20"}, "Dead Bug": {"step": 0, "since": "2026-11-20"}}})
    text = coach.training_data()
    assert '"name": "Supine Heel Slides", "step": 1' in text and '"name": "Dead Bug", "step"' not in text


# --- Notifications -------------------------------------------------------------------------------------------------

@pytest.fixture
def phone(monkeypatch):
    """A phone picked in Settings; what it receives is collected instead of sent."""
    got = []
    monkeypatch.setattr(ha, "available", lambda: True)
    monkeypatch.setattr(ha, "panel_url", lambda: "/hassio/ingress/sample")
    monkeypatch.setattr(ha, "notify", lambda service, title, message, extra=None: got.append(
        {"to": service, "title": title, "message": message, **(extra or {})}))
    library.save_settings({"reminder": {"enabled": True, "time": "07:30", "service": PHONE}})
    return got


def at(monkeypatch, iso):
    now = datetime.datetime.fromisoformat(iso).replace(tzinfo=history.ZoneInfo("America/Denver"))
    monkeypatch.setattr(history, "local_now", lambda: now)


def test_same_as_yesterday_checks_in(phone):
    history.save_checkin(api.DB_PATH, 2, 3, YESTERDAY)
    api._maybe_remind()
    same, scores = phone[0]["actions"]
    assert same["title"] == "Same as yesterday (2 and 3)" and scores["uri"] == "/hassio/ingress/sample"
    api._on_button({"action": same["action"]})
    assert history.get_checkin(api.DB_PATH, TODAY) == {"kidney": 2, "pelvic_floor": 3}
    assert phone[1]["title"] == "Checked in: 2 and 3" and phone[1]["message"].startswith("Today: ")
    assert phone[1]["tag"] == phone[0]["tag"]          # the reply replaces the reminder


def test_high_scores_from_yesterday_make_today_a_recovery_day(phone):
    history.save_checkin(api.DB_PATH, 1, 9, YESTERDAY)
    api._maybe_remind()
    api._on_button({"action": phone[0]["actions"][0]["action"]})
    assert phone[1]["message"] == "Today: Recovery day."


def test_the_button_never_overwrites_a_checkin(phone):
    history.save_checkin(api.DB_PATH, 2, 3, YESTERDAY)
    api._maybe_remind()
    history.save_checkin(api.DB_PATH, 6, 1)
    api._on_button({"action": phone[0]["actions"][0]["action"]})
    assert history.get_checkin(api.DB_PATH) == {"kidney": 6, "pelvic_floor": 1}
    assert phone[1]["title"] == "Already checked in"


def test_yesterdays_reminder_does_not_check_in_today(phone, monkeypatch):
    history.save_checkin(api.DB_PATH, 2, 3, YESTERDAY)
    api._maybe_remind()
    at(monkeypatch, "2026-12-01T06:00")
    api._on_button({"action": phone[0]["actions"][0]["action"]})
    assert history.get_checkin(api.DB_PATH, "2026-12-01") is None and phone[1]["title"] == "Nothing saved"


@pytest.mark.parametrize("day, title", [("2026-11-28", "Same as Saturday (2 and 3)"), ("2026-11-26", None), (None, None)])
def test_the_button_says_which_day_and_leaves_out_old_scores(phone, day, title):
    if day:
        history.save_checkin(api.DB_PATH, 2, 3, day)
    api._maybe_remind()
    assert [b["title"] for b in phone[0]["actions"]] == ([title] if title else []) + ["Set my scores"]


@pytest.mark.parametrize("action", ["", "SOMEONE_ELSES_BUTTON", "WORKOUT_CHECKIN_SAME", "WORKOUT_CHECKIN_SAME_20261130_1_x", None])
def test_other_buttons_are_ignored(phone, action):
    api._on_button({"action": action})
    assert phone == [] and history.get_checkin(api.DB_PATH) is None


def test_the_test_notification_saves_nothing(phone, client):
    history.save_checkin(api.DB_PATH, 2, 3, YESTERDAY)
    assert client.post("/api/ha/test").json() == {"ok": True}
    api._on_button({"action": phone[0]["actions"][0]["action"]})
    assert phone[1]["title"] == "The button works" and history.get_checkin(api.DB_PATH) is None


def test_events_are_read_from_home_assistants_stream(monkeypatch):
    lines = [b"data: ping\n", b"\n",
             b'data: {"event_type": "homeassistant_stop", "data": {}}\n', b"\n",
             b'data: {"event_type": "mobile_app_notification_action", "data": {"action": "A"}}\n', b"\n"]

    class Stream(list):
        def __enter__(self): return self
        def __exit__(self, *a): return False
    asked = []
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout: asked.append(req.full_url) or Stream(lines))
    assert list(ha.events("mobile_app_notification_action")) == [{"action": "A"}]
    assert asked == ["http://supervisor/core/api/stream?restrict=mobile_app_notification_action"]


# --- The evening reminder ------------------------------------------------------------------------------------------

def test_the_evening_reminder_only_comes_when_something_is_left(phone, monkeypatch):
    names = api.todays_workout()["warmup"]
    history.save_draft(api.DB_PATH, [], {names[0]: True}, TODAY)
    at(monkeypatch, TODAY + "T19:55")
    api._maybe_routine_reminder()
    assert phone == []
    at(monkeypatch, TODAY + "T20:00")
    api._maybe_routine_reminder()
    api._maybe_routine_reminder()
    assert len(phone) == 1 and phone[0]["message"].startswith(f"{len(names) - 1} of {len(names)} still to do")


def test_no_evening_reminder_when_it_is_all_ticked_or_off(phone, monkeypatch):
    at(monkeypatch, TODAY + "T21:00")
    library.save_settings({"routine_reminder": {"enabled": False, "time": "20:00"}})
    api._maybe_routine_reminder()
    library.save_settings({"routine_reminder": {"enabled": True, "time": "20:00"}})
    history.save_draft(api.DB_PATH, [], {n: True for n in api.todays_workout()["warmup"]}, TODAY)
    api._maybe_routine_reminder()
    assert phone == []


def test_the_notification_does_not_name_exercises(phone, monkeypatch):
    library.save_settings({"pt_exercises": [{"name": "Sample private exercise", "dose": "", "cues": [], "days": [], "section": "warmup", "sets": 1}]})
    at(monkeypatch, TODAY + "T20:00")
    api._maybe_routine_reminder()
    assert "private" not in json.dumps(phone)


def test_reminder_settings_are_kept_and_checked(phone, client, monkeypatch):
    monkeypatch.setattr(ha, "notify_services", lambda: [PHONE])
    monkeypatch.setattr(ha, "persons", lambda: [])
    body = {"enabled": True, "time": "07:00", "service": PHONE}
    assert client.post("/api/ha/reminder", json={**body, "routine_time": "25:00"}).status_code == 400
    r = client.post("/api/ha/reminder", json={**body, "routine_enabled": False, "routine_time": "21:15", "timer_alerts": False}).json()
    assert r["routine"] == {"enabled": False, "time": "21:15"} and r["timer_alerts"] is False
    r = client.post("/api/ha/reminder", json=body).json()          # an older page doesn't send the new ones
    assert r["routine"] == {"enabled": False, "time": "21:15"} and r["timer_alerts"] is False


# --- Timers on a locked phone --------------------------------------------------------------------------------------

@pytest.fixture
def clock(monkeypatch):
    """Timers that run out when the test says so."""
    made = []

    class Timer:
        def __init__(self, secs, fn, args): self.secs, self.fn, self.args, self.off, self.daemon = secs, fn, args, False, False
        def start(self): made.append(self)
        def cancel(self): self.off = True
        def end(self): self.off or self.fn(*self.args)
    monkeypatch.setattr(api.threading, "Timer", Timer)
    monkeypatch.setattr(api, "_timers", {})
    return made


def test_a_timer_that_ends_on_a_locked_phone_sends_one_notification(phone, client, clock):
    assert client.post("/api/timer", json={"id": "a", "secs": 60, "kind": "rest"}).json() == {"ok": True}
    assert clock[0].secs == 60
    clock[0].end()
    clock[0].end()
    assert len(phone) == 1 and phone[0]["title"] == "Rest is over"
    assert phone[0]["priority"] == "high" and phone[0]["push"] == {"interruption-level": "time-sensitive"}


def test_a_timer_the_page_took_back_or_restarted_stays_quiet(phone, client, clock):
    client.post("/api/timer", json={"id": "a", "secs": 60})
    client.post("/api/timer", json={"id": "a", "secs": 75})        # +15 s
    clock[0].end()
    assert phone == [] and clock[1].secs == 75
    client.post("/api/timer/cancel", json={"id": "a"})
    clock[1].end()
    assert phone == []


def test_no_timers_without_a_phone_or_when_switched_off(client, clock, phone):
    library.save_settings({"timer_alerts": False})
    assert client.post("/api/timer", json={"id": "a", "secs": 60}).json() == {"ok": False}
    library.save_settings({"timer_alerts": True, "reminder": {}})
    assert client.post("/api/timer", json={"id": "a", "secs": 60}).json() == {"ok": False}
    assert clock == [] and client.get("/api/plan").json()["timer_alerts"] is False
