"""Shared setup for the Meal & Grocery Planner tests.

Run from the add-on folder:   python -m pytest tests -q -p no:cacheprovider

Nothing here reaches Home Assistant, Claude or the internet:
  * DB_PATH and OPTIONS_PATH are set BEFORE any backend module is imported, and every test gets a fresh SQLite file
    and no options file (so the defaults apply).
  * api.py starts three background loops at import (prep reminder, recipe sync, pictures); they are not started here.
  * urllib is blocked: a test that opens a real connection fails. `fake_ha` stands in for Home Assistant at the
    HTTP boundary (urlopen), so ha.py's own request building and error handling run for real.
  * The Claude Code CLI is never started: `fake_claude` replaces the subprocess call claude_cli.run makes, and
    `fake_anthropic` replaces the Anthropic SDK client used with an API key.
Scratch files go to ~/.claude/scratchpad/meal-planner-tests (override with MEAL_TEST_TMP), never the Temp folder.
"""
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time
import types
import urllib.error
import urllib.parse
import urllib.request

sys.dont_write_bytecode = True      # keep __pycache__ out of the add-on folder

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = pathlib.Path(os.environ.get("MEAL_TEST_TMP") or pathlib.Path.home() / ".claude" / "scratchpad" / "meal-planner-tests")
RUN = BASE / f"run-{os.getpid()}"
RUN.mkdir(parents=True, exist_ok=True)

os.environ["DB_PATH"] = str(RUN / "import-time.db")
os.environ["OPTIONS_PATH"] = str(RUN / "no-such-options.json")
for _k in ("SUPERVISOR_TOKEN", "MEAL_PLANNER_HA_URL", "MEAL_PLANNER_HA_TOKEN", "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"):
    os.environ.pop(_k, None)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_real_start = threading.Thread.start
threading.Thread.start = lambda self: None      # api.py's background loops: not in tests
try:
    import api  # noqa: E402
finally:
    threading.Thread.start = _real_start

import ai          # noqa: E402
import claude_cli  # noqa: E402
import config      # noqa: E402
import db          # noqa: E402
import ha          # noqa: E402
import training_load  # noqa: E402

from starlette.testclient import TestClient  # noqa: E402


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    if not config.option.basetemp:
        config.option.basetemp = str(RUN / "pytest")


def pytest_sessionfinish(session, exitstatus):
    import gc
    if db._keeper is not None:        # Windows won't delete a database file that is still open
        db._keeper.close()
    gc.collect()
    shutil.rmtree(RUN, ignore_errors=True)


def _no_network(*a, **k):
    raise AssertionError("a test tried to open a real network connection")


