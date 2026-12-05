"""Add-on options from /data/options.json (env vars override for local dev)."""
import json
import os
import re

OPTIONS_PATH = os.getenv("OPTIONS_PATH", "/data/options.json")

WEEK_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
WEEKLY_SECTIONS = ("workouts", "money", "meals", "ski")
_HHMM = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")

_DEFAULTS = {
    "notify_service": "", "morning_notification": True, "morning_time": "07:00",
    "refresh_seconds": 60, "calendars": [], "weather_entity": "",
    "shopping_list": "todo.shopping_list", "api_token": "",
    "weekly_notification": True, "weekly_day": "sun", "weekly_time": "18:00",
    "weekly_sections": list(WEEKLY_SECTIONS),
}


def options():
    opts = dict(_DEFAULTS)
    try:
        with open(OPTIONS_PATH) as f:
            # strip: a token pasted with a trailing newline would break the HTTP headers it goes into
            opts.update({k: v.strip() if isinstance(v, str) else v for k, v in json.load(f).items()
                         if v not in (None, "") and not (isinstance(v, str) and not v.strip())})
    except (OSError, ValueError):
        pass
    try:
        opts["refresh_seconds"] = min(600, max(30, int(opts["refresh_seconds"])))
    except (TypeError, ValueError):
        opts["refresh_seconds"] = 60
    cals = opts.get("calendars")
    opts["calendars"] = [c.strip() for c in cals if isinstance(c, str) and c.strip()] if isinstance(cals, list) else []
    # The weekly look: a day and time Home Assistant has already checked, but a hand-edited options.json falls back
    day = str(opts.get("weekly_day") or "").strip().lower()[:3]
    opts["weekly_day"] = day if day in WEEK_DAYS else _DEFAULTS["weekly_day"]
    if not _HHMM.match(str(opts.get("weekly_time") or "")):
        opts["weekly_time"] = _DEFAULTS["weekly_time"]
    want = opts.get("weekly_sections")
    want = [str(s).strip().lower() for s in want] if isinstance(want, list) else []
    # Empty (or nothing known) means all of them, like Calendars
    opts["weekly_sections"] = [s for s in WEEKLY_SECTIONS if s in want] or list(WEEKLY_SECTIONS)
    return opts
