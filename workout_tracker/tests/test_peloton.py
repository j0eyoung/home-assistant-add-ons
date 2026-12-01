"""Peloton rides: reading uploads, the numbers worked out from them, and logging a ride as today's cardio."""
import datetime

import pytest

import garmin_sync
import history
import peloton
from conftest import NOW, SAMPLES, TODAY


def build(payload, now=None):
    return peloton.build_ride(payload, now=now or NOW)


def ride_payload(seconds=120, step=1.0, start="2026-11-30T06:15:00", **fields):
    """A steady ride: one sample every `step` seconds with the given fields."""
    n = int(seconds / step)
    return {"start": start, "samples": [dict({"t": round(i * step, 3)}, **fields) for i in range(n)]}


# --- Working out the ride from its samples -------------------------------------------------------------------------

def test_sample_file_summary(sample_ride):
    ride, warnings = build(sample_ride)
    samples = sample_ride["samples"]
    assert warnings == []
    assert ride["ride_id"] == "sample-ride-0001" and ride["source"] == "peloton-sniffer" and ride["name"] == "Sample ride"
    assert ride["start"] == "2026-11-30T06:15:00" and ride["date"] == TODAY     # -07:00 is Denver in November
    assert ride["duration_secs"] == 120 and ride["minutes"] == 2 and ride["sample_count"] == 120
    assert ride["total_kj"] == round(sum(s["power_w"] for s in samples) / 1000, 1)
    assert ride["avg_power_w"] == round(sum(s["power_w"] for s in samples) / 120)
    assert ride["max_power_w"] == max(s["power_w"] for s in samples)
    assert ride["avg_cadence_rpm"] == round(sum(s["cadence_rpm"] for s in samples) / 120)
    assert ride["max_resistance_pct"] == 40 and ride["avg_resistance_pct"] == round((80 * 30 + 40 * 40) / 120)
    assert ride["distance_km"] == round(samples[-1]["distance_km"] - samples[0]["distance_km"], 2)
    assert ride["avg_hr"] == round(sum(s["heart_rate_bpm"] for s in samples) / 120) and ride["max_hr"] == 139
    assert ride["calories"] == round(ride["total_kj"]) and ride["calories_estimated"] == 1


def test_cadence_from_nrf52_crank_data():
    """What the nRF52 firmware notifies: one crank turn per message, event time in 1/1024 s, both wrapping at 65536."""
    samples, revs, ticks = [], 65530, 65000
    for i in range(120):                     # a turn every 2/3 s = 90 rpm, for 80 s
        samples.append({"t": round(i * 2 / 3, 3), "power": 100, "crank_revs": revs % 65536, "crank_event_time": ticks % 65536})
        revs += 1
        ticks += 1024 * 2 / 3
    ride, _ = build({"start": "2026-11-30T06:00:00", "samples": samples})
    assert ride["avg_cadence_rpm"] == 90 and ride["max_cadence_rpm"] == 90
    assert ride["avg_power_w"] == 100 and ride["duration_secs"] == 80
    assert ride["total_kj"] == 8.0


def test_cadence_drops_to_zero_when_the_cranks_stop():
    samples = []
    for i in range(70):
        moving = i < 35
        samples.append({"t": i, "crank_revs": min(i, 35), "crank_event_time": (min(i, 35) * 1024) % 65536})
        if not moving:
            samples[-1]["power_w"] = 0
    ride, _ = build({"start": "2026-11-30T06:00:00", "samples": samples})
    assert ride["max_cadence_rpm"] == 60
    assert 20 <= ride["avg_cadence_rpm"] <= 35        # half the ride at 60 rpm, then stopped


def test_record_with_missing_fields():
    """Only a time and resistance: no power, cadence, speed or heart rate. Kept, with those left empty."""
    ride, warnings = build(ride_payload(resistance_pct=35))
    assert warnings == [] and ride["minutes"] == 2 and ride["avg_resistance_pct"] == 35
    for k in ("avg_power_w", "max_power_w", "avg_cadence_rpm", "total_kj", "calories", "distance_km", "avg_speed_kph",
              "avg_hr", "max_hr"):
        assert ride[k] is None, k
    assert ride["calories_estimated"] == 0
    assert peloton.describe(ride) == "2 min Peloton ride (resistance 35%)"


def test_samples_with_no_time_are_turned_away():
    payload = {"samples": [{"power_w": 120, "cadence_rpm": 80}] * 200}
    with pytest.raises(peloton.RideError, match="shorter than a minute"):
        build(payload)


def test_samples_timed_by_clock_instead_of_seconds():
    start = datetime.datetime(2026, 11, 30, 13, 0, tzinfo=datetime.timezone.utc)      # 6:00 am in Denver
    samples = [{"time": (start + datetime.timedelta(seconds=i)).isoformat(), "power_w": 150} for i in range(90)]
    ride, _ = build({"samples": samples})
    assert ride["start"] == "2026-11-30T06:00:00" and ride["duration_secs"] == 90 and ride["total_kj"] == 13.5
    epoch = [{"time": start.timestamp() + i, "power_w": 150} for i in range(90)]
    assert build({"samples": epoch})[0]["start"] == "2026-11-30T06:00:00"


