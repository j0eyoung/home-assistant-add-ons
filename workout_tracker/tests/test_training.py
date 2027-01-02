"""The training logic: when a day becomes a recovery day, how cardio and lifts move on, what core work is picked, and
what counts for the streak and the PT report."""
import datetime

import pytest

import api
import coach
import engine
import history
import insights
import library
import mindbody
import planner
import progression
import readiness
import safety

SNOW = ["skiing", "snowboarding"]
MONDAY = datetime.date(2026, 11, 2)      # ISO week 45: "Build", in the four weeks that began Mon Oct 26


@pytest.fixture
def day(monkeypatch):
    """day(date) moves the clock (9 am that day) and drops the planner's short-lived caches."""
    def go(d):
        d = d if isinstance(d, datetime.date) else datetime.date.fromisoformat(d)
        now = datetime.datetime.combine(d, datetime.time(9), tzinfo=history.ZoneInfo("America/Denver"))
        monkeypatch.setattr(history, "local_now", lambda: now)
        fresh()
        return d
    library.save_settings({"sports": SNOW})
    go(MONDAY)
    return go


def fresh():
    planner._ctx["cache"], planner._ctx["mcache"] = (0.0, None, None), (0.0, None)


def checkin(one, two, date=None):
    history.save_checkin(history_db(), one, two, date)
    fresh()


def history_db():
    return api.DB_PATH


def log(date, workout=None, rpe=5, one=1, two=1, rows=()):
    return history.complete_workout(history_db(), rpe, two, one, "", workout or {}, list(rows), date=str(date))


def sets(name, reps=10, weight=0, n=2):
    return [{"Exercise": name, "Set": i + 1, "Weight (lbs)": weight, "Reps": reps, "Done": True} for i in range(n)]


def walk(date, minutes, progressed_on=None, **scores):
    return log(date, {"cardio_type": "walk", "cardio_minutes": minutes, "cardio_progressed_on": progressed_on or str(date)}, **scores)


def extras(w, goal):
    return [a["name"] for a in w["accessories"] if a["goal"] == goal]


# --- One set of symptom rules --------------------------------------------------------------------------------------

@pytest.mark.parametrize("one, two, recovery", [(1, 1, False), (5, 7, False), (6, 1, True), (1, 8, True), (1, 10, True)])
def test_either_high_score_makes_a_recovery_day(day, one, two, recovery):
    checkin(one, two)
    w = api.todays_workout()
    assert (w["cardio_type"] == "recovery") is recovery
    assert ("Wall-Push Deadbugs" in w["strength"]) is not recovery


def test_the_coach_and_cooldown_use_the_same_limits():
    assert f"symptom score 1 is > {safety.RECOVERY_ABOVE_1} or symptom score 2 is > {safety.RECOVERY_ABOVE_2}," in coach.SYSTEM_INSTRUCTION
    assert "rest and breathing only" in mindbody.cooldown_note(6, 1)
    assert "rest and breathing only" in mindbody.cooldown_note(1, 8)
    assert "rest and breathing only" not in mindbody.cooldown_note(5, 7)


def test_a_change_approved_before_the_checkin_does_not_undo_a_recovery_day(day, client):
    row = "Bent Over Two-Dumbbell Row"
    ok = client.post("/api/plan/changes", json={"changes": [{"op": "add", "name": row},
                                                            {"op": "cardio", "type": "walk", "minutes": 25}]}).json()
    assert ok["applied"] == 2 and row in api.todays_workout()["strength"]
    checkin(1, 9)
    w = api.todays_workout()
    assert w["cardio_type"] == "recovery" and row not in w["strength"]
    checkin(1, 2)                                    # feeling fine after all: the approved change is still there
    assert row in api.todays_workout()["strength"]


def test_no_cycling_while_the_peloton_is_locked(day, client):
    library.save_settings({"sports": SNOW + ["triathlon"]})
    checkin(1, 5)
    assert not readiness.status()["bike"]["ok"]
    assert api.todays_workout()["cardio_type"] == "walk"
    client.post("/api/plan/session2", json={"kind": "cardio", "minutes": 30})
    assert api.todays_workout()["extra_cardio"]["type"] == "walk"


def test_an_unlocked_peloton_stays_within_its_own_minutes(day):
    library.save_settings({"sports": SNOW + ["triathlon"], "machine_override": {"bike": "cleared"}})
    checkin(1, 5)
    w = api.todays_workout()
    assert w["cardio_type"] == "bike" and w["cardio_minutes"] == readiness.status()["bike"]["minutes"] == 12


# --- The newest day, not the newest entry --------------------------------------------------------------------------

