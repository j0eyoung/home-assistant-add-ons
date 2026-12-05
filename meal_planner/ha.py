"""Home Assistant bridge (Supervisor proxy): the shopping list's to-do sync, the prep reminder, and reading one
entity's state (the training-day link)."""
import json
import math
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request

import config
import db
import grocery

SUPERVISOR_CORE = "http://supervisor/core/api"
NEEDS, DONE, GONE = "needs_action", "completed", "gone"
_TODO_RE = re.compile(r"^todo\.[a-z0-9_]+$")
_SERVICE_RE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
_ENTITY_RE = _SERVICE_RE                    # sensor.workout_today has the same shape
_sync_lock = threading.Lock()


def _base():
    # Inside the add-on this is always the Supervisor's proxy with the add-on's own token. MEAL_PLANNER_HA_URL and
    # MEAL_PLANNER_HA_TOKEN only exist to point a local test run at a mock Home Assistant; the add-on never sets them.
    return (os.getenv("MEAL_PLANNER_HA_URL") or SUPERVISOR_CORE).rstrip("/")


def _token():
    return os.getenv("SUPERVISOR_TOKEN") or os.getenv("MEAL_PLANNER_HA_TOKEN") or ""


class HAError(RuntimeError):
    """Home Assistant answered with an HTTP error; .status is the code."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _message(e):
    if e.code in (401, 403):
        return "Home Assistant turned the add-on away. Restart the add-on and try again."
    try:
        text = e.read().decode("utf-8", "ignore")[:300]
    except Exception:
        text = ""
    try:
        text = json.loads(text).get("message") or text
    except (ValueError, AttributeError):
        pass
    text = str(text).strip()
    return f"Home Assistant said: {text}" if text else f"Home Assistant answered with an error ({e.code})."


def _call(method, path, body=None, timeout=10):
    token = _token()
    if not token:
        raise RuntimeError("Not running inside Home Assistant.")
    req = urllib.request.Request(_base() + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        raise HAError(e.code, _message(e))
    except OSError:                          # URLError, refused, timed out
        raise RuntimeError("Can't reach Home Assistant right now. Try again in a minute.")
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def get_state(entity_id):
    """One entity's state from Home Assistant, read only: {"state": ..., "attributes": {...}}, or None when it
    can't be read (no such entity, Home Assistant not reachable, not running inside Home Assistant). Never raises:
    what reads it (the training-day link) is optional and the planner must work without it."""
    ent = str(entity_id or "").strip().lower()
    if not _ENTITY_RE.match(ent):
        return None
    try:
        st = _call("GET", "/states/" + urllib.parse.quote(ent), timeout=5)
    except Exception:
        return None
    return st if isinstance(st, dict) and isinstance(st.get("state"), str) else None


# --- To-do list sync -------------------------------------------------------------------------------------------

def todo_entity():
    ent = str(config.options().get("todo_entity") or "").strip().lower()
    if not _TODO_RE.match(ent):
        raise RuntimeError(f'"{ent}" is not a to-do list. On the add-on\'s Configuration tab, set the to-do list '
                           "(todo_entity) to one like todo.shopping_list.")
    return ent


def check_todo(ent):
    """A clear message when the list is missing or down, instead of Home Assistant quietly ignoring the calls."""
    try:
        st = _call("GET", "/states/" + urllib.parse.quote(ent))
    except HAError as e:
        if e.status == 404:
            raise RuntimeError(f"Home Assistant has no to-do list called {ent}. Check the to-do list name "
                               "(todo_entity) on the add-on's Configuration tab.")
        raise
    if (st or {}).get("state") == "unavailable":
        raise RuntimeError(f"The to-do list {ent} is unavailable in Home Assistant right now. Try again later.")


def todo_items(ent):
    """{summary: status} of what is on the list now, or None when Home Assistant can't say (an older version)."""
    try:
        out = _call("POST", "/services/todo/get_items?return_response", {"entity_id": ent}) or {}
    except HAError:
        return None
    items = (((out.get("service_response") or {}) if isinstance(out, dict) else {}).get(ent) or {}).get("items")
    if not isinstance(items, list):
        return None
    return {str(i["summary"]): i.get("status") for i in items if isinstance(i, dict) and i.get("summary")}


