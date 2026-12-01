"""Import and export. The file format is the same both ways, so an export is also a backup you can import:

{"format": "house-projects", "version": 1, "settings": {...},
 "rooms": [{"name", "notes", "items": [{..., "measures": [...], "alternates": [...]}], "measures": [...],
            "decisions": [...]}],
 "auctions": [{"title", "lot", "url", "house", "room", "for_item", "closes_at", "current_bid", "max_bid", ...}]}

Merge adds what is new and never changes what is already in the app: rooms match by name, items by room and name,
decisions by room, date and text, auctions by lot (or title). Replace saves a backup of the current data first."""
import datetime
import json
import os
import re

import db
import house

FORMAT = "house-projects"
MAX_ROOMS, MAX_ITEMS = 200, 5000
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2})?)?$")


class ImportError_(Exception):
    pass


def _text(v, limit, field, problems, where, required=False):
    if v is None:
        v = ""
    if not isinstance(v, (str, int, float)):
        problems.append(f"{where}: {field} should be text.")
        return ""
    v = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(v)).strip()
    if required and not v:
        problems.append(f"{where}: {field} is empty.")
    if len(v) > limit:
        problems.append(f"{where}: {field} is longer than {limit} characters.")
        v = v[:limit]
    return v


def _money(v, field, problems, where):
    if v in (None, ""):
        return None
    try:
        f = round(float(v), 2)
    except (TypeError, ValueError):
        problems.append(f"{where}: {field} should be a number, not {v!r}.")
        return None
    if not 0 <= f <= 1_000_000:
        problems.append(f"{where}: {field} {f} is out of range.")
        return None
    return f


def _link(v, problems, where):
    v = _text(v, 1000, "link", problems, where)
    if v and not re.match(r"^https?://", v, re.I):
        problems.append(f"{where}: link must start with http:// or https:// ({v[:60]}).")
        return ""
    return v


def _date(v, problems, where, pattern=DATE):
    if v in (None, ""):
        return None
    if not isinstance(v, str) or not pattern.match(v.strip()):
        problems.append(f"{where}: {v!r} is not a date like 2026-11-30.")
        return None
    return v.strip()


def _choice(v, allowed, default, field, problems, where):
    if v in (None, ""):
        return default
    if v not in allowed:
        problems.append(f"{where}: {field} {v!r} is not one of {', '.join(allowed)}.")
        return default
    return v


def _measures(lst, problems, where):
    out = []
    for n, m in enumerate(lst or []):
        w = f"{where}, measure {n + 1}"
        if isinstance(m, str):
            m = {"what": m}
        if not isinstance(m, dict):
            problems.append(f"{w}: should be an object.")
            continue
        result = _text(m.get("result"), 300, "result", problems, w)
        done = _date(m.get("done_on"), problems, w)
        out.append({"what": _text(m.get("what"), 300, "what", problems, w, required=True), "result": result,
                    "done_on": done or (datetime.date.today().isoformat() if result else None)})
    return out


