"""Add-on web server: the phone-first UI in static/ and the JSON API behind it, plus the
/workout endpoints Claude Terminal uses.

The UI is served through Home Assistant ingress under a per-install path prefix, so the
page only ever uses relative URLs (e.g. fetch("api/plan")).

Who may call what is decided in access.py, before any route here runs.
"""
import base64
import binascii
import datetime
import os
import random
import re
import sqlite3
import threading
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import access
import chatlog
import coach
import garmin_sync
import ha
import history
import insights
import library
import media
import meditation
import mindbody
import ninjas_sync
import peloton
import planedit
import planner
import progression
import readiness
import safety
import tts
import wellness
from db import DB_PATH, get_last_log
import engine as engine_mod
from engine import WorkoutEngine
from exercises import GUIDES

HERE = os.path.dirname(os.path.abspath(__file__))
VERSION = "0.21.1"

app = FastAPI(title="AI Workout Tracker")
app.add_middleware(access.Gate)     # the only middleware, so it sees every request before anything else
app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")
engine = WorkoutEngine()

# --- Exercise library (kept in memory; refreshed so background API Ninjas additions show up) ----

_library = {"loaded_at": 0.0, "entries": [], "by_name": {}}
_library_lock = threading.Lock()


def get_library():
    with _library_lock:
        if time.time() - _library["loaded_at"] > 600:
            entries = library.get_library(DB_PATH)
            _library.update(loaded_at=time.time(), entries=entries, by_name={e["name"]: e for e in entries})
    return _library


def library_card(e, why=None):
    similar = (e["image_match"] or "").startswith("similar")
    dose, sets = library.dose_for(e)
    return {
        "name": e["name"], "dose": dose, "sets": sets, "why": why,
        "images": e["images"], "image_note": f"Picture shows a similar movement ({e['image_match'][9:]})." if similar else None,
        "steps": e["instructions"], "tips": e["tips"], "safe": e["safe"],
        "warning": None if e["safe"] else
        "Filtered out of your plans: " + "; ".join(library.FLAG_REASONS.get(f, f) for f in e["constraint_tags"]) + ".",
        "muscles": e["muscles"], "equipment": e["equipment"], "level": e["level"],
        "sources": [library.SOURCE_NAMES.get(s, s) for s in e["sources"]],
        "weighted": e["equipment"] not in WEIGHTLESS_EQUIPMENT and not is_hold(dose, e["name"]),
        "hold": is_hold(dose, e["name"]), "hold_secs": hold_secs(dose, e["name"]),
        "rest_secs": rest_secs(dose, is_hold(dose, e["name"])), "each_side": each_side(dose, e["name"], e.get("single_arm")),
    }


_EACH = re.compile(r"each (side|leg|arm)|per side", re.I)
_ONE_SIDED = re.compile(r"single|one[- ]?(arm|leg)|side|lunge|split|pigeon|figure[- ]?four|lizard|quad|hamstring|calf|"
                        r"hip flexor|piriformis|it band|clamshell|unilateral|alternating", re.I)


_CLEARLY_ONE_SIDED = re.compile(r"side plank|single[- ]leg|one[- ]leg|single[- ]arm|one[- ]arm|pigeon|figure[- ]?four", re.I)


def each_side(dose, name, single=False):
    """Done one side at a time (left, then right)? '...each side if one-sided' only counts for one-sided moves."""
    if not _EACH.search(dose or ""):
        return bool(_CLEARLY_ONE_SIDED.search(name or ""))
    return "if one-sided" not in (dose or "") or bool(single) or bool(_ONE_SIDED.search(name or ""))


_HOLD = re.compile(r"\bhold\b|\b\d+(?:-\d+)?\s*(?:s|sec|secs|seconds|min|mins)\b", re.I)


def is_hold(dose, name):
    """Timed holds (wall sits, planks, stretches): tracked as check marks, one per hold, not reps. The library gives
    every exercise the same rep dose, so there a plank is always a hold. A PT's own dose goes through pt_timing()."""
    return bool(_HOLD.search(f"{dose or ''} {name}")) or any(w in name.lower() for w in ("plank", "wall sit"))


_SECS = re.compile(r"(\d+)(?:\s*-\s*\d+)?\s*(s|sec|secs|seconds|min|mins)\b", re.I)
_REST = re.compile(r"(\d+)\s*(?:s|sec|seconds)\s*rest|\brest\s*(?:for\s+)?(\d+)\s*(?:s|sec|seconds)\b", re.I)


def hold_secs(dose, name=""):
    """Starting length of one hold, from the dose text ("3 x 45 s" -> 45, "2 x 20-30 s hold" -> 20, "3 min" -> 180)."""
    m = _SECS.search(dose or "") or _SECS.search(name or "")
    if not m:
        return 30
    n = int(m.group(1))
    return n * 60 if m.group(2).lower().startswith("min") else n


def rest_secs(dose, hold=False):
    m = _REST.search(dose or "")
    return int(m.group(1) or m.group(2)) if m else (45 if hold else 60)


_TIME = r"\d+(?:\s*[-–]\s*\d+)?\s*(?:s|secs?|seconds?|mins?|minutes?)\b"
_REST_PART = re.compile(rf"{_TIME}\s*(?:of\s+)?rest\b|\brest\s*(?:for\s+)?{_TIME}", re.I)
# The reps in a dose: "2 x 10", "10 reps", "10 each side". The number in "3 x 30 s", 3 x 30" or "3 x 30 hold" is seconds.
_REPS = re.compile(r"""\d+\s*[x×]\s*(\d+)(?:\s*[-–]\s*\d+)?
                       (?!\d|\s*[-–]\s*\d|\s*["″”'’]|\s*(?:s|secs?|seconds?|mins?|minutes?)\b|\s*holds?\b(?!\s*(?:for\s+)?\d))
                       |(\d+)\s*(?:reps?|(?:each|per)\s+(?:side|leg|arm))\b""", re.I | re.X)
TIMED_REP_SECS, MAX_TIMED_REPS = 15, 10


def pt_timing(dose, name, sets):
    """(timed holds?, seconds, how many sets or holds) for a dose from the user's PT, where the numbers mean what they say.

    Reps are counted, whatever the name and even with a short hold in each: "2 x 12" on a side plank with leg lifts, or
    "3 x 8, 5 s hold". A few long holds get a timer each: "1 x 4, 30 s hold" is four of them. Rest is never a hold."""
    text = _REST_PART.sub("", dose or "")
    secs, reps = hold_secs(text, name), _REPS.search(text)
    if not reps:
        return is_hold(text, name), secs, sets
    each = sets * int(reps.group(1) or reps.group(2))
    if _SECS.search(text) and secs >= TIMED_REP_SECS and each <= MAX_TIMED_REPS:
        return True, secs, each
    return False, secs, sets


# Equipment where you don't track pounds: bodyweight, bands (tension, not lbs), rings, sliders, and so on
WEIGHTLESS_EQUIPMENT = {"bodyweight", "bands", "stability ball", "foam roller", "pull-up bar", "suspension trainer",
                        "sliders", "rings", "cardio machine"}


PT_SECTIONS = ("warmup", "strength")


def pt_exercises():
    """Exercises the user's PT gave them, added in Settings: [{name, dose, cues, days (0=Mon; empty = every day), section, sets}]."""
    return library.load_settings().get("pt_exercises") or []


def pt_for_day(d):
    return [p for p in pt_exercises() if not p.get("days") or d.weekday() in p["days"]]


# Core work, recognised by its name
_CORE_WORK = re.compile(r"\bcore\b|\bt[v]?as?\b|transvers|pelvic|kegel|dead ?bug|bird[- ]?dog|pallof|heel slide|"
                        r"\bbridges?\b|\bplanks?\b|\babs?\b|abdom|brac(?:e|ing)\b|leaky|canister", re.I)


def pt_core(d, resting=()):
    """Core exercises from the PT that go with strength on this date."""
    return [p for p in pt_for_day(d) if p.get("section") == "strength" and p["name"] not in resting
            and _CORE_WORK.search(p["name"])]


_PLANK = re.compile(r"\bplank|side bridge", re.I)


def is_core(name):
    """Core control moves, which keep to their dose instead of adding reps every time."""
    return name in engine_mod.BASE_CORE or bool(engine_mod.core_family(name) or _PLANK.search(name))


def core_step(name):
    """(the harder step the user chose for a core move, 0 = just the dose; the day it began)"""
    s = (library.load_settings().get("core_steps") or {}).get(name) or {}
    return int(s.get("step") or 0), s.get("since")


def _save_core_step(name, step):
    steps = library.load_settings().get("core_steps") or {}
    library.save_settings({"core_steps": {**steps, name: {"step": step, "since": history.local_today()}}})


def how_to(name, why=None):
    """Dose, pictures and steps for an exercise in today's plan."""
    pt = next((p for p in pt_exercises() if p["name"] == name), None)
    guide = {"dose": pt["dose"] or "As your PT showed you", "cues": pt.get("cues") or [], "sets": pt.get("sets") or 3} if pt \
        else GUIDES.get(name)
    if guide:
        dose, sets = guide["dose"], guide.get("sets", 3)
        hold, secs, count = pt_timing(dose, name, sets) if pt else (is_hold(dose, name), hold_secs(dose, name), sets)
        return {"name": name, "dose": dose, "sets": count, "why": why, "timed_reps": count != sets,
                "images": guide.get("images", []), "image_note": guide.get("image_note"),
                "steps": guide["cues"], "tips": [], "safe": True, "warning": None, "weighted": False,
                "hold": hold, "hold_secs": secs, "rest_secs": rest_secs(dose, hold),
                "each_side": each_side(dose, name), "pt": bool(pt)}
    entry = get_library()["by_name"].get(name)
    if entry:
        return library_card(entry, why)
    return {"name": name, "dose": None, "sets": 3, "why": why, "images": [], "image_note": None,
            "steps": [], "tips": [], "safe": True, "warning": None}


SPORT_OPTIONS = [("skiing", "Skiing"), ("snowboarding", "Snowboarding"), ("triathlon", "Triathlon")]


def _season(today):
    """Snow-season phase for a snow sport you have ticked; None otherwise."""
    if not ({"skiing", "snowboarding"} & set(selected_sports())):
        return None
    return planner.season_info(today)


def selected_sports():
    chosen = library.load_settings().get("sports")
    return chosen if chosen is not None else ["skiing", "snowboarding", "triathlon"]


def current_log(date_iso=None):
    """The last logged workout's numbers, with the newest scores: that day's own check-in if there is one, otherwise
    whichever is the more recent day, the last workout or the last check-in. `scored_on` says which day that was.
    For the days ahead (the Week tab) it is the last workout, as before: this morning's check-in is about today."""
    today = history.local_today()
    day = date_iso or today
    last = dict(get_last_log(day))
    last["scored_on"] = last["date"]
    ck = history.latest_checkin(DB_PATH, day) if day <= today else None
    if ck and (ck["date"] == day or ck["date"] > (last["date"] or "")):
        last.update(kidney_flank_pain=ck["kidney"], pelvic_floor_tightness=ck["pelvic_floor"], scored_on=ck["date"])
    return last


# --- "Bothered me": an exercise sits out for a while, then comes back with a reminder to go lighter ----------------

PAUSE_DAYS = 14
BACK_NOTE_DAYS = 14


def paused(date_iso=None):
    """{name: {"since", "until"}} for exercises sitting out on this date."""
    d = date_iso or history.local_today()
    return {n: p for n, p in (library.load_settings().get("paused") or {}).items() if p["until"] >= d}


def recently_back(date_iso=None):
    """Exercises whose pause ended in the last two weeks: {name: since}."""
    d = datetime.date.fromisoformat(date_iso or history.local_today())
    out = {}
    for n, p in (library.load_settings().get("paused") or {}).items():
        until = datetime.date.fromisoformat(p["until"])
        if until < d <= until + datetime.timedelta(days=BACK_NOTE_DAYS):
            out[n] = p["since"]
    return out


def _drop_paused(ops):
    """Removes 'add' changes for paused exercises: (kept ops, reasons)."""
    resting = paused()
    lower = {n.lower(): (n, p) for n, p in resting.items()}
    st = readiness.status()
    kept, why = [], []
    for op in ops:
        hit = lower.get(str(op.get("name") or "").strip().lower()) if op.get("op") == "add" else None
        machine = op.get("type") if op.get("op") in ("cardio", "extra_cardio", "day") else None
        if hit:
            why.append(f"{hit[0]} is paused until {datetime.date.fromisoformat(hit[1]['until']):%b %d} because it bothered you.")
        elif machine in st and not st[machine]["ok"]:
            why.append(f"The {st[machine]['name']} isn't unlocked yet: {st[machine]['why']}")
        else:
            kept.append(op)
    return kept, why


def garmin_today(date_iso=None):
    """Garmin-driven lighter day for today, if the switch is on in Settings (it is off by default)."""
    today = history.local_today()
    if (date_iso or today) != today or not library.load_settings().get("garmin_adjust"):
        return {"level": None, "reasons": []}
    return garmin_sync.recovery_signal(today)


