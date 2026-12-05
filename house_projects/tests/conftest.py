"""Shared setup for the House Projects tests. Run from the add-on folder:  python -m pytest tests -q -p no:cacheprovider

No Home Assistant and no real database: DB_PATH is set before any backend import and each test gets a fresh
SQLite file. Scratch files go in one folder per run under ~/.claude/scratchpad, which is deleted when the run ends."""
import itertools
import os
import pathlib
import shutil
import sys

sys.dont_write_bytecode = True

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRATCH = pathlib.Path.home() / ".claude" / "scratchpad" / "house-projects-tests"
RUN = SCRATCH / f"run-{os.getpid()}"
RUN.mkdir(parents=True, exist_ok=True)
os.environ["DB_PATH"] = str(RUN / "import-time.db")
os.environ.pop("SUPERVISOR_TOKEN", None)
sys.path.insert(0, str(ROOT))

try:
    import api  # noqa: E402
    import db  # noqa: E402
    from starlette.testclient import TestClient  # noqa: E402
except BaseException:
    shutil.rmtree(RUN, ignore_errors=True)   # the run stops here, so pytest_sessionfinish below never runs
    raise

_n = itertools.count(1)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    folder = RUN / f"test-{next(_n)}"
    folder.mkdir()
    monkeypatch.setattr(db, "DB_PATH", str(folder / "t.db"))
    monkeypatch.setattr(db, "_keeper", None)
    db.init_db()
    yield
    if db._keeper is not None:   # this test's own keeper; close it so Windows lets the folder go at the end
        db._keeper.close()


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


def pytest_sessionfinish(session, exitstatus):
    """Deletes this run's scratch folder (and the parent once it is empty)."""
    if db._keeper is not None:   # the import-time keeper
        db._keeper.close()
        db._keeper = None
    shutil.rmtree(RUN, ignore_errors=True)
    if RUN.exists():
        print(f"\nCould not delete the test scratch folder {RUN}; remove it by hand.")
    try:
        SCRATCH.rmdir()          # only succeeds when no other run is using it
    except OSError:
        pass
