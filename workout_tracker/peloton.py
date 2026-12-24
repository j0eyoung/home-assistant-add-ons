"""Peloton rides: the bike's numbers, sent to the add-on by whatever reads them (the bike sniffer board, a laptop
script, a Home Assistant automation), kept per ride and offered on Today as cardio to log, like a Garmin activity.

How a ride gets here
--------------------
POST it to the add-on when the ride ends, on its own port on the home network (http://<home-assistant>:8501, the
same port Claude Terminal uses) or through ingress. Uploading needs no key, because a small board can't keep one; an
upload can be up to 10 MB (5 MB as CSV). Two ways, the same fields:

  POST /api/peloton/rides        JSON, as below
  POST /api/peloton/rides/csv    a CSV file as the body: one header row of sample field names, one row per sample.
                                 Ride details go in the query string: ?start=...&ride_id=...&name=...&source=...

  {
    "ride_id": "itsybitsy-0042",           optional; sending the same ride again updates it instead of adding another.
                                           Letters, digits and . _ : - only, up to 64. Without one the start time is used.
    "start":   "2026-11-30T06:15:00-07:00", optional ISO time (or Unix seconds). With an offset it's converted to Home
                                           Assistant's time zone; without one it's taken as local time. Left out (a
                                           board with no clock), the ride is taken to have ended when it arrives.
    "name":    "Morning ride",             optional
    "source":  "peloton-sniffer",          optional: what sent it
    "samples": [ {"t": 0, "power_w": 112, "cadence_rpm": 82, "resistance_pct": 34, "speed_kph": 27.1,
                  "distance_km": 0.0, "heart_rate_bpm": 118}, ... ],
    "summary": { "duration_secs": 1800, "total_kj": 250, "calories": 260, "distance_km": 14.2, ... }  optional
  }

Sample fields (every one is optional except a time; leave out what the bike or board doesn't have):
  t                 seconds since the ride started (or "time": an ISO timestamp or Unix seconds per sample; then "start"
                    defaults to the first sample's time). One sample a second is ideal; anything up to 10 s apart works.
  power_w           watts (Cycling Power Measurement "instantaneous power"; the Peloton's "output")
  cadence_rpm       crank revolutions per minute
  crank_revs, crank_event_time
                    the Cycling Speed and Cadence Measurement's raw crank data (cumulative crank revolutions, and the
                    last crank event time in 1/1024 s, both 16-bit and wrapping). Used to work out cadence when a
                    sample has no cadence_rpm, which is what the nRF52 BLE firmware sends.
  resistance_pct    the Peloton's resistance, 0-100
  speed_kph         km/h (or speed_mph)
  distance_km       distance so far, km (or distance_mi). Without it, distance comes from speed.
  heart_rate_bpm    heart rate, if a strap is paired with the board
Short names also work: power, cadence, resistance, hr, heart_rate.

What is worked out from the samples (a value in "summary" wins over the worked-out one):
  duration_secs     first to last sample, plus one sample's length
  total_kj          output: watts x seconds / 1000. A gap of more than 10 s between samples counts as paused.
  calories          given, or estimated as about 1 kcal per kJ of output (the usual cycling rule of thumb)
  distance_km       from distance_km samples, else from speed
  averages/maxima   power, cadence, resistance, speed and heart rate, averaged over time

Samples are kept with the ride (one list per field) so a chart can be drawn later. Rides shorter than a minute are
turned away as noise. Nothing here talks to the bike or to Peloton's service.

Examples with made-up numbers: samples/peloton_ride.json and samples/peloton_ride.csv. From a laptop:
  curl -X POST http://homeassistant.local:8501/api/peloton/rides -H "Content-Type: application/json" \\
       --data-binary @samples/peloton_ride.json
  curl -X POST "http://homeassistant.local:8501/api/peloton/rides/csv?start=2026-11-30T06:15:00" \\
       -H "Content-Type: text/csv" --data-binary @samples/peloton_ride.csv
The answer is {"ok", "created", "ride": the summary, "warnings": [...]}; a 400 says in plain words what was wrong.
GET /api/peloton/rides lists the last 30 days, GET /api/peloton/rides/<ride_id> adds the samples, and
POST /api/peloton/rides/ignore {"ids": [...]} stops a ride (a test upload, say) being offered on Today. Unlike the
uploads, these three need the add-on's access key when called on the port (see access.py):
  curl -H "Authorization: Bearer <access key>" http://homeassistant.local:8501/api/peloton/rides"""
import datetime
import json
import re
import sqlite3

from db import DB_PATH
import history

