"""Shopping list -> Home Assistant to-do list, and the prep reminder, against a mock Home Assistant."""
import urllib.error

import api
import db
import ha


def add(client, text, store=None):
    return client.post("/api/grocery/quick", json={"text": text, "store": store}).json()["item"]


def sync(client):
    r = client.post("/api/grocery/sync")
    assert r.status_code == 200, r.text
    return r.json()


def test_adds_each_item_once_with_amount_and_store(client, fake_ha):
    add(client, "2 lb chicken thighs", "costco")
    add(client, "eggs")
    r = sync(client)
    assert (r["added"], r["ticked"], r["removed"]) == (2, 0, 0)
    assert sorted(fake_ha.items()) == ["Chicken thighs (2 lb) [Costco]", "Eggs [King Soopers]"]
    assert fake_ha.token == "Bearer test-token"
    assert all(b["entity_id"] == "todo.shopping_list" for _, b in fake_ha.changes())

    fake_ha.calls.clear()
    again = sync(client)                          # nothing changed: no duplicates, no writes
    assert again == {"added": 0, "ticked": 0, "reopened": 0, "removed": 0, "synced": 0}
    assert fake_ha.changes() == []
    assert len(fake_ha.items()) == 2


def test_ticks_unticks_and_removes(client, fake_ha):
    milk, bread, rice = add(client, "milk"), add(client, "bread"), add(client, "rice")
    sync(client)
    client.post(f"/api/grocery/{milk['id']}/check?checked=true")
    client.delete(f"/api/grocery/{bread['id']}")
    r = sync(client)
    assert (r["ticked"], r["removed"], r["added"]) == (1, 1, 0)
    assert fake_ha.items(status="completed") == ["Milk [King Soopers]"]
    assert fake_ha.items(status="needs_action") == ["Rice [King Soopers]"]

    client.post(f"/api/grocery/{milk['id']}/check?checked=false")      # taken back out of the cart
    assert sync(client)["reopened"] == 1
    assert sorted(fake_ha.items(status="needs_action")) == ["Milk [King Soopers]", "Rice [King Soopers]"]

    client.post(f"/api/grocery/{rice['id']}/check?checked=true")
    client.post("/api/grocery/finish", json={"to_pantry": []})          # the trip is over: ticked rows leave the list
    assert sync(client)["removed"] == 1
    assert fake_ha.items() == ["Milk [King Soopers]"]


def test_changed_amount_replaces_the_item(client, fake_ha):
    it = add(client, "2 lb chicken thighs")
    sync(client)
    client.put(f"/api/grocery/{it['id']}", json={"name": "Chicken thighs", "qty": 3, "unit": "lb", "store": "costco", "aisle": "Meat"})
    r = sync(client)
    assert (r["added"], r["removed"]) == (1, 1)
    assert fake_ha.items() == ["Chicken thighs (3 lb) [Costco]"]


def test_items_added_by_voice_are_left_alone(client, fake_ha):
    fake_ha.lists["todo.shopping_list"].append({"summary": "Dog food", "status": "needs_action", "uid": "v1"})
    milk = add(client, "milk")
    sync(client)
    client.delete(f"/api/grocery/{milk['id']}")
    sync(client)
    assert fake_ha.items() == ["Dog food"]


def test_item_removed_in_home_assistant_is_not_sent_again(client, fake_ha):
    milk = add(client, "milk")
    sync(client)
    fake_ha.lists["todo.shopping_list"].clear()                          # "Hey Google, remove milk"
    assert sync(client)["added"] == 0
    client.post(f"/api/grocery/{milk['id']}/check?checked=true")
    r = sync(client)                                                     # no update of a missing item, no error
    assert r["synced"] == 0 and fake_ha.items() == []


def test_older_home_assistant_without_get_items(client, fake_ha):
    fake_ha.get_items_supported = False
    milk = add(client, "milk")
    sync(client)
    fake_ha.lists["todo.shopping_list"].clear()                          # removed in HA; the add-on can't see it
    client.post(f"/api/grocery/{milk['id']}/check?checked=true")
    assert sync(client)["ticked"] == 0                                   # the 400 means "gone": no error for the cook
    client.post(f"/api/grocery/{milk['id']}/check?checked=false")
    assert sync(client)["added"] == 0                                    # and it is not put back


def test_upgrade_from_0_3_1_does_not_duplicate(client, fake_ha):
    """0.3.1 marked rows synced without keeping what it sent; those items are already on the list."""
    fake_ha.get_items_supported = False
    milk = add(client, "milk")
    db.run("UPDATE grocery SET synced=1 WHERE id=?", (milk["id"],))
    fake_ha.lists["todo.shopping_list"].append({"summary": "Milk [King Soopers]", "status": "needs_action", "uid": "old"})
    add(client, "eggs")
    assert sync(client)["added"] == 1
    assert sorted(fake_ha.items()) == ["Eggs [King Soopers]", "Milk [King Soopers]"]