class _NoCLI:
    """claude_cli.subprocess when no fake is installed: starting the real CLI fails the test."""
    CalledProcessError = subprocess.CalledProcessError
    TimeoutExpired = subprocess.TimeoutExpired
    DEVNULL, PIPE, STDOUT = subprocess.DEVNULL, subprocess.PIPE, subprocess.STDOUT

    @staticmethod
    def run(*a, **k):
        raise AssertionError("a test tried to start the real Claude CLI")

    Popen = run


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(db, "_keeper", None)
    db.init_db()
    monkeypatch.setattr(config, "OPTIONS_PATH", str(tmp_path / "no-such-options.json"))
    for k in ("SUPERVISOR_TOKEN", "MEAL_PLANNER_HA_URL", "MEAL_PLANNER_HA_TOKEN", "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr("urllib.request.urlopen", _no_network)
    monkeypatch.setattr("urllib.request.OpenerDirector.open", _no_network)
    monkeypatch.setattr(claude_cli, "binary", lambda: None)
    monkeypatch.setattr(claude_cli, "subprocess", _NoCLI)
    monkeypatch.setattr(claude_cli, "_status_cache", (0.0, {}))
    api._gen.update(status="idle", message="", skipped=0, finished=None)
    training_load.reset()
    yield
    wait_generation(timeout=15)       # never leave a generation thread writing into the next test's database


def wait_generation(timeout=15):
    end = time.time() + timeout
    while api._gen["status"] == "running" and time.time() < end:
        time.sleep(0.05)
    return dict(api._gen)


@pytest.fixture
def set_options(monkeypatch, tmp_path):
    """set_options(todo_entity="todo.groceries", ...) writes the options.json config.options() reads."""
    path = tmp_path / "options.json"

    def _set(**opts):
        path.write_text(json.dumps(opts), encoding="utf-8")
        monkeypatch.setattr(config, "OPTIONS_PATH", str(path))
    return _set


@pytest.fixture(scope="session")
def _session_client():
    with TestClient(api.app) as c:   # one event-loop thread for the whole run (a bare TestClient starts one per request)
        yield c


@pytest.fixture
def client(_session_client):
    return _session_client


# ---------------------------------------------------------------- Home Assistant

class FakeHA:
    """Home Assistant Core behind the Supervisor proxy, as far as the add-on uses it. Behaves like the real REST API:
    a service call naming an entity that doesn't exist is quietly accepted (200, nothing happens), update_item and
    remove_item of an item that isn't on the list answer 400, and get_items needs ?return_response."""

    def __init__(self, base):
        self.base = base
        self.lists = {"todo.shopping_list": []}     # entity -> [{"summary", "status", "uid"}]
        self.states = {}                            # entity -> state (default: the number of open items)
        self.notify_services = {"mobile_app_pixel"}
        self.calls = []                             # (method, path, body)
        self.fail = {}                              # (method, path) -> HTTP status or an Exception, once
        self.get_items_supported = True
        self.token = None
        self._uid = 0

    # helpers for tests
    def items(self, entity="todo.shopping_list", status=None):
        return [i["summary"] for i in self.lists[entity] if status is None or i["status"] == status]

    def changes(self):
        """Service calls that changed something (not reads)."""
        return [(p.rsplit("/", 1)[-1], b) for m, p, b in self.calls
                if m == "POST" and p.startswith("/services/") and "get_items" not in p]

    def _err(self, url, code, message):
        return urllib.error.HTTPError(url, code, "error", {}, io.BytesIO(json.dumps({"message": message}).encode()))

    def __call__(self, req, timeout=None):
        url = req.full_url
        assert url.startswith(self.base), f"call went to {url}, not the mock Home Assistant"
        path = url[len(self.base):]
        body = json.loads(req.data) if req.data else None
        method = req.get_method()
        self.calls.append((method, path, body))
        self.token = req.headers.get("Authorization")
        f = self.fail.pop((method, path.split("?")[0]), None)
        if isinstance(f, Exception):
            raise f
        if f:
            raise self._err(url, f, "forced failure")
        out = self._handle(url, method, path, body)
        return io.BytesIO(json.dumps(out).encode())

    def _handle(self, url, method, path, body):
        if method == "GET" and path.startswith("/states/"):
            ent = urllib.parse.unquote(path[len("/states/"):])
            if ent in self.states:
                st = self.states[ent]           # a plain state, or the whole state object (timestamps, attributes)
                return {"entity_id": ent, **st} if isinstance(st, dict) else {"entity_id": ent, "state": st}
            if ent not in self.lists:
                raise self._err(url, 404, "Entity not found.")
            return {"entity_id": ent, "state": str(len(self.items(ent, "needs_action")))}
        if method == "POST" and path.startswith("/services/todo/"):
            svc, _, query = path[len("/services/todo/"):].partition("?")
            ent = body.get("entity_id")
            todo = self.lists.get(ent)
            if svc == "get_items":
                if not self.get_items_supported or query != "return_response":
                    raise self._err(url, 400, "Service call requires responses but caller did not ask for responses")
                return {"changed_states": [], "service_response": {ent: {"items": [dict(i) for i in todo or []]}}}
            if todo is None:
                return []                           # like HA: a missing entity is only a warning in its log
            if svc == "add_item":
                self._uid += 1
                todo.append({"summary": body["item"], "status": "needs_action", "uid": str(self._uid)})
                return []
            names = body["item"] if isinstance(body["item"], list) else [body["item"]]
            found = [next((i for i in todo if i["summary"] == n or i["uid"] == n), None) for n in names]
            if None in found:
                raise self._err(url, 400, f"Unable to find to-do list item: {names[found.index(None)]}")
            if svc == "update_item":
                found[0]["status"] = body.get("status", found[0]["status"])
                return []
            if svc == "remove_item":
                for i in found:
                    todo.remove(i)
                return []
        if method == "POST" and path.startswith("/services/notify/"):
            if path[len("/services/notify/"):] not in self.notify_services:
                raise self._err(url, 400, "Service not found.")
            return []
        raise AssertionError(f"unexpected Home Assistant call: {method} {path}")


@pytest.fixture
def fake_ha(monkeypatch):
    """Home Assistant at a local test address through the MEAL_PLANNER_HA_URL / _TOKEN override."""
    fake = FakeHA("http://mock-ha.test/core/api")
    monkeypatch.setenv("MEAL_PLANNER_HA_URL", fake.base)
    monkeypatch.setenv("MEAL_PLANNER_HA_TOKEN", "test-token")
    monkeypatch.setattr("urllib.request.urlopen", fake)
    return fake


# ---------------------------------------------------------------- Claude

def recipe(name="Chicken rice bowl", slot="dinner", servings=1, **extra):
    r = {"name": name, "meal_type": slot, "servings": servings,
         "ingredients": [{"name": "Chicken thighs", "qty": 0.5, "unit": "lb", "aisle": "Meat", "store": "costco", "note": ""},
                         {"name": "Rice", "qty": 0.5, "unit": "cup", "aisle": "Pantry", "store": "king_soopers", "note": ""}],
         "steps": ["Cook the rice for 15 minutes.", "Grill the chicken."],
         "calories": 520, "protein": 38, "carbs": 55, "fat": 14, "cost_per_serving": 3.2}
    r.update(extra)
    return r


def week_reply(prompt):
    """What Claude sends back for a week: one recipe per day and meal, for the dates in the prompt."""
    import re
    dates = re.findall(r'"date": "(\d{4}-\d{2}-\d{2})"', prompt)
    return json.dumps([{"date": d, "slot": s, "recipe": recipe(f"{s.title()} bowl {d}", s)}
                       for d in dates for s in ("breakfast", "lunch", "dinner")])


class FakeClaude:
    """The `claude -p` subprocess. replies: a list used in order (a str is stdout, an Exception is raised); when it
    runs out, `default(prompt)` answers. calls: [(args, prompt, timeout, env)]."""

    CalledProcessError = subprocess.CalledProcessError
    TimeoutExpired = subprocess.TimeoutExpired
    DEVNULL, PIPE, STDOUT = subprocess.DEVNULL, subprocess.PIPE, subprocess.STDOUT

    def __init__(self):
        self.replies = []
        self.calls = []
        self.default = lambda p: week_reply(p) if "Plan breakfast, lunch and dinner" in p else json.dumps(recipe())

    def run(self, args, input=None, timeout=None, env=None, check=False, **kw):
        assert args[0] == "/fake/claude", "the real CLI must never run in tests"
        self.calls.append((list(args), input, timeout, env))
        r = self.replies.pop(0) if self.replies else self.default(input)
        if isinstance(r, Exception):
            raise r
        return subprocess.CompletedProcess(args, 0, stdout=r, stderr="")

    def Popen(self, *a, **k):
        raise AssertionError("sign-in is not exercised in tests")


@pytest.fixture
def fake_claude(monkeypatch):
    fake = FakeClaude()
    monkeypatch.setattr(claude_cli, "binary", lambda: "/fake/claude")
    monkeypatch.setattr(claude_cli, "_status_cache", (time.time() + 3600, {"loggedIn": True, "authMethod": "claude.ai"}))
    monkeypatch.setattr(claude_cli, "subprocess", fake)
    return fake


class FakeAnthropic:
    """anthropic.Anthropic: records the client settings and each request; replies like FakeClaude."""

    def __init__(self):
        self.replies = []
        self.clients = []
        self.requests = []
        outer = self

        class Client:
            def __init__(self, **kw):
                outer.clients.append(kw)
                self.messages = types.SimpleNamespace(create=outer._create)
        self.Client = Client

    def _create(self, **kw):
        self.requests.append(kw)
        r = self.replies.pop(0) if self.replies else json.dumps(recipe("API stew"))
        if isinstance(r, Exception):
            raise r
        return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text=r)])


@pytest.fixture
def fake_anthropic(monkeypatch, set_options):
    import anthropic
    fake = FakeAnthropic()
    monkeypatch.setattr(anthropic, "Anthropic", fake.Client)
    set_options(anthropic_api_key="sk-test")
    return fake