def test_a_back_dated_ski_day_does_not_lift_a_recovery_day(day, client):
    log(MONDAY, one=7)
    day("2026-11-03")
    assert api.todays_workout()["cardio_type"] == "recovery"
    r = client.post("/api/snowday", json={"sport": "skiing", "hours": 3, "rpe": 4, "pelvic_floor": 1, "kidney": 1, "date": "2026-10-28"})
    assert r.status_code == 200
    fresh()
    assert api.todays_workout()["cardio_type"] == "recovery"


def test_the_more_recent_of_checkin_and_workout_counts(day):
    log(MONDAY, one=1, two=1)
    checkin(1, 9, "2026-11-03")                      # a bad morning, nothing logged that day
    day("2026-11-04")
    assert api.todays_workout()["cardio_type"] == "recovery"
    log("2026-11-04", one=2, two=2)                  # a later workout with better scores
    day("2026-11-05")
    assert api.todays_workout()["cardio_type"] != "recovery"


def test_todays_checkin_wins_and_is_only_about_today(day):
    log(MONDAY, one=1, two=1)
    checkin(8, 1)
    assert api.current_log()["kidney_flank_pain"] == 8
    assert api.current_log("2026-11-05")["kidney_flank_pain"] == 1


# --- Cardio follows the last session of its own type ---------------------------------------------------------------

def minutes_by_week(day, sports, weeks=8):
    library.save_settings({"sports": sports})
    out = []
    for i in range(weeks * 7):
        d = day(MONDAY + datetime.timedelta(days=i))
        checkin(1, 1)
        w = api.todays_workout()
        log(d, w)
        out.append((d, w["cardio_type"], w["cardio_minutes"]))
    return out


def test_walks_build_up_through_rest_days_and_other_cardio(day):
    walks = [m for _, kind, m in minutes_by_week(day, SNOW) if kind == "walk"]
    assert walks[0] == 20 and walks[-1] == 45
    assert all(0 <= b - a <= 5 for a, b in zip(walks, walks[1:]))      # never back to the start, never a jump


def test_runs_and_swims_both_build_up_and_runs_stop_sooner(day):
    done = minutes_by_week(day, SNOW + ["triathlon"])
    runs, swims = [m for _, k, m in done if k == "run"], [m for _, k, m in done if k == "swim"]
    assert runs[0] == 20 and max(runs) == engine.CARDIO_CAPS["run"]
    assert swims[0] == 20 and swims[-1] >= 40


def cardio():
    w = api.todays_workout()
    return w["cardio_minutes"], w["cardio_note"]


def test_minutes_go_up_only_when_it_is_going_well(day):
    walk("2026-10-30", 25, "2026-10-20")
    checkin(1, 1)
    assert cardio()[0] == 30
    checkin(4, 1)
    assert cardio()[0] == 25
    checkin(1, 7)
    assert cardio()[0] == 25
    checkin(1, 1)
    log("2026-11-01", {"type": "snow", "cardio_type": "snow", "cardio_minutes": 300}, rpe=9)      # a hard ski day since
    assert cardio()[0] == 25


def test_a_hard_session_cuts_the_minutes_back(day):
    walk("2026-10-30", 40, "2026-10-20", rpe=9)
    assert cardio() == (30, "Cut back from 40 min: that day's effort was 9/10.")


def test_a_long_break_starts_over_and_a_short_one_holds(day):
    walk("2026-10-15", 40, "2026-10-01")             # 18 days ago
    assert cardio()[0] == 40
    day("2026-11-13")                                # 29 days ago
    assert cardio() == (20, "Starting length for this type of cardio.")


@pytest.mark.parametrize("done, planned", [(150, 45), (4, 10)])
def test_what_the_watch_recorded_stays_within_the_plans_limits(day, done, planned):
    walk("2026-11-01", done)
    minutes, note = cardio()
    assert minutes == planned and str(done) in note


def test_an_easy_second_session_does_not_set_the_main_one(day):
    walk("2026-10-31", 35)
    log("2026-10-31", {"session": 2, "cardio_type": "walk", "cardio_minutes": 10})
    assert cardio()[0] == 35


# --- Lifts and core stay for four weeks ----------------------------------------------------------------------------

def picks_by_theme(day, start, weeks, goals=("legs", "upper back", "core", "balance")):
    out = {}
    for i in range(weeks * 7):
        d = day(start + datetime.timedelta(days=i))
        checkin(1, 1)
        plan = planner.day_plan(d, SNOW)
        if plan["focus"] == "strength" and plan["phase"] != "Easy week":
            w = api.todays_workout()
            out.setdefault(plan["theme"], []).append([a["name"] for a in w["accessories"] if a["goal"] in goals])
            log(d, w)
    return out


