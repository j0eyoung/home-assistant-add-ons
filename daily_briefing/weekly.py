"""The weekly look: workouts against the plan, money against the weekly allowance and the bills coming up, the
next seven dinners and what to use up, and the best ski day with the lifts open. Built like the daily sections:
each one fails on its own ("Unavailable", "Not set up", "Off season", "Turned off"), is published as
sensor.daily_briefing_week_<key> and is sent to the phone once a week.

Reads the other add-ons over Home Assistant's internal network and never writes to them. Kept in memory only.
Nothing from work or from a calendar is put in here: the Week view is cast to the TV."""
import collections
import datetime
import threading
import time

import addons
import config
import ha
import sections
import sections_ha

Off = addons.Off
REBUILD_SECONDS = 1800      # the week changes slowly, and a rebuild asks four add-ons for a week of data each
FRESH_SECONDS = 300         # the phone summary is built from data no older than this
TICK_SECONDS = 60
MAX_BILLS, MAX_USE_UP, MAX_RESORTS = 4, 5, 6


def _date(iso):
    return datetime.date.fromisoformat(str(iso)[:10])


def _wd(iso):
    """2026-10-21 -> Wed"""
    return _date(iso).strftime("%a")


def _md(d):
    """Oct 21 (no leading zero, no platform-specific strftime flags)."""
    d = d if isinstance(d, datetime.date) else _date(d)
    return f"{d.strftime('%b')} {d.day}"


def week_label(today):
    """The Monday-to-Sunday week `today` is in: "Oct 19 – Oct 25"."""
    monday = today - datetime.timedelta(days=today.weekday())
    return f"{_md(monday)} – {_md(monday + datetime.timedelta(days=6))}"


def _is_send_day(n):
    return config.WEEK_DAYS[n.weekday()] == config.options()["weekly_day"]


def _more(items, cap):
    return [f"+ {len(items) - cap} more"] if len(items) > cap else []


# ---------------------------------------------------------------- workouts (Workout Tracker /api/week)
_FOCUS_ORDER = ("strength", "cardio", "recovery")


def _workout_name(d):
    """Tue cardio, Thu strength, Sat snow day: skiing"""
    return f"{d.get('weekday') or _wd(d['date'])} {str(d.get('label') or d.get('focus') or 'workout').lower()}"


def workouts():
    if addons._sensor("sensor.workout_today") is None:
        raise Off("Workout Tracker not found")
    days = (addons._get("workout", "/api/week?offset=0") or {}).get("days") or []
    planned = [d for d in days if d.get("focus") != "rest" or d.get("status") == "done"]
    if not planned:
        return {"headline": "No workouts planned", "lines": ["No workouts planned this week"]}
    done = [d for d in planned if d.get("status") == "done"]
    missed = [d for d in planned if d.get("status") == "missed"]
    todo = [d for d in planned if d.get("status") in ("today", "upcoming")]
    headline = f"{len(done)} of {len(planned)} workouts done"
    lines, phone = [headline], headline
    if missed:
        lines.append("Missed: " + ", ".join(_workout_name(d) for d in missed))
        phone += " · missed " + ", ".join(str(d.get("weekday") or _wd(d["date"])) for d in missed)
    if todo:
        lines.append("Still to do: " + ", ".join(_workout_name(d) for d in todo))
    elif not missed:
        lines.append("Every planned workout done")
    streak = addons._sensor("sensor.workout_streak")
    if streak is not None:
        try:
            n = int(float(streak["state"]))
            lines.append(f"Streak: {n} day{'s' if n != 1 else ''}")
        except ValueError:
            pass
    if _is_send_day(sections_ha.now()):        # the day of the weekly summary: what next week holds
        try:
            nxt = (addons._get("workout", "/api/week?offset=1") or {}).get("days") or []
            count = collections.Counter(d.get("focus") for d in nxt)
            bits = [f"{count[f]} {f}" for f in _FOCUS_ORDER if count[f]]
            if bits:
                lines.append("Next week: " + ", ".join(bits))
                phone += " · next week " + ", ".join(bits)
        except Exception:
            pass            # this week is still worth showing
    return {"headline": headline, "lines": lines, "phone": phone}