def validate(data):
    """Returns (clean data, problems). Any problem stops the import; the list says exactly what to fix."""
    problems = []
    if not isinstance(data, dict):
        return None, ["The file is not a House Projects export (expected a JSON object)."]
    if data.get("format") not in (None, FORMAT):
        problems.append(f"format is {data.get('format')!r}; expected {FORMAT!r}.")
    if data.get("version") not in (None, 1):
        problems.append(f"version {data.get('version')!r} is newer than this add-on understands (1).")
    rooms_in = data.get("rooms") or []
    if not isinstance(rooms_in, list):
        return None, ["rooms should be a list."]
    if len(rooms_in) > MAX_ROOMS:
        problems.append(f"More than {MAX_ROOMS} rooms.")
    rooms, n_items = [], 0
    for rn, r in enumerate(rooms_in[:MAX_ROOMS]):
        where = f"Room {rn + 1}"
        if not isinstance(r, dict):
            problems.append(f"{where}: should be an object.")
            continue
        name = _text(r.get("name"), 120, "name", problems, where, required=True)
        where = f"Room {name or rn + 1}"
        items = []
        for itn, it in enumerate(r.get("items") or []):
            w = f"{where}, item {itn + 1}"
            if not isinstance(it, dict):
                problems.append(f"{w}: should be an object.")
                continue
            iname = _text(it.get("name"), 300, "name", problems, w, required=True)
            w = f"{where}, {iname[:50] or 'item ' + str(itn + 1)}"
            qty = it.get("qty", 1)
            try:
                qty = int(qty)
                if not 1 <= qty <= 999:
                    raise ValueError
            except (TypeError, ValueError):
                problems.append(f"{w}: qty should be a whole number from 1 to 999.")
                qty = 1
            alts = []
            for an, a in enumerate(it.get("alternates") or []):
                aw = f"{w}, option {an + 1}"
                if not isinstance(a, dict):
                    problems.append(f"{aw}: should be an object.")
                    continue
                alts.append({"name": _text(a.get("name"), 300, "name", problems, aw, required=True),
                             "price": _money(a.get("price"), "price", problems, aw),
                             "store": _text(a.get("store"), 80, "store", problems, aw),
                             "link": _link(a.get("link"), problems, aw),
                             "notes": _text(a.get("notes"), 2000, "notes", problems, aw)})
            items.append({
                "name": iname,
                "status": _choice(it.get("status"), house.STATUSES, "choose", "status", problems, w),
                "source": _choice(it.get("source"), house.SOURCES, "buy", "source", problems, w),
                "qty": qty,
                "price": _money(it.get("price"), "price", problems, w),
                "paid": _money(it.get("paid"), "paid", problems, w),
                "store": _text(it.get("store"), 80, "store", problems, w),
                "link": _link(it.get("link"), problems, w),
                "notes": _text(it.get("notes"), 2000, "notes", problems, w),
                "status_date": _date(it.get("status_date"), problems, w),
                "measures": _measures(it.get("measures"), problems, w),
                "alternates": alts,
            })
        n_items += len(items)
        decisions = []
        for dn, d in enumerate(r.get("decisions") or []):
            w = f"{where}, decision {dn + 1}"
            if not isinstance(d, dict):
                problems.append(f"{w}: should be an object.")
                continue
            decisions.append({"date": _date(d.get("date"), problems, w) or datetime.date.today().isoformat(),
                              "text": _text(d.get("text"), 1000, "text", problems, w, required=True)})
        rooms.append({"name": name, "notes": _text(r.get("notes"), 2000, "notes", problems, where),
                      "items": items, "measures": _measures(r.get("measures"), problems, where),
                      "decisions": decisions})
    if n_items > MAX_ITEMS:
        problems.append(f"More than {MAX_ITEMS} items.")
    room_names = {r["name"].lower() for r in rooms}
    auctions = []
    for an, a in enumerate(data.get("auctions") or []):
        w = f"Auction {an + 1}"
        if not isinstance(a, dict):
            problems.append(f"{w}: should be an object.")
            continue
        room = _text(a.get("room"), 120, "room", problems, w)
        if room and room.lower() not in room_names and not db.one("SELECT id FROM rooms WHERE lower(name)=?",
                                                                   (room.lower(),)):
            problems.append(f"{w}: room {room!r} is not in the file or the app.")
        auctions.append({
            "title": _text(a.get("title"), 300, "title", problems, w, required=True),
            "lot": _text(a.get("lot"), 60, "lot", problems, w),
            "url": _link(a.get("url"), problems, w),
            "house": _text(a.get("house"), 80, "house", problems, w),
            "room": room,
            "for_item": _text(a.get("for_item"), 300, "for_item", problems, w),
            "closes_at": _date(a.get("closes_at"), problems, w, DATETIME),
            "current_bid": _money(a.get("current_bid"), "current_bid", problems, w),
            "max_bid": _money(a.get("max_bid"), "max_bid", problems, w),
            "status": _choice(a.get("status"), house.AUCTION_STATUSES, "watching", "status", problems, w),
            "notes": _text(a.get("notes"), 2000, "notes", problems, w),
        })
    settings = {}
    for k in house.DEFAULT_SETTINGS:
        v = (data.get("settings") or {}).get(k)
        if v is not None:
            f = _money(v, k, problems, "Settings")
            if f is not None:
                if f > 100:
                    problems.append(f"Settings: {k} {f} should be a percentage under 100.")
                else:
                    settings[k] = f
    return {"rooms": rooms, "auctions": auctions, "settings": settings}, problems


def _existing():
    rooms = {r["name"].lower(): r for r in db.rows("SELECT * FROM rooms")}
    items = {(i["room_id"], i["name"].lower()) for i in db.rows("SELECT room_id, name FROM items")}
    decisions = {(d["room_id"], d["date"], d["text"].lower()) for d in db.rows("SELECT room_id, date, text FROM decisions")}
    auctions = {(a["lot"] or a["title"]).lower() for a in db.rows("SELECT lot, title FROM auctions")}
    return rooms, items, decisions, auctions


