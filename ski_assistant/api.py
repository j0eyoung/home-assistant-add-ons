"""API + single-page UI. Served through Home Assistant ingress on port 8099."""
import datetime as dt
import ipaddress
import os
import re
from concurrent.futures import ThreadPoolExecutor
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

import accuracy
import advisor
import claudecode
import dailysnow
import db
import drive
import forecast
import garmin
import ha
import livestatus
import ranking
import resortinfo
import resorts
import scheduler
import season
import settings
import snotel
import traffic
import trailmap
import transit
import util

app = FastAPI(title="Ski Assistant", docs_url=None, redoc_url=None, openapi_url=None)
STATIC = os.path.join(os.path.dirname(__file__), "static")


def _version():
    """The add-on version from config.yaml, stamped into the page's file links (?v=) so an update loads fresh files."""
    try:
        with open(os.path.join(os.path.dirname(__file__), "config.yaml"), encoding="utf-8") as f:
            return re.search(r'^version:\s*"?([^"\n]+)"?', f.read(), re.M).group(1)
    except Exception:
        return "dev"


VERSION = _version()
ALERT_IN = float(os.getenv("POWDER_ALERT_INCHES", "6"))

# Inside Home Assistant only the ingress proxy (172.30.32.2, already logged in to HA) gets the whole app. Other
# add-ons on the internal network (the Daily Briefing reads /api/best-days and /api/live) may only read
# forecasts and rankings: no changes, no sign-ins, no settings (home location, entities) and no keys.
# Outside Home Assistant (local development) everything is allowed.
INGRESS = ipaddress.ip_address("172.30.32.2")
HASSIO_NET = ipaddress.ip_network("172.30.32.0/23")
PRIVATE_READS = ("/api/settings", "/api/garmin", "/api/claude", "/api/map", "/api/traffic", "/api/days")


@app.middleware("http")
async def _only_home_assistant(request: Request, call_next):
    if os.getenv("SUPERVISOR_TOKEN"):
        try:
            ip = ipaddress.ip_address(request.client.host)
        except Exception:
            ip = None
        path = request.url.path
        reader = (ip is not None and ip in HASSIO_NET and request.method == "GET" and path.startswith("/api/")
                  and not path.startswith(PRIVATE_READS) and "refresh" not in request.query_params)
        if ip != INGRESS and not reader:
            return JSONResponse({"detail": "Open Ski Assistant from Home Assistant."}, status_code=403)
    return await call_next(request)


@app.middleware("http")
async def _fresh_ui(request, call_next):
    """The browser checks the page and its files with the add-on each load (a quick 304 when unchanged), so an
    update shows straight away instead of the old cached copy."""
    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.on_event("startup")
def _startup():
    db.init()
    scheduler.start()
    garmin.start_background(on_new_today=_garmin_new_today)


def _garmin_new_today(activities):
    """A ride recorded on Garmin today: the boot and glove drying reminder."""
    r = garmin.nearest_resort(activities[0].get("startLatitude"), activities[0].get("startLongitude"))
    scheduler.drying_reminder(r["name"] if r else "the mountain")


# Conditions and planning
@app.get("/api/resorts")
def get_resorts():
    return resorts.load()


@app.put("/api/resorts")
def put_resorts(items: List[dict]):
    try:
        resorts.save(items)
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e))
    return resorts.load()


@app.get("/api/best-days")
def best_days(date: Optional[str] = None, skis: bool = False, departure: Optional[str] = None):
    return ranking.best_days(resorts.load(), date, skis=skis, departure=departure)


@app.get("/api/alerts")
def alerts():
    return ranking.powder_alerts(resorts.load(), threshold_in=ALERT_IN)


@app.get("/api/outlook")
def outlook(days: int = 5, skis: bool = False, departure: Optional[str] = None):
    """The Today tab's day plates and sign: the top resort for each of the next few days, the best of those days,
    and any powder alerts."""
    o = ranking.outlook(resorts.load(), days, skis=skis, departure=departure)
    return {**o, "powder_in": ALERT_IN, "alerts": alerts()}


@app.get("/api/snowpack")
def snowpack_all():
    return {r["id"]: snotel.resort_snowpack(r) for r in resorts.load()}


@app.get("/api/live")
def live():
    return {r["id"]: livestatus.live_status(r) for r in resorts.load()}


@app.get("/api/transit")
def transit_all():
    return {r["id"]: transit.for_resort(r) for r in resorts.load()}


class Ask(BaseModel):
    question: str
    date: Optional[str] = None
    skis: bool = False
    departure: Optional[str] = None


@app.post("/api/ask")
def ask(a: Ask):
    if not advisor.available():
        raise HTTPException(400, "Connect Claude in Settings first.")
    try:
        return advisor.ask(a.question.strip()[:500], a.date, a.skis, a.departure)
    except Exception as e:
        raise HTTPException(502, f"Claude request failed: {e}")