BLOCK = datetime.date(2026, 10, 26)       # ISO week 44: Base


def test_the_same_lifts_come_back_every_week_for_four_weeks(day):
    picks = picks_by_theme(day, BLOCK, 3)
    assert set(picks) == set(planner.THEMES)
    for theme, weeks in picks.items():
        assert len(weeks) == 3 and weeks[0] == weeks[1] == weeks[2], theme
    assert picks_by_theme(day, BLOCK + datetime.timedelta(days=28), 1) != {t: w[:1] for t, w in picks.items()}


def test_stretches_still_change(day):
    names = {tuple(p) for p in sum(picks_by_theme(day, BLOCK, 3, goals=("mobility",)).values(), []) if p}
    assert len(names) > 3


def test_the_four_weeks_begin_on_the_base_week(day):
    for i in range(28):
        assert planner.lifts_from(BLOCK + datetime.timedelta(days=i)) == "2026-10-26"
    assert planner.lifts_from(BLOCK + datetime.timedelta(days=28)) == "2026-11-23"
    # ISO week 53 makes the round over New Year five weeks long: still one round, not two
    assert planner.lifts_from(datetime.date(2026, 12, 30)) == planner.lifts_from(datetime.date(2027, 1, 20)) == "2026-12-21"


def test_a_coach_plan_starts_its_own_four_weeks(day):
    weeks = [{"phase": p, "focus": "", "start": str(MONDAY + datetime.timedelta(days=7 * i))}
             for i, p in enumerate(("Base", "Build", "Build+", "Easy week"))]
    planner.save_block({"start": str(MONDAY), "goal": "", "weeks": weeks, "days": {}, "created": str(MONDAY)})
    assert planner.lifts_from(MONDAY + datetime.timedelta(days=20)) == str(MONDAY)
    assert planner.lifts_from(MONDAY + datetime.timedelta(days=30)) == "2026-11-30"      # the plan is over: a new round


def strength_day(day, theme, monday=MONDAY):
    """Moves to that week's day for a muscle group, with the days before it logged (skipped ones would be re-planned)."""
    for i in range(7):
        d = day(monday + datetime.timedelta(days=i))
        checkin(1, 1)
        if planner.day_plan(d, SNOW)["theme"] == theme:
            return d
        log(d)
    raise AssertionError(theme)


def test_pausing_one_lift_leaves_the_others_and_it_comes_back(day, client):
    strength_day(day, "back")
    before = extras(api.todays_workout(), "upper back")
    client.post("/api/exercise/pause", json={"name": before[1]})
    during = extras(api.todays_workout(), "upper back")
    assert during[0] == before[0] and during[1] != before[1]
    client.post("/api/exercise/unpause", json={"name": before[1]})
    assert extras(api.todays_workout(), "upper back") == before


def test_a_shrug_is_not_the_back_lift_of_the_month():
    by_name = api.get_library()["by_name"]
    pool = [by_name[n] for n in ("Cable Shrugs", "Standing Dumbbell Upright Row", "Seated Cable Rows")]
    assert [e["name"] for e in engine.slot_options(pool, "upper back")] == ["Seated Cable Rows"]


def test_balance_moves_are_beginner_ones():
    def move(name, level, images):
        return {"name": name, "safe": True, "equipment": "bodyweight", "goal_tags": ["balance", "legs"], "level": level,
                "muscles": ["quads"], "images": images, "instructions": []}
    pool = [move("Assisted Pistol Squat", "intermediate", ["a.jpg"]), move("March", "beginner", [])]
    assert [e["name"] for e in engine.slot_options(pool, "balance")] == ["March"]


@pytest.mark.parametrize("theme, goal", [("legs", "legs"), ("back", "upper back")])
def test_the_first_lift_has_a_weight_that_can_go_up(day, theme, goal):
    strength_day(day, theme)
    by_name = api.get_library()["by_name"]
    first = by_name[extras(api.todays_workout(), goal)[0]]
    assert progression.next_weight(first["equipment"], 20) is not None and first["equipment"] in engine._STEP_WEIGHTS
    assert engine.LIFT_MUSCLES[goal][0] & set(first["muscles"])


def test_a_lift_done_well_comes_back_heavier(day):
    d = strength_day(day, "back")
    name = extras(api.todays_workout(), "upper back")[0]
    log(d, api.todays_workout(), rows=sets(name, reps=12, weight=20))
    day(d + datetime.timedelta(days=1))
    checkin(1, 1)
    card = api.with_progress(api.how_to(name), api.current_log(), "Build")
    assert card["progress"]["weight"] == 25


# --- Core work and PT exercises ------------------------------------------------------------------------------------