def _generate(date_iso):
    """The engine's workout for a date, following that day's place in the weekly plan."""
    goals = selected_sports()
    d = datetime.date.fromisoformat(date_iso)
    day = planner.day_plan(d, goals)
    resting = paused(date_iso)
    entries = [e for e in get_library()["entries"] if e["name"] not in resting]
    gsig = garmin_today(date_iso)
    focus = "recovery" if gsig["level"] == "recovery" and day["focus"] in ("strength", "cardio") else day["focus"]
    w = engine.generate_next_workout(
        current_log(date_iso), today=d, library=entries, equipment=library.selected_equipment(),
        goals=goals, focus=focus, cardio_type=day["cardio_type"], theme=day["theme"],
        season_phase=day.get("season_phase"), machines=readiness.status(), lifts_from=planner.lifts_from(d),
        last_cardio=lambda kind: history.last_cardio(DB_PATH, kind, date_iso, engine_mod.LAYOFF_DAYS),
        pt_core=len(pt_core(d, resting)))
    if day.get("pt_first"):
        # PT first, every day: the walk, the other PT program and the PT's exercises. The app's own picks sit out, unless
        # the coach made this a strength day and the symptoms allow it: then the lifts follow the PT work
        w.update(pt_first=True, pt_app=planner.pt_focus(d).get("app") or "")
        if day["focus"] != "strength" or w.get("cardio_type") == "recovery":
            w.update(strength=[], accessories=[])
        if w.get("cardio_type") == "recovery":
            w["cardio"] = f"{w['cardio_minutes']} min: Light walking, at a pace where you can talk in full sentences."
    if gsig["level"] == "lighter" and w.get("cardio_type") != "recovery":
        # Garmin says go lighter: one fewer extra and about a quarter less cardio
        engine_mod.drop_an_extra(w)
        if w.get("cardio_minutes"):
            w = planedit.apply(w, [{"op": "cardio", "type": w["cardio_type"],
                                    "minutes": max(10, int(w["cardio_minutes"] * 0.75 / 5) * 5),
                                    "why": "lighter day from your Garmin data"}])
    # Your PT's exercises for this weekday: daily ones join the non-negotiables, the rest go with strength, right after
    # the two base core moves so they come before the lifts
    at = 0 if day.get("pt_first") else sum(1 for n in w["strength"] if n in engine_mod.BASE_CORE) or len(w["strength"])
    for p in pt_for_day(d):
        if p.get("section") == "strength":
            if p["name"] not in w["strength"]:
                w["strength"] = w["strength"][:at] + [p["name"]] + w["strength"][at:]
                at += 1
        elif p["name"] not in w["warmup"]:
            w["warmup"] = w["warmup"] + [p["name"]]
    if resting:   # the fixed exercises (wall sits and so on) sit out too
        w["strength"] = [n for n in w["strength"] if n not in resting]
        w["accessories"] = [a for a in w.get("accessories", []) if a["name"] not in resting]
    if day["phase"] == "Easy week" and day["focus"] == "strength":
        engine_mod.drop_an_extra(w)
    if day.get("cardio_minutes") and w.get("cardio_type") != "recovery":
        # minutes the coach put in the week: never more than 10 above what progression allows
        minutes = min(int(day["cardio_minutes"]), (w.get("cardio_minutes") or 0) + 10)
        w = planedit.apply(w, [{"op": "cardio", "type": w["cardio_type"], "minutes": minutes, "why": "weekly plan"}])
    return w


def workout_on(date_iso):
    """A date's workout with the changes approved for it. On a recovery day only the gentle ones still apply."""
    w = _generate(date_iso)
    changes = planedit.overrides_for(date_iso)
    if w.get("cardio_type") == "recovery":
        changes = planedit.fits_recovery(changes, get_library()["by_name"])
    return planedit.apply(w, changes)


def todays_workout():
    return workout_on(history.local_today())


# --- Draft rows: the page uses {exercise, set, weight, reps, done}; 0.2.x drafts used table headers ---

def _page_row(r):
    if "exercise" in r:
        return r
    return {"exercise": r.get("Exercise"), "set": r.get("Set"), "weight": r.get("Weight (lbs)"),
            "reps": r.get("Reps"), "done": bool(r.get("Done"))}


def _history_row(r):
    return {"Exercise": r.get("exercise"), "Set": r.get("set"), "Weight (lbs)": r.get("weight"),
            "Reps": r.get("reps"), "Done": bool(r.get("done"))}


# --- Pages and API ---------------------------------------------------------------------------------

@app.get("/")
def index():
    return FileResponse(os.path.join(HERE, "static", "index.html"), headers={"Cache-Control": "no-cache"})


def with_progress(card, last, phase):
    """Adds last time's sets and a suggested weight and reps to an exercise card."""
    back = recently_back()
    if card["name"] in back:
        card["bothered"] = (f"This bothered you on {datetime.date.fromisoformat(back[card['name']]):%b %d} and sat out for a while. "
                            "Go lighter today, and tap 'Bothered me' again if it still does.")
    date, sets = history.last_session(DB_PATH, card["name"])
    suggest = progression.suggest_hold if card.get("hold") else progression.suggest
    if card.get("pt"):
        card["progress"] = progression.pt_dose(date, sets, card.get("dose"), bothered=card["name"] in back,
                                               hold_secs=card["hold_secs"] if card.get("hold") else None)
    elif is_core(card["name"]):
        ladder = progression.core_ladder(card.get("hold"))
        step, since = core_step(card["name"])
        taken = ladder[:step]
        card["sets"] += sum(s.get("sets", 0) for s in taken)
        card["progress"], offer = progression.suggest_core(
            history.recent_sessions(DB_PATH, card["name"], progression.CORE_SESSIONS), card.get("dose"), card["sets"],
            len(taken), since, phase, last.get("rpe"), last.get("kidney_flank_pain"), last.get("pelvic_floor_tightness"),
            hold=bool(card.get("hold")), secs=card.get("hold_secs") or 30, bothered=card["name"] in back)
        card["core"] = {"step": len(taken), "how": [s["how"] for s in taken if s.get("how")], "offer": offer}
    else:
        card["progress"] = suggest(date, sets, phase, last.get("rpe"), last.get("kidney_flank_pain"),
                                   last.get("pelvic_floor_tightness"), equipment=card.get("equipment"),
                                   dose=card.get("dose"), bothered=card["name"] in back)
        card["progress"] = progression.after_pt_focus(
            card["progress"], date, sets, library.load_settings().get("pt_focus"),
            datetime.date.fromisoformat(history.local_today()), card.get("equipment"))
    if card["progress"]:
        card["progress"]["sets"] = sets                   # last time's sets, for "Same as last time"
    if card.get("hold") and card["progress"]:
        card["hold_secs"] = card["progress"]["secs"]      # today's target, a little longer than last time
    return card


def _cooldown_for(w, last, today):
    """Today's cool-down cards and the day type they follow (used by the plan and the guided cool-down)."""
    kidney, pf = last.get("kidney_flank_pain"), last.get("pelvic_floor_tightness")
    day_focus = planner.day_plan(datetime.date.fromisoformat(today), selected_sports())["focus"]
    if w.get("cardio_type") == "recovery":
        day_focus = "recovery"                     # a high symptom score 1 turns any day into recovery
    elif w.get("pt_first"):
        day_focus = "strength"                     # PT exercises come last, so it winds down like a strength day
    cards = mindbody.cooldown(kidney, pf, focus=day_focus, day=today, equipment=library.selected_equipment(),
                              all_tools=bool(w.get("pt_first")))
    return day_focus, cards


def _day_line(today):
    d = datetime.date.fromisoformat(today)
    day = planner.day_plan(d, selected_sports())
    found = planner.block_week(d) if planner.block(d) else None
    return {"focus": day["focus"], "label": day.get("theme_label") if day["focus"] == "strength" and not day.get("pt_first") else planner.label(day),
            "block_week": found[0] + 1 if found else None}


@app.get("/api/plan")
def plan():
    today = history.local_today()
    w = todays_workout()
    why = {a["name"]: a["why"] for a in w.get("accessories", [])}
    draft = history.load_draft(DB_PATH, today) or {}
    last = current_log(today)
    kidney, pf = last.get("kidney_flank_pain"), last.get("pelvic_floor_tightness")
    phase = planner.phase(datetime.date.fromisoformat(today))
    equipment = library.selected_equipment()
    day_focus, cool_cards = _cooldown_for(w, last, today)
    warmup_cards = [how_to(n) for n in w["warmup"]]
    # Vibration board primer on strength days (fine at any symptom level, short and lowest setting)
    if day_focus == "strength":
        warmup_cards += mindbody.tool_cards(equipment, "warmup")
    for c in warmup_cards:   # timed openers (2 min breathing, vibration board) get a timer on their card
        if "hold" not in c:
            c["hold"], c["hold_secs"] = is_hold(c.get("dose"), c["name"]), hold_secs(c.get("dose"), c["name"])
    season = _season(datetime.date.fromisoformat(today))
    if season and season["phase"] in ("Taper", "Opening day"):
        phase = "Easy week"          # opening week: hold loads, one set fewer
    gsig = garmin_today(today)
    if gsig["level"]:
        phase = "Easy week"          # Garmin says go lighter: hold loads, one set fewer
    return {
        "garmin": gsig,
        "season": season,
        "at_pt": _pt_here["inside"],
        "questions": wellness.questions(DB_PATH)["open"],
        "water": {k: v for k, v in wellness.water_status(DB_PATH, datetime.date.fromisoformat(today)).items()
                  if k in ("goal", "total", "pct")},
        "bio": {k: v for k, v in insights.bio_status(DB_PATH, datetime.date.fromisoformat(today)).items()
                if k in ("due", "last", "next", "enabled")},
        # a ski readiness check every two weeks until opening day
        "ski_due": bool(season and season.get("days", 0) > 0 and insights.ski_status(DB_PATH, datetime.date.fromisoformat(today))["due"]),
        "phase": phase,
        "timer_alerts": timer_alerts(),      # the page hands its timers over, for when the phone locks
        # for the letterhead: what kind of day this is, and which week of a coach's 4-week plan
        "day": _day_line(today),
        # exercises sitting out because they bothered you, shown greyed at the end of the strength list
        "paused": [{"name": n, "until": p["until"]} for n, p in sorted(paused(today).items())],
        "coach_changes": len(planedit.overrides_for(today)),
        "checkin": history.get_checkin(DB_PATH, today),
        "snow_today": history.snow_days(DB_PATH, 5).get(today),
        "garmin_acts": garmin_offers(today),
        "peloton_rides": peloton.offers(today),   # rides the bike sent today, to tick as today's cardio
        "snow_sport": bool({"skiing", "snowboarding"} & set(selected_sports())),
        "last_scores": {"kidney": last.get("kidney_flank_pain"), "pelvic_floor": last.get("pelvic_floor_tightness")},
        "cooldown": {"note": mindbody.cooldown_note(kidney, pf, day_focus, cool_cards), "cards": cool_cards,
                     "title": {"cardio": "Qigong cool-down", "recovery": "Recovery wind-down", "rest": "Recovery wind-down"}.get(day_focus, "Cool-down")},
        "date": today,
        "warmup": warmup_cards,
        "strength": [with_progress(how_to(n, why.get(n)), last, phase) for n in w["strength"]],
        "cardio": {"text": w["cardio"], "minutes": w.get("cardio_minutes"), "note": w.get("cardio_note"),
                   "type": w.get("cardio_type")},
        # a "PT first" day: the page starts with the walk, then the other PT program, then the PT's exercises
        # ("easy" says why the walk is short: this morning's "scores", or a "planned" rest or recovery day)
        "pt_first": {"until": planner.pt_focus(datetime.date.fromisoformat(today))["until"], "app": w["pt_app"],
                     "easy": None if w.get("cardio_type") != "recovery" else "scores" if safety.recovery_needed(kidney, pf) else "planned"}
                    if w.get("pt_first") else None,
        "extra_cardio": w.get("extra_cardio"),
        "session2": planedit.session2_names(today),
        "done": _done_today(today),
        "draft": {"tracker": [_page_row(r) for r in draft.get("tracker", [])], "checks": draft.get("checks", {})},
    }


class Draft(BaseModel):
    date: str
    tracker: list[dict] = []
    checks: dict[str, bool] = {}


def _clean_row(r):
    """One set row as the page sends it, with only real numbers kept (a stored NaN or Infinity would stop the plan
    and History from loading)."""
    r = _page_row(r if isinstance(r, dict) else {})
    return {"exercise": str(r.get("exercise") or "")[:200], "set": history._number(r.get("set"), int),
            "weight": history._number(r.get("weight"), float), "reps": history._number(r.get("reps"), int),
            "done": bool(r.get("done"))}


@app.put("/api/draft")
def save_draft(d: Draft):
    if d.date != history.local_today():
        raise HTTPException(409, "A new day has started; reload the plan.")
    history.save_draft(DB_PATH, [_clean_row(r) for r in d.tracker], d.checks, d.date)
    return {"ok": True}


