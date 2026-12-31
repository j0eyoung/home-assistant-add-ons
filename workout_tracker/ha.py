"""Home Assistant: sensors for today's workout and your streak, and a morning check-in reminder to your phone.

The add-on talks to Home Assistant through the Supervisor (SUPERVISOR_TOKEN, given to add-ons with
homeassistant_api: true), so there is nothing to set up except picking your phone in Settings."""
import json
import math
import os
import re
import urllib.error
import urllib.parse
import urllib.request

CORE = "http://supervisor/core/api"
SUPERVISOR = "http://supervisor"


def _token():
    return os.getenv("SUPERVISOR_TOKEN", "")


def available():
    return bool(_token())


def _call(method, url, body=None, timeout=10):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {_token()}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw else None


def set_state(entity_id, state, attributes):
    """Creates or updates a sensor (it lives until Home Assistant restarts; the add-on refreshes it every few minutes)."""
    return _call("POST", f"{CORE}/states/{entity_id}", {"state": str(state)[:255], "attributes": attributes})


def notify_services():
    """Phone notification services from the Home Assistant companion app, e.g. ["mobile_app_joes_pixel"]."""
    try:
        for domain in _call("GET", f"{CORE}/services") or []:
            if domain.get("domain") == "notify":
                names = sorted(domain.get("services", {}).keys())
                return [n for n in names if n.startswith("mobile_app")] + [n for n in names if not n.startswith("mobile_app")]
    except Exception:
        pass
    return []


_ENTITY_ID = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")


def valid_entity_id(entity_id):
    """A Home Assistant entity id like sensor.withings_weight (nothing else goes into a Home Assistant address)."""
    return bool(_ENTITY_ID.match(str(entity_id or "")))


def entity(entity_id):
    """One entity's state as {"state", "attributes"}, or None."""
    if not valid_entity_id(entity_id):
        return None
    try:
        return _call("GET", f"{CORE}/states/{entity_id}")
    except Exception:
        return None


def _states(domain):
    try:
        return [s for s in (_call("GET", f"{CORE}/states") or []) if s.get("entity_id", "").startswith(domain + ".")]
    except Exception:
        return []


def history(entity_ids, start_iso):
    """{entity_id: [(timestamp, state)]} for changes since start (the state already set at start is left out,
    so a reading isn't copied again each time this is asked)."""
    entity_ids = [e for e in entity_ids if valid_entity_id(e)]
    if not entity_ids:
        return {}
    url = (f"{CORE}/history/period/{urllib.parse.quote(start_iso)}?filter_entity_id={','.join(entity_ids)}"
           "&minimal_response&no_attributes&skip_initial_state")
    out = {}
    for series in _call("GET", url, timeout=30) or []:
        if series:
            out[series[0].get("entity_id")] = [(p.get("last_changed") or p.get("last_updated"), p.get("state"))
                                                for p in series]
    return out


def persons():
    return [{"id": s["entity_id"], "name": s.get("attributes", {}).get("friendly_name") or s["entity_id"],
             "state": s.get("state")} for s in _states("person")]


def person_location(person_id):
    """(latitude, longitude, accuracy in metres) from the phone's Home Assistant app, or None."""
    p = entity(person_id) if person_id else None
    a = (p or {}).get("attributes") or {}
    if a.get("latitude") is None or a.get("longitude") is None:
        return None
    return float(a["latitude"]), float(a["longitude"]), float(a.get("gps_accuracy") or 0)


def distance_m(lat1, lon1, lat2, lon2):
    """Metres between two points (haversine)."""
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def geocode(address):
    """Up to 3 matches for an address from OpenStreetMap (Nominatim): [{"label", "lat", "lon"}]."""
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
        {"q": address, "format": "jsonv2", "limit": 3, "addressdetails": 0})
    req = urllib.request.Request(url, headers={"User-Agent": "AI-Workout-Tracker/1.0 (Home Assistant add-on)",
                                               "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=15) as r:
        rows = json.loads(r.read() or b"[]")
    return [{"label": x.get("display_name", ""), "lat": float(x["lat"]), "lon": float(x["lon"])} for x in rows]


_panel = {"url": None}


def panel_url():
    """Where a tapped notification opens: this add-on's page in Home Assistant."""
    if _panel["url"] is None:
        try:
            slug = (_call("GET", f"{SUPERVISOR}/addons/self/info") or {}).get("data", {}).get("slug")
            _panel["url"] = f"/hassio/ingress/{slug}" if slug else ""
        except Exception:
            _panel["url"] = ""
    return _panel["url"] or None


def direct_address():
    """This add-on's own address on the home network (host IP plus the published port), for the phone's home screen.
    {"url", "port", "host"}; url is None when the port isn't published in the add-on's Network settings. The port
    asks for the access key (access.py), so api.py adds the key to these addresses before the page shows them."""
    port, host = None, None
    try:
        net = (_call("GET", f"{SUPERVISOR}/addons/self/info") or {}).get("data", {}).get("network") or {}
        port = net.get("8501/tcp")
    except Exception:
        pass
    try:
        for iface in (_call("GET", f"{SUPERVISOR}/network/info") or {}).get("data", {}).get("interfaces", []):
            addrs = (iface.get("ipv4") or {}).get("address") or []
            if iface.get("primary") and addrs:
                host = addrs[0].split("/")[0]
                break
    except Exception:
        pass
    if not available():   # running outside Home Assistant (local testing)
        port = port or 8501
    return {"url": f"http://{host or 'homeassistant.local'}:{port}/" if port else None, "port": port,
            "host": host, "fallback": f"http://homeassistant.local:{port}/" if port and host else None}


def events(event_type, timeout=120):
    """Home Assistant's events of one type as they happen, each as its data. Runs until the connection drops (Home
    Assistant sends a "ping" every 50 s, so a silent connection is a dead one)."""
    req = urllib.request.Request(f"{CORE}/stream?restrict={urllib.parse.quote(event_type)}",
                                 headers={"Authorization": f"Bearer {_token()}", "Accept": "text/event-stream"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for line in r:
            if not line.startswith(b"data:"):
                continue
            try:
                event = json.loads(line[5:])
            except ValueError:          # "ping"
                continue
            if isinstance(event, dict) and event.get("event_type") == event_type:
                yield event.get("data") or {}


def notify(service, title, message, extra=None):
    """Sends a phone notification. `extra` is more for its "data": buttons ("actions"), a "tag" (a new notification
    with the same tag replaces the old one) or how urgent it is."""
    data = dict(extra or {})
    url = panel_url()
    if url:
        data.update(clickAction=url, url=url)   # Android uses clickAction, iPhone uses url
    return _call("POST", f"{CORE}/services/notify/{service}", {"title": title, "message": message, "data": data})