MIN_RIDE_SECS = 60
MAX_SAMPLES = 30000            # about eight hours at one a second
MAX_GAP_SECS = 10              # a longer gap between samples counts as paused
SAME_RIDE_MINUTES = 15         # a watch ride starting this close to a Peloton ride is the same ride
CARRY_CADENCE_SECS = 3         # CSC data: no new crank turn for this long means you stopped pedalling

FIELDS = ("power_w", "cadence_rpm", "resistance_pct", "speed_kph", "distance_km", "heart_rate_bpm")
RANGES = {"power_w": (0, 3000), "cadence_rpm": (0, 250), "resistance_pct": (0, 100), "speed_kph": (0, 100),
          "distance_km": (0, 1000), "heart_rate_bpm": (30, 250)}
ALIASES = {"power": "power_w", "watts": "power_w", "output_w": "power_w", "cadence": "cadence_rpm", "rpm": "cadence_rpm",
           "resistance": "resistance_pct", "hr": "heart_rate_bpm", "heart_rate": "heart_rate_bpm"}
SUMMARY_KEYS = ("duration_secs", "distance_km", "total_kj", "calories", "avg_power_w", "max_power_w", "avg_cadence_rpm",
                "max_cadence_rpm", "avg_resistance_pct", "max_resistance_pct", "avg_speed_kph", "max_speed_kph",
                "avg_hr", "max_hr")
ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
LIST_COLUMNS = ("ride_id, date, start, source, name, duration_secs, minutes, distance_km, total_kj, calories, "
                "calories_estimated, avg_power_w, max_power_w, avg_cadence_rpm, max_cadence_rpm, avg_resistance_pct, "
                "max_resistance_pct, avg_speed_kph, max_speed_kph, avg_hr, max_hr, sample_count, received_at, status, log_id")


class RideError(ValueError):
    """The upload can't be used; the message says why, in plain words."""