def test_core_slots_hold_core_control_not_crunches_or_push_ups(day):
    names = {n for theme in picks_by_theme(day, BLOCK, 1, goals=("core",)).values() for picks in theme for n in picks}
    assert {"Dead Bug", "Pallof Press"} & names
    for n in names:
        assert engine.core_family(n) or n == "Side Bridge", n


@pytest.mark.parametrize("name, flag", [
    ("Air Bike", "core_pressure"), ("Elbow to Knee", "core_pressure"), ("Cocoons", "core_pressure"), ("Butt-Ups", "core_pressure"),
    ("Seated Leg Tucks", "core_pressure"), ("Cable Judo Flip", "twisting"), ("Kettlebell Pirate Ships", "twisting")])
def test_crunches_and_twists_with_other_names_are_filtered_out(name, flag):
    assert flag in api.get_library()["by_name"][name]["constraint_tags"]


@pytest.mark.parametrize("name", ["Dead Bug", "Pallof Press", "Bent Over Two-Dumbbell Row", "Butt Lift (Bridge)"])
def test_good_moves_are_still_allowed(name):
    assert api.get_library()["by_name"][name]["safe"]


PT = [{"name": "Pelvic floor drops", "dose": "3 x 8", "cues": [], "days": [], "section": "strength", "sets": 3},
      {"name": "Ankle rocks", "dose": "2 x 15", "cues": [], "days": [], "section": "strength", "sets": 2},
      {"name": "TA activation", "dose": "10 breaths", "cues": [], "days": [], "section": "warmup", "sets": 3}]


def test_pt_core_work_takes_a_core_slot_and_comes_before_the_lifts(day):
    strength_day(day, "legs")
    before = api.todays_workout()
    library.save_settings({"pt_exercises": PT})
    after = api.todays_workout()
    assert len(extras(after, "core")) == len(extras(before, "core")) - 1       # only the core one takes a core slot
    assert extras(after, "legs") == extras(before, "legs")
    assert after["strength"][:4] == engine.BASE_CORE + ["Pelvic floor drops", "Ankle rocks"]
    assert "TA activation" in after["warmup"]


def test_the_pts_dose_never_goes_up_by_itself(day):
    library.save_settings({"pt_exercises": PT})
    log("2026-11-01", rows=sets("Pelvic floor drops", reps=12, n=3))
    p = api.with_progress(api.how_to("Pelvic floor drops"), api.current_log(), "Build+")["progress"]
    assert (p["reps"], p["sets_delta"], p["note"]) == (8, 0, "Your PT's dose: 3 x 8.")
    assert api.with_progress(api.how_to("Pelvic floor drops"), api.current_log(), "Easy week")["progress"]["sets_delta"] == 0


def test_a_timed_pt_exercise_keeps_its_seconds(day):
    library.save_settings({"pt_exercises": [{"name": "Bridge hold", "dose": "3 x 30 s hold", "cues": [], "days": [], "section": "strength", "sets": 3}]})
    log("2026-11-01", rows=sets("Bridge hold", reps=45, n=3))
    card = api.with_progress(api.how_to("Bridge hold"), api.current_log(), "Build")
    assert card["hold_secs"] == 30 and card["progress"]["last"] == "45 s, 45 s, 45 s"


def pt_card(name, dose):
    library.save_settings({"pt_exercises": [{"name": name, "dose": dose, "cues": [], "days": [], "section": "strength", "sets": 2}]})
    return api.with_progress(api.how_to(name), api.current_log(), "Build")


def pt_form_card(name, dose):
    """The same, saved the way Settings does it: the dose says how many sets."""
    library.save_settings({"pt_exercises": api._clean_pt([{"name": name, "dose": dose, "section": "strength", "sets": 3}])})
    return api.with_progress(api.how_to(name), api.current_log(), "Build")


def test_a_pt_plank_with_reps_counts_reps(day):
    log("2026-11-01", rows=sets("Side plank with leg lifts", reps=12, n=2))
    card = pt_card("Side plank with leg lifts", "2 x 12 each side")
    assert not card["hold"] and card["each_side"] and card["sets"] == 2 and card["rest_secs"] == 60
    assert (card["progress"]["last"], card["progress"]["reps"]) == ("12, 12 reps", 12)


@pytest.mark.parametrize("dose, hold", [
    ("2 x 10", False), ("2 x 8-10 each side", False), ("10 reps", False), ("10 per side", False),
    ("3 x 30 s hold", True), ("2 x 20-30 sec each", True), ('3 x 30"', True), ('3 x 20-30"', True),
    ("", True), ("As your PT showed you", True)])
def test_the_pts_dose_decides_if_a_plank_is_timed(day, dose, hold):
    assert pt_card("Side plank", dose)["hold"] is hold