class Completion(BaseModel):
    rpe: int
    pelvic_floor: int
    kidney: int
    notes: str = ""
    tracker: list[dict] = []
    checks: dict[str, bool] = {}   # daily non-negotiables ticked today
    session: int = 1          # 2 = the second session of the day, logged on its own
    cardio_garmin_ids: list[str] = []   # cardio your watch recorded today, ticked to log instead of the planned minutes
    cardio_peloton_ids: list[str] = []  # rides your Peloton sent today, ticked the same way
    date: str | None = None   # set when the phone saved it offline and sends it later


def _records(log_id, names):
    """Personal records set by a just-saved workout, kept in its History entry."""
    holds = {n for n in names if how_to(n).get("hold")}
    prs = insights.personal_records(DB_PATH, log_id, holds)
    if prs:
        history.update_workout(DB_PATH, log_id, prs=prs)
    return prs


OFFLINE_DAYS = 3     # a workout saved on the phone offline is still accepted this many days later


def _workout_for(day):
    return workout_on(day)


def _garmin_cardio(w, ids, day):
    """Today's cardio as your watch recorded it: the minutes and type of the ticked activities."""
    acts = [a for a in (garmin_sync.get_activity(i) for i in ids)
            if a and a["date"] == day and a["kind"] in garmin_sync.CARDIO_KINDS]
    if not acts:
        return w, []
    minutes = sum(a["minutes"] for a in acts)
    main = max(acts, key=lambda a: a["minutes"])
    hr = [a["avg_hr"] for a in acts if a.get("avg_hr")]
    what = ", ".join(f"{a['minutes']} min {a['label'].lower()}" for a in acts)
    w = dict(w, cardio_minutes=minutes, cardio_type=main["kind"], cardio_planned_minutes=w.get("cardio_minutes"),
             cardio=f"{what} (from Garmin{f', average heart rate {round(sum(hr) / len(hr))}' if hr else ''})",
             cardio_source="garmin", garmin_ids=[a["activity_id"] for a in acts])
    return w, [a["activity_id"] for a in acts]


def _same_rides(garmin_ids, rides):
    """Splits the ticked watch activities into (to count, the same ride the Peloton sent). A watch ride that started
    within a few minutes of a Peloton ride is that ride: it's counted once, with the Peloton's numbers."""
    if not rides:
        return list(garmin_ids), []
    keep, same = [], []
    for i in garmin_ids:
        a = garmin_sync.get_activity(i)
        if a and a["kind"] == "bike" and any(peloton.same_ride(r, a["start"]) for r in rides):
            same.append(i)
        else:
            keep.append(i)
    return keep, same


def _peloton_cardio(w, rides):
    """Today's cardio as the Peloton recorded it: the ticked rides' minutes, with their power and cadence."""
    if not rides:
        return w, []
    ids = [r["ride_id"] for r in rides]
    minutes = sum(r["minutes"] for r in rides)
    text = "; ".join(peloton.describe(r) for r in rides)
    out = dict(w)
    if out.get("cardio_source") == "garmin":     # watch cardio ticked too: both count, the longer part names the type
        watch = out.get("cardio_minutes") or 0
        out.update(cardio_minutes=watch + minutes, cardio_type="bike" if minutes >= watch else out.get("cardio_type"),
                   cardio=f"{out.get('cardio')}; {text}", cardio_source="garmin+peloton")
    else:
        out.update(cardio_minutes=minutes, cardio_type="bike", cardio_planned_minutes=out.get("cardio_minutes"),
                   cardio=text, cardio_source="peloton")
    out["peloton_ids"] = ids
    out["peloton_rides"] = [{k: r[k] for k in ("ride_id", "start", "minutes", "distance_km", "total_kj", "calories",
                                               "avg_power_w", "max_power_w", "avg_cadence_rpm", "avg_resistance_pct",
                                               "avg_hr", "max_hr")} for r in rides]
    return out, ids


# One workout or snow day is saved at a time: a phone sending its saved workout again while the first send is still
# being saved must get "already logged", not a second copy in History
_log_lock = threading.Lock()


@app.post("/api/complete")
def complete(c: Completion):
    with _log_lock:
        return _complete(c)


# On a "PT first" day the walk and the other PT program have their own tick boxes, kept with the daily routine's ticks
WALK_TICK, PT_APP_TICK = "pt-first:walk", "pt-first:app"


def _complete(c):
    today = history.local_today()
    if c.date and c.date != today:
        oldest = (datetime.date.fromisoformat(today) - datetime.timedelta(days=OFFLINE_DAYS)).isoformat()
        if not (oldest <= c.date < today):
            raise HTTPException(400, "That workout is too old to add from the phone. Add it to History by hand.")
        today = c.date      # the day it was done
    w = _workout_for(today)
    names2 = set(planedit.session2_names(today))
    if str(c.session) in _done_today(today):
        raise HTTPException(409, "Already logged today.")
    if c.session == 2:
        w2 = {"session": 2, "strength": [n for n in w["strength"] if n in names2], "extra_cardio": w.get("extra_cardio"),
              "cardio_type": (w.get("extra_cardio") or {}).get("type"), "cardio_minutes": (w.get("extra_cardio") or {}).get("minutes"),
              "cardio": (f"{w['extra_cardio']['minutes']} min easy {w['extra_cardio']['type']}: {w['extra_cardio']['text']}"
                         if w.get("extra_cardio") else "")}
        rows = [r for r in c.tracker if _page_row(r).get("exercise") in names2]
        log_id = history.complete_workout(DB_PATH, c.rpe, c.pelvic_floor, c.kidney, c.notes, w2,
                                          [_history_row(_page_row(r)) for r in rows], date=today)
        prs = _records(log_id, {_page_row(r).get("exercise") for r in rows})
        _ha_refresh_soon()
        return {"ok": True, "log_id": log_id, "prs": prs}
    # First session: log everything except the second session, and keep the second session's sets in the draft
    first = dict(w, strength=[n for n in w["strength"] if n not in names2])
    first.pop("extra_cardio", None)
    first["accessories"] = [a for a in first.get("accessories", []) if a["name"] not in names2]
    checks = c.checks or (history.load_draft(DB_PATH, today) or {}).get("checks") or {}
    first["warmup_done"] = [n for n in w.get("warmup", []) if checks.get(n)]
    rides = peloton.rides_for(c.cardio_peloton_ids, today)
    garmin_pick, same_ride = _same_rides(c.cardio_garmin_ids, rides)
    first, garmin_ids = _garmin_cardio(first, garmin_pick, today)
    first, ride_ids = _peloton_cardio(first, rides)
    first["day_type"] = insights.day_type(first, today, selected_sports())
    if first.get("pt_first"):
        first["pt_app_done"] = bool(first.get("pt_app") and checks.get(PT_APP_TICK))
        if not checks.get(WALK_TICK) and not first.get("cardio_source"):
            # the walk has its own tick, so one left empty wasn't done: it mustn't count toward the next walk's length
            first.update(cardio="", cardio_type=None, cardio_planned_minutes=first.get("cardio_minutes"), cardio_minutes=None)
    mine = [r for r in c.tracker if _page_row(r).get("exercise") not in names2]
    kept = [r for r in c.tracker if _page_row(r).get("exercise") in names2]
    log_id = history.complete_workout(DB_PATH, c.rpe, c.pelvic_floor, c.kidney, c.notes, first,
                                      [_history_row(_page_row(r)) for r in mine], date=today)
    garmin_sync.mark(garmin_ids + same_ride, "logged", log_id)
    peloton.mark(ride_ids, "logged", log_id)
    if kept:
        history.save_draft(DB_PATH, [_clean_row(r) for r in kept], {}, today)
    prs = _records(log_id, {_page_row(r).get("exercise") for r in mine})
    _ha_refresh_soon()
    return {"ok": True, "log_id": log_id, "prs": prs}


@app.get("/api/history")
def workout_history(limit: int = 60):
    return {"workouts": history.get_history(DB_PATH, limit), "exercises": history.logged_exercises(DB_PATH)}


def bothered_dates(name):
    """Every day you tapped "Bothered me" on an exercise (the log, plus the start of its last pause)."""
    s = library.load_settings()
    dates = {b["date"] for b in (s.get("bothered_log") or []) if b.get("name") == name}
    p = (s.get("paused") or {}).get(name)
    if p and p.get("since"):
        dates.add(p["since"])
    return sorted(dates)


@app.get("/api/progress")
def progress(exercise: str):
    """One exercise over time: weight (or reps, or hold seconds) per day, with the days it bothered you."""
    days = history.exercise_progress(DB_PATH, exercise)
    info = how_to(exercise)
    if info.get("hold"):
        kind = "hold"
    elif any(d["top_weight_lbs"] for d in days):
        kind = "weight"
    else:
        kind = "reps"
    p = paused().get(exercise)
    return {"exercise": exercise, "kind": kind, "days": days, "bothered": bothered_dates(exercise),
            "paused_until": p["until"] if p else None}


@app.get("/api/trends")
def symptom_trends(days: int = 30):
    """The two symptom scores by day with workout effort, and the patterns in them."""
    return insights.trends(DB_PATH, max(7, min(days, 120)), datetime.date.fromisoformat(history.local_today()),
                           selected_sports())


@app.get("/api/biofeedback")
def biofeedback():
    """Biofeedback readings from physio sessions, and whether the next one is due to be logged."""
    return insights.bio_status(DB_PATH, datetime.date.fromisoformat(history.local_today()))


class BioSession(BaseModel):
    date: str
    values: dict[str, float | None] = {}
    notes: str = ""


@app.post("/api/biofeedback")
def save_biofeedback(b: BioSession):
    try:
        d = datetime.date.fromisoformat(b.date)
    except ValueError:
        raise HTTPException(400, "The date must look like 2026-10-19.")
    if d > datetime.date.fromisoformat(history.local_today()):
        raise HTTPException(400, "That date is in the future.")
    if not insights.save_bio(DB_PATH, d.isoformat(), b.values, b.notes, insights.bio_settings()["unit"]):
        raise HTTPException(400, "Enter at least one reading or a note.")
    return biofeedback()


@app.delete("/api/biofeedback/{date}")
def delete_biofeedback(date: str):
    insights.delete_bio(DB_PATH, date)
    return biofeedback()


class Snooze(BaseModel):
    days: int = 3


@app.post("/api/biofeedback/snooze")
def snooze_biofeedback(s: Snooze):
    until = datetime.date.fromisoformat(history.local_today()) + datetime.timedelta(days=max(1, min(s.days, 14)))
    library.save_settings({"biofeedback": {**(library.load_settings().get("biofeedback") or {}), "snooze_until": until.isoformat()}})
    return biofeedback()


@app.get("/api/report/pt")
def pt_visit_report(days: int = 30):
    """Everything to show the PT at a visit, for the last 14 to 90 days."""
    today = datetime.date.fromisoformat(history.local_today())
    days = max(7, min(days, 90))
    r = insights.pt_report(DB_PATH, days, today, selected_sports(), insights.routine_names(),
                           lambda n: bool(how_to(n).get("hold")))
    water = [d for d in wellness.water_days(DB_PATH, days, today) if d["oz"]]
    q = wellness.questions(DB_PATH)
    r.update(body=wellness.body_status(DB_PATH, today, days),
             water={"days_logged": len(water), "avg": round(sum(d["oz"] for d in water) / len(water)) if water else None,
                    "goal": wellness.water_settings()["goal"]},
             questions={"open": q["open"], "asked": [x for x in q["asked"] if x["asked_on"] >= r["from"]]})
    return r


# --- Questions for the PT ------------------------------------------------------------------------------------------

@app.get("/api/questions")
def pt_questions():
    return wellness.questions(DB_PATH)


class Question(BaseModel):
    text: str
    source: str = "me"


@app.post("/api/questions")
def add_pt_question(q: Question):
    if not wellness.add_question(DB_PATH, q.text, q.source):
        raise HTTPException(400, "Type a question.")
    return wellness.questions(DB_PATH)


class Asked(BaseModel):
    answer: str = ""
    undo: bool = False


@app.post("/api/questions/{qid}/asked")
def question_asked(qid: int, a: Asked):
    wellness.mark_asked(DB_PATH, qid, a.answer, a.undo)
    return wellness.questions(DB_PATH)


@app.delete("/api/questions/{qid}")
def delete_pt_question(qid: int):
    wellness.delete_question(DB_PATH, qid)
    return wellness.questions(DB_PATH)


