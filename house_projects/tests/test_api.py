import json
import os
import pathlib

import pytest

import db
import importer

ROOT = pathlib.Path(__file__).resolve().parent.parent


def item(client, room, **kw):
    body = {"room_id": room["id"], "name": "Bookcase", "status": "buy", "price": 100, "store": "Hardware Hut"} | kw
    r = client.post("/api/items", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def state(client):
    return client.get("/api/state").json()


def test_index_and_static(client):
    r = client.get("/")
    assert r.status_code == 200 and "__V__" not in r.text and "static/ds/ds.css" in r.text
    assert client.get("/static/ds/ds.css").status_code == 200
    assert client.get("/static/icon.png").status_code == 200


def test_room_crud_and_order(client):
    a = client.post("/api/rooms", json={"name": "Office"}).json()
    b = client.post("/api/rooms", json={"name": "Bathroom", "notes": "Black fixtures"}).json()
    assert [r["name"] for r in state(client)["rooms"]] == ["Office", "Bathroom"]
    client.post("/api/rooms/order", json={"ids": [b["id"], a["id"]]})
    assert [r["name"] for r in state(client)["rooms"]] == ["Bathroom", "Office"]
    assert client.patch(f"/api/rooms/{a['id']}", json={"name": "Study"}).json()["name"] == "Study"
    assert client.post("/api/rooms", json={"name": "  "}).status_code == 422
    assert client.delete(f"/api/rooms/{a['id']}").status_code == 200
    assert client.delete(f"/api/rooms/{a['id']}").status_code == 404


def test_item_validation(client, room):
    assert client.post("/api/items", json={"room_id": room["id"], "name": "x", "status": "maybe"}).status_code == 422
    assert client.post("/api/items", json={"room_id": room["id"], "name": "x", "link": "javascript:alert(1)"}).status_code == 422
    assert client.post("/api/items", json={"room_id": room["id"], "name": "x", "qty": 0}).status_code == 422
    assert client.post("/api/items", json={"room_id": room["id"], "name": "x", "price": -1}).status_code == 422
    assert client.post("/api/items", json={"room_id": 999, "name": "x"}).status_code == 404
    it = item(client, room, link="https://example.com/a")
    assert client.patch(f"/api/items/{it['id']}", json={"link": "ftp://x"}).status_code == 422
    # null clears a price, a missing field leaves it alone
    assert client.patch(f"/api/items/{it['id']}", json={"notes": "n"}).json()["price"] == 100
    assert client.patch(f"/api/items/{it['id']}", json={"price": None}).json()["price"] is None


def test_status_change_stamps_date_and_logs_drop(client, room):
    it = item(client, room, status="choose")
    p = client.patch(f"/api/items/{it['id']}", json={"status": "dropped"}).json()
    assert p["status"] == "dropped" and p["status_date"]
    decs = state(client)["decisions"]
    assert decs[-1]["text"] == "Dropped Bookcase." and decs[-1]["auto"] == 1


def test_alternates_swap_and_undo(client, room):
    it = item(client, room, status="choose", name="Oak bookcase", price=310.4)
    r = client.post(f"/api/items/{it['id']}/alternates", json={"name": "Pine bookcase", "price": 96.15}).json()
    alt = r["alternates"][0]
    used = client.post(f"/api/items/{it['id']}/use-alternate", json={"alternate_id": alt["id"]}).json()
    assert used["item"]["name"] == "Pine bookcase" and used["item"]["status"] == "buy"
    assert used["item"]["alternates"][0]["name"] == "Oak bookcase"
    assert state(client)["decisions"][-1]["text"] == "Picked Pine bookcase over Oak bookcase."
    undo = client.post(f"/api/items/{it['id']}/use-alternate", json={
        "alternate_id": alt["id"], "status": used["prev_status"], "remove_decision": used["decision_id"]}).json()
    assert undo["item"]["name"] == "Oak bookcase" and undo["item"]["status"] == "choose"
    assert state(client)["decisions"] == []
    assert client.delete(f"/api/alternates/{alt['id']}").json()["alternates"] == []


def test_measure_moves_item_to_buy(client, room):
    it = client.post("/api/items", json={"room_id": room["id"], "name": "Shoe rack", "status": "measure",
                                         "measures": ["Hall width", "Door swing"]}).json()
    ms = [m for m in state(client)["measures"] if m["item_id"] == it["id"]]
    assert len(ms) == 2
    r1 = client.patch(f"/api/measures/{ms[0]['id']}", json={"result": "40.25 in"}).json()
    assert r1["measure"]["done_on"] and r1["moved"] is None
    r2 = client.patch(f"/api/measures/{ms[1]['id']}", json={"result": "11.5 in"}).json()
    assert r2["moved"] == {"item_id": it["id"], "from": "measure", "to": "buy"}
    s = state(client)
    assert next(i for i in s["items"] if i["id"] == it["id"])["status"] == "buy"
    # blank result opens it again
    assert client.patch(f"/api/measures/{ms[1]['id']}", json={"result": ""}).json()["measure"]["done_on"] is None
    # room-level measure
    m = client.post("/api/measures", json={"room_id": room["id"], "what": "Closet floor"}).json()
    assert m["item_id"] is None and client.delete(f"/api/measures/{m['id']}").status_code == 200


def test_shop_tick_finish_undo(client, room):
    a = item(client, room, name="Hooks", store="Corner Shop", price=7.15, qty=2)
    b = item(client, room, name="Light", store="Hardware Hut ", price=52.3)
    c = item(client, room, name="Lamp", store="hardware hut", price=40)
    assert client.post("/api/shop/tick", json={"item_id": a["id"], "in_cart": True}).json()["in_cart"] == 1
    client.post("/api/shop/tick", json={"item_id": b["id"], "in_cart": True})
    client.post("/api/shop/tick", json={"item_id": c["id"], "in_cart": True})
    # ticks are on the server, so a second device sees them
    assert sum(i["in_cart"] for i in state(client)["items"]) == 3
    ids = client.post("/api/shop/finish", json={"store": "HARDWARE HUT"}).json()["ids"]
    assert sorted(ids) == sorted([b["id"], c["id"]])
    s = {i["id"]: i for i in state(client)["items"]}
    assert s[b["id"]]["status"] == "bought" and s[a["id"]]["status"] == "buy" and s[a["id"]]["in_cart"]
    client.post("/api/shop/undo-finish", json={"ids": ids})
    s = {i["id"]: i for i in state(client)["items"]}
    assert s[b["id"]]["status"] == "buy" and s[b["id"]]["in_cart"]
    # an item that left the list cannot be ticked
    client.patch(f"/api/items/{a['id']}", json={"status": "ordered"})
    assert client.post("/api/shop/tick", json={"item_id": a["id"], "in_cart": True}).status_code == 409


def test_rev_changes_on_write(client, room):
    r0 = client.get("/api/rev").json()["rev"]
    item(client, room)
    assert client.get("/api/rev").json()["rev"] > r0


def test_totals(client, room):
    item(client, room, name="A", price=100, qty=2, status="buy")            # planned 200
    item(client, room, name="B", price=50, status="bought")                  # planned+spent 50
    item(client, room, name="C", price=80, paid=60, status="installed")      # planned+spent 60 (paid wins)
    item(client, room, name="D", price=999, status="dropped")                # ignored
    item(client, room, name="E", price=200, source="gift", status="ordered") # gift, not Joe's money
    item(client, room, name="F", status="choose", price=None)                # no price yet
    t = state(client)["totals"]
    assert t["planned"] == 310 and t["spent"] == 110 and t["left"] == 200
    assert t["unpriced"] == 1 and t["gifts"] == 200
    assert t["counts"]["dropped"] == 1
    assert state(client)["rooms"][0]["totals"]["planned"] == 310


def test_auctions_and_settings(client, room):
    # sales tax starts at 0 until the user sets their own rate
    assert state(client)["settings"] == {"premium_pct": 13.0, "tax_pct": 0.0}
    a = client.post("/api/auctions", json={"title": "Oak bookcase", "lot": "A-1042", "room_id": room["id"],
                                           "current_bid": 15, "max_bid": 80, "closes_at": "2026-10-30T18:30"}).json()
    assert a["total_at_max"] == round(80 * 1.13, 2)
    client.put("/api/settings", json={"premium_pct": 10, "tax_pct": 5})
    assert state(client)["settings"] == {"premium_pct": 10.0, "tax_pct": 5.0}
    assert state(client)["auctions"][0]["total_at_max"] == round(80 * 1.10 * 1.05, 2)
    assert client.patch(f"/api/auctions/{a['id']}", json={"status": "won", "current_bid": 40}).json()["total_now"] == 46.2
    assert client.post("/api/auctions", json={"title": "x", "url": "data:text/html,hi"}).status_code == 422
    assert client.post("/api/auctions", json={"title": "x", "closes_at": "Thursday"}).status_code == 422
    assert client.post("/api/auctions", json={"title": "x", "room_id": 999}).status_code == 404
    assert client.put("/api/settings", json={"tax_pct": 150}).status_code == 422
    assert client.delete(f"/api/auctions/{a['id']}").status_code == 200


def test_decisions(client, room):
    d = client.post(f"/api/rooms/{room['id']}/decisions", json={"text": "Paint the door blue", "date": "2026-10-06"}).json()
    assert d["auto"] == 0 and d["date"] == "2026-10-06"
    assert client.patch(f"/api/decisions/{d['id']}", json={"text": "Paint the door blue (not green)"}).json()["text"].endswith("green)")
    assert client.post(f"/api/rooms/{room['id']}/decisions", json={"text": "x", "date": "06/10"}).status_code == 422
    assert client.delete(f"/api/decisions/{d['id']}").status_code == 200


def test_sample_import_export_round_trip(client):
    r = client.post("/api/sample").json()
    assert r["rooms_new"] == 3 and r["items_new"] == 10 and r["auctions_new"] == 1
    s = state(client)
    assert len(s["rooms"]) == 3 and len(s["items"]) == 10
    assert s["settings"]["tax_pct"] == 0          # the sample never sets anyone's sales tax
    fan = next(i for i in s["items"] if i["name"].startswith("Bookcase, 5 shelves"))
    assert fan["alternates"] and fan["status"] == "measure"
    auction = s["auctions"][0]
    assert auction["item_id"] == next(i["id"] for i in s["items"] if i["name"] == "Utility sink faucet, brushed nickel")
    # loading it again changes nothing (merge skips what is there)
    again = client.post("/api/sample").json()
    assert again["items_new"] == 0 and again["items_skipped"] == 10 and again["decisions_new"] == 0
    assert len(state(client)["items"]) == 10

    exported = client.get("/api/export")
    assert exported.headers["content-disposition"].startswith("attachment")
    data = exported.json()
    assert data["format"] == "house-projects" and len(data["rooms"]) == 3
    # replace needs confirm, keeps a backup, and gives back the same data
    assert client.post("/api/import", json={"data": data, "mode": "replace"}).status_code == 400
    res = client.post("/api/import", json={"data": data, "mode": "replace", "confirm": "replace"}).json()
    assert res["backup"].startswith("house-projects-")
    assert (pathlib.Path(db.DB_PATH).parent / "backups" / res["backup"]).exists()
    again = client.get("/api/export").json()
    for k in ("rooms", "auctions", "settings"):
        assert again[k] == data[k]


def test_import_preview_reports_problems(client):
    bad = {"format": "house-projects", "rooms": [{"name": "Hall", "items": [
        {"name": "Runner", "status": "wanted", "price": "cheap", "link": "javascript:x", "qty": 0},
        {"name": ""}]}], "auctions": [{"title": "Lot", "room": "Garage"}]}
    r = client.post("/api/import/preview", json={"data": bad}).json()
    assert r["ok"] is False
    text = " ".join(r["problems"])
    for bit in ("status 'wanted'", "price should be a number", "link must start", "qty", "name is empty",
                "room 'Garage'"):
        assert bit in text, bit
    assert client.post("/api/import", json={"data": bad}).status_code == 422
    assert client.post("/api/import/preview", json={"data": {"format": "other"}}).json()["ok"] is False


def test_import_merge_never_changes_existing(client, room):
    it = item(client, room, name="Fan", price=100, status="bought")
    data = {"format": "house-projects", "version": 1, "rooms": [{"name": "office", "items": [
        {"name": "FAN", "status": "buy", "price": 5}, {"name": "Desk lamp", "status": "buy", "price": 23.7}],
        "decisions": [{"date": "2026-10-06", "text": "Shelf goes left of the window"}]}]}
    p = client.post("/api/import/preview", json={"data": data}).json()["plan"]
    assert p["rooms_matched"] == 1 and p["items_new"] == 1 and p["items_skipped"] == 1 and p["decisions_new"] == 1
    client.post("/api/import", json={"data": data})
    s = state(client)
    fan = next(i for i in s["items"] if i["id"] == it["id"])
    assert fan["status"] == "bought" and fan["price"] == 100
    assert len(s["rooms"]) == 1 and len(s["items"]) == 2


def test_seed_file_shape_matches_importer():
    """A private list kept outside the repo must import cleanly. Point HOUSE_PROJECTS_SEED at the file to check it."""
    path = os.getenv("HOUSE_PROJECTS_SEED")
    if not path:
        pytest.skip("HOUSE_PROJECTS_SEED is not set (the path of a House Projects .json file to check)")
    seed = pathlib.Path(path)
    assert seed.is_file(), f"HOUSE_PROJECTS_SEED points at {seed}, which is not a file"
    clean, problems = importer.validate(json.loads(seed.read_text(encoding="utf-8")))
    assert problems == []
    assert clean["rooms"]


def test_only_ingress_when_in_home_assistant(client, monkeypatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    assert client.get("/api/state").status_code == 403
