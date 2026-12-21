"""Shared setup for the Ski Assistant tests.

Run from the ski_assistant folder:   python -m pytest tests -q -p no:cacheprovider

Nothing here touches Home Assistant, the MQTT broker or the network:
  * DB_PATH, SETTINGS_PATH and RESORTS_PATH point into a throwaway folder BEFORE any add-on module is imported
    (db, settings and resorts read them at import), and every test gets its own fresh copies.
  * Every test starts with no SUPERVISOR_TOKEN and urllib's urlopen blocked.
  * The background loops (scheduler, Garmin) only start on FastAPI's startup event, which the TestClient below
    never fires (it is not used as a context manager).
  * `feed` stubs the outside data ranking.best_days reads (forecast, drive, live report and the rest).
"""
import datetime as dt
import os
import pathlib
import sys
import tempfile

sys.dont_write_bytecode = True      # keep __pycache__ out of the add-on folder

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
_BOOT = pathlib.Path(tempfile.mkdtemp(prefix="ski-tests-"))
os.environ["DB_PATH"] = str(_BOOT / "ski.db")
os.environ["SETTINGS_PATH"] = str(_BOOT / "settings.json")
os.environ["RESORTS_PATH"] = str(_BOOT / "resorts.json")
os.environ["POWDER_ALERT_INCHES"] = "6"
os.environ.pop("SUPERVISOR_TOKEN", None)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import api        # noqa: E402
import db         # noqa: E402
import drive      # noqa: E402
import gear       # noqa: E402
import ha         # noqa: E402
import learner    # noqa: E402
import livestatus # noqa: E402
import ranking    # noqa: E402
import resortinfo # noqa: E402
import resorts    # noqa: E402
import settings   # noqa: E402
import snotel     # noqa: E402
import traffic    # noqa: E402
import transit    # noqa: E402
import util       # noqa: E402
import weather    # noqa: E402

from starlette.testclient import TestClient  # noqa: E402

TZ = util.TZ
# A Tuesday in early season, outside the Dec 20 - Jan 3 holiday window
TUESDAY = dt.date(2026, 12, 8)


def at(date, hour=7, minute=0):
    return dt.datetime.combine(date, dt.time(hour, minute), TZ)


def pytest_sessionfinish(session, exitstatus):
    import shutil
    shutil.rmtree(_BOOT, ignore_errors=True)


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "ski.db"))
    monkeypatch.setattr(settings, "PATH", str(tmp_path / "settings.json"))
    monkeypatch.setattr(resorts, "RESORTS_PATH", str(tmp_path / "resorts.json"))
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)

    def no_network(*a, **k):
        raise AssertionError("a test tried to open a real network connection")
    monkeypatch.setattr("urllib.request.urlopen", no_network)
    monkeypatch.setattr(learner, "_day", {})
    monkeypatch.setitem(ha._panel, "url", None)
    db.init()


@pytest.fixture
def clock(monkeypatch):
    """clock(datetime) sets util.now() and util.today() everywhere; starts at 7am on TUESDAY."""
    def _set(when):
        monkeypatch.setattr(util, "now", lambda: when)
        monkeypatch.setattr(util, "today", lambda: when.date())
    _set(at(TUESDAY))
    return _set


def day(date, snow_in=0.0, snow_day_in=0.0, tmax_f=28.0, tmin_f=12.0, gust_mph=15.0, wind_mph=8.0,
        surface=None, cloud_day=40, flat_light=False):
    """One forecast day the way weather.forecast returns it."""
    return {"date": date.isoformat() if hasattr(date, "isoformat") else date, "snow_in": snow_in,
            "snow_day_in": snow_day_in, "tmax_f": tmax_f, "tmin_f": tmin_f, "gust_mph": gust_mph,
            "wind_mph": wind_mph, "surface": surface, "cloud_day": cloud_day, "flat_light": flat_light}


class Feed:
    """What ranking.best_days reads from the outside world, per resort id.

    feed.days["copper"] = [day(...), ...]   (or an Exception to raise)
    feed.drive_min["copper"] = 80
    feed.live["copper"] = {...}             (livestatus.live_status)
    feed.not_open = {"eldora"}
    feed.pct["copper"] = 60                 (resortinfo.beginner_pct)
    """

    def __init__(self, monkeypatch):
        self.days, self.drive_min, self.live, self.pct = {}, {}, {}, {}
        self.not_open = set()
        monkeypatch.setattr(weather, "forecast", self._forecast)
        monkeypatch.setattr(drive, "plan", self._plan)
        monkeypatch.setattr(resortinfo, "beginner_pct", lambda r: self.pct.get(r["id"]))
        monkeypatch.setattr(livestatus, "live_status", lambda r: self.live.get(r["id"]))
        monkeypatch.setattr(livestatus, "summary", lambda live: None)
        monkeypatch.setattr(livestatus, "season_state",
                            lambda r, live: "not_open" if r["id"] in self.not_open else "open")
        monkeypatch.setattr(gear, "call", lambda *a, **k: None)
        monkeypatch.setattr(transit, "for_resort", lambda r: None)
        monkeypatch.setattr(snotel, "resort_snowpack", lambda r: None)
        monkeypatch.setattr(traffic, "waze_sensors", lambda: [])
        monkeypatch.setattr(traffic, "for_resort", lambda r, sensors: None)

    def _forecast(self, r, past_days=None):
        v = self.days[r["id"]]
        if isinstance(v, Exception):
            raise v
        return v

    def _plan(self, r, dep, date, arrive_by, buffer_min, powder=False):
        mins = self.drive_min.get(r["id"], 75)
        return {"drive_min": mins, "leave_at": "06:30", "powder": powder}


@pytest.fixture
def feed(monkeypatch, clock):
    return Feed(monkeypatch)


def resort(rid, name=None, **kw):
    return {"id": rid, "name": name or rid.title(), "lat": 39.6, "lon": -105.9, "base_ft": 9000, "summit_ft": 12000,
            "pass": "ikon", "pass_days": None, **kw}


@pytest.fixture
def client():
    return TestClient(api.app)


@pytest.fixture
def client_from():
    """client_from("172.30.32.2") is a TestClient whose requests come from that address."""
    return lambda ip: TestClient(api.app, client=(ip, 50000))