@app.post("/api/questions/suggest")
def suggest_pt_questions():
    """The coach reads the user's recent data and suggests questions; nothing is saved until they add them."""
    q = wellness.questions(DB_PATH)
    today = datetime.date.fromisoformat(history.local_today())
    t = insights.trends(DB_PATH, 30, today, selected_sports())
    lines = ["Questions they already have: " + ("; ".join(x["text"] for x in q["open"]) or "none"),
             "Questions they have already asked: " + ("; ".join(x["text"] for x in q["asked"][:10]) or "none"),
             "Their PT exercises now: " + ("; ".join(f"{p['name']} ({p['dose']})" for p in pt_exercises()) or "none added"),
             "Exercises they marked as bothering them: " + ("; ".join(f"{n} (since {p['since']})" for n, p in
                                                                    (library.load_settings().get("paused") or {}).items()) or "none"),
             "Patterns in their symptom scores: " + " ".join(t["notes"])]
    items, error = coach.pt_questions("\n".join(lines))
    return {"suggestions": [s for s in items if s.lower() not in {x["text"].lower() for x in q["open"]}], "error": error}


# --- Water ---------------------------------------------------------------------------------------------------------

def _water_sensor():
    if ha.available():
        st = wellness.water_status(DB_PATH, datetime.date.fromisoformat(history.local_today()))
        ha.set_state("sensor.workout_water_today", st["total"], {
            "friendly_name": "Water today", "icon": "mdi:cup-water", "unit_of_measurement": "fl. oz",
            "goal": st["goal"], "percent": st["pct"]})


@app.get("/api/water")
def water():
    return wellness.water_status(DB_PATH, datetime.date.fromisoformat(history.local_today()))


class Water(BaseModel):
    oz: float


@app.post("/api/water")
def add_water(w: Water):
    if not 0 < w.oz <= 100:
        raise HTTPException(400, "Between 1 and 100 oz.")
    wellness.add_water(DB_PATH, w.oz)
    threading.Thread(target=lambda: _quietly(_water_sensor), daemon=True).start()
    return water()


@app.post("/api/water/undo")
def undo_water():
    wellness.undo_water(DB_PATH)
    threading.Thread(target=lambda: _quietly(_water_sensor), daemon=True).start()
    return water()


# --- Weight and blood pressure -------------------------------------------------------------------------------------

@app.get("/api/body")
def body(days: int = 90):
    return wellness.body_status(DB_PATH, datetime.date.fromisoformat(history.local_today()), max(7, min(days, 730)))


class Reading(BaseModel):
    kind: str                       # weight | bp
    weight: float | None = None     # lb
    systolic: float | None = None
    diastolic: float | None = None
    pulse: float | None = None


@app.post("/api/body")
def add_body_reading(r: Reading):
    if r.kind == "weight" and r.weight and 50 <= r.weight <= 600:
        wellness.add_reading(DB_PATH, "weight", round(r.weight, 1))
    elif r.kind == "bp" and r.systolic and r.diastolic and 60 <= r.systolic <= 260 and 30 <= r.diastolic <= 160:
        pulse = r.pulse if r.pulse is not None and 20 <= r.pulse <= 250 else None
        wellness.add_reading(DB_PATH, "bp", r.systolic, r.diastolic, pulse)
    else:
        raise HTTPException(400, "Check the numbers.")
    return body()


@app.delete("/api/body/{rid}")
def delete_body_reading(rid: int):
    wellness.delete_reading(DB_PATH, rid)
    return body()


@app.get("/api/body/sensors")
def body_sensors():
    return {"available": ha.available(), "options": wellness.sensor_options() if ha.available() else {},
            "chosen": library.load_settings().get("body") or {}, "status": wellness.connection_status(DB_PATH)}


class BodySensors(BaseModel):
    weight_entity: str = ""
    sys_entity: str = ""
    dia_entity: str = ""
    pulse_entity: str = ""


@app.post("/api/body/sensors")
def save_body_sensors(b: BodySensors):
    old = library.load_settings().get("body") or {}
    chosen = {k: v.strip() for k, v in b.model_dump().items() if not v or v.startswith("sensor.")}
    library.save_settings({"body": {**old, **chosen, "last_sync": ""}})
    try:
        added = wellness.sync_from_ha(DB_PATH, full=True)
    except Exception as e:
        return {**body_sensors(), "message": f"Saved, but couldn't read the history yet ({type(e).__name__})."}
    return {**body_sensors(), "message": f"Saved. Copied {added} reading{'s' if added != 1 else ''} from Home Assistant."}


@app.get("/api/skitests")
def ski_tests():
    return insights.ski_status(DB_PATH, datetime.date.fromisoformat(history.local_today()))


class SkiResults(BaseModel):
    values: dict[str, float | None]


@app.post("/api/skitests")
def save_ski_tests(r: SkiResults):
    n = insights.save_ski_results(DB_PATH, r.values, history.local_today())
    if not n:
        raise HTTPException(400, "Enter at least one result.")
    return ski_tests()


@app.get("/api/install")
def install_info(request: Request):
    """The add-on's own address on the home network, for adding it to the phone's home screen. The links carry the
    access key (opening one signs that phone in), so only a caller who already has full access is given them."""
    info = ha.direct_address()
    if getattr(request.state, "full_access", False):
        for k in ("url", "fallback"):
            if info.get(k):
                info[k] = access.pairing_link(info[k])
    return info


@app.get("/sw.js")
def service_worker():
    # Served from the root so it can cover the whole app when it's opened at its own address
    return FileResponse(os.path.join(HERE, "static", "sw.js"), media_type="text/javascript",
                        headers={"Cache-Control": "no-cache"})


@app.get("/api/library")
def search_library(q: str = "", focus: str = "", muscle: str = "", equipment: str = "",
                   pictures: bool = True, filtered: bool = False, offset: int = 0, limit: int = 25):
    entries = get_library()["entries"]
    words = q.lower().split()
    results = [
        e for e in entries
        if (filtered or e["safe"]) and (not pictures or e["images"])
        and all(w in e["name"].lower() for w in words)
        and (not focus or focus in e["goal_tags"])
        and (not muscle or muscle in e["muscles"])
        and (not equipment or e["equipment"] == equipment)
    ]
    return {
        "total": len(results), "all": len(entries), "safe": sum(e["safe"] for e in entries),
        "results": [library_card(e) for e in results[offset:offset + limit]],
        "muscles": sorted({m for e in entries for m in e["muscles"]}),
        "equipment": sorted({e["equipment"] for e in entries}),
    }


@app.get("/api/status")
def status():
    return {"version": VERSION, "claude_token": coach.has_token(), "ninjas": ninjas_sync.status(),
            "credits": library.CREDITS}


class CoachMessage(BaseModel):
    message: str
    recent: list[dict] = []     # ignored: the conversation is kept on the add-on so the phone and the PC share it


@app.get("/api/coach/chat")
def coach_chat():
    return {"messages": chatlog.messages(DB_PATH), "busy": chatlog.busy()}


class ChatImport(BaseModel):
    messages: list[dict]


@app.post("/api/coach/chat/import")
def coach_chat_import(c: ChatImport):
    """One-time: brings in the chat a device had saved on its own, only if the shared chat is still empty."""
    if chatlog.count(DB_PATH) == 0:
        for m in c.messages[-50:]:
            role, text = m.get("role"), str(m.get("content") or "")[:20000]
            if role in ("user", "assistant") and text:
                extra = {k: m[k] for k in ("error", "changes", "rejected", "applied", "dismissed", "block",
                                           "block_notes", "block_applied") if k in m}
                chatlog.add(DB_PATH, role, text, extra)
    return coach_chat()


class ChatFlags(BaseModel):
    applied: int | None = None
    dismissed: bool | None = None
    block_applied: bool | None = None        # the 4-week plan: applied (True) or turned down (False)


@app.post("/api/coach/chat/{mid}/state")
def coach_chat_state(mid: int, f: ChatFlags):
    flags = {k: v for k, v in f.model_dump().items() if v is not None}
    if flags:
        chatlog.update(DB_PATH, mid, **flags)
    return coach_chat()


@app.delete("/api/coach/chat")
def coach_chat_clear():
    chatlog.clear(DB_PATH)
    return coach_chat()


@app.post("/api/coach")
def ask_coach(m: CoachMessage):
    # saved first, so the other device sees the question while the coach is still thinking
    recent = chatlog.recent(DB_PATH, 6)
    chatlog.add(DB_PATH, "user", m.message.strip()[:4000])
    chatlog.set_busy(True)
    try:
        r = _ask_coach(m.message, recent)
    except Exception as e:
        r = {"reply": None, "error": f"{type(e).__name__}: {str(e)[:160]}", "rejected": [], "changes": []}
    finally:
        chatlog.set_busy(False)
    if r["error"]:
        chatlog.add(DB_PATH, "assistant", f"Coach hit an error: {r['error']}", {"error": True})
    else:
        extra = {"changes": r["changes"], "rejected": r["rejected"]}
        if r.get("block") or r.get("block_notes"):
            extra.update(block=r.get("block"), block_notes=r.get("block_notes") or [])
        chatlog.add(DB_PATH, "assistant", r["reply"] or "(no reply)", extra)
    return r


def _ask_coach(message, recent):
    plan = todays_workout()
    lib = get_library()
    today = datetime.date.fromisoformat(history.local_today())
    ck = history.get_checkin(DB_PATH)
    ck_line = (f"TODAY'S MORNING CHECK-IN (the user's own scores, 1-10): symptom score 1 {ck['kidney']}, symptom score 2 "
               f"{ck['pelvic_floor']}. Use these for today.") if ck else "No morning check-in yet today."
    resting = paused()
    pause_line = ("PAUSED EXERCISES (they bothered the user; do not suggest them until the date): " +
                  "; ".join(f"{n} until {p['until']}" for n, p in resting.items())) if resting else ""
    st = readiness.status()
    pause_line += ("\nCARDIO MACHINES (cardio type 'bike' = Peloton, 'row' = water rower; only suggest unlocked ones): " +
                   "; ".join(f"{v['name']}: {'unlocked, ' + str(v['minutes']) + ' min max' if v['ok'] else 'locked. ' + v['why']}"
                             for v in st.values()))
    entries = [e for e in lib["entries"] if e["name"] not in resting]
    # the 4-week block format only goes in when the user asks about the next few weeks (it is long)
    wants_block = bool(planedit.ASKS_FOR_BLOCK.search(message or ""))
    context = "\n\n".join(x for x in [planedit.INSTRUCTIONS, planedit.block_instructions(today) if wants_block else "",
                                      ck_line, pause_line,
                                      planedit.context(plan, entries, library.selected_equipment(), selected_sports()),
                                      planedit.week_context(today, selected_sports()),
                                      planedit.block_context(today)] if x)
    info = _season(today)
    season_text = (f"{info['opening']} ({info['days']} days away)" if info["days"] > 0 else f"{info['opening']} (it has opened)") + \
        f". Phase: {info['phase']}: {info['text']}" if info else ""
    reply, error = coach.ask(message, recent, plan_context=context, season=season_text, sports=selected_sports())
    reply, bdata = planedit.extract(reply, planedit.PLAN_BLOCK)
    reply, data = planedit.extract(reply)
    ops, pause_rejects = _drop_paused((data or {}).get("changes") or [])
    changes, rejected = planedit.validate({"changes": [c for c in ops if c.get("op") != "day"]}, plan, lib["by_name"],
                                          library.selected_equipment())
    rejected = pause_rejects + rejected
    days, days_bad = planedit.validate_days([c for c in ops if c.get("op") == "day"], today, selected_sports())
    block, block_notes = planedit.validate_block(bdata, today, selected_sports(), readiness.status()) if bdata else (None, [])
    return {"reply": reply, "error": error, "rejected": rejected + days_bad,
            "changes": [dict(c, label=planedit.label(c)) for c in changes + days],
            "block": planedit.block_preview(block, selected_sports()) if block else None, "block_notes": block_notes}


class BlockPlan(BaseModel):
    block: dict           # the preview the coach's reply showed (weeks of labelled days)


def _block_input(preview):
    """The page sends back the preview; turn it into what validate_block checks (days as dicts)."""
    return {"start": preview.get("start"), "goal": preview.get("goal"),
            "weeks": [{"phase": w.get("phase"), "focus": w.get("focus"), "days": w.get("days") or []}
                      for w in (preview.get("weeks") or []) if isinstance(w, dict)]}


@app.post("/api/plan/block")
def apply_block(p: BlockPlan):
    """The user tapped Apply on the coach's 4-week plan. Checked again here, so only a valid block is ever saved."""
    today = datetime.date.fromisoformat(history.local_today())
    block, notes = planedit.validate_block(_block_input(p.block), today, selected_sports(), readiness.status())
    if not block:
        return {"ok": False, "applied": 0, "rejected": notes}
    planner.save_block(block)
    return {"ok": True, "applied": 1, "rejected": notes}


@app.post("/api/block/clear")
def clear_block():
    planner.clear_block()
    return {"ok": True}


class PlanChanges(BaseModel):
    changes: list[dict]


