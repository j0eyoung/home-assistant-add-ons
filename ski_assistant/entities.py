"""The ski entities in Home Assistant (sensor.ski_best_bet and the rest).

With an MQTT broker (the Mosquitto add-on), they are made through MQTT discovery: real entities with a unique id,
grouped under a "Ski Assistant" device, that can be renamed, put in an area and kept in history, and whose last
value is kept by the broker (retained), so they are back straight away after Home Assistant restarts. While the
add-on is stopped they show as unavailable instead of an old value.

Without a broker they are written as plain states over Home Assistant's API, as before 0.13.0: those have no
unique id and are gone after a Home Assistant restart until the next 15-minute update.

The first time MQTT is used, the old plain states are removed so the new entities keep the same entity ids
(sensor.ski_best_bet, not sensor.ski_best_bet_2) and the dashboard card in DOCS.md keeps working."""
import json
import threading

import db
import ha

DISCOVERY = "homeassistant"
BASE = "ski_assistant"
AVAILABILITY = f"{BASE}/status"
DEVICE = {"identifiers": [BASE], "name": "Ski Assistant", "manufacturer": "Home Assistant add-on",
          "model": "Ski Assistant"}

_lock = threading.Lock()
_mqtt = {"client": None}


def entity(component, key, name, icon, state, attributes=None, unit=None):
    """One entity to publish. component is "sensor" or "binary_sensor"; a binary sensor's state is a bool."""
    return {"component": component, "key": key, "name": name, "icon": icon, "state": state,
            "attributes": attributes or {}, "unit": unit}


def entity_id(e):
    return f"{e['component']}.ski_{e['key']}"


def _state_text(e):
    if e["component"] == "binary_sensor":
        return "on" if e["state"] else "off"
    return str(e["state"])[:255]


def broker():
    """The MQTT broker the Supervisor hands out (needs `services: mqtt:want`), or None when there isn't one."""
    try:
        data = (ha._call("GET", f"{ha.SUPERVISOR}/services/mqtt") or {}).get("data") or {}
    except Exception:
        return None
    return data if data.get("host") else None


def _connect(cfg):
    """A connected paho client that keeps itself connected and marks the entities online each time it (re)connects."""
    import paho.mqtt.client as mqtt

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=BASE)
    if cfg.get("username"):
        c.username_pw_set(cfg["username"], cfg.get("password") or None)
    if cfg.get("ssl"):
        c.tls_set()
    c.will_set(AVAILABILITY, "offline", qos=1, retain=True)
    c.on_connect = lambda client, userdata, flags, reason, props: client.publish(AVAILABILITY, "online", qos=1,
                                                                                 retain=True)
    c.connect(cfg["host"], int(cfg.get("port") or 1883), keepalive=60)
    c.loop_start()
    return c


def client():
    """The MQTT client, connecting on first use; None when there's no broker or it can't be reached (tried again
    at the next update)."""
    with _lock:
        if _mqtt["client"] is None and ha.available():
            cfg = broker()
            if cfg:
                try:
                    _mqtt["client"] = _connect(cfg)
                    print(f"[entities] publishing through MQTT at {cfg['host']}", flush=True)
                except Exception as e:
                    print(f"[entities] MQTT broker at {cfg.get('host')} unreachable ({e}); using plain states",
                          flush=True)
        return _mqtt["client"]


def discovery(e):
    """(topic, payload) of the MQTT discovery message for one entity."""
    topic = f"{BASE}/{e['key']}"
    cfg = {"name": e["name"], "unique_id": f"{BASE}_{e['key']}", "default_entity_id": entity_id(e),
           "state_topic": f"{topic}/state", "json_attributes_topic": f"{topic}/attributes",
           "availability_topic": AVAILABILITY, "icon": e["icon"], "device": DEVICE}
    if e["component"] == "binary_sensor":
        cfg |= {"payload_on": "on", "payload_off": "off"}
    if e["unit"]:
        cfg["unit_of_measurement"] = e["unit"]
    return f"{DISCOVERY}/{e['component']}/{BASE}/{e['key']}/config", cfg


def _remove_plain_states(entities):
    """Once: clear the plain states earlier versions wrote, so the MQTT entities can take their entity ids."""
    if not db.once("entities:mqtt_migrated"):
        return
    for e in entities:
        try:
            ha._call("DELETE", f"{ha.CORE}/states/{entity_id(e)}")
        except Exception:
            pass  # not there (a new install): nothing to clear


def publish(entities):
    """Publish every entity; returns "mqtt" or "states" (the way it went)."""
    c = client()
    if c is None:
        for e in entities:
            attrs = {"friendly_name": f"Ski: {e['name'].lower()}", "icon": e["icon"], **e["attributes"]}
            if e["unit"]:
                attrs["unit_of_measurement"] = e["unit"]
            ha.set_state(entity_id(e), _state_text(e), attrs)
        return "states"
    _remove_plain_states(entities)
    for e in entities:
        # Discovery is sent every time: Home Assistant ignores an unchanged one, and it comes back if the broker
        # lost its retained messages
        topic, cfg = discovery(e)
        c.publish(topic, json.dumps(cfg), qos=1, retain=True)
        c.publish(f"{BASE}/{e['key']}/attributes", json.dumps(e["attributes"]), qos=1, retain=True)
        c.publish(f"{BASE}/{e['key']}/state", _state_text(e), qos=1, retain=True)
    return "mqtt"