# ---------------------------------------------------------------- money (Budget /api/summary)
def money():
    token = config.options()["api_token"]
    if not token:
        raise Off("Not set up")
    s = addons._get("money", "/api/summary", token)
    usd = addons._usd
    sts = s.get("safeToSpend") or {}
    month = f"{usd(s.get('spent') or 0)} of {usd(s['budgeted'])}" if s.get("budgeted") is not None else None
    if sts.get("weekly") is not None and sts.get("left") is not None:
        weekly, left = float(sts["weekly"]), float(sts["left"])
        headline = (f"{usd(left)} over the {usd(weekly)} weekly allowance" if left < 0
                    else f"{usd(left)} left of {usd(weekly)} this week")
        lines = [headline]
        if sts.get("spent") is not None:
            lines.append(f"Spent {usd(sts['spent'])} of {usd(weekly)} this week")
        if month:
            lines.append(f"Month so far: {month}")
    elif month:
        headline = f"{month} spent this month"
        lines = [headline]
    else:
        headline = "No budget data"
        lines = [headline]
    phone = headline
    bills = sorted((b for b in s.get("upcoming") or [] if b.get("due")), key=lambda b: str(b["due"]))
    if bills:
        total = usd(sum(float(b.get("amount") or 0) for b in bills))
        lines.append(f"Bills in the next 7 days: {total}")
        lines += [f"{_md(b['due'])}: {b.get('merchant') or 'Bill'} {usd(b.get('amount') or 0)}" for b in bills[:MAX_BILLS]]
        lines += _more(bills, MAX_BILLS)
        phone += f" · bills in the next 7 days {total}"
    elif "upcoming" in s:
        lines.append("No bills in the next 7 days")
    lines += [str(c["message"]) for c in (s.get("cardsDue") or [])[:2] if c.get("message")]
    for b in [b for b in (s.get("yearlyBills") or {}).get("dueSoon") or [] if b.get("due")][:2]:
        short = float(b.get("short") or 0)
        lines.append(f"{b.get('name') or 'Yearly bill'} {usd(b.get('amount') or 0)} due {_md(b['due'])}"
                     + (f" ({usd(short)} short)" if short > 0 else ""))
    return {"headline": headline, "lines": lines, "phone": phone}


# ---------------------------------------------------------------- meals (Meal Planner /meals/week, /meals/pantry)
def meals():
    today = sections_ha.now().date()
    days = addons._get("meals", f"/meals/week?start={today.isoformat()}") or []
    dinners = [(d["date"], ((d.get("meals") or {}).get("dinner") or {}).get("name")) for d in days if d.get("date")]
    planned = [(day, name) for day, name in dinners if name]
    if not planned:
        headline, lines = "No dinners planned", ["No dinners planned for the next 7 days"]
    else:
        headline = f"{len(planned)} of {len(dinners)} dinners planned"
        lines = [headline] + [f"{_wd(day)}: {name}" for day, name in planned]
        missing = [_wd(day) for day, name in dinners if not name]
        if missing:
            lines.append("No dinner yet: " + ", ".join(missing))
    phone = headline
    try:
        soon = [i for i in addons._get("meals", "/meals/pantry").get("use_soon") or [] if i.get("name")]
        if soon:
            def when(i):
                exp = str(i.get("expires") or "")[:10]
                return "" if not exp else " (expired)" if exp < today.isoformat() else f" ({_wd(exp)})"
            lines.append("Use up: " + ", ".join(f"{i['name']}{when(i)}" for i in soon[:MAX_USE_UP])
                         + (f", + {len(soon) - MAX_USE_UP} more" if len(soon) > MAX_USE_UP else ""))
            phone += " · use up " + ", ".join(str(i["name"]) for i in soon[:3])
    except Exception:
        pass                # the dinners are still worth showing
    return {"headline": headline, "lines": lines, "phone": phone}


# ---------------------------------------------------------------- ski (Ski Assistant /api/outlook, /api/live)
def ski():
    month = sections_ha.now().month
    live, lifts = {}, False
    try:
        live, lifts = addons._lifts_open()
    except Exception:
        if month not in addons.SKI_MONTHS:
            raise
    if month not in addons.SKI_MONTHS and not lifts:
        raise Off("Off season")
    o = addons._get("ski", "/api/outlook?days=7") or {}
    best = next((d for d in o.get("days") or [] if d.get("date") == o.get("best_date")), None)
    if not best:
        return {"headline": "No ski data", "lines": ["No ski data right now"]}
    headline = f"Best day: {_wd(best['date'])} at {best['resort']}"
    bits = []
    if best.get("fresh_in") is not None:
        bits.append(f"{addons._num(best['fresh_in'])} in fresh")
    if best.get("tmax_f") is not None:
        bits.append(f"high {round(float(best['tmax_f']))}°F")
    if best.get("gust_mph") is not None:
        bits.append(f"gusts {round(float(best['gust_mph']))} mph")
    lines = [headline]
    if bits:
        lines.append(f"{_wd(best['date'])} {_md(best['date'])}: {', '.join(bits)}")
    for a in (o.get("alerts") or [])[:2]:
        if a.get("resort") and a.get("snow_in") is not None:
            lines.append(f"Powder: {a['resort']} {addons._num(a['snow_in'])} in"
                         + (f" from {_wd(a['first_day'])}" if a.get("first_day") else ""))
    try:                    # lifts open now, by resort; the names come with today's ranking
        names = {r["id"]: r for r in addons._get("ski", "/api/best-days") or [] if r.get("id")}
        rows = []
        for rid, v in live.items():
            r = names.get(rid)
            if not r or not v.get("lifts_total"):
                continue
            n = int(v.get("lifts_open") or 0)
            rows.append((-n, f"{r['resort']}: not open" if r.get("not_open") and not n
                         else f"{r['resort']}: {n} of {v['lifts_total']} lifts"))
        rows.sort()
        lines += [text for _, text in rows[:MAX_RESORTS]] + _more(rows, MAX_RESORTS)
    except Exception:
        pass                # the best day is still worth showing
    phone = headline + (f" · {bits[0]}" if bits else "")
    return {"headline": headline, "lines": lines, "phone": phone}