@app.post("/api/plan/changes")
def apply_changes(p: PlanChanges):
    """The user approved the coach's changes. Checked again here, so only valid ones are ever saved."""
    lib = get_library()
    today = history.local_today()
    plan = workout_on(today)
    ops, pause_rejects = _drop_paused(p.changes)
    day_ops = [c for c in ops if c.get("op") == "day"]
    allowed, rejected = planedit.validate({"changes": [c for c in ops if c.get("op") != "day"]}, plan,
                                          lib["by_name"], library.selected_equipment())
    rejected = pause_rejects + rejected
    days_ok, days_bad = planedit.validate_days(day_ops, datetime.date.fromisoformat(today), selected_sports())
    if allowed:
        planedit.save(today, allowed)
    if days_ok:
        planner.save_changes(days_ok)
    return {"ok": True, "applied": len(allowed) + len(days_ok), "rejected": rejected + days_bad}


@app.get("/api/week")
def get_week(offset: int = 0):
    """The week (Monday to Sunday). offset 0 = this week, 1 = next week, up to 3 (the end of a 4-week block)."""
    today = datetime.date.fromisoformat(history.local_today())
    offset = max(-1, min(offset, 3))
    start = planner.monday(today) + datetime.timedelta(days=7 * offset)
    goals = selected_sports()
    done = {w["date"] for w in history.get_history(DB_PATH, 60) if (w.get("workout") or {}).get("session") != 2}
    days = planner.week(start, today, goals, done)
    snow = history.snow_days(DB_PATH, 60)
    for day in days:
        if day["date"] in snow:
            day["label"] = "Snow day: " + snow[day["date"]]
    rp = planner.replan_map(goals) if offset == 0 else {}
    replan = None
    if rp:
        names = {"core": "core activation", "legs": "legs", "back": "back and posture", "hips": "hips and balance", "full": "full body"}
        replan = {"missed": [names[t] for t in rp["missed"]], "dropped": [names[t] for t in rp["dropped"]]}
    for day in days:
        if day["status"] in ("today", "upcoming") and (day["focus"] in ("strength", "cardio") or day.get("pt_first")):
            w = _generate(day["date"])
            day["strength"] = [n for n in w["strength"]] if day["focus"] == "strength" or day.get("pt_first") else []
            day["cardio_text"] = _cardio_words(w)
    season = library.load_settings().get("season_start") or ""
    weeks_left = None
    if season:
        try:
            weeks_left = max(0, (datetime.date.fromisoformat(season) - today).days // 7)
        except ValueError:
            pass
    block = planner.block(today)
    preview = planedit.block_preview(block, goals) if block else None
    if preview:
        for w in preview["weeks"]:
            w["shown"] = w["start"] == start.isoformat()
            w["current"] = w["start"] == planner.monday(today).isoformat()
            w["offset"] = (datetime.date.fromisoformat(w["start"]) - planner.monday(today)).days // 7
    found = planner.block_week(start)
    shown = [planner.pt_focus(start + datetime.timedelta(days=i)) for i in range(7)]
    return {"pt_focus": next((f for f in shown if f), None), "start": start.isoformat(), "offset": offset, "days": days, "sports": goals, "phase": planner.phase(start),
            "season": _season(today), "replan": replan, "machines": readiness.status(today),
            "season_start": season, "weeks_to_season": weeks_left, "block": preview,
            "block_week": {"n": found[0] + 1, **found[1]} if found and preview else None}


@app.post("/api/week/reset")
def reset_week():
    planner.clear_week(planner.monday(datetime.date.fromisoformat(history.local_today())))
    return {"ok": True}


class SecondSession(BaseModel):
    kind: str                # strength | core | mobility | cardio
    minutes: int = 20


@app.post("/api/plan/session2")
def add_second_session(s: SecondSession):
    """A second workout on request: built from the same safe library, checked like the coach's changes."""
    lib = get_library()
    equipment = library.selected_equipment()
    today = datetime.date.fromisoformat(history.local_today())
    plan = workout_on(today.isoformat())
    last = current_log(today.isoformat())
    pf = last.get("pelvic_floor_tightness") or 1
    recovery = plan.get("cardio_type") == "recovery"
    if s.kind not in ("strength", "core", "mobility", "cardio"):
        raise HTTPException(400, "Choose strength, core, mobility or cardio.")
    if recovery and s.kind == "strength":
        return {"ok": False, "message": "Today is a recovery day, so a second strength session isn't added. Core, mobility or an easy walk work."}

    changes = []
    if s.kind == "cardio":
        machines = readiness.status()
        bike = not recovery and safety.cardio_ok("bike", pf, machines)     # not while the Peloton is locked
        ctype = "swim" if ("triathlon" in selected_sports() and pf >= 7) else ("bike" if bike else "walk")
        longest = min(30, machines["bike"]["minutes"]) if ctype == "bike" else 30
        changes.append({"op": "extra_cardio", "type": ctype, "minutes": max(5, min(s.minutes, longest)), "why": "easy, later in the day"})
    else:
        if s.kind == "strength":
            used = planner.day_plan(today, selected_sports()).get("theme")
            theme = next(t for t in ("legs", "back", "hips", "core") if t != used)
            slots = engine_mod.theme_slots(theme, selected_sports())[:4]
            label = {"legs": "legs", "back": "back and posture", "hips": "hips and balance", "core": "core"}[theme]
        elif s.kind == "core":
            slots = engine_mod.THEME_SLOTS["core"]
            label = "core"
        else:
            slots = [("mobility", "Hip and spine mobility"), ("mobility", "Rib and pelvic mobility")]
            label = "mobility"
        resting = paused()
        picks = engine_mod.pick_accessories([e for e in lib["entries"] if e["name"] not in resting],
                                            set(equipment) | {"bodyweight"}, today, recovery,
                                            set(plan["strength"]), selected_sports(), slots=slots, seed="session2",
                                            lifts_from=planner.lifts_from(today))
        changes = [{"op": "add", "name": p["name"], "why": f"second session, {label}"} for p in picks]
    allowed, rejected = planedit.validate({"changes": changes}, plan, lib["by_name"], equipment)
    if allowed:
        planedit.save(today.isoformat(), allowed)
    return {"ok": bool(allowed), "added": len(allowed), "rejected": rejected,
            "message": None if allowed else "Nothing safe could be added with your equipment."}


_GUIDE_GOALS = {"Wall Sits (45s)": "legs", "Banded Lateral Walks": "legs", "Wall Tibialis Raises": "legs",
                "Supine Heel Slides": "core", "Wall-Push Deadbugs": "core"}


class SwapRequest(BaseModel):
    name: str


@app.post("/api/plan/swap")
def swap_exercise(s: SwapRequest):
    """A different safe exercise for the same muscle group, for today only."""
    lib = get_library()
    today = history.local_today()
    plan = workout_on(today)
    if s.name not in plan["strength"]:
        raise HTTPException(404, "That exercise isn't in today's plan.")
    entry = lib["by_name"].get(s.name)
    goals = [g for g in (entry["goal_tags"] if entry else []) if g in ("legs", "core", "upper back", "mobility", "balance")]
    goal = goals[0] if goals else _GUIDE_GOALS.get(s.name, "core")
    equipment = set(library.selected_equipment()) | {"bodyweight"}
    resting = paused()
    pool = [e for e in lib["entries"] if e["safe"] and goal in e["goal_tags"] and e["equipment"] in equipment
            and e["name"] not in plan["strength"] and e["name"] not in resting and e["name"] != s.name]
    pool = engine_mod.slot_options(pool, goal)      # the same kinds of moves the plan picks from
    if not pool:
        return {"ok": False, "message": "No other safe exercise for that muscle group with your equipment."}
    pick = random.choice(pool)
    changes = [{"op": "remove", "name": s.name, "why": f"swapped for {pick['name']}"},
               {"op": "add", "name": pick["name"], "why": f"swapped in for {s.name}"}]
    allowed, rejected = planedit.validate({"changes": changes}, plan, lib["by_name"], library.selected_equipment())
    if len(allowed) < 2:
        return {"ok": False, "message": rejected[0] if rejected else "Couldn't swap that one."}
    planedit.save(today, allowed)
    return {"ok": True, "name": pick["name"]}


class PauseRequest(BaseModel):
    name: str
    days: int = PAUSE_DAYS


@app.post("/api/exercise/pause")
def pause_exercise(p: PauseRequest):
    """'Bothered me': the exercise sits out for a while (not forever), then returns with a go-lighter note."""
    today = datetime.date.fromisoformat(history.local_today())
    days = max(1, min(p.days, 60))
    all_p = library.load_settings().get("paused") or {}
    name = p.name.strip()[:120]
    all_p[name] = {"since": today.isoformat(), "until": (today + datetime.timedelta(days=days - 1)).isoformat()}
    log = [b for b in (library.load_settings().get("bothered_log") or [])
           if not (b.get("name") == name and b.get("date") == today.isoformat())]
    log.append({"name": name, "date": today.isoformat()})
    library.save_settings({"paused": all_p, "bothered_log": log[-500:]})
    if core_step(name)[0]:                       # a core move comes back one step easier
        _save_core_step(name, core_step(name)[0] - 1)
    return {"ok": True, "until": all_p[p.name.strip()[:120]]["until"]}


@app.post("/api/exercise/unpause")
def unpause_exercise(p: PauseRequest):
    all_p = library.load_settings().get("paused") or {}
    all_p.pop(p.name, None)
    library.save_settings({"paused": all_p})
    return {"ok": True}


class CoreStep(BaseModel):
    name: str
    step: int


@app.post("/api/exercise/step")
def set_core_step(s: CoreStep):
    """The user tapped a harder step on a core move, or went back to an easier one. Up only when it is on offer."""
    w = plan()
    card = next((c for c in w["strength"] if c["name"] == s.name and c.get("core")), None)
    if not card:
        raise HTTPException(404, "That core move isn't in today's plan.")
    now, offer = card["core"]["step"], card["core"]["offer"]
    if not (0 <= s.step < now or (offer and s.step == offer["step"])):
        raise HTTPException(409, "That step isn't on offer right now.")
    _save_core_step(s.name, s.step)
    return {"ok": True, "step": s.step}


class CheckIn(BaseModel):
    kidney: int
    pelvic_floor: int


@app.post("/api/checkin")
def save_checkin(c: CheckIn):
    """This morning's two symptom scores. Today's plan is built from these instead of last session's."""
    history.save_checkin(DB_PATH, c.kidney, c.pelvic_floor)
    _ha_refresh_soon()
    return {"ok": True, "checkin": history.get_checkin(DB_PATH)}


@app.post("/api/plan/reset")
def reset_changes():
    planedit.clear(history.local_today())
    return {"ok": True}


def _done_today(today):
    """Today's logged sessions ("1" and/or "2") with a short summary for the Today page."""
    done = {}
    for w in history.get_history(DB_PATH, 10):
        if w["date"] != today:
            continue
        key = "2" if (w.get("workout") or {}).get("session") == 2 else "1"
        if key in done:
            continue
        sets = [s for s in w["sets"] if s.get("done")]
        done[key] = {"rpe": w.get("rpe"), "sets": len(sets), "exercises": len({s["exercise"] for s in sets}),
                     "minutes": (w.get("workout") or {}).get("cardio_minutes"),
                     "pt_app": (w.get("workout") or {}).get("pt_app") if (w.get("workout") or {}).get("pt_app_done") else None,
                     "prs": (w.get("workout") or {}).get("prs", [])}
    return done


def _logged_dates():
    """Dates with a logged first session (a second session on its own doesn't count as that day's workout)."""
    return {w["date"] for w in history.get_history(DB_PATH, 30) if (w.get("workout") or {}).get("session") != 2}


planner.set_context(lambda: datetime.date.fromisoformat(history.local_today()), _logged_dates,
                    lambda: set(history.snow_days(DB_PATH, 30)), readiness.status)


class MachineOverride(BaseModel):
    machine: str      # bike | row
    value: str        # auto | cleared | not_yet


@app.post("/api/machines")
def set_machine_override(m: MachineOverride):
    if m.machine not in readiness.MACHINES or m.value not in readiness.OVERRIDES:
        raise HTTPException(400, "Unknown machine or setting.")
    ov = library.load_settings().get("machine_override") or {}
    ov[m.machine] = m.value
    library.save_settings({"machine_override": ov})
    planner._ctx["mcache"] = (0.0, None)
    return readiness.status()


@app.get("/api/machines")
def get_machines():
    return readiness.status()


class SnowDay(BaseModel):
    sport: str                 # skiing | snowboarding
    hours: float = 3
    rpe: int = 6
    kidney: int = 1
    pelvic_floor: int = 1
    notes: str = ""
    date: str | None = None          # a day in the last two weeks; today when not given
    garmin_ids: list[str] = []       # the watch activities this snow day came from


SNOW_BACK_DAYS = 14


@app.post("/api/snowday")
def log_snow_day(s: SnowDay):
    """A day on the slopes counts as that day's workout (legs and cardio); tomorrow's legs get a break."""
    with _log_lock:
        return _log_snow_day(s)


def _log_snow_day(s):
    if s.sport not in ("skiing", "snowboarding"):
        raise HTTPException(400, "Choose skiing or snowboarding.")
    today = history.local_today()
    day = s.date or today
    oldest = (datetime.date.fromisoformat(today) - datetime.timedelta(days=SNOW_BACK_DAYS)).isoformat()
    if not (oldest <= day <= today):
        raise HTTPException(400, "Pick a day in the last two weeks.")
    if day in history.snow_days(DB_PATH, 60):
        garmin_sync.mark(s.garmin_ids, "logged")
        raise HTTPException(409, "That day already has a snow day logged.")
    hours = max(0.5, min(float(s.hours), 12))
    workout = {"type": "snow", "sport": s.sport, "hours": hours, "strength": [],
               "cardio": f"{hours:g} h {s.sport}" + (" (from Garmin)" if s.garmin_ids else ""),
               "cardio_type": "snow", "cardio_minutes": int(hours * 60)}
    if s.garmin_ids:
        workout["garmin_ids"] = s.garmin_ids
    draft = history.load_draft(DB_PATH, day)       # keep anything already typed in that day's gym workout
    log_id = history.complete_workout(DB_PATH, s.rpe, s.pelvic_floor, s.kidney, s.notes, workout, [], date=day)
    if draft:
        history.save_draft(DB_PATH, draft.get("tracker", []), draft.get("checks", {}), day)
    garmin_sync.mark(s.garmin_ids, "logged", log_id)
    _ha_refresh_soon()
    return {"ok": True, "log_id": log_id}


# --- Garmin activities on Today: ski days to log, and today's cardio to log instead of the planned minutes ---------

def garmin_offers(today):
    """None when Garmin isn't connected. Snow: one offer per day in the last week with no snow day logged yet.
    Cardio: today's walks, runs, rides, rows and swims that aren't logged yet."""
    if not garmin_sync.connected():
        return None
    since = (datetime.date.fromisoformat(today) - datetime.timedelta(days=7)).isoformat()
    logged = set(history.snow_days(DB_PATH, 60))
    acts = garmin_sync.activities(since)
    days = {}
    for a in acts:
        if a["kind"] in garmin_sync.SNOW_KINDS and a["date"] not in logged:
            d = days.setdefault(a["date"], {"date": a["date"], "kind": a["kind"], "minutes": 0, "names": [], "ids": []})
            d["minutes"] += a["minutes"]
            d["ids"].append(a["activity_id"])
            if a["name"] and a["name"] not in d["names"]:
                d["names"].append(a["name"])
            if d["kind"] == "snow":
                d["kind"] = a["kind"]
    snow = [dict(d, label=garmin_sync.KIND_LABELS[d["kind"]]) for _, d in sorted(days.items())]
    cardio = [{k: a[k] for k in ("activity_id", "kind", "label", "name", "minutes", "avg_hr", "distance_km", "start")}
              for a in acts if a["kind"] in garmin_sync.CARDIO_KINDS and a["date"] == today]
    return {"snow": snow, "cardio": cardio}


class ActivityIds(BaseModel):
    ids: list[str]


@app.post("/api/garmin/activities/check")
def garmin_check_activities():
    ok, msg = garmin_sync.sync_activities(datetime.date.fromisoformat(history.local_today()))
    if not ok:
        raise HTTPException(502, msg)
    return {"ok": True, "message": msg, "offers": garmin_offers(history.local_today())}


@app.post("/api/garmin/activities/ignore")
def garmin_ignore_activities(a: ActivityIds):
    """'Not a snow day': it stops being offered."""
    garmin_sync.mark(a.ids, "ignored")
    return {"ok": True}


@app.on_event("startup")
def _start_garmin_sync():
    garmin_sync.start_background(history.local_today)


# --- Peloton rides: the bike's numbers, sent by the sniffer board (or any script) when a ride ends ----------------
# The upload format is described at the top of peloton.py. Rides show on Today under cardio, like a watch activity.
# The two uploads are the only routes that change anything without the access key (the board can't hold one);
# access.py stops each at its size limit as it arrives.

PELOTON_CSV_MAX_BYTES = 5_000_000


class PelotonRide(BaseModel):
    ride_id: str | None = None
    start: str | float | None = None
    name: str = ""
    source: str = ""
    samples: list[dict] | None = None
    summary: dict | None = None


def _save_ride(payload):
    try:
        ride, warnings = peloton.build_ride(payload)
    except peloton.RideError as e:
        raise HTTPException(400, str(e))
    created = peloton.store(ride)
    return {"ok": True, "created": created, "ride": peloton.get_ride(ride["ride_id"]), "warnings": warnings}


@app.post("/api/peloton/rides")
def peloton_upload(r: PelotonRide):
    return _save_ride(r.model_dump())


@app.post("/api/peloton/rides/csv")
async def peloton_upload_csv(request: Request, start: str | None = None, ride_id: str | None = None,
                             name: str = "", source: str = ""):
    """The same ride as a CSV body: a header row of sample field names (t, power_w, cadence_rpm...), one row a sample."""
    body = await request.body()
    if len(body) > PELOTON_CSV_MAX_BYTES:
        raise HTTPException(413, "That CSV is too big for one ride.")
    try:
        samples = peloton.parse_csv(body.decode("utf-8"))
    except UnicodeDecodeError:
        raise HTTPException(400, "Send the CSV as UTF-8 text.")
    except peloton.RideError as e:
        raise HTTPException(400, str(e))
    return _save_ride({"start": start, "ride_id": ride_id, "name": name, "source": source, "samples": samples})


@app.get("/api/peloton/rides")
def peloton_list(days: int = 30):
    since = (datetime.date.fromisoformat(history.local_today()) - datetime.timedelta(days=max(1, min(days, 3650)))).isoformat()
    return {"rides": peloton.rides(since)}


@app.get("/api/peloton/rides/{ride_id}")
def peloton_ride(ride_id: str):
    ride = peloton.get_ride(ride_id, with_samples=True)
    if not ride:
        raise HTTPException(404, "No ride with that id.")
    return ride


@app.post("/api/peloton/rides/ignore")
def peloton_ignore(a: ActivityIds):
    """'Not a ride' (a test upload, say): it stops being offered on Today."""
    peloton.mark(a.ids, "ignored")
    return {"ok": True}


# --- Home Assistant: sensors and the morning reminder --------------------------------------------------------------

TOLD_TO_RECOVER_DAYS = 3     # after this long without new scores, an empty day is just an empty day


def _told_to_recover(d):
    """Did the app make this past day a recovery day, from the user's scores or (when that is on) their Garmin?"""
    last = current_log(d.isoformat())
    if last["scored_on"] and safety.recovery_needed(last["kidney_flank_pain"], last["pelvic_floor_tightness"]) \
            and (d - datetime.date.fromisoformat(last["scored_on"])).days <= TOLD_TO_RECOVER_DAYS:
        return True
    return bool(library.load_settings().get("garmin_adjust")) and \
        garmin_sync.recovery_signal(d.isoformat())["level"] == "recovery"


def streak():
    """Days in a row with a logged workout; today counts once it's logged. Resting when the plan says so doesn't break
    it (or add to it): a rest or recovery day in the week, or a day the app turned into recovery."""
    logged = {w["date"] for w in history.get_history(DB_PATH, 400)}
    d = datetime.date.fromisoformat(history.local_today())
    if d.isoformat() not in logged:
        d -= datetime.timedelta(days=1)
    n = 0
    for _ in range(365):
        if d.isoformat() in logged:
            n += 1
        elif planner.day_plan(d, selected_sports())["focus"] not in ("rest", "recovery") and not _told_to_recover(d):
            break
        d -= datetime.timedelta(days=1)
    return n


def ha_refresh():
    """Pushes today's workout and the streak to Home Assistant (sensor.workout_today, sensor.workout_streak)."""
    if not ha.available():
        return
    w = todays_workout()
    done = history.local_today() in _logged_dates()
    state = _today_in_words(w, done)
    ha.set_state("sensor.workout_today", state, {
        "friendly_name": "Today's workout", "icon": "mdi:dumbbell", "done": done,
        "checked_in": bool(history.get_checkin(DB_PATH)), "exercises": w.get("strength", []), "cardio": w.get("cardio", "")})
    n = streak()
    ha.set_state("sensor.workout_streak", n, {"friendly_name": "Workout streak", "icon": "mdi:fire",
                                              "unit_of_measurement": "days"})


def _cardio_words(w):
    kind = "easy walk" if w.get("pt_first") and w.get("cardio_type") == "recovery" else w.get("cardio_type")
    return f"{w.get('cardio_minutes')} min {kind}"


def _today_in_words(w, done):
    if done:
        return "Done"
    if w.get("pt_first"):
        return f"PT first: {_cardio_words(w)}, then your PT work"
    day = planner.day_plan(datetime.date.fromisoformat(history.local_today()), selected_sports())
    if w.get("cardio_type") == "recovery" or day["focus"] in ("rest", "recovery"):
        return "Rest day" if day["focus"] == "rest" else "Recovery day"
    if day["focus"] == "cardio":
        return f"Cardio: {w.get('cardio_minutes')} min {w.get('cardio_type')}"
    return f"Strength: {day.get('theme_label') or 'strength'}"


def _ha_refresh_soon():
    threading.Thread(target=lambda: _quietly(ha_refresh), daemon=True).start()


def _quietly(fn):
    try:
        fn()
    except Exception as e:
        print(f"Home Assistant update failed: {e}", flush=True)


# --- The morning check-in reminder, with a button that checks in for you ---------------------------------------------

CHECKIN_TAG = "workout-checkin"               # the reply takes the reminder's place on the phone
CHECKIN_ACTION = "WORKOUT_CHECKIN_SAME"       # + _<day>_<score 1>_<score 2>: exactly what the button says
TEST_ACTION = "WORKOUT_CHECKIN_TEST"
SAME_SCORES_DAYS = 3                          # older scores say little about today, so there is no button for them


def _phone():
    """The phone picked in Settings for the reminders, or None."""
    return (library.load_settings().get("reminder") or {}).get("service") if ha.available() else None


def _same_scores():
    """What "Same as yesterday" stands for this morning: (its words, score 1, score 2), or None."""
    today = datetime.date.fromisoformat(history.local_today())
    last = current_log((today - datetime.timedelta(days=1)).isoformat())
    if not last["scored_on"]:
        return None
    day = datetime.date.fromisoformat(last["scored_on"])
    if (today - day).days > SAME_SCORES_DAYS:
        return None
    one, two = last["kidney_flank_pain"] or 1, last["pelvic_floor_tightness"] or 1
    name = "yesterday" if (today - day).days == 1 else day.strftime("%A")
    return f"Same as {name} ({one} and {two})", one, two


def _checkin_buttons(test=False):
    same = _same_scores()
    buttons = []
    if same:
        action = TEST_ACTION if test else f"{CHECKIN_ACTION}_{history.local_today().replace('-', '')}_{same[1]}_{same[2]}"
        buttons.append({"action": action, "title": same[0]})
    elif test:
        buttons.append({"action": TEST_ACTION, "title": "Same as yesterday"})
    if ha.panel_url():
        buttons.append({"action": "URI", "title": "Set my scores", "uri": ha.panel_url()})
    return {"tag": CHECKIN_TAG, "actions": buttons}


def _on_button(data):
    """A button was tapped on a phone notification. Home Assistant tells every listener, so most aren't for this app."""
    action, phone = str(data.get("action") or ""), _phone()
    if action == TEST_ACTION and phone:
        ha.notify(phone, "The button works", "This was a test, so nothing was saved.", {"tag": CHECKIN_TAG})
        return
    m = re.fullmatch(CHECKIN_ACTION + r"_(\d{8})_(\d{1,2})_(\d{1,2})", action)
    if not m:
        return
    today = history.local_today()
    if m[1] != today.replace("-", ""):
        title, text = "Nothing saved", "That reminder was from another day. Open the app to check in for today."
    elif history.get_checkin(DB_PATH, today):
        title, text = "Already checked in", "You'd checked in today, so your scores stay as they are."
    else:
        history.save_checkin(DB_PATH, int(m[2]), int(m[3]), today)
        title = f"Checked in: {int(m[2])} and {int(m[3])}"
        text = f"Today: {_today_in_words(todays_workout(), today in _logged_dates())}."
        _ha_refresh_soon()
    if phone:
        ha.notify(phone, title, text, {"tag": CHECKIN_TAG})


def _listen_for_buttons():
    wait = 5
    while True:
        if not _phone():
            time.sleep(15)
            continue
        began = time.monotonic()
        try:
            for data in ha.events("mobile_app_notification_action"):
                _quietly(lambda: _on_button(data))
        except Exception as e:
            print(f"Notification buttons: lost the connection to Home Assistant ({type(e).__name__}), trying again.", flush=True)
        wait = 5 if time.monotonic() - began > 300 else min(wait * 2, 300)
        time.sleep(wait)


def _maybe_remind():
    r = library.load_settings().get("reminder") or {}
    if not (r.get("enabled") and r.get("service") and ha.available()):
        return
    now = history.local_now()
    today = now.date().isoformat()
    if r.get("sent") == today or now.strftime("%H:%M") < r.get("time", "07:30"):
        return
    if history.get_checkin(DB_PATH) or today in _logged_dates():
        return
    ha.notify(r["service"], "How do you feel today?",
              "Tap to log your morning check-in scores. Today's plan adapts to them.", _checkin_buttons())
    library.save_settings({"reminder": {**r, "sent": today}})


def routine_reminder():
    r = library.load_settings().get("routine_reminder") or {}
    return {"enabled": bool(r.get("enabled", True)), "time": r.get("time", "20:00"), "sent": r.get("sent")}


def _maybe_routine_reminder():
    """Once an evening: a reminder if part of the daily core routine isn't ticked yet."""
    r, phone, now = routine_reminder(), _phone(), history.local_now()
    today = now.date().isoformat()
    if not (r["enabled"] and phone) or r["sent"] == today or now.strftime("%H:%M") < r["time"]:
        return
    names = todays_workout()["warmup"]
    ticked = history.routine_ticks(DB_PATH, today, today).get(today, {}).get("done", set())
    left = sum(1 for n in names if n not in ticked)
    if left:
        ha.notify(phone, "Your daily core routine", ("Nothing is ticked yet today." if left == len(names) else
                  f"{left} of {len(names)} still to do today.") + " Tap to open it and tick off what you've done.",
                  {"tag": "workout-routine"})
    library.save_settings({"routine_reminder": {**r, "sent": today}})


# --- Rest and hold timers that reach a locked phone -------------------------------------------------------------------
# A locked phone stops the page, and its timer with it. So the page hands each timer to the add-on as well, and takes it
# back just before the end if the screen is still on. Otherwise the add-on sends a notification.

_timers = {}
_timers_lock = threading.Lock()


def timer_alerts():
    return bool(library.load_settings().get("timer_alerts", True)) and bool(_phone())


def _drop_timer(tid):
    with _timers_lock:
        t = _timers.pop(tid, None)
    if t:
        t.cancel()


def _timer_done(tid, kind):
    with _timers_lock:
        if _timers.pop(tid, None) is None:
            return
    phone = _phone()
    if phone:
        title, text = ("Time's up", "Your hold is done.") if kind == "hold" else ("Rest is over", "Time for your next set.")
        # it has to arrive now or not at all: high priority on Android, time-sensitive on iPhone
        _quietly(lambda: ha.notify(phone, title, text, {
            "tag": "workout-timer", "ttl": 0, "priority": "high", "channel": "Workout timer", "importance": "high",
            "timeout": 60, "push": {"interruption-level": "time-sensitive"}}))


class PhoneTimer(BaseModel):
    id: str
    secs: int = 0
    kind: str = "rest"


@app.post("/api/timer")
def start_phone_timer(t: PhoneTimer):
    """Starts (or, with the same id, restarts) the add-on's copy of the page's timer."""
    tid = t.id[:40]
    _drop_timer(tid)
    if not timer_alerts() or len(_timers) >= 20:
        return {"ok": False}
    timer = threading.Timer(max(1, min(t.secs, 1800)), _timer_done, (tid, t.kind))
    timer.daemon = True
    with _timers_lock:
        _timers[tid] = timer
    timer.start()
    return {"ok": True}


@app.post("/api/timer/cancel")
def cancel_phone_timer(t: PhoneTimer):
    _drop_timer(t.id[:40])
    return {"ok": True}


# --- At the PT office: when your phone enters the PT zone, a reminder to ask about new exercises ---------------------

_pt_here = {"inside": False}


def _pt_message():
    names = [p["name"] for p in pt_exercises()]
    msg = "Ask your PT if there are any new exercises, or changes to the ones you do. Add them in Settings › From your PT."
    if names:
        msg += " You're doing now: " + ", ".join(names[:6]) + ("…" if len(names) > 6 else "") + "."
    open_q = wellness.questions(DB_PATH)["open"]
    if open_q:
        msg += f" You have {len(open_q)} question{'s' if len(open_q) != 1 else ''} to ask: open the app to see them."
    if insights.bio_settings()["enabled"]:
        msg += " Readings today? Log them after the session."
    return msg


def _maybe_water_nudge():
    """Once a day at the chosen time: a nudge if you're under half your water goal."""
    w = wellness.water_settings()
    service = (library.load_settings().get("reminder") or {}).get("service")
    now = history.local_now()
    today = now.date().isoformat()
    if not (w["nudge"] and service and ha.available()) or w["sent"] == today or now.strftime("%H:%M") < w["time"]:
        return
    st = wellness.water_status(DB_PATH, now.date())
    if st["total"] < st["goal"] / 2:
        ha.notify(service, "Time for some water 💧",
                  f"You're at {st['total']:g} of {st['goal']} oz today. A glass now keeps you on track.")
    library.save_settings({"water": {**(library.load_settings().get("water") or {}), "sent": today}})


def _maybe_pt_visit():
    """Checked every minute: the first time today the phone is at the PT office, send the reminder."""
    v = library.load_settings().get("pt_visit") or {}
    if not (v.get("enabled") and v.get("lat") is not None and v.get("person") and ha.available()):
        _pt_here["inside"] = False
        return
    loc = ha.person_location(v["person"])
    # within the radius, allowing for GPS accuracy (capped so a vague fix across town doesn't count)
    _pt_here["inside"] = bool(loc) and ha.distance_m(loc[0], loc[1], v["lat"], v["lon"]) <= \
        int(v.get("radius") or 150) + min(loc[2], 100)
    today = history.local_today()
    service = v.get("service") or (library.load_settings().get("reminder") or {}).get("service")
    if _pt_here["inside"] and v.get("notified") != today and service:
        ha.notify(service, "At PT? Ask about new exercises 🏥", _pt_message())
        library.save_settings({"pt_visit": {**v, "notified": today}})


@app.on_event("startup")
def _start_ha_loop():
    def loop():
        time.sleep(30)
        tick = 0
        while True:
            _quietly(_maybe_pt_visit)          # every minute, so the PT reminder comes soon after you arrive
            if tick % 5 == 0:
                _quietly(ha_refresh)
                _quietly(_water_sensor)
                _quietly(_maybe_remind)
                _quietly(_maybe_routine_reminder)
                _quietly(_maybe_water_nudge)
                _quietly(lambda: wellness.sync_from_ha(DB_PATH))   # new scale / BP readings (e.g. Withings)
            tick += 1
            time.sleep(60)
    threading.Thread(target=loop, daemon=True).start()
    threading.Thread(target=_listen_for_buttons, daemon=True).start()


@app.get("/api/ha")
def ha_info():
    r = library.load_settings().get("reminder") or {}
    v = library.load_settings().get("pt_visit") or {}
    up = ha.available()
    return {"available": up, "services": ha.notify_services() if up else [],
            "reminder": {"enabled": bool(r.get("enabled")), "time": r.get("time", "07:30"), "service": r.get("service", "")},
            "routine": {k: v for k, v in routine_reminder().items() if k != "sent"},
            "timer_alerts": bool(library.load_settings().get("timer_alerts", True)),
            "persons": ha.persons() if up else [],
            "pt_visit": {"enabled": bool(v.get("enabled")), "address": v.get("address", ""), "label": v.get("label", ""),
                         "lat": v.get("lat"), "lon": v.get("lon"), "radius": int(v.get("radius") or 150),
                         "person": v.get("person", ""), "service": v.get("service") or r.get("service", ""),
                         "inside": _pt_here["inside"]}}


class PTVisit(BaseModel):
    enabled: bool
    address: str = ""
    label: str = ""
    lat: float | None = None
    lon: float | None = None
    radius: int = 150
    person: str = ""
    service: str = ""


@app.post("/api/ha/ptvisit")
def save_pt_visit(p: PTVisit):
    if p.lat is not None and p.lon is not None and not (-90 <= p.lat <= 90 and -180 <= p.lon <= 180):
        p.lat = p.lon = None           # not a place on the map (a stored NaN would stop Settings loading)
    if p.enabled and (p.lat is None or p.lon is None):
        raise HTTPException(400, "Find the PT office address first.")
    if p.enabled and not p.person:
        raise HTTPException(400, "Pick whose phone to follow.")
    old = library.load_settings().get("pt_visit") or {}
    library.save_settings({"pt_visit": {**old, "enabled": p.enabled, "address": p.address.strip()[:200],
                                        "label": p.label.strip()[:300], "lat": p.lat, "lon": p.lon,
                                        "radius": max(50, min(p.radius, 1000)), "person": p.person,
                                        "service": p.service.strip()}})
    threading.Thread(target=lambda: _quietly(_maybe_pt_visit), daemon=True).start()
    return ha_info()


class Address(BaseModel):
    address: str


@app.post("/api/ha/ptvisit/find")
def find_pt_office(a: Address):
    """Looks the PT office address up on OpenStreetMap."""
    if len(a.address.strip()) < 5:
        raise HTTPException(400, "Type the full address.")
    try:
        return {"matches": ha.geocode(a.address.strip()[:200])}
    except Exception as e:
        return {"matches": [], "error": f"Couldn't look it up ({type(e).__name__})."}


class Who(BaseModel):
    person: str


@app.post("/api/ha/ptvisit/here")
def pt_office_here(w: Who):
    """Uses the phone's current location as the PT office (tap it while you're there)."""
    if not w.person.startswith("person."):
        raise HTTPException(400, "Pick whose phone to follow.")
    loc = ha.person_location(w.person)
    if not loc:
        raise HTTPException(400, "Home Assistant doesn't have a location for that phone yet.")
    return {"lat": round(loc[0], 6), "lon": round(loc[1], 6), "accuracy": loc[2]}


@app.post("/api/ha/ptvisit/test")
def test_pt_visit():
    v = library.load_settings().get("pt_visit") or {}
    service = v.get("service") or (library.load_settings().get("reminder") or {}).get("service")
    if not service:
        raise HTTPException(400, "Pick your phone first.")
    try:
        ha.notify(service, "At PT? Ask about new exercises 🏥", _pt_message())
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:120]}"}