@pytest.mark.parametrize("dose", ["3 x 8, 5 s hold", "3 x 8 x 5 s", "3 x 8 hold 5 sec", "3 x 8 each side, 5 sec holds", "3 x 8, short hold at the top",
                                  "3 x 8, 60 s rest", "3 x 8, rest for 60 s", "3 x 8, 3 s lower", "3 x 8, 5 s hold, 60 s rest", "3 x 8, 20 s hold"])
def test_reps_with_a_short_hold_or_a_rest_are_still_reps(day, dose):
    log("2026-11-01", rows=sets("Heel raise", reps=7, n=3))
    card = pt_form_card("Heel raise", dose)
    assert (card["hold"], card["sets"], card["timed_reps"]) == (False, 3, False)
    assert (card["progress"]["last"], card["progress"]["reps"]) == ("7, 7, 7 reps", 8)
    assert card["rest_secs"] == 60


@pytest.mark.parametrize("dose, holds, secs", [
    ("1 x 4, 30 s hold", 4, 30), ("1 x 4, 20-30 sec each side", 4, 20), ("2 x 3 reps, 1 min hold", 6, 60),   # a timer for each rep
    ("3 x 30 s hold", 3, 30), ("3 x 20 - 30 s", 3, 20), ("3 x 30 hold", 3, 30), ("8 x 5 s hold", 8, 5), ("3 x 45 s, 90 s rest", 3, 45)])
def test_long_holds_keep_their_timers(day, dose, holds, secs):
    card = pt_form_card("Heel raise", dose)
    assert (card["hold"], card["sets"], card["hold_secs"]) == (True, holds, secs)


def test_the_rest_in_a_dose_sets_the_rest_timer(day):
    assert pt_form_card("Heel raise", "3 x 8, 90 s rest")["rest_secs"] == pt_form_card("Heel raise", "3 x 8, rest 90 s")["rest_secs"] == 90


def test_other_planks_and_wall_sits_stay_timed(day):
    """The library gives every exercise the same rep dose, so its planks go by name."""
    assert "x 10-12" in api.how_to("Plank")["dose"]
    assert api.how_to("Plank")["hold"] and api.how_to("Wall Sit")["hold"] and api.how_to("Wall Sits (45s)")["hold"]


def test_a_pt_plank_takes_a_core_slot(day):
    strength_day(day, "legs")
    before = api.todays_workout()
    pt_card("Side plank with leg lifts", "2 x 12 each side")
    after = api.todays_workout()
    assert len(extras(after, "core")) == len(extras(before, "core")) - 1
    assert after["strength"][:3] == engine.BASE_CORE + ["Side plank with leg lifts"]


def test_an_easy_week_drops_a_lift_before_core(day):
    d = strength_day(day, "legs", BLOCK + datetime.timedelta(days=21))
    assert planner.day_plan(d, SNOW)["phase"] == "Easy week"
    w = api.todays_workout()
    assert len(extras(w, "core")) == 2 and len(extras(w, "legs")) == 1


def test_the_routine_counts_on_days_without_a_workout(day):
    library.save_settings({"pt_exercises": PT})
    names = engine.DAILY_WARMUP
    log("2026-10-31", {"warmup": names, "warmup_done": names[:2]})                           # a workout, two ticked
    history.save_draft(history_db(), [], {names[0]: True, "TA activation": True}, "2026-11-01")     # a rest day, only the routine
    history.save_draft(history_db(), [], {names[0]: False}, "2026-10-30")                    # opened, nothing ticked
    got, counted = insights.routine_summary(history_db(), "2026-10-20", "2026-11-02")
    by = {r["name"]: (r["done"], r["of"]) for r in got}
    assert counted == 2
    assert by[names[0]] == (2, 2) and by[names[1]] == (1, 2) and by[names[3]] == (0, 2)
    assert by["TA activation"] == (1, 1)             # only counts from the first day it was there


def test_the_coach_is_told_about_the_routine_and_the_pt_exercises(day):
    library.save_settings({"pt_exercises": PT})
    history.save_draft(history_db(), [], {"Core Canister Breathing (Leaky Can)": True}, "2026-11-01")
    text = coach.training_data()
    assert '"name": "Core Canister Breathing (Leaky Can)", "done": 1, "of": 1' in text
    assert '"name": "Pelvic floor drops", "dose": "3 x 8", "days": "every day", "part_of": "strength"' in text


# --- The streak ----------------------------------------------------------------------------------------------------

def three_days(day):
    for i in range(3):
        log(MONDAY + datetime.timedelta(days=i))


