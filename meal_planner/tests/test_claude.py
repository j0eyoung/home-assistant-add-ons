"""Plan the week and swap one meal with Claude, end to end through the API, with Claude mocked at the CLI subprocess
(subscription) and at the Anthropic SDK (API key)."""
import json
import subprocess
import types

import pytest

import ai
import api
from conftest import recipe, wait_generation


def generate(client, **body):
    r = client.post("/api/plan/generate", json=body)
    assert r.status_code == 200, r.text
    return wait_generation()


def planned(client, start=None):
    days = client.get("/api/plan" + (f"?start={start}" if start else "")).json()
    return {(d["date"], s): m["name"] for d in days for s, m in d["meals"].items() if m}


# ---------------------------------------------------------------- the week

def test_generate_week_through_the_cli(client, fake_claude):
    g = generate(client, notes="Guests on Friday")
    assert g["status"] == "done", g
    assert g["message"] == "Week ready: 21 meals planned, grocery list updated."
    assert len(planned(client)) == 21
    items = [i["name"] for s in client.get("/api/grocery").json() for a in s["aisles"] for i in a["items"]]
    assert "Chicken thighs" in items and "Rice" in items

    args, prompt, timeout, env = fake_claude.calls[0]
    assert args[:2] == ["/fake/claude", "-p"] and args[args.index("--tools") + 1] == ""   # text calls get no tools
    assert args[args.index("--model") + 1] == "claude-sonnet-5-5"
    assert "Guests on Friday" in prompt and "EXCEPT ocean fish" in prompt
    assert "SUPERVISOR_TOKEN" not in env and "ANTHROPIC_API_KEY" not in env
    assert timeout == 600


def test_generate_needs_claude(client):
    r = client.post("/api/plan/generate", json={})
    assert r.status_code == 400
    assert r.json()["detail"] == ai.NOT_CONNECTED
    assert api._gen["status"] == "idle"


def test_generate_timeout_is_reported(client, fake_claude):
    fake_claude.replies = [subprocess.TimeoutExpired("claude", 600)]
    g = generate(client)
    assert (g["status"], g["message"]) == ("error", "Claude took too long. Try again.")
    assert planned(client) == {}
    assert client.get("/api/plan/generate").json()["status"] == "error"     # what the page polls


def test_generate_unreadable_reply(client, fake_claude):
    fake_claude.replies = ["Sorry, I can't help with that right now."]
    g = generate(client)
    assert (g["status"], g["message"]) == ("error", "Claude's answer couldn't be read. Try again.")


def test_generate_reply_for_other_days_changes_nothing(client, fake_claude):
    fake_claude.replies = [json.dumps([{"date": "1999-01-01", "slot": "dinner", "recipe": recipe()}])]
    g = generate(client)
    assert g["status"] == "error" and g["message"].startswith("Claude's plan had no meals for these days.")
    assert planned(client) == {}


def test_generate_replaces_ocean_fish(client, fake_claude):
    today = api.week_dates()[0]

    def reply(prompt):
        if "Plan breakfast" in prompt:
            return json.dumps([{"date": today, "slot": "dinner", "recipe": recipe("Salmon teriyaki")},
                               {"date": today, "slot": "lunch", "recipe": recipe("Turkey wrap", "lunch")}])
        return json.dumps(recipe("Shrimp tacos"))
    fake_claude.default = reply
    g = generate(client)
    assert g["status"] == "done" and g["message"].startswith("Week ready: 2 meals")
    assert planned(client)[(today, "dinner")] == "Shrimp tacos"
    assert "no fish at all" in fake_claude.calls[1][1]


def test_generate_while_running_is_refused(client, fake_claude):
    api._gen.update(status="running")
    try:
        r = client.post("/api/plan/generate", json={})
        assert r.status_code == 409 and "already being generated" in r.json()["detail"]
    finally:
        api._gen.update(status="idle")


# ---------------------------------------------------------------- one meal

def test_swap_one_meal(client, fake_claude):
    d = api.week_dates()[0]
    fake_claude.replies = [json.dumps({"recipe": recipe("Beef chili")})]          # wrapped in an envelope: still fine
    r = client.post("/api/plan/meal", json={"date": d, "slot": "dinner", "hint": "Soup"})
    assert r.status_code == 200, r.text
    assert planned(client)[(d, "dinner")] == "Beef chili"
    prompt, timeout = fake_claude.calls[0][1], fake_claude.calls[0][2]
    assert "Hint: Soup" in prompt
    assert timeout <= 270          # the page waits 300 s; the add-on must answer first


def test_swap_through_claude_terminal(client, fake_claude):
    d = api.week_dates()[0]
    r = client.post("/meals/swap", json={"date": d, "slot": "lunch", "hint": "something with chicken"})
    assert r.status_code == 200
    assert [m["name"] for m in r.json()["meals"]] == ["Chicken rice bowl"]


