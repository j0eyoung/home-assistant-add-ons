"""Shared setup for the Workout Tracker tests.

Run from the add-on folder:   python -m pytest tests -q -p no:cacheprovider
(needs fastapi, pydantic and tzdata from requirements.txt, plus pytest and httpx)

Nothing touches Home Assistant, Garmin, the network or the real database: every path the add-on keeps files in is
pointed at a scratch folder before the backend is imported, each test gets its own copy of a database built once per
run (the exercise library takes a few seconds to build), the clock is fixed and urlopen is blocked. Scratch goes to
~/.claude/scratchpad/workout-tracker-tests, never the Temp folder.

The `client` fixture calls as this machine itself (127.0.0.1), which access.py lets do everything. test_access.py makes
its own clients to call from other addresses."""
import datetime
import os
import pathlib
import shutil
import sys

sys.dont_write_bytecode = True

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
BASE = pathlib.Path(os.environ.get("WORKOUT_TEST_TMP")
                    or pathlib.Path.home() / ".claude" / "scratchpad" / "workout-tracker-tests")
RUN = BASE / f"run-{os.getpid()}"
RUN.mkdir(parents=True, exist_ok=True)

os.environ.update({
    "DB_PATH": str(RUN / "template.db"), "SETTINGS_PATH": str(RUN / "settings.json"),
    "LIBRARY_CACHE_DIR": str(RUN / "sources"), "MEDIA_CACHE_DIR": str(RUN / "media"),
    "POSE_PHOTO_DIR": str(RUN / "poses"), "VOICE_DIR": str(RUN / "voices"), "TTS_CACHE_DIR": str(RUN / "tts"),
    "GARMIN_TOKEN_PATH": str(RUN / "no-garmin-tokens.json"), "CLAUDE_CONFIG_DIR": str(RUN / "claude"),
    "ACCESS_KEY_PATH": str(RUN / "access_key"),
    "TZ": "America/Denver",
})
for name in ("SUPERVISOR_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"):
    os.environ.pop(name, None)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import urllib.request  # noqa: E402

import db        # noqa: E402


def _offline(*a, **k):
    raise OSError("the tests run offline")


_real_urlopen = urllib.request.urlopen
urllib.request.urlopen = _offline    # the library's downloadable sources are skipped: it builds from the two shipped files
db.init_db()     # builds the exercise library once into the template database
urllib.request.urlopen = _real_urlopen
import access    # noqa: E402
import api       # noqa: E402
import garmin_sync  # noqa: E402
import history   # noqa: E402
import library   # noqa: E402
import peloton   # noqa: E402

from starlette.testclient import TestClient  # noqa: E402

NOW = datetime.datetime(2026, 11, 30, 7, 30, tzinfo=history.ZoneInfo("America/Denver"))
TODAY = NOW.date().isoformat()


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    if not config.option.basetemp:
        config.option.basetemp = str(RUN / "pytest")


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(RUN, ignore_errors=True)


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    """A fresh database and settings file, a fixed clock (7:30 am on 2026-11-30, Denver), Garmin not connected, and
    no access key yet (no access_key option, none made)."""
    path = tmp_path / "workout.db"
    shutil.copyfile(os.environ["DB_PATH"], path)
    for mod in list(sys.modules.values()):
        if getattr(mod, "DB_PATH", None) is not None and str(getattr(mod, "__file__", "") or "").startswith(str(ROOT)):
            monkeypatch.setattr(mod, "DB_PATH", str(path))
    monkeypatch.setattr(library, "SETTINGS_PATH", str(tmp_path / "settings.json"))
    monkeypatch.setattr(garmin_sync, "TOKEN_PATH", str(tmp_path / "no-garmin-tokens.json"))
    monkeypatch.setattr(access, "KEY_PATH", str(tmp_path / "access_key"))
    monkeypatch.setattr(access, "OPTIONS_PATH", str(tmp_path / "options.json"))
    monkeypatch.setitem(access._key, "value", None)
    monkeypatch.setattr(history, "local_now", lambda: NOW)

    def no_network(*a, **k):
        raise AssertionError("a test tried to open a real network connection")
    monkeypatch.setattr("urllib.request.urlopen", no_network)
    monkeypatch.setattr(api, "_ha_refresh_soon", lambda: None)
    return path


@pytest.fixture
def client():
    # no "with": the startup loops (Garmin, Home Assistant) don't run. Without an address TestClient calls as
    # "testclient", which access.py treats as a stranger.
    return TestClient(api.app, client=("127.0.0.1", 50000))


@pytest.fixture
def sample_ride():
    import json
    return json.loads((SAMPLES / "peloton_ride.json").read_text(encoding="utf-8"))
