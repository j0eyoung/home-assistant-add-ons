"""entities.py and scheduler.sensor_entities: the ski entities in Home Assistant, over MQTT discovery or, without
a broker, as plain states."""
import json

import pytest

import entities
import ha
import ranking
import scheduler
import season
from conftest import TUESDAY


class FakeMQTT:
    def __init__(self):
        self.sent = []   # (topic, payload, qos, retain)

    def publish(self, topic, payload, qos=0, retain=False):
        self.sent.append((topic, payload, qos, retain))

    def last(self, topic):
        return next(p for t, p, *_ in reversed(self.sent) if t == topic)


class FakeHA:
    def __init__(self, mqtt=None):
        self.mqtt = mqtt          # what /services/mqtt answers, or an Exception
        self.states = []          # set_state writes
        self.deleted = []

    def __call__(self, method, url, body=None, timeout=10):
        if url == f"{ha.SUPERVISOR}/services/mqtt":
            if isinstance(self.mqtt, Exception):
                raise self.mqtt
            return {"result": "ok", "data": self.mqtt}
        if method == "POST" and url.startswith(f"{ha.CORE}/states/"):
            self.states.append((url.rsplit("/", 1)[1], body["state"], body["attributes"]))
            return {}
        if method == "DELETE" and url.startswith(f"{ha.CORE}/states/"):
            self.deleted.append(url.rsplit("/", 1)[1])
            return {}
        raise AssertionError(f"unexpected Home Assistant call: {method} {url}")


@pytest.fixture
def home(monkeypatch):
    """home(mqtt={...}) is Home Assistant with that broker (None: no Mosquitto add-on); returns (fake_ha, connects)."""
    def _make(mqtt=None, connect_error=None):
        fake = FakeHA(mqtt if mqtt is not None else OSError("400: no MQTT service"))
        connects = []

        def connect(cfg):
            connects.append(cfg)
            if connect_error:
                raise connect_error
            return FakeMQTT()
        monkeypatch.setenv("SUPERVISOR_TOKEN", "t")
        monkeypatch.setattr(ha, "_call", fake)
        monkeypatch.setattr(entities, "_connect", connect)
        monkeypatch.setitem(entities._mqtt, "client", None)
        return fake, connects
    return _make


BROKER = {"host": "core-mosquitto", "port": 1883, "username": "addons", "password": "pw", "ssl": False}
SAMPLE = [entities.entity("sensor", "best_bet", "Best bet", "mdi:ski", "Copper Mountain", {"fresh_in": 8.0}),
          entities.entity("sensor", "days_this_season", "Days this season", "mdi:snowflake", 4, unit="days"),
          entities.entity("binary_sensor", "powder_day", "Powder day", "mdi:snowflake-alert", True)]


# ---------------------------------------------------------------- MQTT discovery
def test_with_a_broker_the_entities_are_made_through_mqtt_discovery(home):
    fake, connects = home(BROKER)
    assert entities.publish(SAMPLE) == "mqtt"
    assert connects == [BROKER] and fake.states == []
    mq = entities._mqtt["client"]
    cfg = json.loads(mq.last("homeassistant/sensor/ski_assistant/best_bet/config"))
    assert cfg["unique_id"] == "ski_assistant_best_bet"
    assert cfg["default_entity_id"] == "sensor.ski_best_bet"
    assert cfg["state_topic"] == "ski_assistant/best_bet/state"
    assert cfg["availability_topic"] == "ski_assistant/status"
    assert cfg["device"]["identifiers"] == ["ski_assistant"]
    assert mq.last("ski_assistant/best_bet/state") == "Copper Mountain"
    assert json.loads(mq.last("ski_assistant/best_bet/attributes")) == {"fresh_in": 8.0}
    assert json.loads(mq.last("homeassistant/sensor/ski_assistant/days_this_season/config")
                      )["unit_of_measurement"] == "days"
    powder = json.loads(mq.last("homeassistant/binary_sensor/ski_assistant/powder_day/config"))
    assert powder["default_entity_id"] == "binary_sensor.ski_powder_day" and powder["payload_on"] == "on"
    assert mq.last("ski_assistant/powder_day/state") == "on"
    assert all(retain and qos == 1 for _, _, qos, retain in mq.sent)   # back straight after a restart


