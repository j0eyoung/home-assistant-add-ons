"""api.py: who may call what inside Home Assistant, and the checks on what gets saved."""
import pytest

import advisor
import db
import ranking
import resorts
import scheduler
from conftest import TUESDAY

INGRESS = "172.30.32.2"
OTHER_ADDON = "172.30.33.7"
LAN = "192.168.1.20"


@pytest.fixture
def quiet_ranking(monkeypatch):
    monkeypatch.setattr(ranking, "best_days", lambda *a, **k: [])
    monkeypatch.setattr(ranking, "powder_alerts", lambda *a, **k: [])


# ---------------------------------------------------------------- only Home Assistant
def test_outside_home_assistant_everything_is_open(client, quiet_ranking):
    assert client.get("/api/settings").status_code == 200
    assert client.get("/api/best-days").status_code == 200


def test_home_assistants_own_pages_get_everything(monkeypatch, client_from, quiet_ranking):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "t")
    c = client_from(INGRESS)
    assert c.get("/api/settings").status_code == 200
    assert c.put("/api/settings", json={"arrive_by": "09:00"}).json()["arrive_by"] == "09:00"
    assert c.get("/api/days").status_code == 200


@pytest.mark.parametrize("path", ["/api/best-days", "/api/briefing", "/api/outlook?days=2", "/api/gear"])
def test_other_add_ons_may_read_forecasts_and_picks(monkeypatch, client_from, quiet_ranking, path):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "t")
    assert client_from(OTHER_ADDON).get(path).status_code == 200


@pytest.mark.parametrize("method, path", [
    ("GET", "/api/settings"), ("GET", "/api/garmin"), ("GET", "/api/claude"), ("GET", "/api/map"),
    ("GET", "/api/traffic/debug"), ("GET", "/api/days"), ("GET", "/api/daily-snow?refresh=true"),
    ("GET", "/"), ("POST", "/api/days"), ("PUT", "/api/settings"), ("PUT", "/api/resorts"),
    ("POST", "/api/garmin/disconnect"), ("DELETE", "/api/days/1"),
])
def test_other_add_ons_cant_change_anything_or_read_private_settings(monkeypatch, client_from, method, path):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "t")
    r = client_from(OTHER_ADDON).request(method, path, json={})
    assert r.status_code == 403 and r.json()["detail"] == "Open Ski Assistant from Home Assistant."


@pytest.mark.parametrize("ip", [LAN, "172.30.34.1", "testclient"])
def test_nothing_outside_home_assistants_network_gets_in(monkeypatch, client_from, quiet_ranking, ip):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "t")
    assert client_from(ip).get("/api/best-days").status_code == 403


# ---------------------------------------------------------------- season log
def test_a_ride_day_is_saved_and_listed(client, clock):
    r = client.post("/api/days", json={"date": "2026-12-01", "resort_id": "copper", "equipment": "ski",
                                       "vertical_ft": 12000, "notes": "Bouncing off groomers"})
    assert r.status_code == 200
    day_id = r.json()["id"]
    assert [d["id"] for d in client.get("/api/days").json()] == [day_id]
    assert client.patch(f"/api/days/{day_id}", json={"equipment": "board"}).status_code == 200
    assert client.get("/api/days").json()[0]["equipment"] == "board"
    assert client.delete(f"/api/days/{day_id}").json() == {"ok": True}
    assert client.get("/api/days").json() == []


def test_a_day_logged_today_sends_the_drying_reminder(client, clock, monkeypatch):
    sent = []
    monkeypatch.setattr(scheduler, "drying_reminder", sent.append)
    client.post("/api/days", json={"date": TUESDAY.isoformat(), "resort_id": "copper", "equipment": "board"})
    client.post("/api/days", json={"date": "2026-12-01", "resort_id": "copper", "equipment": "board"})
    assert sent == ["Copper Mountain"]


@pytest.mark.parametrize("body", [
    {"date": "2026-02-30", "resort_id": "copper", "equipment": "ski"},
    {"date": "next tuesday", "resort_id": "copper", "equipment": "ski"},
    {"date": "2026-12-01", "resort_id": "copper", "equipment": "ski", "vertical_ft": -5},
    {"date": "2026-12-01", "resort_id": "x" * 101, "equipment": "ski"},
])
def test_days_that_arent_real_are_refused(client, body):
    assert client.post("/api/days", json=body).status_code == 422
    assert db.q("SELECT * FROM days") == []