def test_resting_when_told_to_keeps_the_streak(day):
    three_days(day)
    checkin(1, 8, "2026-11-05")
    day("2026-11-06")
    assert api.streak() == 3
    log("2026-11-06")
    assert api.streak() == 4


def test_skipping_a_normal_day_still_breaks_it(day):
    three_days(day)
    checkin(1, 2, "2026-11-05")
    day("2026-11-06")
    assert api.streak() == 0


def test_an_old_bad_score_does_not_keep_the_streak_forever(day):
    three_days(day)
    checkin(8, 1, "2026-11-05")
    day("2026-11-09")
    assert api.streak() == 3
    day("2026-11-12")
    assert api.streak() == 0


# --- PT first: a few weeks where the PT work leads -------------------------------------------------------------------

PT_SETS = [{"name": "Made-up hip lift", "dose": "2 x 10", "cues": [], "days": [], "section": "strength", "sets": 2},
           {"name": "Made-up weekday reach", "dose": "2 x 5", "cues": [], "days": [0, 1, 2, 3, 4], "section": "strength", "sets": 2}]


def pt_first(client, until="2026-12-01", app="Another app", **more):
    r = client.put("/api/settings", json={"pt_focus": {"enabled": True, "until": until, "app": app}, **more})
    assert r.status_code == 200, r.text
    fresh()
    return r.json()["pt_focus"]


def finish(client, **ticks):
    checks = {{"walk": api.WALK_TICK, "app": api.PT_APP_TICK}[k]: v for k, v in ticks.items()}
    r = client.post("/api/complete", json={"rpe": 4, "pelvic_floor": 1, "kidney": 1, "checks": checks})
    assert r.status_code == 200, r.text
    return history.get_history(history_db(), 1)[0]["workout"]


def test_pt_first_is_a_walk_then_the_other_program_then_the_pts_exercises(day, client):
    checkin(1, 1)
    before = client.get("/api/plan").json()
    assert before["pt_first"] is None and len(before["strength"]) > 3
    pt_first(client, pt_exercises=PT_SETS)
    plan = client.get("/api/plan").json()
    assert plan["pt_first"] == {"until": "2026-12-01", "app": "Another app", "easy": None}
    assert [e["name"] for e in plan["strength"]] == ["Made-up hip lift", "Made-up weekday reach"]
    assert plan["cardio"]["type"] == "walk" and plan["cardio"]["minutes"] == 20
    assert [e["name"] for e in plan["warmup"]][:4] == engine.DAILY_WARMUP
    assert plan["day"]["label"] == "PT first"


def test_pt_first_days_end_with_the_vibration_board_and_then_the_inversion_table(day, client):
    gear = ["vibration plate", "inversion table"]
    before = [e["name"] for e in client.get("/api/plan").json()["warmup"]]
    pt_first(client, equipment=gear)
    for i in range(6):
        d = day(MONDAY + datetime.timedelta(days=i))
        checkin(1, 1)
        plan = client.get("/api/plan").json()
        names = [c["name"] for c in plan["cooldown"]["cards"]]
        assert names[-2:] == ["Vibration board leg release", "Inversion table decompression"] and len(names) > 4, d
        assert "ends with the vibration board, then the inversion table" in plan["cooldown"]["note"]
        assert plan["cooldown"]["title"] == "Cool-down"
        assert [e["name"] for e in plan["warmup"]] == before      # the daily non-negotiables are those of a strength day
    client.put("/api/settings", json={"equipment": ["vibration plate"]})
    names = [c["name"] for c in client.get("/api/plan").json()["cooldown"]["cards"]]
    assert names[-1] == "Vibration board leg release" and "Inversion table decompression" not in names
    client.put("/api/settings", json={"equipment": []})
    assert not [c for c in client.get("/api/plan").json()["cooldown"]["cards"] if c["category"] == "recovery tool"]


def test_pt_first_is_seven_days_a_week(day, client):
    pt_first(client, pt_exercises=PT_SETS)
    week = client.get("/api/week").json()
    assert [d["label"] for d in week["days"]] == ["PT first"] * 6 + ["PT first, easy day"]
    assert [d["cardio_text"] for d in week["days"]] == ["20 min walk"] * 6 + ["15 min easy walk"]
    both = ["Made-up hip lift", "Made-up weekday reach"]
    assert [d["strength"] for d in week["days"]] == [both] * 5 + [both[:1]] * 2      # the days your PT set still count
    assert week["pt_focus"]["until"] == "2026-12-01"
    assert "cool-down" in week["days"][1]["mind"]