# ---------------------------------------------------------------- build and publish
SECTIONS = [
    ("workouts", "Workouts", "mdi:dumbbell", workouts),
    ("money", "Money", "mdi:cash", money),
    ("meals", "Meals", "mdi:silverware-fork-knife", meals),
    ("ski", "Ski", "mdi:ski", ski),
]

_latest = {"data": None, "at": 0.0}
_lock = threading.Lock()


def _turned_off():
    raise Off("Turned off")


def build():
    """The weekly sections, now. {"updated": iso, "label": "Oct 19 – Oct 25", "sections": [...]}. A section left
    out of the Weekly sections option is not read at all and shows "Turned off" (its TV card says so too)."""
    want = config.options()["weekly_sections"]
    out = [sections.build_one(key, title, icon, fn if key in want else _turned_off)
           for key, title, icon, fn in SECTIONS]
    n = sections_ha.now()
    return {"updated": n.isoformat(timespec="seconds"), "label": week_label(n.date()), "sections": out}


def notification_text(data):
    """The weekly phone summary: one line per section that has something to say."""
    return "\n".join(f"{s['title']}: {s.get('phone') or s['headline']}" for s in data["sections"] if s["status"] == "ok")


def publish(data):
    """Writes sensor.daily_briefing_week_<key> and _week_summary (only the ones whose value changed)."""
    written = 0
    for s in data["sections"]:
        written += ha.publish(f"sensor.daily_briefing_week_{s['key']}", s["headline"],
                              {"friendly_name": f"Daily briefing week {s['title'].lower()}", "icon": s["icon"],
                               "status": s["status"], "lines": s["lines"], "markdown": sections.markdown(s)})
    ok = sum(1 for s in data["sections"] if s["status"] == "ok")
    written += ha.publish("sensor.daily_briefing_week_summary", data["label"],
                          {"friendly_name": "Daily briefing week", "icon": "mdi:calendar-week",
                           "sections_ok": ok, "sections_total": len(data["sections"]),
                           "markdown": "\n\n".join(f"**{s['title']}:** {s['headline']}" for s in data["sections"]
                                                   if s["status"] != "off")})
    return written


def latest():
    with _lock:
        return _latest["data"]


def refresh():
    data = build()
    with _lock:
        _latest.update(data=data, at=time.time())
    return data


# ---------------------------------------------------------------- background loop
_sent = {"week": None}      # (ISO year, ISO week) of the last weekly summary


def _after_send_time(n):
    """True on the weekly day once the weekly time has passed."""
    h, m = (int(x) for x in config.options()["weekly_time"].split(":"))
    return _is_send_day(n) and (n.hour, n.minute) >= (h, m)


def _tick(first):
    n = sections_ha.now()
    week = tuple(n.date().isocalendar())[:2]
    if first and _after_send_time(n):
        _sent["week"] = week        # started after the weekly time (an update or a restart): do not send it late
    due = (ha.available() and config.options()["weekly_notification"] and _sent["week"] != week
           and _after_send_time(n))
    age = time.time() - _latest["at"]
    data = latest()
    if data is None or age >= REBUILD_SECONDS or (due and age >= FRESH_SECONDS):
        data = refresh()
    if ha.available():
        try:
            publish(data)           # writes only what changed, and everything again every 15 minutes
        except Exception as e:
            print(f"Daily briefing: could not publish the weekly sensors: {e}", flush=True)
    if not due:
        return
    svc = ha.notify_service()
    if not svc:
        return                      # no phone found yet: asked again on the next round
    _sent["week"] = week            # claimed first, so a failing send is not repeated every minute
    try:
        ha.send_summary(svc, f"Your week · {data['label']}", notification_text(data), tag="daily-briefing-week")
    except Exception as e:
        print(f"Daily briefing: weekly summary failed: {e}", flush=True)


def start():
    def loop():
        first = True
        while True:
            try:
                _tick(first)
            except Exception as e:
                print(f"Daily briefing: weekly refresh failed: {e}", flush=True)
            first = False
            time.sleep(TICK_SECONDS)
    threading.Thread(target=loop, daemon=True, name="briefing-week").start()