def plan(clean, mode):
    """What an import would do, without doing it."""
    if mode == "replace":
        n_items = sum(len(r["items"]) for r in clean["rooms"])
        return {"mode": mode, "rooms_new": len(clean["rooms"]), "rooms_matched": 0, "items_new": n_items,
                "items_skipped": 0,
                "measures_new": sum(len(r["measures"]) + sum(len(i["measures"]) for i in r["items"]) for r in clean["rooms"]),
                "decisions_new": sum(len(r["decisions"]) for r in clean["rooms"]),
                "decisions_skipped": 0, "auctions_new": len(clean["auctions"]), "auctions_skipped": 0,
                "will_remove": {k: db.one(f"SELECT count(*) AS n FROM {k}")["n"] for k in ("rooms", "items", "auctions")}}
    rooms, items, decisions, auctions = _existing()
    out = {"mode": mode, "rooms_new": 0, "rooms_matched": 0, "items_new": 0, "items_skipped": 0, "measures_new": 0,
           "decisions_new": 0, "decisions_skipped": 0, "auctions_new": 0, "auctions_skipped": 0}
    seen_items = set()
    for r in clean["rooms"]:
        ex = rooms.get(r["name"].lower())
        out["rooms_matched" if ex else "rooms_new"] += 1
        rid = ex["id"] if ex else None
        for it in r["items"]:
            key = (rid, it["name"].lower())
            if (rid is not None and key in items) or (r["name"].lower(), key[1]) in seen_items:
                out["items_skipped"] += 1
            else:
                seen_items.add((r["name"].lower(), key[1]))
                out["items_new"] += 1
                out["measures_new"] += len(it["measures"])
        if not ex:
            out["measures_new"] += len(r["measures"])
        else:
            have = {m["what"].lower() for m in db.rows("SELECT what FROM measures WHERE room_id=? AND item_id IS NULL",
                                                       (rid,))}
            out["measures_new"] += sum(1 for m in r["measures"] if m["what"].lower() not in have)
        for d in r["decisions"]:
            if rid is not None and (rid, d["date"], d["text"].lower()) in decisions:
                out["decisions_skipped"] += 1
            else:
                out["decisions_new"] += 1
    for a in clean["auctions"]:
        out["auctions_skipped" if (a["lot"] or a["title"]).lower() in auctions else "auctions_new"] += 1
    return out


def backup_dir():
    return os.path.join(os.path.dirname(os.path.abspath(db.DB_PATH)), "backups")