def test_equipment_must_be_board_or_skis(client):
    assert client.post("/api/days", json={"date": "2026-12-01", "resort_id": "copper", "equipment": "sled"}
                       ).status_code == 400
    assert client.patch("/api/days/1", json={"equipment": "sled"}).status_code == 400
    assert client.post("/api/gear", json={"date": "2026-12-01", "equipment": "ski", "kind": "polish"}
                       ).status_code == 400
    assert client.post("/api/gear", json={"date": "2026-12-01", "equipment": "ski", "kind": "wax"}
                       ).status_code == 200


def test_going_saves_the_plan_even_outside_home_assistant(client, clock):
    r = client.post("/api/going", json={"date": "2026-12-09", "resort_id": "abasin"})
    assert "Saved" in r.json()["note"]
    assert db.q("SELECT date, resort_id FROM plans") == [{"date": "2026-12-09", "resort_id": "abasin"}]
    assert client.post("/api/going", json={"date": "2026-13-01", "resort_id": "abasin"}).status_code == 422


# ---------------------------------------------------------------- resorts
@pytest.mark.parametrize("rid", ["../settings", "a b", "", "x" * 61, 7])
def test_resort_ids_cant_reach_outside_the_trail_map_folder(client, rid):
    item = {"id": rid, "name": "X", "lat": 39, "lon": -105, "base_ft": 9000, "summit_ft": 12000}
    r = client.put("/api/resorts", json=[item])
    assert r.status_code == 400
    assert [x["id"] for x in resorts.load()] == [x["id"] for x in resorts.DEFAULT_RESORTS]


def test_a_resort_list_is_saved_when_complete(client):
    item = {"id": "loveland", "name": "Loveland", "lat": 39.68, "lon": -105.9, "base_ft": 10800, "summit_ft": 13010}
    assert client.put("/api/resorts", json=[{k: v for k, v in item.items() if k != "lat"}]).status_code == 400
    assert [x["id"] for x in client.put("/api/resorts", json=[item]).json()] == ["loveland"]


def test_unknown_resorts_and_bands(client):
    assert client.get("/api/resort/nowhere").status_code == 404
    assert client.get("/api/resort/nowhere/trailmap").status_code == 404
    assert client.get("/api/resort/copper?band=moon").status_code == 400


# ---------------------------------------------------------------- Claude and the Daily Briefing
def test_ask_needs_claude_connected_first(client, monkeypatch):
    monkeypatch.setattr(advisor, "available", lambda: False)
    r = client.post("/api/ask", json={"question": "Where Saturday?"})
    assert r.status_code == 400 and "Connect Claude" in r.json()["detail"]


def test_the_briefing_text_for_the_daily_briefing(client, monkeypatch):
    monkeypatch.setattr(ranking, "best_days", lambda *a, **k: [
        {"resort": "Broken", "error": "forecast failed"},
        {"resort": "Copper Mountain", "fresh_in": 8.0, "tmax_f": 22.4, "gust_mph": 18.6, "leave": {"leave_at": "06:10"}}])
    monkeypatch.setattr(ranking, "powder_alerts", lambda *a, **k: [
        {"resort": "Copper Mountain", "snow_in": 9.5, "first_day": "2026-12-08"}])
    assert client.get("/api/briefing").text == (
        "Best ski pick today: Copper Mountain (8.0 in fresh, high 22F, gusts 19 mph). Leave by 06:10.\n"
        "Powder alert: Copper Mountain 9.5 in from 2026-12-08.")


def test_the_briefing_says_so_when_theres_nothing(client, quiet_ranking):
    assert client.get("/api/briefing").text == "No ski data right now."


def test_the_page_links_its_files_with_the_add_on_version(client):
    import api
    page = client.get("/").text
    assert "__V__" not in page
    assert f'static/ds/ds.css?v={api.VERSION}' in page and f'static/app.js?v={api.VERSION}' in page
    assert api.VERSION != "dev"