def test_items_already_on_the_list_are_taken_over(client, fake_ha):
    fake_ha.lists["todo.shopping_list"].append({"summary": "Milk [King Soopers]", "status": "needs_action", "uid": "x"})
    milk = add(client, "milk")
    assert sync(client)["added"] == 0
    client.delete(f"/api/grocery/{milk['id']}")
    assert sync(client)["removed"] == 1 and fake_ha.items() == []


def test_a_dropped_connection_keeps_what_was_done(client, fake_ha):
    add(client, "milk")
    add(client, "eggs")
    calls = {"n": 0}
    real = fake_ha._handle

    def flaky(url, method, path, body):
        if path == "/services/todo/add_item":
            calls["n"] += 1
            if calls["n"] == 2:
                raise urllib.error.URLError("connection reset")
        return real(url, method, path, body)
    fake_ha._handle = flaky
    r = client.post("/api/grocery/sync")
    assert r.status_code == 502 and "Can't reach Home Assistant" in r.json()["detail"]
    assert len(fake_ha.items()) == 1
    fake_ha._handle = real
    assert sync(client)["added"] == 1                                    # only the one that didn't make it
    assert len(fake_ha.items()) == 2


def test_missing_todo_list_says_so(client, fake_ha, set_options):
    set_options(todo_entity="todo.groceries")
    add(client, "milk")
    r = client.post("/api/grocery/sync")
    assert r.status_code == 502
    assert r.json()["detail"].startswith("Home Assistant has no to-do list called todo.groceries.")
    assert fake_ha.changes() == []                                       # nothing quietly "sent"


def test_todo_setting_that_is_not_a_list(client, fake_ha, set_options):
    set_options(todo_entity="shopping_list")
    r = client.post("/api/grocery/sync")
    assert r.status_code == 502 and "is not a to-do list" in r.json()["detail"]
    assert fake_ha.calls == []


def test_unavailable_list(client, fake_ha):
    fake_ha.states["todo.shopping_list"] = "unavailable"
    add(client, "milk")
    r = client.post("/api/grocery/sync")
    assert r.status_code == 502 and "unavailable" in r.json()["detail"]


def test_changing_the_list_setting_never_touches_the_old_list(client, fake_ha, set_options):
    fake_ha.lists["todo.groceries"] = []
    milk = add(client, "milk")
    sync(client)
    set_options(todo_entity="todo.groceries")
    client.delete(f"/api/grocery/{milk['id']}")
    add(client, "eggs")
    r = sync(client)
    assert (r["added"], r["removed"]) == (1, 0)
    assert fake_ha.items() == ["Milk [King Soopers]"]
    assert fake_ha.items("todo.groceries") == ["Eggs [King Soopers]"]


def test_home_assistant_errors_in_plain_words(client, fake_ha):
    add(client, "milk")
    fake_ha.fail[("GET", "/states/todo.shopping_list")] = 401
    r = client.post("/api/grocery/sync")
    assert r.status_code == 502 and "turned the add-on away" in r.json()["detail"]
    fake_ha.fail[("GET", "/states/todo.shopping_list")] = urllib.error.URLError("timed out")
    r = client.post("/api/grocery/sync")
    assert "Can't reach Home Assistant" in r.json()["detail"]
    fake_ha.fail[("POST", "/services/todo/add_item")] = 500
    r = client.post("/api/grocery/sync")
    assert r.json()["detail"] == "Home Assistant said: forced failure"


def test_outside_home_assistant(client):
    add(client, "milk")
    r = client.post("/api/grocery/sync")
    assert r.status_code == 502 and r.json()["detail"] == "Not running inside Home Assistant."


def test_supervisor_is_the_default(monkeypatch):
    seen = []

    def urlopen(req, timeout=None):
        seen.append((req.full_url, req.headers.get("Authorization")))
        raise urllib.error.URLError("no supervisor here")
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sup-token")
    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    try:
        ha.check_todo("todo.shopping_list")
    except RuntimeError:
        pass
    assert seen == [("http://supervisor/core/api/states/todo.shopping_list", "Bearer sup-token")]


# ---------------------------------------------------------------- notifications

def test_prep_reminder_goes_to_the_phone(client, fake_ha, set_options, fake_claude):
    set_options(notify_service="mobile_app_pixel")
    tomorrow = api.week_dates()[1]
    assert client.post("/api/plan/meal", json={"date": tomorrow, "slot": "dinner"}).status_code == 200
    msg = api.reminder_message(tomorrow)
    assert msg == "Tomorrow: dinner: Chicken rice bowl"
    ha.notify(msg)
    assert fake_ha.calls[-1] == ("POST", "/services/notify/mobile_app_pixel", {"title": "Meal prep", "message": msg})


def test_notify_problems(fake_ha, set_options):
    set_options(notify_service="")
    ha.notify("hi")
    assert fake_ha.calls == []
    set_options(notify_service="notify.mobile_app_gone")
    try:
        ha.notify("hi")
        raise AssertionError("expected an error")
    except ha.HAError as e:
        assert str(e) == "Home Assistant said: Service not found."
    set_options(notify_service="../states/x")
    try:
        ha.notify("hi")
        raise AssertionError("expected an error")
    except RuntimeError as e:
        assert "is not a notify service" in str(e)