def test_the_old_plain_states_are_cleared_once_so_the_entity_ids_stay_the_same(home):
    fake, connects = home(BROKER)
    entities.publish(SAMPLE)
    entities.publish(SAMPLE)
    assert fake.deleted == ["sensor.ski_best_bet", "sensor.ski_days_this_season", "binary_sensor.ski_powder_day"]
    assert len(connects) == 1     # one connection, kept


def test_without_a_broker_they_are_plain_states_as_before(home):
    fake, connects = home(None)
    assert entities.publish(SAMPLE) == "states"
    assert connects == [] and fake.deleted == []
    by = {e: (s, a) for e, s, a in fake.states}
    assert by["sensor.ski_best_bet"] == ("Copper Mountain", {"friendly_name": "Ski: best bet", "icon": "mdi:ski",
                                                             "fresh_in": 8.0})
    assert by["sensor.ski_days_this_season"][1]["unit_of_measurement"] == "days"
    assert by["binary_sensor.ski_powder_day"][0] == "on"


def test_an_unreachable_broker_falls_back_and_is_tried_again_next_time(home):
    fake, connects = home(BROKER, connect_error=ConnectionRefusedError("refused"))
    assert entities.publish(SAMPLE) == "states"
    assert entities.publish(SAMPLE) == "states"
    assert len(connects) == 2 and len(fake.states) == 6


def test_outside_home_assistant_nothing_connects(monkeypatch):
    monkeypatch.setitem(entities._mqtt, "client", None)
    assert entities.client() is None


# ---------------------------------------------------------------- what the sensors say
def _row(rid, name, fresh, **kw):
    return {"id": rid, "resort": name, "score": 70, "fresh_in": fresh, "leave": {"leave_at": "06:05"}, **kw}


@pytest.fixture
def picks(monkeypatch, clock):
    def _set(today_rows, outlook=None):
        monkeypatch.setattr(ranking, "best_days", lambda *a, **k: today_rows)
        monkeypatch.setattr(ranking, "outlook", lambda *a, **k: outlook or {"days": [], "best_date": None})
    return _set


def by_key(ents):
    return {e["key"]: e for e in ents}


def test_powder_day_is_on_when_the_top_open_pick_has_the_alert_depth(picks):
    picks([_row("closed", "Closed", 20, not_open=True), _row("copper", "Copper Mountain", 6.0)])
    p = by_key(scheduler.sensor_entities())["powder_day"]
    assert p["state"] is True and p["attributes"]["resort"] == "Copper Mountain"
    assert p["attributes"]["threshold_in"] == 6


def test_powder_day_is_off_below_the_alert_depth_or_with_no_picks(picks):
    picks([_row("copper", "Copper Mountain", 5.9)])
    assert by_key(scheduler.sensor_entities())["powder_day"]["state"] is False
    picks([{"resort": "X", "error": "forecast failed"}])
    ents = by_key(scheduler.sensor_entities())
    assert ents["powder_day"]["state"] is False and "best_today" not in ents


def test_best_bet_and_days_this_season(picks, monkeypatch):
    monkeypatch.setattr(ha, "panel_url", lambda: "/hassio/ingress/abc_ski_assistant")
    when = TUESDAY.replace(day=10).isoformat()
    picks([_row("copper", "Copper Mountain", 1)], {"best_date": when, "days": [
        {"date": when, "resort": "Arapahoe Basin", "fresh_in": 9.0, "tmax_f": 21.6, "gust_mph": 24.4,
         "leave": {"leave_at": "13:05", "drive_min": 95}, "next_best": "Copper Mountain"}]})
    season.add_day("2026-12-01", "copper", "ski")
    ents = by_key(scheduler.sensor_entities())
    bet = ents["best_bet"]
    assert bet["state"] == "Arapahoe Basin"
    assert bet["attributes"] == {"date": when, "day": "Thursday", "fresh_in": 9.0, "high_f": 22, "gust_mph": 24,
                                 "leave_at": "1:05 pm", "drive": "1 hr 35 min", "next_best": "Copper Mountain",
                                 "panel": "/hassio/ingress/abc_ski_assistant"}
    assert ents["days_this_season"]["state"] == 1 and ents["days_this_season"]["unit"] == "days"
    assert ents["best_today"]["attributes"] == {"score": 70, "fresh_in": 1, "leave_at": "06:05"}