class Reminder(BaseModel):
    enabled: bool
    time: str = "07:30"
    service: str = ""
    routine_enabled: bool | None = None
    routine_time: str | None = None
    timer_alerts: bool | None = None


@app.post("/api/ha/reminder")
def save_reminder(r: Reminder):
    evening = routine_reminder()
    if r.routine_enabled is not None:
        evening["enabled"] = r.routine_enabled
    if r.routine_time is not None:
        evening["time"] = r.routine_time
    if not all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t) for t in (r.time, evening["time"])):
        raise HTTPException(400, "Use a time like 07:30.")
    old = library.load_settings().get("reminder") or {}
    patch = {"reminder": {**old, "enabled": r.enabled, "time": r.time, "service": r.service.strip()},
             "routine_reminder": evening}
    if r.timer_alerts is not None:
        patch["timer_alerts"] = r.timer_alerts
    library.save_settings(patch)
    return ha_info()


@app.post("/api/ha/test")
def ha_test():
    r = library.load_settings().get("reminder") or {}
    if not r.get("service"):
        raise HTTPException(400, "Pick your phone first.")
    try:
        ha.notify(r["service"], "How do you feel today? (test)", "This is how your morning check-in reminder will look. "
                  "Try the first button: a reply means it works. Nothing is saved.", _checkin_buttons(test=True))
        _quietly(ha_refresh)
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:120]}"}


