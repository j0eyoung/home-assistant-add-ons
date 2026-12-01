"""Shared setup for the House Projects tests. Run from the add-on folder:  python -m pytest tests -q -p no:cacheprovider

No Home Assistant and no real database: DB_PATH is set before any backend import and each test gets a fresh
SQLite file. Scratch files go under ~/.claude/scratchpad."""
import os
import pathlib
import sys

sys.dont_write_bytecode = True

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
RUN = pathlib.Path.home() / ".claude" / "scratchpad" / "house-projects-tests" / f"run-{os.getpid()}"
RUN.mkdir(parents=True, exist_ok=True)
os.environ["DB_PATH"] = str(RUN / "import-time.db")
os.environ.pop("SUPERVISOR_TOKEN", None)
sys.path.insert(0, str(ROOT))

import api  # noqa: E402
import db  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(db, "_keeper", None)
    db.init_db()
    yield


@pytest.fixture(scope="session")
def _session_client():
    with TestClient(api.app) as c:   # one event-loop thread for the whole run (a bare TestClient starts one per request)
        yield c


@pytest.fixture
def client(_session_client):
    return _session_client


@pytest.fixture
def room(client):
    return client.post("/api/rooms", json={"name": "Office"}).json()
