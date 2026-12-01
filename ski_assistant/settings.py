"""User settings in one small JSON file (rewritten only when the user saves)."""
import json
import os
import re

PATH = os.getenv("SETTINGS_PATH", "/config/ski_settings.json")

DEFAULTS = {
    # Departure points for drive time. Home is a placeholder (downtown Denver): edit it in Settings.
    "departures": [{"name": "Home", "lat": 39.7392, "lon": -104.9903}],
    "default_departure": "Home",
    "arrive_by": "08:30",          # when you want to be at the lifts
    "buffer_min": 20,              # parking, boots, lift line
    "wax_every_days": {"board": 5, "ski": 5},
    "tune_every_days": {"board": 15, "ski": 15},
    # Home Assistant tie-ins; leave blank to skip
    "phone_service": "",           # e.g. mobile_app_pixel
    "tts_entity": "",              # e.g. tts.home_assistant_cloud
    "speaker_entity": "",          # media_player to announce on
    "powder_lights": [],           # light/switch entities to turn on for a powder morning
    "wake_time": "06:30",
    "tracker_entity": "",          # device_tracker for your phone
    "climate_entity": "",
    "normal_temp_f": 68,
    "drying_reminder": True,
    "weekend_outlook": True,       # Thursday evening phone note: best weekend day and when to leave
    "outlook_time": "18:00",
    "storm_alerts": True,          # storm trending up (next-5-day total jumps and the models agree)
    "packing_todo": "",            # to-do list entity for the packing list, e.g. todo.ski_packing (blank = shopping list)
    "waze_sensors": {},            # {resort_id: sensor.entity_id}; empty = match Waze sensors by name
    "calendar_entity": "",         # calendar.* to skip days you're busy (timed events 8am-3pm); blank = off
}


TIMES = ("arrive_by", "wake_time", "outlook_time")


def _hhmm(v, default):
    """'6:30' -> '06:30'. The scheduler compares times as text, so '6:30' would never come round."""
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(v or ""))
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    return default


def load():
    s = json.loads(json.dumps(DEFAULTS))
    try:
        with open(PATH, encoding="utf-8") as f:
            saved = json.load(f)
        if isinstance(saved, dict):
            s.update(saved)
    except (OSError, ValueError):
        pass
    for k in TIMES:
        s[k] = _hhmm(s.get(k), DEFAULTS[k])
    deps = [d for d in s.get("departures") or [] if isinstance(d, dict) and d.get("name")
            and isinstance(d.get("lat"), (int, float)) and isinstance(d.get("lon"), (int, float))]
    s["departures"] = deps or json.loads(json.dumps(DEFAULTS["departures"]))
    # A number box left as text comes back as null (NaN): fall back rather than break leave times and upkeep
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v == v
    for k in ("buffer_min", "normal_temp_f"):
        if not num(s.get(k)):
            s[k] = DEFAULTS[k]
    for k in ("wax_every_days", "tune_every_days"):
        v = s.get(k) if isinstance(s.get(k), dict) else {}
        s[k] = {eq: v[eq] if num(v.get(eq)) else DEFAULTS[k][eq] for eq in ("board", "ski")}
    return s


def save(patch):
    s = load()
    for k, v in patch.items():
        if k in DEFAULTS:
            s[k] = v
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=1)
    return s


def departure(name=None):
    s = load()
    name = name or s["default_departure"]
    deps = s["departures"]
    return next((d for d in deps if d["name"] == name), deps[0])