def test_summary_only_ride():
    ride, _ = build({"start": "2026-11-30T06:00:00", "summary": {"duration_secs": 1800, "total_kj": 300, "calories": 320,
                                                                 "avg_power_w": 167, "distance_km": 15.5}})
    assert ride["minutes"] == 30 and ride["total_kj"] == 300 and ride["calories"] == 320 and ride["calories_estimated"] == 0
    assert ride["samples"] is None and ride["sample_count"] == 0 and ride["avg_cadence_rpm"] is None
    assert peloton.describe(ride) == "30 min Peloton ride (average 167 W, 300 kJ, 15.5 km)"


def test_summary_wins_over_worked_out_numbers(sample_ride):
    sample_ride["summary"] = {"total_kj": 99.5}
    assert build(sample_ride)[0]["total_kj"] == 99.5


def test_out_of_range_values_are_left_out_with_a_warning():
    payload = ride_payload(power_w=150)
    payload["samples"][5]["power_w"] = 9000
    payload["samples"][6]["heart_rate_bpm"] = 10
    ride, warnings = build(payload)
    assert ride["max_power_w"] == 150 and ride["avg_hr"] is None
    assert warnings == ["Left out 1 heart rate value outside the usual range.", "Left out 1 power value outside the usual range."]


def test_a_long_gap_counts_as_paused():
    samples = [{"t": t, "power_w": 200} for t in range(60)] + [{"t": t, "power_w": 200} for t in range(120, 180)]
    ride, _ = build({"start": "2026-11-30T06:00:00", "samples": samples})
    assert ride["duration_secs"] == 180          # elapsed time
    assert ride["total_kj"] == 23.8              # 119 s of riding at 200 W: the 61 s gap adds nothing


def test_speed_in_mph_and_distance_from_speed():
    ride, _ = build(ride_payload(seconds=3600, step=10, speed_mph=20))
    assert ride["avg_speed_kph"] == 32.2 and ride["distance_km"] == 32.19


def test_no_start_means_it_just_finished():
    payload = ride_payload()
    del payload["start"]
    ride, _ = build(payload)
    assert ride["start"] == "2026-11-30T07:28:00" and ride["ride_id"] == "peloton-20261130-072800"


@pytest.mark.parametrize("payload, message", [
    (ride_payload(seconds=30, power_w=100), "shorter than a minute"),
    (ride_payload(start="2026-12-02T06:00:00", power_w=100), "in the future"),
    (dict(ride_payload(power_w=100), ride_id="bad id!"), "ride_id"),
    ({"start": "yesterday", "samples": []}, "ISO time"),
    ({"samples": "nope"}, "must be a list"),
    ({"samples": [1, 2, 3]}, "must be an object"),
    ({"summary": [1]}, "summary must be an object"),
])
def test_unusable_uploads(payload, message):
    with pytest.raises(peloton.RideError, match=message):
        build(payload)


def test_same_ride_window():
    ride = {"start": "2026-11-30T06:15:00"}
    assert peloton.same_ride(ride, "2026-11-30 06:20:31")
    assert not peloton.same_ride(ride, "2026-11-30 06:45:00")
    assert not peloton.same_ride(ride, "")


# --- The API ---------------------------------------------------------------------------------------------------------

def test_upload_list_and_read(client, sample_ride):
    r = client.post("/api/peloton/rides", json=sample_ride)
    assert r.status_code == 200 and r.json()["created"] is True
    assert r.json()["ride"]["total_kj"] == build(sample_ride)[0]["total_kj"] and r.json()["ride"]["status"] == "new"
    again = client.post("/api/peloton/rides", json=sample_ride).json()       # the board sent it twice
    assert again["created"] is False
    listed = client.get("/api/peloton/rides").json()["rides"]
    assert [x["ride_id"] for x in listed] == ["sample-ride-0001"] and "samples" not in listed[0]
    one = client.get("/api/peloton/rides/sample-ride-0001").json()
    assert one["samples"]["t"][:3] == [0, 1, 2] and len(one["samples"]["power_w"]) == 120
    assert set(one["samples"]) == {"t", "power_w", "cadence_rpm", "resistance_pct", "speed_kph", "distance_km", "heart_rate_bpm"}
    assert client.get("/api/peloton/rides/nope").status_code == 404


def test_upload_csv_matches_json(client, sample_ride):
    body = (SAMPLES / "peloton_ride.csv").read_bytes()
    r = client.post("/api/peloton/rides/csv", params={"start": "2026-11-30T06:15:00", "ride_id": "csv-1"}, content=body,
                    headers={"Content-Type": "text/csv"})
    assert r.status_code == 200
    from_csv, from_json = r.json()["ride"], build(sample_ride)[0]
    for k in ("start", "duration_secs", "total_kj", "avg_power_w", "avg_cadence_rpm", "distance_km", "avg_hr", "max_hr"):
        assert from_csv[k] == from_json[k], k