def test_unlocked_machines_do_not_replace_the_walk(day, client, monkeypatch):
    pt_first(client)
    st = {k: {"ok": True, "minutes": 15, "name": k, "why": ""} for k in ("bike", "row")}
    monkeypatch.setitem(planner._ctx, "machines", lambda: st)
    for i in range(6):
        assert planner.day_plan(MONDAY + datetime.timedelta(days=i), SNOW)["cardio_type"] == "walk"


def test_the_usual_plan_comes_back_after_the_last_day(day, client):
    usual = planner.day_plan(datetime.date(2026, 11, 13), SNOW)
    pt_first(client, until="2026-11-12")
    assert planner.day_plan(datetime.date(2026, 11, 12), SNOW).get("pt_first")
    day("2026-11-13")
    assert planner.day_plan(datetime.date(2026, 11, 13), SNOW) == usual
    assert client.get("/api/settings").json()["pt_focus"]["enabled"] is False


def test_days_done_as_pt_first_are_not_moved_up_as_skipped_lifts(day, client):
    pt_first(client, until="2026-11-04")
    day("2026-11-05")
    assert planner.replan_map(SNOW) == {}


def gentle_pt_day(plan, easy):
    """A short easy walk, the other program and the PT's exercises, without the app's own picks or its harder work."""
    assert plan["pt_first"]["easy"] == easy and plan["pt_first"]["app"] == "Another app"
    assert (plan["cardio"]["type"], plan["cardio"]["minutes"]) == ("recovery", 15)
    assert plan["cardio"]["text"].startswith("15 min: Light walking")
    assert plan["strength"][0]["name"] == "Made-up hip lift" and all(e["pt"] for e in plan["strength"])
    assert [e["name"] for e in plan["warmup"]] == engine.DAILY_WARMUP
    assert [c["name"] for c in plan["cooldown"]["cards"]][-2:] == ["Vibration board leg release", "Inversion table decompression"]
    assert "ends with the vibration board, then the inversion table" in plan["cooldown"]["note"]


@pytest.mark.parametrize("one, two", [(6, 1), (1, 8)])
def test_high_scores_shorten_the_walk_and_keep_the_pt(day, client, one, two):
    pt_first(client, pt_exercises=PT_SETS)
    checkin(one, two)
    gentle_pt_day(client.get("/api/plan").json(), "scores")
    w = finish(client, walk=True, app=True)
    assert w["day_type"] == "Recovery" and w["pt_app_done"] is True


def test_the_rest_day_and_a_coachs_recovery_day_have_pt_too(day, client):
    pt_first(client, pt_exercises=PT_SETS)
    planner.save_changes([{"date": "2026-11-03", "focus": "recovery"}, {"date": "2026-11-04", "focus": "rest"}])
    for d in ("2026-11-03", "2026-11-04", "2026-11-08"):       # the coach's two, then the usual Sunday rest
        day(d)
        checkin(1, 1)
        gentle_pt_day(client.get("/api/plan").json(), "planned")
        assert api._today_in_words(api.todays_workout(), False) == "PT first: 15 min easy walk, then your PT work"


def test_a_skipped_rest_day_of_pt_shows_as_missed(day, client):
    pt_first(client)
    day("2026-11-09")
    assert client.get("/api/week?offset=-1").json()["days"][6]["status"] == "missed"


def test_lifts_the_coach_adds_to_a_day_come_after_the_pt_work(day, client):
    pt_first(client, pt_exercises=PT_SETS)
    planner.save_changes([{"date": "2026-11-05", "focus": "strength"}, {"date": "2026-11-06", "focus": "cardio", "type": "walk", "minutes": 30}])
    day("2026-11-05")
    checkin(1, 1)
    plan = client.get("/api/plan").json()
    names = [e["name"] for e in plan["strength"]]
    assert plan["pt_first"] and names[:2] == ["Made-up hip lift", "Made-up weekday reach"] and len(names) > 4
    assert plan["cardio"]["type"] == "walk" and plan["day"]["label"] == "PT first, then strength"
    checkin(1, 9)                                             # a bad morning still takes the lifts out
    gentle_pt_day(client.get("/api/plan").json(), "scores")
    day("2026-11-06")
    checkin(1, 1)
    plan = client.get("/api/plan").json()
    assert plan["pt_first"] and plan["cardio"]["minutes"] == 30


def test_pt_first_wins_over_a_four_week_plan(day, client):
    planner.save_block({"start": "2026-11-02", "goal": "", "created": "2026-11-02",
                        "weeks": [{"phase": "Base", "focus": "", "start": str(MONDAY + datetime.timedelta(days=7 * i))} for i in range(4)],
                        "days": {"2026-11-03": {"focus": "strength", "theme": "legs"}, "2026-11-04": {"focus": "rest"}}})
    pt_first(client)
    assert planner.day_plan(datetime.date(2026, 11, 3), SNOW).get("pt_first")
    rest = planner.day_plan(datetime.date(2026, 11, 4), SNOW)
    assert rest["focus"] == "rest" and rest["pt_first"]        # the plan's rest day keeps the walk easy; PT stays