@app.get("/api/garmin")
def garmin_state():
    return garmin_sync.status()


class GarminLogin(BaseModel):
    email: str
    password: str


@app.post("/api/garmin/connect")
def garmin_connect(g: GarminLogin):
    result = garmin_sync.connect(g.email, g.password)
    if result["ok"] and not result["needs_mfa"]:
        garmin_sync.sync(datetime.date.fromisoformat(history.local_today()))
    return {**result, **garmin_sync.status()}


class GarminCode(BaseModel):
    code: str


@app.post("/api/garmin/mfa")
def garmin_mfa(c: GarminCode):
    result = garmin_sync.submit_mfa(c.code)
    if result["ok"]:
        garmin_sync.sync(datetime.date.fromisoformat(history.local_today()))
    return {**result, **garmin_sync.status()}


@app.post("/api/garmin/sync")
def garmin_sync_now():
    ok, message = garmin_sync.sync(datetime.date.fromisoformat(history.local_today()))
    return {"ok": ok, "message": message, **garmin_sync.status()}


@app.post("/api/garmin/disconnect")
def garmin_disconnect():
    garmin_sync.disconnect()
    return garmin_sync.status()


@app.post("/api/media/test")
def media_test():
    return media.test()


@app.get("/api/media/yoga/{name}")
def yoga_picture(name: str):
    """A yoga picture from the private B2 bucket (cached on first use)."""
    try:
        path = media.get(name)
    except FileNotFoundError:
        raise HTTPException(404, "No such picture")
    except Exception as e:
        raise HTTPException(502, f"Couldn't load the picture: {e}")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=2592000"})


@app.get("/api/mindbody")
def mind_body():
    return mindbody.cards()


class PosePhoto(BaseModel):
    slug: str
    data: str      # the JPEG, base64 (the phone shrinks it first, so it is a few hundred KB)


