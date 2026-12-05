"""Training-day link (optional, off by default): how hard today's workout is, read from the Workout Tracker
add-on's Home Assistant sensor, as a soft hint for the meals Claude writes for today.

Read only: one GET of the sensor's state. Nothing is written to Home Assistant or to the workout add-on. The sensor
covers TODAY only, so only today gets a hint; no other day's training is guessed. There are no nutrition goals or
protein targets here: the hint nudges portions and nothing checks the result.

The three numbers below are the whole policy. Change them here.
"""
import datetime
import re
import threading
import time

import config
import db
import ha

HEAVY_PORTION_PERCENT = 12      # heavy training day: meals about this much bigger than a usual portion
REST_PORTION_PERCENT = 10       # rest or recovery day: meals about this much smaller than a usual portion
HEAVY_CARDIO_MINUTES = 45       # a cardio day this long or longer counts as heavy; a shorter one changes nothing

HEAVY, MODERATE, REST = "heavy", "moderate", "rest"
CACHE_SECONDS = 120             # the Plan tab asks on every draw; Home Assistant is asked at most this often
_SETTING = "training_load_seen"  # the day's load as last read, so it is still known once the sensor says "Done"
_CARDIO_RE = re.compile(r"^cardio:\s*(\d+)\s*min")
_TEXT = {
    HEAVY: ("bigger portions, more protein",
            "Meals Claude writes for today get bigger portions, with more protein at dinner."),
    MODERATE: ("usual portions", "Usual portions today."),
    REST: ("lighter meals", "Meals Claude writes for today come out a little lighter."),
}
_cache = {"key": None, "at": 0.0, "value": None}
_lock = threading.Lock()


def _load(load, label):
    short, detail = _TEXT[load]
    return {"load": load, "label": label, "reason": f"{label}: {short}", "detail": detail}


def classify(state, earlier=None):
    """Workout Tracker's sensor.workout_today state -> {"load", "label", "reason", "detail"}, or None when it says
    nothing about today's training (no sensor, unavailable, a state this doesn't know).

    Strength day, or cardio of HEAVY_CARDIO_MINUTES or more: heavy. Shorter cardio: moderate (nothing changes).
    Rest day and Recovery day: rest. "Done" (today's workout is logged) no longer says what kind of day it was, so
    it keeps `earlier`, the load read before the workout was logged, and is None without one."""
    s = " ".join(str(state or "").lower().split())
    if s.startswith("strength"):
        return _load(HEAVY, "Strength day")
    if s.startswith("cardio"):
        m = _CARDIO_RE.match(s)
        if m and int(m.group(1)) >= HEAVY_CARDIO_MINUTES:
            return _load(HEAVY, "Long cardio day")
        return _load(MODERATE, "Cardio day")
    if s == "rest day":
        return _load(REST, "Rest day")
    if s == "recovery day":
        return _load(REST, "Recovery day")
    if s == "done" and isinstance(earlier, dict) and earlier.get("load") in _TEXT:
        return _load(earlier["load"], str(earlier.get("label") or "Training day"))
    return None


def prompt_line(load, date, slot=None):
    """The extra line for Claude's prompt: one meal (`slot` given) or that day inside a week plan. "" when there
    is nothing to change, so the prompt is exactly what it was without the link."""
    kind = (load or {}).get("load")
    if kind == HEAVY:
        if slot:
            return (f"Today is a hard training day: make each serving about {HEAVY_PORTION_PERCENT}% larger than a "
                    f"usual portion{' and make it protein-forward' if slot == 'dinner' else ''}.\n")
        return (f"{date} is a hard training day: make each serving of that day's meals about "
                f"{HEAVY_PORTION_PERCENT}% larger than a usual portion and make its dinner protein-forward.\n")
    if kind == REST:
        if slot:
            return (f"Today is a rest day: keep this meal a little lighter, each serving about "
                    f"{REST_PORTION_PERCENT}% smaller than a usual portion.\n")
        return (f"{date} is a rest day: keep that day's meals a little lighter, each serving about "
                f"{REST_PORTION_PERCENT}% smaller than a usual portion.\n")
    return ""


def _on(value):
    return value is True or str(value).strip().lower() in ("true", "1", "yes", "on")


def _fresh(st, day):
    """False when Home Assistant last heard from the sensor before today (the workout add-on is stopped and the
    sensor still shows an old day). True when it can't tell."""
    stamps = []
    for k in ("last_reported", "last_updated", "last_changed"):
        try:
            stamps.append(datetime.datetime.fromisoformat(str(st.get(k)).replace("Z", "+00:00")).astimezone())
        except (TypeError, ValueError):
            pass
    return not stamps or max(stamps).date().isoformat() >= day


def _read(entity, day):
    st = ha.get_state(entity)
    if not st or not _fresh(st, day):
        return None
    seen = db.get_setting(_SETTING) or {}
    load = classify(st["state"], seen if seen.get("date") == day and seen.get("entity") == entity else None)
    if load and str(st["state"]).strip().lower() != "done":
        now = {"date": day, "entity": entity, "load": load["load"], "label": load["label"]}
        if now != seen:                          # written only when the day's load changes: a few times a day
            db.set_setting(_SETTING, now)
    return load


def today():
    """Today's training load, or None when the link is off or the sensor says nothing. Never raises."""
    try:
        opts = config.options()
        if not _on(opts.get("training_load_sync")):
            return None
        entity = str(opts.get("training_load_entity") or "").strip().lower()
        day = datetime.date.today().isoformat()
        with _lock:
            if _cache["key"] == (entity, day) and time.monotonic() - _cache["at"] < CACHE_SECONDS:
                return _cache["value"]
        value = _read(entity, day)
        with _lock:
            _cache.update(key=(entity, day), at=time.monotonic(), value=value)
        return value
    except Exception as e:
        print(f"Training-day link failed: {e}", flush=True)
        return None


def for_date(date):
    """The load to plan `date` with: today's, and nothing for any other day."""
    return today() if date == datetime.date.today().isoformat() else None


def reset():
    """Forget the cached reading (used by the tests)."""
    with _lock:
        _cache.update(key=None, at=0.0, value=None)