@pytest.mark.parametrize("reply, message", [
    (subprocess.TimeoutExpired("claude", 270), "Claude took too long. Try again."),
    ("no json here", "Claude's answer couldn't be read. Try again."),
    (json.dumps(["just", "words"]), "Claude's answer didn't include a recipe. Try again."),
    (subprocess.CalledProcessError(1, "claude", output="Invalid API key · Please run /login"),
     "Claude sign-in expired or invalid. Reconnect on the Plan tab."),
    ("Claude AI usage limit reached|1767225600", "Your Claude plan's usage limit is reached. Try again after it resets."),
])
def test_swap_errors_are_plain(client, fake_claude, reply, message):
    fake_claude.replies = [reply, reply]
    d = api.week_dates()[0]
    r = client.post("/api/plan/meal", json={"date": d, "slot": "dinner"})
    assert r.status_code == 502
    assert r.json()["detail"] == message
    assert planned(client) == {}


def test_swap_fish_twice(client, fake_claude):
    fake_claude.replies = [json.dumps(recipe("Tuna melt")), json.dumps(recipe("Cod curry"))]
    r = client.post("/api/plan/meal", json={"date": api.week_dates()[0], "slot": "dinner"})
    assert r.json()["detail"] == "Claude kept suggesting fish. Try again."
    assert len(fake_claude.calls) == 2


def test_swap_needs_claude(client):
    r = client.post("/api/plan/meal", json={"date": api.week_dates()[0], "slot": "dinner"})
    assert r.status_code == 502 and r.json()["detail"] == ai.NOT_CONNECTED


def test_swap_while_claude_is_busy(client, fake_claude):
    assert ai._slot.acquire(blocking=False)
    try:
        r = client.post("/api/plan/meal", json={"date": api.week_dates()[0], "slot": "dinner"})
        assert r.status_code == 429 and "already working" in r.json()["detail"]
    finally:
        ai._slot.release()


def test_two_tries_share_one_deadline(fake_claude, monkeypatch):
    clock = iter([0, 200, 260])          # start, before try 1, before try 2 (only 10 s left: no second try)
    monkeypatch.setattr(ai, "time", types.SimpleNamespace(monotonic=lambda: next(clock)))
    fake_claude.replies = [json.dumps(recipe("Tuna melt"))]
    with pytest.raises(RuntimeError, match="kept suggesting fish"):
        ai.regenerate_meal("2026-12-01", "dinner", 1, [])
    assert [c[2] for c in fake_claude.calls] == [70]


# ---------------------------------------------------------------- API key instead of the CLI

def _api_errors():
    import anthropic
    try:
        import httpx2 as hx
    except ImportError:          # older SDKs use httpx
        import httpx as hx
    req = hx.Request("POST", "https://api.anthropic.com/v1/messages")
    resp = lambda code: hx.Response(code, request=req)
    return [
        (anthropic.AuthenticationError("bad", response=resp(401), body=None), "Claude turned down the API key"),
        (anthropic.APITimeoutError(request=req), "Claude took too long. Try again."),
        (anthropic.APIConnectionError(request=req), "Can't reach Claude."),
        (anthropic.RateLimitError("slow", response=resp(429), body=None), "Claude is over its limit"),
        (anthropic.NotFoundError("nf", response=resp(404), body=None), 'Claude doesn\'t know the model "claude-sonnet-5-5"'),
        (anthropic.InternalServerError("x", response=resp(529), body=None), "Claude is having trouble"),
        (anthropic.BadRequestError("x", response=resp(400), body={"error": {"message": "Your credit balance is too low"}}),
         "Claude couldn't do that: Your credit balance is too low"),
    ]


def test_swap_with_api_key(client, fake_anthropic):
    d = api.week_dates()[0]
    r = client.post("/api/plan/meal", json={"date": d, "slot": "dinner"})
    assert r.status_code == 200, r.text
    assert planned(client)[(d, "dinner")] == "API stew"
    assert fake_anthropic.clients[0]["api_key"] == "sk-test"
    assert fake_anthropic.clients[0]["max_retries"] == 0 and fake_anthropic.clients[0]["timeout"] <= 270
    assert fake_anthropic.requests[0]["model"] == "claude-sonnet-5-5"


def test_generate_with_api_key(client, fake_anthropic):
    from conftest import week_reply
    fake_anthropic.replies = [week_reply(json.dumps([{"date": d} for d in api.week_dates()]))]
    g = generate(client)
    assert g["status"] == "done" and len(planned(client)) == 21


def test_api_key_errors_are_plain(client, fake_anthropic):
    for err, message in _api_errors():
        fake_anthropic.replies = [err]
        r = client.post("/api/plan/meal", json={"date": api.week_dates()[0], "slot": "dinner"})
        assert r.status_code == 502
        assert r.json()["detail"].startswith(message), (type(err).__name__, r.json()["detail"])


def test_api_key_is_the_fallback_when_the_cli_fails(client, fake_claude, fake_anthropic):
    fake_claude.replies = [subprocess.CalledProcessError(1, "claude", output="Something broke")]
    r = client.post("/api/plan/meal", json={"date": api.week_dates()[0], "slot": "dinner"})
    assert r.status_code == 200 and len(fake_anthropic.requests) == 1