@app.get("/api/mindbody/photo/{slug}")
def own_pose_photo(slug: str):
    path = mindbody.own_photo_path(slug)
    if not path or not os.path.exists(path):
        raise HTTPException(404, "No photo for that pose")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=2592000"})


@app.post("/api/mindbody/photo")
def save_pose_photo(p: PosePhoto):
    """Your own photo of a pose, shown in Mind & Body and in cool-downs instead of any other picture of it."""
    try:
        data = base64.b64decode(p.data.split(",", 1)[-1], validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(400, "That photo couldn't be read.")
    err = mindbody.save_own_photo(p.slug, data)
    if err:
        raise HTTPException(400, err)
    return {"ok": True}


@app.delete("/api/mindbody/photo/{slug}")
def delete_pose_photo(slug: str):
    if not mindbody.own_photo_path(slug):
        raise HTTPException(404, "No such pose")
    mindbody.delete_own_photo(slug)
    return {"ok": True}


@app.get("/api/meditation")
def meditation_library():
    items, error = meditation.practices()
    return {"practices": items, "error": error, "credit": meditation.CREDIT,
            "categories": [{"id": c, "label": meditation.LABELS.get(c, c.title())}
                           for c in sorted({p["category"] for p in items})]}


class ScriptRequest(BaseModel):
    minutes: int = 5
    focus: str = ""


@app.post("/api/meditation/script")
def meditation_script(r: ScriptRequest):
    script, error = coach.meditation_script(max(2, min(r.minutes, 15)), r.focus)
    return {"script": script, "error": error}


@app.get("/api/voices")
def voices():
    return {"voices": tts.catalog(), "selected": library.load_settings().get("voice", tts.DEFAULT_VOICE)}


class TTSRequest(BaseModel):
    voice: str = tts.DEFAULT_VOICE
    text: str = ""
    preview: bool = False


@app.post("/api/tts")
def make_audio(r: TTSRequest):
    text = tts.PREVIEW_TEXT if r.preview else r.text.strip()[:12000]
    if not text:
        raise HTTPException(400, "Nothing to read")
    return tts.public(tts.start(r.voice, text))


class QigongSession(BaseModel):
    voice: str = tts.DEFAULT_VOICE
    seconds: int = 45      # quiet time per move


@app.post("/api/qigong/session")
def qigong_session(q: QigongSession):
    """A guided Baduanjin session spoken by your chosen voice, as one audio file with a timeline of the moves."""
    segments, cards = mindbody.qigong_session(max(20, min(q.seconds, 120)))
    job = tts.start_session(q.voice, segments)
    steps = [{"name": "Getting ready", "image": None}] + \
        [{"name": c["name"], "image": (c["images"] or [None])[0], "note": c.get("image_note")} for c in cards] + \
        [{"name": "Breathing to finish", "image": None}]
    return {**tts.public(job), "steps": steps}


class GuidedRequest(BaseModel):
    voice: str = tts.DEFAULT_VOICE
    seconds: int = 45


@app.post("/api/cooldown/guided")
def guided_cooldown(g: GuidedRequest):
    """Today's cool-down, exactly as shown on the Today tab, read aloud with time for each pose or move."""
    today = history.local_today()
    w = todays_workout()
    _, cards = _cooldown_for(w, current_log(today), today)
    segments, steps = mindbody.guided_segments(cards, max(20, min(g.seconds, 120)))
    job = tts.start_session(g.voice, segments)
    return {**tts.public(job), "steps": steps}


class BreathingRequest(BaseModel):
    voice: str = tts.DEFAULT_VOICE
    pace: str = "calm"          # calm = 4 in / 6 out, quicker = 3 in / 5 out


@app.post("/api/breathing/session")
def breathing_session(b: BreathingRequest):
    """Guided core canister (leaky can) breathing: 40 paced breaths, counted by your chosen voice."""
    segments, steps = wellness.breathing_session(b.pace)
    job = tts.start_session(b.voice, segments)
    return {**tts.public(job), "steps": steps}


@app.get("/api/tts/{key}/timeline")
def audio_timeline(key: str):
    t = tts.timeline(key)
    if t is None:
        raise HTTPException(404, "No timeline")
    return {"timeline": t}


@app.get("/api/tts/{key}")
def audio_status(key: str):
    job = tts.status(key)
    if not job:
        raise HTTPException(404, "Unknown audio")
    return tts.public(job)


@app.get("/api/tts/{key}/audio")
def audio_file(key: str):
    job = tts.status(key)
    if not job or job["status"] != "ready":
        raise HTTPException(404, "Audio isn't ready")
    return FileResponse(job["path"], media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})


@app.get("/api/settings")
def get_settings():
    return {"equipment": library.selected_equipment(), "equipment_options": library.EQUIPMENT_OPTIONS,
            "media_base_url": library.load_settings().get("media_base_url", ""), "media_private": media.configured(),
            "sports": selected_sports(), "sport_options": [{"id": i, "label": l} for i, l in SPORT_OPTIONS],
            "season_start": library.load_settings().get("season_start", ""),
            "paused": [{"name": n, "since": p["since"], "until": p["until"]} for n, p in sorted(paused().items())],
            "machines": readiness.status() if "triathlon" not in selected_sports() else None,
            "gear_notes": library.load_settings().get("gear_notes", library.DEFAULT_GEAR_NOTES),
            "weights": progression.owned_weights(),
            "garmin_adjust": bool(library.load_settings().get("garmin_adjust", False)),
            "pt_exercises": pt_exercises(), "pt_focus": pt_focus_settings(),
            "biofeedback": insights.bio_settings(), "bio_units": insights.BIO_UNITS,
            "water": wellness.water_settings()}


def pt_focus_settings():
    """"PT first" as Settings shows it: on or off, its last day (a month from now to start with) and the other program."""
    today = datetime.date.fromisoformat(history.local_today())
    f = library.load_settings().get("pt_focus") or {}
    on = bool(planner.pt_focus(today))
    return {"enabled": on, "until": f["until"] if on else (today + datetime.timedelta(days=30)).isoformat(),
            "app": f.get("app") or "", "min": today.isoformat(),
            "max": (today + datetime.timedelta(days=planner.PT_FOCUS_MAX_DAYS)).isoformat()}


def _clean_pt_focus(new):
    """Checks "PT first" from Settings. Turning it off ends it yesterday, so the lifts still know they sat out."""
    today = datetime.date.fromisoformat(history.local_today())
    old = library.load_settings().get("pt_focus") or {}
    running = planner.pt_focus(today)
    app = " ".join(str(new.get("app", old.get("app")) or "").split())[:40]
    if not new.get("enabled"):
        ended = {"until": (today - datetime.timedelta(days=1)).isoformat()} if running else {}
        return {**old, **ended, "app": app}
    try:
        until = datetime.date.fromisoformat(str(new.get("until")))
    except ValueError:
        raise HTTPException(400, "Pick the last day for PT first")
    if not 0 <= (until - today).days <= planner.PT_FOCUS_MAX_DAYS:
        raise HTTPException(400, "The last day must be between today and three months from now")
    return {"start": running["start"] if running else today.isoformat(), "until": until.isoformat(), "app": app}


def _clean_pt(items):
    """Checks the PT exercise list from Settings: unique names, short text, real weekdays."""
    out, seen = [], set()
    for p in items[:20]:
        name = str(p.get("name") or "").strip()[:80]
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        cues = [str(c).strip()[:300] for c in (p.get("cues") or []) if str(c).strip()][:12]
        days = sorted({int(x) for x in (p.get("days") or []) if str(x).isdigit() and 0 <= int(x) <= 6})
        dose = str(p.get("dose") or "").strip()[:80]
        m = re.match(r"\s*(\d+)\s*[x×]", dose)     # "2 x 12 each side": the dose says how many sets
        try:
            sets = int(m.group(1)) if m else int(p.get("sets") or 3)
        except (TypeError, ValueError):
            sets = 3
        out.append({"name": name, "dose": dose, "cues": cues,
                    "days": [] if len(days) == 7 else days,
                    "section": p.get("section") if p.get("section") in PT_SECTIONS else "warmup",
                    "sets": max(1, min(sets, 10))})
    return out


class Settings(BaseModel):
    garmin_adjust: bool | None = None
    equipment: list[str] | None = None
    gear_notes: str | None = None
    weights: dict | None = None          # {"dumbbell": [5, 10...], "kettlebell": [15], "bar_step": 5, "cable_step": 5}
    media_base_url: str | None = None
    voice: str | None = None
    sports: list[str] | None = None
    season_start: str | None = None
    pt_exercises: list[dict] | None = None
    pt_focus: dict | None = None         # {"enabled", "until": the last day, "app": another PT program's name}
    biofeedback: dict | None = None      # {"enabled", "unit", "every_days"}
    water: dict | None = None            # {"goal", "nudge", "time"}


@app.put("/api/settings")
def put_settings(s: Settings):
    patch = {}
    if s.water is not None:
        old = library.load_settings().get("water") or {}
        try:
            goal = max(16, min(int(s.water.get("goal", old.get("goal", 80))), 300))
        except (TypeError, ValueError):
            goal = 80
        t = str(s.water.get("time", old.get("time", "14:00")))
        patch["water"] = {**old, "goal": goal, "nudge": bool(s.water.get("nudge", old.get("nudge", True))),
                          "time": t if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t) else "14:00"}
    if s.biofeedback is not None:
        old = library.load_settings().get("biofeedback") or {}
        b = s.biofeedback
        try:
            every = max(7, min(int(b.get("every_days", old.get("every_days", 14))), 60))
        except (TypeError, ValueError):
            every = 14
        patch["biofeedback"] = {**old, "enabled": bool(b.get("enabled", old.get("enabled"))), "every_days": every,
                                "unit": b.get("unit") if b.get("unit") in insights.BIO_UNITS else old.get("unit", "mmHg")}
    if s.pt_exercises is not None:
        patch["pt_exercises"] = _clean_pt(s.pt_exercises)
    if s.pt_focus is not None:
        patch["pt_focus"] = _clean_pt_focus(s.pt_focus)
    if s.equipment is not None:
        # "bodyweight" is always available; unknown names are dropped
        patch["equipment"] = sorted({e for e in s.equipment if e in library.EQUIPMENT_OPTIONS} | {"bodyweight"})
    if s.gear_notes is not None:
        patch["gear_notes"] = s.gear_notes.strip()[:2000]
    if s.weights is not None:
        patch["weights"] = progression.clean_weights(s.weights, progression.owned_weights())
    if s.garmin_adjust is not None:
        patch["garmin_adjust"] = s.garmin_adjust
    if s.sports is not None:
        patch["sports"] = [x for x, _ in SPORT_OPTIONS if x in s.sports]
    if s.season_start is not None:
        try:
            patch["season_start"] = datetime.date.fromisoformat(s.season_start).isoformat() if s.season_start else ""
        except ValueError:
            raise HTTPException(400, "The season date must look like 2026-12-01")
    if s.voice is not None and s.voice in tts.VOICES:
        patch["voice"] = s.voice
    if s.media_base_url is not None:
        url = s.media_base_url.strip().rstrip("/")
        if url and not url.startswith("https://"):
            raise HTTPException(400, "The media address must start with https://")
        patch["media_base_url"] = url
    if patch:
        library.save_settings(patch)
        planner.forget_replan()
    return get_settings()


@app.get("/api/claude")
def claude_state():
    return coach.login_state()


@app.post("/api/claude/login")
def claude_login():
    return coach.start_login()


class LoginCode(BaseModel):
    code: str


@app.post("/api/claude/code")
def claude_code(c: LoginCode):
    return coach.send_code(c.code)


@app.post("/api/claude/cancel")
def claude_cancel():
    return coach.cancel_login()


@app.post("/api/claude/logout")
def claude_logout():
    coach.logout()
    return coach.login_state()


@app.post("/api/report")
def make_report():
    _, error = coach.report()
    return {"ok": error is None, "error": error, "path": "/config/workout_tracker/progress_report.html"}


# --- Claude Terminal endpoints (unchanged from 0.1.x) ----------------------------------------------

class SymptomLog(BaseModel):
    rpe: int
    pelvic_floor_tightness: int
    kidney_flank_pain: int
    notes: str = ""


@app.get("/workout/today")
def get_todays_workout():
    """Claude Terminal can call this to see what the user is supposed to do today."""
    return todays_workout()


@app.post("/workout/log")
def log_symptoms(log: SymptomLog):
    """Claude Terminal can call this to log the user's symptom scores and force the engine to adapt."""
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        INSERT INTO daily_logs (date, completed, rpe, pelvic_floor_tightness, kidney_flank_pain, notes, executed_workout)
        VALUES (?, 1, ?, ?, ?, ?, ?)
    """, (history.local_today(), log.rpe, log.pelvic_floor_tightness, log.kidney_flank_pain, log.notes, "{}"))
    conn.commit()
    conn.close()
    return {"status": "success", "message": "Symptoms logged. Tomorrow's workout has been auto-regulated."}