def _ensure_table(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS peloton_rides (
        ride_id TEXT PRIMARY KEY, date TEXT, start TEXT, source TEXT, name TEXT, duration_secs INTEGER, minutes INTEGER,
        distance_km REAL, total_kj REAL, calories INTEGER, calories_estimated INTEGER, avg_power_w INTEGER,
        max_power_w INTEGER, avg_cadence_rpm INTEGER, max_cadence_rpm INTEGER, avg_resistance_pct INTEGER,
        max_resistance_pct INTEGER, avg_speed_kph REAL, max_speed_kph REAL, avg_hr INTEGER, max_hr INTEGER,
        sample_count INTEGER, samples JSON, received_at TEXT, status TEXT DEFAULT 'new', log_id INTEGER)""")


# --- Reading the upload -------------------------------------------------------------------------------------------

def _num(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, str):
        v = v.strip()
        if not v:
            return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def _local_tz():
    return history.local_now().tzinfo


def _parse_time(s, what):
    """ISO text (or Unix seconds) -> a naive local datetime, converted to Home Assistant's time zone when it has an
    offset."""
    epoch = _num(s)
    if isinstance(s, datetime.datetime):
        dt = s
    elif epoch is not None and epoch > 1e9:          # a board with a network clock may send Unix time
        dt = datetime.datetime.fromtimestamp(epoch, tz=datetime.timezone.utc)
    else:
        text = str(s or "").strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.datetime.fromisoformat(text)
        except ValueError:
            raise RideError(f"{what} must be an ISO time like 2026-11-30T06:15:00 (got {str(s)[:40]!r}).")
    if dt.tzinfo is not None:
        dt = dt.astimezone(_local_tz()).replace(tzinfo=None)
    return dt.replace(microsecond=0)


def _clean_sample(raw, warnings):
    """One sample -> {"t" or "time", canonical fields}; values outside sensible ranges are dropped with a warning."""
    if not isinstance(raw, dict):
        raise RideError("Each sample must be an object with a time and the bike's numbers.")
    s = {}
    for k, v in raw.items():
        key = str(k).strip().lower()
        key = ALIASES.get(key, key)
        if key in ("time", "timestamp"):
            s["time"] = v
            continue
        if key == "speed_mph":
            n = _num(v)
            key, v = "speed_kph", (n * 1.609344 if n is not None else None)
        elif key == "distance_mi":
            n = _num(v)
            key, v = "distance_km", (n * 1.609344 if n is not None else None)
        if key in FIELDS or key in ("t", "crank_revs", "crank_event_time"):
            n = _num(v)
            if n is None:
                continue
            limits = RANGES.get(key)
            if limits is not None and not (limits[0] <= n <= limits[1]):
                warnings[key] = warnings.get(key, 0) + 1
                continue
            s[key] = n
    return s


def _derive_cadence(samples):
    """Cadence from the CSC crank data where a sample has none: crank turns over crank time, both 16-bit counters."""
    prev, last_turn_t, carried = None, None, None
    for s in samples:
        if "crank_revs" not in s or "crank_event_time" not in s:
            prev = None
            continue
        if prev is not None and "cadence_rpm" not in s:
            revs = (int(s["crank_revs"]) - int(prev["crank_revs"])) % 65536
            ticks = (int(s["crank_event_time"]) - int(prev["crank_event_time"])) % 65536
            if revs and ticks:
                rpm = revs * 60 * 1024 / ticks
                if rpm <= RANGES["cadence_rpm"][1]:
                    carried, last_turn_t = rpm, s["t"]
                    s["cadence_rpm"] = rpm
            elif carried is not None and last_turn_t is not None and s["t"] - last_turn_t < CARRY_CADENCE_SECS:
                s["cadence_rpm"] = carried
            else:
                s["cadence_rpm"] = 0.0
        prev = s
    return samples


def _prepare_samples(raw_samples, start, warnings):
    """Cleans, times and sorts the samples. Returns (samples with "t" from 0, start datetime or None)."""
    if raw_samples is None:
        return [], start
    if not isinstance(raw_samples, list):
        raise RideError("samples must be a list.")
    if len(raw_samples) > MAX_SAMPLES:
        raise RideError(f"Too many samples ({len(raw_samples)}); send at most {MAX_SAMPLES}, about eight hours at one a second.")
    cleaned = [_clean_sample(r, warnings) for r in raw_samples]
    timed = [s for s in cleaned if "t" in s]
    stamped = [s for s in cleaned if "t" not in s and "time" in s]
    if stamped and not timed:
        for s in stamped:
            s["at"] = _parse_time(s.pop("time"), "A sample's time")
        first = min(s["at"] for s in stamped)
        origin = start if start is not None else first
        start = origin
        for s in stamped:
            s["t"] = (s.pop("at") - origin).total_seconds()
        timed = stamped
    dropped = len(cleaned) - len(timed)
    if dropped:
        warnings["no_time"] = warnings.get("no_time", 0) + dropped
    for s in timed:
        s.pop("time", None)
    timed.sort(key=lambda s: s["t"])
    out, seen = [], set()
    for s in timed:                       # one sample per moment: a repeat of the same t is dropped
        if s["t"] in seen or s["t"] < 0:
            continue
        seen.add(s["t"])
        out.append(s)
    if out and out[0]["t"] != 0:
        base = out[0]["t"]
        for s in out:
            s["t"] -= base
    return _derive_cadence(out), start


def _step(samples):
    """A typical gap between samples (the median), for the last sample's length."""
    gaps = sorted(b["t"] - a["t"] for a, b in zip(samples, samples[1:]) if 0 < b["t"] - a["t"] <= MAX_GAP_SECS)
    return gaps[len(gaps) // 2] if gaps else 1.0


def summarise(samples):
    """Totals, averages and maxima worked out from the samples."""
    if not samples:
        return {}
    step = _step(samples)
    weights = []
    for i, s in enumerate(samples):
        gap = samples[i + 1]["t"] - s["t"] if i + 1 < len(samples) else step
        weights.append(gap if gap <= MAX_GAP_SECS else 0.0)
    out: dict[str, float] = {"duration_secs": float(round(samples[-1]["t"] + step))}

    def avg_max(key):
        """(time-weighted average, maximum) of a field, or None when no sample has it."""
        pairs = [(float(s[key]), w) for s, w in zip(samples, weights) if key in s]
        if not pairs:
            return None
        total_w = sum(w for _, w in pairs)
        avg = sum(v * w for v, w in pairs) / total_w if total_w else sum(v for v, _ in pairs) / len(pairs)
        return avg, max(v for v, _ in pairs)

    for key, a_name, m_name in (("power_w", "avg_power_w", "max_power_w"), ("cadence_rpm", "avg_cadence_rpm", "max_cadence_rpm"),
                                ("resistance_pct", "avg_resistance_pct", "max_resistance_pct"),
                                ("heart_rate_bpm", "avg_hr", "max_hr"), ("speed_kph", "avg_speed_kph", "max_speed_kph")):
        found = avg_max(key)
        if found is not None:
            out[a_name], out[m_name] = found
    if any("power_w" in s for s in samples):
        out["total_kj"] = round(sum(s.get("power_w", 0) * w for s, w in zip(samples, weights)) / 1000, 1)
    dist = [s["distance_km"] for s in samples if "distance_km" in s]
    if dist:
        out["distance_km"] = round(max(dist) - min(dist), 2)
    elif any("speed_kph" in s for s in samples):
        out["distance_km"] = round(sum(s.get("speed_kph", 0) * w for s, w in zip(samples, weights)) / 3600, 2)
    return out


def _columns(samples):
    """Samples as one list per field (much smaller to keep than a list of objects)."""
    keys = ["t"] + [k for k in FIELDS if any(k in s for s in samples)]
    return {k: [(round(s[k], 2) if k in s else None) for s in samples] for k in keys}


def build_ride(payload, now=None):
    """The upload -> (ride row ready to store, warnings). Raises RideError when it can't be used."""
    if not isinstance(payload, dict):
        raise RideError("Send the ride as a JSON object.")
    warnings = {}
    now = (now or history.local_now()).replace(tzinfo=None, microsecond=0)
    start = _parse_time(payload["start"], "start") if payload.get("start") else None
    samples, start = _prepare_samples(payload.get("samples"), start, warnings)
    worked = summarise(samples)
    given = payload.get("summary") or {}
    if not isinstance(given, dict):
        raise RideError("summary must be an object.")
    for k in SUMMARY_KEYS:
        n = _num(given.get(k))
        if n is not None and n >= 0:
            worked[k] = n
    duration = int(round(worked.get("duration_secs") or 0))
    if duration < MIN_RIDE_SECS:
        raise RideError(f"That's {duration} s of riding; rides shorter than a minute aren't kept. "
                        "Send samples with a time (t, in seconds) or a summary with duration_secs.")
    if start is None:
        start = now - datetime.timedelta(seconds=duration)     # a board with no clock: it just finished
    if start > now + datetime.timedelta(minutes=5):
        raise RideError("The ride's start is in the future. Check the board's clock or leave start out.")
    ride_id = str(payload.get("ride_id") or "").strip() or f"peloton-{start:%Y%m%d-%H%M%S}"
    if not ID_RE.match(ride_id):
        raise RideError("ride_id may only use letters, digits and . _ : - (up to 64).")
    def whole(k):
        v = worked.get(k)
        return None if v is None else int(round(v))

    def tenths(k, places=1):
        v = worked.get(k)
        return None if v is None else round(v, places)

    kj = tenths("total_kj")
    calories, estimated = whole("calories"), False
    if calories is None and kj is not None:
        calories, estimated = int(round(kj)), True              # about 1 kcal burned per kJ of output
    distance = tenths("distance_km", 2)
    ride: dict = {
        "ride_id": ride_id, "date": start.date().isoformat(), "start": start.isoformat(),
        "source": str(payload.get("source") or "peloton")[:60], "name": str(payload.get("name") or "").strip()[:120],
        "duration_secs": duration, "minutes": max(1, int(round(duration / 60))),
        "distance_km": distance or None,                        # 0 km (no speed from the bike) shows as no distance
        "total_kj": kj, "calories": calories, "calories_estimated": int(estimated),
        "sample_count": len(samples), "samples": json.dumps(_columns(samples)) if samples else None,
        "received_at": now.isoformat(),
    }
    for k in ("avg_power_w", "max_power_w", "avg_cadence_rpm", "max_cadence_rpm", "avg_resistance_pct",
              "max_resistance_pct", "avg_hr", "max_hr"):
        ride[k] = whole(k)
    for k in ("avg_speed_kph", "max_speed_kph"):
        ride[k] = tenths(k)
    notes = []
    names = {"no_time": "samples with no time", "power_w": "power", "cadence_rpm": "cadence", "resistance_pct": "resistance",
             "speed_kph": "speed", "distance_km": "distance", "heart_rate_bpm": "heart rate"}
    for k, n in sorted(warnings.items()):
        notes.append(f"Left out {n} {names.get(k, k)} value{'s' if n != 1 else ''}"
                     + ("" if k == "no_time" else " outside the usual range") + ".")
    return ride, notes


def parse_csv(text):
    """CSV text (a header row of sample field names) -> a list of sample dicts."""
    import csv
    import io
    rows = list(csv.DictReader(io.StringIO(text.lstrip(chr(0xFEFF)))))
    if not rows:
        raise RideError("The CSV has no samples. The first row names the fields (t, power_w, cadence_rpm...).")
    return [{k: v for k, v in r.items() if k is not None} for r in rows]


# --- Storing and reading rides ------------------------------------------------------------------------------------

def store(ride):
    """Adds the ride, or refreshes it when the same ride_id comes again (keeping whether it was logged or set aside).
    Returns True when it's new."""
    conn = sqlite3.connect(DB_PATH)
    _ensure_table(conn)
    known = conn.execute("SELECT 1 FROM peloton_rides WHERE ride_id = ?", (ride["ride_id"],)).fetchone() is not None
    cols = [k for k in ride]
    conn.execute(
        f"INSERT INTO peloton_rides ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))}) "
        f"ON CONFLICT(ride_id) DO UPDATE SET {', '.join(f'{c} = excluded.{c}' for c in cols if c != 'ride_id')}",
        [ride[c] for c in cols])
    conn.commit()
    conn.close()
    return not known


def _rows(sql, args=()):
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        _ensure_table(conn)
        rows = [dict(r) for r in conn.execute(sql, args)]
        conn.close()
    except sqlite3.Error:
        return []
    return rows


def rides(since_iso=None, statuses=None):
    """Ride summaries (no samples), newest first."""
    where, args = [], []
    if since_iso:
        where.append("date >= ?")
        args.append(since_iso)
    if statuses:
        where.append(f"status IN ({','.join('?' * len(statuses))})")
        args.extend(statuses)
    sql = f"SELECT {LIST_COLUMNS} FROM peloton_rides" + (f" WHERE {' AND '.join(where)}" if where else "") + " ORDER BY start DESC"
    return [dict(r, label="Peloton ride") for r in _rows(sql, args)]


def get_ride(ride_id, with_samples=False):
    found = _rows(f"SELECT {LIST_COLUMNS}{', samples' if with_samples else ''} FROM peloton_rides WHERE ride_id = ?",
                  (str(ride_id),))
    if not found:
        return None
    r = dict(found[0], label="Peloton ride")
    if with_samples:
        try:
            r["samples"] = json.loads(r["samples"]) if r["samples"] else None
        except ValueError:
            r["samples"] = None
    return r


def mark(ride_ids, status, log_id=None):
    """status: logged (it's in the app now) or ignored (not a ride you want offered)."""
    ids = [str(i) for i in ride_ids or []]
    if not ids:
        return
    conn = sqlite3.connect(DB_PATH)
    _ensure_table(conn)
    conn.executemany("UPDATE peloton_rides SET status = ?, log_id = ? WHERE ride_id = ?", [(status, log_id, i) for i in ids])
    conn.commit()
    conn.close()


OFFER_KEYS = ("ride_id", "label", "name", "minutes", "start", "distance_km", "total_kj", "calories", "calories_estimated",
              "avg_power_w", "avg_cadence_rpm", "avg_resistance_pct", "avg_hr")


def offers(today):
    """Today's rides that aren't logged or set aside yet, oldest first, for the cardio section."""
    return [{k: r[k] for k in OFFER_KEYS} for r in reversed(rides(today, ("new",))) if r["date"] == today]


def rides_for(ride_ids, day):
    """The ticked rides that belong to that day and aren't logged yet."""
    out = []
    for i in dict.fromkeys(str(x) for x in ride_ids or []):
        r = get_ride(i)
        if r and r["date"] == day and r["status"] == "new":
            out.append(r)
    return out


def _when(text):
    try:
        return datetime.datetime.fromisoformat(str(text).replace(" ", "T")[:19])
    except ValueError:
        return None


def same_ride(ride, other_start):
    """Did a watch activity starting at other_start record this same ride?"""
    a, b = _when(ride["start"]), _when(other_start)
    if a is None or b is None:
        return False
    return abs((a - b).total_seconds()) <= SAME_RIDE_MINUTES * 60


def describe(ride):
    """'30 min Peloton ride (average 142 W, 84 rpm, 255 kJ)' for History and the logged workout."""
    bits = []
    if ride.get("avg_power_w") is not None:
        bits.append(f"average {ride['avg_power_w']} W")
    if ride.get("avg_cadence_rpm") is not None:
        bits.append(f"{ride['avg_cadence_rpm']} rpm")
    if ride.get("avg_resistance_pct") is not None:
        bits.append(f"resistance {ride['avg_resistance_pct']}%")
    if ride.get("total_kj") is not None:
        bits.append(f"{ride['total_kj']:g} kJ")
    if ride.get("distance_km"):
        bits.append(f"{ride['distance_km']:g} km")
    if ride.get("avg_hr"):
        bits.append(f"average heart rate {ride['avg_hr']}")
    return f"{ride['minutes']} min Peloton ride" + (f" ({', '.join(bits)})" if bits else "")