@app.get("/api/briefing", response_class=PlainTextResponse)
def briefing():
    """Short plain-text summary for the Daily Briefing add-on."""
    rows = [r for r in ranking.best_days(resorts.load()) if "error" not in r]
    lines = []
    if rows:
        t = rows[0]
        lines.append(f"Best ski pick today: {t['resort']} ({t['fresh_in']} in fresh, high {round(t['tmax_f'])}F, "
                     f"gusts {round(t['gust_mph'])} mph). Leave by {t['leave']['leave_at']}.")
    for a in alerts():
        lines.append(f"Powder alert: {a['resort']} {a['snow_in']} in from {a['first_day']}.")
    return "\n".join(lines) or "No ski data right now."


# OpenSnow-style forecast
def _report(r, names=True):
    """Observed snow and the resort's own report; names=False leaves out the per-lift and per-trail lists."""
    live = livestatus.live_status(r)
    return {"snotel": snotel.resort_snowpack(r), "reported": live if names else livestatus.summary(live)}


def _row(r):
    try:
        return {"id": r["id"], "name": r["name"], "pass": r.get("pass"), "summary": forecast.summary(r),
                **_report(r, names=False)}
    except Exception as e:
        return {"id": r["id"], "name": r["name"], "pass": r.get("pass"), "error": str(e)}


@app.get("/api/forecast")
def forecast_all():
    """Every resort's snow summary (last 5 days, next 15) and observed snow, fetched in parallel."""
    rs = resorts.load()
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(_row, rs))
    for row, r in zip(rows, rs):
        row["lat"], row["lon"] = r["lat"], r["lon"]
    return rows


@app.get("/api/resort/{resort_id}")
def resort_detail(resort_id: str, band: str = "mid", departure: Optional[str] = None):
    r = next((x for x in resorts.load() if x["id"] == resort_id), None)
    if not r:
        raise HTTPException(404, "unknown resort")
    if band not in forecast.BANDS:
        raise HTTPException(400, "band must be base, mid or summit")
    try:
        days = forecast.daily(r, band)
        hours = forecast.next48(r, band)
        as_of = forecast.hourly(r)["as_of"]
    except Exception as e:
        raise HTTPException(502, f"forecast failed: {e}")
    st = settings.load()
    today = util.today().isoformat()
    return {"resort": {k: r[k] for k in ("id", "name", "base_ft", "summit_ft", "lat", "lon")} | {"pass": r.get("pass")},
            "band": band, "elevations": forecast.band_ft(r), "models": list(forecast.MODELS.values()),
            "daily": days, "next48": hours, "as_of": as_of, **_report(r),
            "info": resortinfo.info(r) | {"openskimap_url": resortinfo.openskimap_url(r)},
            "transit": transit.for_resort(r), "traffic": traffic.for_resort(r), "accuracy": accuracy.scores(r["id"]),
            "leave_today": drive.plan(r, settings.departure(departure), today, st["arrive_by"], st["buffer_min"])}


@app.get("/api/resort/{resort_id}/trailmap")
def resort_trailmap(resort_id: str):
    """Runs and lifts from OpenStreetMap, each marked open or closed from the resort's live report."""
    r = next((x for x in resorts.load() if x["id"] == resort_id), None)
    if not r:
        raise HTTPException(404, "unknown resort")
    try:
        return trailmap.for_resort(r)
    except Exception as e:
        raise HTTPException(502, f"trail map failed: {e}")


@app.get("/api/traffic")
def traffic_now():
    """Waze sensors found in Home Assistant, which resort each matches, I-70 corridor alerts and COtrip travel times."""
    sensors = traffic.waze_sensors()
    roads = sorted({x for r in resorts.load() for x in traffic.roads_for(r)})
    return {"waze_sensors": sensors, "waze": {r["id"]: traffic.waze_for(r, sensors) for r in resorts.load()},
            "cotrip": traffic.alerts(roads), "travel_times": traffic.travel_times()}


@app.get("/api/traffic/debug")
def traffic_debug():
    return traffic.debug()


@app.get("/api/daily-snow")
def daily_snow(refresh: bool = False):
    try:
        return dailysnow.get(refresh=refresh)
    except Exception as e:
        raise HTTPException(502, f"Daily Snow failed: {e}")


# Season log
def _iso_date(v):
    """Dates are stored as text and compared as text, so only a real YYYY-MM-DD gets in."""
    try:
        return dt.date.fromisoformat(str(v).strip()[:10]).isoformat()
    except ValueError:
        raise ValueError("Dates look like 2026-12-05.")


class Day(BaseModel):
    date: str
    resort_id: str = Field(max_length=100)
    equipment: str  # board | ski
    vertical_ft: Optional[int] = Field(None, ge=0, le=1_000_000)
    notes: str = Field("", max_length=2000)

    @field_validator("date")
    @classmethod
    def check_date(cls, v):
        return _iso_date(v)