def test_bad_uploads_are_400(client):
    assert client.post("/api/peloton/rides/csv", content=b"", headers={"Content-Type": "text/csv"}).status_code == 400
    assert client.post("/api/peloton/rides/csv", content=b"t,power_w\n0,\xff\n", headers={"Content-Type": "text/csv"}).status_code == 400
    short = client.post("/api/peloton/rides", json=ride_payload(seconds=20, power_w=90))
    assert short.status_code == 400 and "shorter than a minute" in short.json()["detail"]
    assert client.post("/api/peloton/rides", json={"samples": [], "summary": "x"}).status_code == 422


def test_todays_ride_is_offered_and_logged_as_cardio(client, sample_ride):
    client.post("/api/peloton/rides", json=sample_ride)
    plan = client.get("/api/plan").json()
    assert [r["ride_id"] for r in plan["peloton_rides"]] == ["sample-ride-0001"]
    planned = plan["cardio"]["minutes"]
    r = client.post("/api/complete", json={"rpe": 5, "pelvic_floor": 2, "kidney": 2, "cardio_peloton_ids": ["sample-ride-0001"]})
    assert r.status_code == 200
    w = client.get("/api/history").json()["workouts"][0]["workout"]
    assert w["cardio_source"] == "peloton" and w["cardio_type"] == "bike" and w["cardio_minutes"] == 2
    assert w["cardio_planned_minutes"] == planned and w["peloton_ids"] == ["sample-ride-0001"]
    assert w["cardio"].startswith("2 min Peloton ride (average ") and "kJ" in w["cardio"]
    ride = peloton.get_ride("sample-ride-0001")
    assert ride is not None and ride["status"] == "logged" and ride["log_id"] == r.json()["log_id"]
    assert client.get("/api/plan").json()["peloton_rides"] == []


def test_yesterdays_or_ignored_rides_are_not_offered(client, sample_ride):
    client.post("/api/peloton/rides", json=dict(sample_ride, ride_id="old", start="2026-11-29T18:00:00"))
    client.post("/api/peloton/rides", json=sample_ride)
    assert [r["ride_id"] for r in client.get("/api/plan").json()["peloton_rides"]] == ["sample-ride-0001"]
    assert client.post("/api/peloton/rides/ignore", json={"ids": ["sample-ride-0001"]}).status_code == 200
    assert client.get("/api/plan").json()["peloton_rides"] == []
    r = client.post("/api/complete", json={"rpe": 5, "pelvic_floor": 2, "kidney": 2, "cardio_peloton_ids": ["sample-ride-0001", "old"]})
    w = client.get("/api/history").json()["workouts"][0]["workout"]
    assert r.status_code == 200 and w.get("cardio_source") is None      # neither counts: one is set aside, one is yesterday's


def _watch(activity_id, start, type_key, minutes):
    garmin_sync.store_activities([{"activityId": activity_id, "startTimeLocal": start, "activityType": {"typeKey": type_key},
                                   "duration": minutes * 60, "distance": 0, "averageHR": 120, "calories": 100}])


def test_watch_and_peloton_record_the_same_ride_once(client, sample_ride):
    client.post("/api/peloton/rides", json=sample_ride)
    _watch("g-bike", "2026-11-30 06:16:02", "indoor_cycling", 3)      # the watch was on for the same ride
    _watch("g-walk", "2026-11-30 07:00:00", "walking", 20)            # and a walk after
    r = client.post("/api/complete", json={"rpe": 5, "pelvic_floor": 2, "kidney": 2,
                                           "cardio_garmin_ids": ["g-bike", "g-walk"], "cardio_peloton_ids": ["sample-ride-0001"]})
    assert r.status_code == 200
    w = client.get("/api/history").json()["workouts"][0]["workout"]
    assert w["cardio_minutes"] == 22 and w["cardio_source"] == "garmin+peloton"
    assert w["cardio_type"] == "walk"                                  # the longer part of the day's cardio
    assert w["cardio"].startswith("20 min walk (from Garmin") and "; 2 min Peloton ride" in w["cardio"]
    for activity_id in ("g-bike", "g-walk"):                            # neither is offered again
        a = garmin_sync.get_activity(activity_id)
        assert a is not None and a["status"] == "logged" and a["log_id"] == r.json()["log_id"]


def test_watch_only_cardio_is_unchanged(client):
    _watch("g-run", "2026-11-30 06:00:00", "running", 25)
    client.post("/api/complete", json={"rpe": 5, "pelvic_floor": 2, "kidney": 2, "cardio_garmin_ids": ["g-run"]})
    w = client.get("/api/history").json()["workouts"][0]["workout"]
    assert w["cardio_source"] == "garmin" and w["cardio_minutes"] == 25 and w["cardio_type"] == "run"
    assert w["cardio"] == "25 min run (from Garmin, average heart rate 120)" and "peloton_ids" not in w


def test_local_time_is_home_assistants():
    assert history.local_today() == TODAY