def todo_text(g):
    """'Chicken thighs (2 lb) [King Soopers]': the same text 0.3.1 sent, so items already on the list are found."""
    q = g.get("qty")
    q = q if isinstance(q, (int, float)) and math.isfinite(q) and q > 0 else 0
    qty = f"{q:g} {g.get('unit') or ''}".strip() if q else ""
    return f"{g['name']}{f' ({qty})' if qty else ''} [{grocery.STORE_LABEL.get(g.get('store'), 'Other')}]"


def _service(name, data):
    return _call("POST", f"/services/todo/{name}", data)


def _try_item(name, data):
    """update_item / remove_item. False when the item is no longer there (removed in Home Assistant)."""
    try:
        _service(name, data)
        return True
    except HAError as e:
        if e.status in (400, 404, 500):
            return False
        raise


def sync_grocery():
    """Make the Home Assistant to-do list match the shopping list: new items are added, items ticked in the planner
    are ticked off there too (and put back when unticked), and items that left the planner's list are removed.
    Only items this add-on put on the list are ever changed; what was added by voice or by hand is left alone, and
    an item someone removed in Home Assistant is not sent again. Returns how many of each it did."""
    with _sync_lock:
        ent = todo_entity()
        check_todo(ent)
        rows = db.rows("SELECT name, qty, unit, store, checked, synced FROM grocery")
        want = {}
        for g in rows:                       # the same item twice counts once; still to get wins
            t = todo_text(g)
            want[t] = NEEDS if not g["checked"] else want.get(t, DONE)
        state = db.get_setting("ha_todo") or {}
        if state.get("entity") == ent and isinstance(state.get("items"), dict):
            sent = dict(state["items"])
        elif not state:                      # first sync since 0.3.1, which sent items without keeping their text
            sent = {todo_text(g): NEEDS for g in rows if g["synced"] and not g["checked"]}
        else:
            sent = {}                        # the list setting changed: start fresh, never touch the old list
        have = todo_items(ent)
        n = {"added": 0, "ticked": 0, "reopened": 0, "removed": 0}
        try:
            for t, status in want.items():
                if t not in sent:
                    if status == DONE:
                        continue             # bought before it was ever sent
                    if have is None or t not in have:
                        _service("add_item", {"entity_id": ent, "item": t})
                        n["added"] += 1
                    sent[t] = NEEDS          # already on the list: taken over as it is
                elif sent[t] not in (status, GONE):
                    if have is not None and t not in have:
                        sent[t] = GONE
                    elif _try_item("update_item", {"entity_id": ent, "item": t, "status": status}):
                        n["ticked" if status == DONE else "reopened"] += 1
                        sent[t] = status
                    else:
                        sent[t] = GONE
            for t in [t for t in sent if t not in want]:
                if sent[t] != GONE and (have is None or t in have) and _try_item("remove_item", {"entity_id": ent, "item": t}):
                    n["removed"] += 1
                del sent[t]
        finally:                             # keep what was done even if Home Assistant dropped out half way
            db.set_setting("ha_todo", {"entity": ent, "items": sent})
        n["synced"] = sum(n.values())
        return n


# --- Notifications ----------------------------------------------------------------------------------------------

def notify(message, title="Meal prep"):
    svc = str(config.options()["notify_service"] or "").strip().lower()
    if svc and "." not in svc:
        svc = "notify." + svc            # "mobile_app_pixel" -> "notify.mobile_app_pixel"
    if not svc:
        return
    if not _SERVICE_RE.match(svc):
        raise RuntimeError(f'"{svc}" is not a notify service. Use one like notify.mobile_app_pixel.')
    _call("POST", "/services/" + svc.replace(".", "/", 1), {"title": title, "message": message})