def save_backup(reason):
    """Writes the current data to backups/ next to the database; keeps the newest ten."""
    folder = backup_dir()
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = os.path.join(folder, f"house-projects-{stamp}-{reason}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(export(), f, indent=2)
    files = sorted(n for n in os.listdir(folder) if n.startswith("house-projects-") and n.endswith(".json"))
    for old in files[:-10]:
        try:
            os.remove(os.path.join(folder, old))
        except OSError:
            pass
    return os.path.basename(path)


def apply(clean, mode):
    """Runs the import in one transaction. Replace keeps a backup first."""
    result = plan(clean, mode)
    if mode == "replace":
        result["backup"] = save_backup("before-replace")
    now = house.now()
    with db.Tx() as c:
        if mode == "replace":
            for t in ("auctions", "decisions", "measures", "alternates", "items", "rooms"):
                c.execute(f"DELETE FROM {t}")
        rooms = {r["name"].lower(): r["id"] for r in (dict(x) for x in c.execute("SELECT id, name FROM rooms"))}
        items = {(i["room_id"], i["name"].lower()) for i in (dict(x) for x in c.execute("SELECT room_id, name FROM items"))}
        decisions = {(d["room_id"], d["date"], d["text"].lower())
                     for d in (dict(x) for x in c.execute("SELECT room_id, date, text FROM decisions"))}
        sort = c.execute("SELECT COALESCE(MAX(sort), 0) FROM rooms").fetchone()[0]
        for r in clean["rooms"]:
            rid = rooms.get(r["name"].lower())
            new_room = rid is None
            if new_room:
                sort += 1
                rid = c.execute("INSERT INTO rooms(name, notes, sort, added) VALUES(?,?,?,?)",
                                (r["name"], r["notes"], sort, now)).lastrowid
                rooms[r["name"].lower()] = rid
            isort = c.execute("SELECT COALESCE(MAX(sort), 0) FROM items WHERE room_id=?", (rid,)).fetchone()[0]
            for it in r["items"]:
                if (rid, it["name"].lower()) in items:
                    continue
                items.add((rid, it["name"].lower()))
                isort += 1
                iid = c.execute(
                    "INSERT INTO items(room_id, name, status, source, qty, price, paid, store, link, notes, status_date,"
                    " sort, added, updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (rid, it["name"], it["status"], it["source"], it["qty"], it["price"], it["paid"], it["store"],
                     it["link"], it["notes"], it["status_date"], isort, now, now)).lastrowid
                for n, a in enumerate(it["alternates"]):
                    c.execute("INSERT INTO alternates(item_id, name, price, store, link, notes, sort) VALUES(?,?,?,?,?,?,?)",
                              (iid, a["name"], a["price"], a["store"], a["link"], a["notes"], n + 1))
                for m in it["measures"]:
                    c.execute("INSERT INTO measures(room_id, item_id, what, result, done_on, added) VALUES(?,?,?,?,?,?)",
                              (rid, iid, m["what"], m["result"], m["done_on"], now))
            have = {x[0].lower() for x in c.execute("SELECT what FROM measures WHERE room_id=? AND item_id IS NULL", (rid,))}
            for m in r["measures"]:
                if m["what"].lower() in have:
                    continue
                c.execute("INSERT INTO measures(room_id, item_id, what, result, done_on, added) VALUES(?,?,?,?,?,?)",
                          (rid, None, m["what"], m["result"], m["done_on"], now))
            for d in r["decisions"]:
                if (rid, d["date"], d["text"].lower()) in decisions:
                    continue
                decisions.add((rid, d["date"], d["text"].lower()))
                c.execute("INSERT INTO decisions(room_id, date, text, auto, added) VALUES(?,?,?,0,?)",
                          (rid, d["date"], d["text"], now))
        known = {(a[0] or a[1]).lower() for a in c.execute("SELECT lot, title FROM auctions")}
        for a in clean["auctions"]:
            key = (a["lot"] or a["title"]).lower()
            if key in known:
                continue
            known.add(key)
            rid = rooms.get(a["room"].lower()) if a["room"] else None
            iid = None
            if rid and a["for_item"]:
                row = c.execute("SELECT id FROM items WHERE room_id=? AND lower(name)=?", (rid, a["for_item"].lower())).fetchone()
                iid = row[0] if row else None
            c.execute("INSERT INTO auctions(title, lot, url, house, room_id, item_id, for_item, closes_at, current_bid,"
                      " max_bid, status, notes, added, updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (a["title"], a["lot"], a["url"], a["house"], rid, iid, a["for_item"], a["closes_at"],
                       a["current_bid"], a["max_bid"], a["status"], a["notes"], now, now))
        if clean["settings"] and (mode == "replace" or not db.get_setting("money")):
            merged = house.settings() | clean["settings"]
            c.execute("INSERT INTO settings(key,value) VALUES('money',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                      (json.dumps(merged),))
    return result


def export():
    rooms = db.rows("SELECT * FROM rooms ORDER BY sort, id")
    items = db.rows("SELECT * FROM items ORDER BY sort, id")
    alts = db.rows("SELECT * FROM alternates ORDER BY sort, id")
    measures = db.rows("SELECT * FROM measures ORDER BY id")
    decisions = db.rows("SELECT * FROM decisions ORDER BY date, id")
    room_name = {r["id"]: r["name"] for r in rooms}
    item_name = {i["id"]: i["name"] for i in items}

    def m_out(m):
        return {"what": m["what"], "result": m["result"], "done_on": m["done_on"]}

    out_rooms = []
    for r in rooms:
        its = []
        for i in (x for x in items if x["room_id"] == r["id"]):
            its.append({k: i[k] for k in ("name", "status", "source", "qty", "price", "paid", "store", "link", "notes",
                                          "status_date")} |
                       {"measures": [m_out(m) for m in measures if m["item_id"] == i["id"]],
                        "alternates": [{k: a[k] for k in ("name", "price", "store", "link", "notes")}
                                       for a in alts if a["item_id"] == i["id"]]})
        out_rooms.append({"name": r["name"], "notes": r["notes"], "items": its,
                          "measures": [m_out(m) for m in measures if m["room_id"] == r["id"] and m["item_id"] is None],
                          "decisions": [{"date": d["date"], "text": d["text"]} for d in decisions if d["room_id"] == r["id"]]})
    auctions = [{"title": a["title"], "lot": a["lot"], "url": a["url"], "house": a["house"],
                 "room": room_name.get(a["room_id"], ""), "for_item": item_name.get(a["item_id"]) or a["for_item"],
                 "closes_at": a["closes_at"], "current_bid": a["current_bid"], "max_bid": a["max_bid"],
                 "status": a["status"], "notes": a["notes"]}
                for a in db.rows("SELECT * FROM auctions ORDER BY id")]
    return {"format": FORMAT, "version": 1, "exported": house.now(), "settings": house.settings(),
            "rooms": out_rooms, "auctions": auctions}