class Going(BaseModel):
    date: str
    resort_id: str = Field(max_length=100)
    skis: bool = False

    @field_validator("date")
    @classmethod
    def check_date(cls, v):
        return _iso_date(v)


@app.post("/api/going")
def going(g: Going):
    """'I'm going': puts the day's packing list on the Home Assistant to-do list."""
    db.x("INSERT OR IGNORE INTO plans(date, resort_id, created) VALUES (?,?,?)",
         (g.date, g.resort_id, util.now().strftime("%Y-%m-%d %H:%M")))
    if not ha.available():
        return {"added": [], "note": "Saved. The packing list goes to Home Assistant when the add-on runs there."}
    added = scheduler.packing_list(g.resort_id, g.date, skis=g.skis)
    return {"added": added, "note": f"{len(added)} items added to your list." if added else "Already on your list."}


@app.get("/api/stats")
def stats():
    return season.stats()


@app.get("/api/recap")
def recap():
    return season.recap()


@app.get("/api/days")
def days():
    return season.list_days()


@app.post("/api/days")
def add_day(d: Day):
    if d.equipment not in ("board", "ski"):
        raise HTTPException(400, "equipment must be board or ski")
    new_id = season.add_day(d.date, d.resort_id, d.equipment, d.vertical_ft, d.notes)
    name = next((r["name"] for r in resorts.load() if r["id"] == d.resort_id), d.resort_id)
    if d.date == util.today().isoformat():
        scheduler.drying_reminder(name)
    return {"id": new_id}


class DayEquipment(BaseModel):
    equipment: str


@app.patch("/api/days/{day_id}")
def set_day_equipment(day_id: int, e: DayEquipment):
    if e.equipment not in ("board", "ski"):
        raise HTTPException(400, "equipment must be board or ski")
    season.set_equipment(day_id, e.equipment)
    return {"ok": True}


@app.delete("/api/days/{day_id}")
def delete_day(day_id: int):
    season.delete_day(day_id)
    return {"ok": True}


# Garmin import
class GarminLogin(BaseModel):
    email: str
    password: str


class GarminCode(BaseModel):
    code: str


@app.get("/api/garmin")
def garmin_state():
    return garmin.status()


@app.post("/api/garmin/connect")
def garmin_connect(g: GarminLogin):
    result = garmin.connect(g.email, g.password)
    if result["ok"] and not result["needs_mfa"]:
        garmin.sync()
    return {**result, **garmin.status()}


@app.post("/api/garmin/mfa")
def garmin_mfa(c: GarminCode):
    result = garmin.submit_mfa(c.code)
    if result["ok"]:
        garmin.sync()
    return {**result, **garmin.status()}


@app.post("/api/garmin/sync")
def garmin_sync():
    added, error, _ = garmin.sync()
    return {"added": added, "error": error, **garmin.status()}


@app.post("/api/garmin/disconnect")
def garmin_disconnect():
    garmin.disconnect()
    return garmin.status()


# Gear upkeep
class Service(BaseModel):
    date: str
    equipment: str
    kind: str  # wax | tune

    @field_validator("date")
    @classmethod
    def check_date(cls, v):
        return _iso_date(v)


@app.get("/api/gear")
def gear_upkeep():
    return season.upkeep()


@app.post("/api/gear")
def add_service(s: Service):
    if s.equipment not in ("board", "ski") or s.kind not in ("wax", "tune"):
        raise HTTPException(400, "equipment must be board or ski, kind wax or tune")
    return {"id": season.add_service(s.date, s.equipment, s.kind)}


# Settings
@app.get("/api/map")
def map_config():
    """Basemap for the radar and trail maps. A CARTO key (add-on option) is used by the browser to load its tiles."""
    return {"carto_key": os.getenv("CARTO_API_KEY", "")}


@app.get("/api/settings")
def get_settings():
    return {"settings": settings.load(), "phones": ha.notify_services() if ha.available() else [],
            "in_home_assistant": ha.available()}


@app.put("/api/settings")
def put_settings(patch: dict):
    try:
        return settings.save(patch)
    except OSError as e:
        raise HTTPException(400, str(e))


# Claude Code sign-in (same flow as the Workout Tracker)
@app.get("/api/claude")
def claude_state():
    return claudecode.login_state()


@app.post("/api/claude/login")
def claude_login():
    return claudecode.start_login()


class LoginCode(BaseModel):
    code: str = Field(max_length=500)


@app.post("/api/claude/code")
def claude_code(c: LoginCode):
    return claudecode.send_code(c.code)


@app.post("/api/claude/cancel")
def claude_cancel():
    return claudecode.cancel_login()


@app.post("/api/claude/logout")
def claude_logout():
    claudecode.logout()
    return claudecode.login_state()


@app.get("/")
def index():
    with open(os.path.join(STATIC, "index.html"), encoding="utf-8") as f:
        return HTMLResponse(f.read().replace("__V__", VERSION))


app.mount("/static", StaticFiles(directory=STATIC), name="static")