def test_what_was_ticked_is_what_gets_logged(day, client):
    pt_first(client, pt_exercises=PT_SETS)
    w = finish(client, walk=True, app=True)
    assert (w["cardio_type"], w["cardio_minutes"], w["pt_app"], w["pt_app_done"]) == ("walk", 20, "Another app", True)
    assert w["day_type"] == "PT first"
    done = client.get("/api/plan").json()["done"]["1"]
    assert (done["minutes"], done["pt_app"]) == (20, "Another app")
    report = api.insights.pt_report(history_db(), 30, MONDAY, SNOW, [], api.is_hold)
    assert (report["pt_app_sessions"], report["pt_app"]) == (1, "Another app")


def test_a_walk_left_unticked_is_not_logged(day, client):
    pt_first(client)
    w = finish(client, app=False)
    assert w["cardio_minutes"] is None and w["cardio_type"] is None and w["pt_app_done"] is False
    assert w["day_type"] == "PT first"
    assert history.last_cardio(history_db(), "walk", str(MONDAY), 28) is None
    assert client.get("/api/plan").json()["done"]["1"]["pt_app"] is None


def test_the_usual_day_logs_its_cardio_without_a_tick(day, client):
    assert finish(client)["cardio_minutes"] == 20


def test_pt_first_without_another_program(day, client):
    pt_first(client, app="  ")
    assert client.get("/api/plan").json()["pt_first"]["app"] == ""
    assert finish(client, walk=True, app=True)["pt_app_done"] is False


@pytest.mark.parametrize("until", ["", "2026-11-01", "2027-03-01", "soon", None])
def test_the_last_day_has_to_make_sense(day, client, until):
    r = client.put("/api/settings", json={"pt_focus": {"enabled": True, "until": until}})
    assert r.status_code == 400 and planner.pt_focus(MONDAY) is None


def test_turning_it_off_goes_back_right_away_and_keeps_the_name(day, client):
    pt_first(client)
    day("2026-11-10")
    saved = pt_first(client, until="2026-11-20")
    assert library.load_settings()["pt_focus"]["start"] == "2026-11-02" and saved["until"] == "2026-11-20"
    r = client.put("/api/settings", json={"pt_focus": {"enabled": False}}).json()["pt_focus"]
    assert (r["enabled"], r["app"], r["until"]) == (False, "Another app", "2026-12-10")
    assert client.get("/api/plan").json()["pt_first"] is None


def test_lifts_start_lighter_after_weeks_of_pt_first(day):
    focus = {"start": "2026-11-02", "until": "2026-12-01"}
    lift = [{"weight": 50, "reps": 12}, {"weight": 50, "reps": 12}]
    args = dict(equipment="barbell", weights=progression.owned_weights())
    up = progression.suggest("2026-10-30", lift, "Build", 5, 1, 1, dose="3 x 8-12", **args)
    assert up["weight"] > 50
    back = progression.after_pt_focus(up, "2026-10-30", lift, focus, datetime.date(2026, 12, 3), **args)
    assert back["weight"] < 50 and back["reps"] == 12 and "First time in 5 weeks" in back["note"]
    hold = progression.suggest_hold("2026-10-30", [{"weight": None, "reps": 45}], "Build", 5, 1, 1)
    held = progression.after_pt_focus(hold, "2026-10-30", [{"weight": None, "reps": 45}], focus, datetime.date(2026, 12, 3))
    assert hold["secs"] == 50 and held["secs"] == 45
    # not during it, not once it has been done again, not after a few days of PT first, and not without one
    for date, f, today in (("2026-10-30", focus, "2026-11-28"), ("2026-12-03", focus, "2026-12-30"),
                           ("2026-10-30", {"start": "2026-11-02", "until": "2026-11-06"}, "2026-11-09"), ("2026-10-30", None, "2026-12-03")):
        assert progression.after_pt_focus(up, date, lift, f, datetime.date.fromisoformat(today), **args) == up


def test_the_coach_is_told_that_pt_comes_first(day, client):
    assert "PT FIRST" not in api.planedit.week_context(MONDAY, SNOW)
    pt_first(client)
    text = api.planedit.week_context(MONDAY, SNOW)
    assert "PT FIRST until 2026-12-01" in text and "(Another app)" in text and "Mon 2026-11-02: PT first" in text
    assert "PT has no days off" in text and "Sun 2026-11-08: PT first, easy day" in text
