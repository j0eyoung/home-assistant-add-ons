"""House Projects logic: rooms, items and their options, measures, the decision log, the shopping list, the auction
watch list and the planned / spent totals. The API layer (api.py) only validates and calls these."""
import datetime
import re

import db

STATUSES = ["choose", "measure", "buy", "ordered", "bought", "installed", "dropped"]
STATUS_LABELS = {"choose": "To choose", "measure": "Measure first", "buy": "To buy", "ordered": "Ordered",
                 "bought": "Bought", "installed": "Installed", "dropped": "Dropped"}
SOURCES = ["buy", "gift", "have"]
SPENT = {"ordered", "bought", "installed"}           # money has gone out (for items Joe buys)
AUCTION_STATUSES = ["watching", "bid", "won", "lost", "passed"]
DEFAULT_SETTINGS = {"premium_pct": 13.0, "tax_pct": 0.0}   # sales tax is the user's local rate: set it in the menu

ITEM_FIELDS = ("room_id", "name", "status", "source", "qty", "price", "paid", "store", "link", "notes", "status_date")
ALT_FIELDS = ("name", "price", "store", "link", "notes")
AUCTION_FIELDS = ("title", "lot", "url", "house", "room_id", "item_id", "for_item", "closes_at", "current_bid",
                  "max_bid", "status", "notes")


class NotFound(Exception):
    pass


class Invalid(Exception):
    pass


def today():
    return datetime.date.today().isoformat()


def now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def store_key(store):
    """Groups "Home Depot", "home depot " and "HOME DEPOT" together on the shopping list."""
    return re.sub(r"\s+", " ", (store or "").strip()).lower()


# ── Money ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def line_cost(item):
    return None if item.get("price") is None else round(item["price"] * item.get("qty", 1), 2)


def planned_cost(item):
    """What the item is planned to cost Joe: his own buys that are not dropped."""
    if item["source"] != "buy" or item["status"] == "dropped":
        return None
    return item["paid"] if item.get("paid") is not None else line_cost(item)


def spent_cost(item):
    if item["source"] != "buy" or item["status"] not in SPENT:
        return None
    return item["paid"] if item.get("paid") is not None else line_cost(item)


def settings():
    s = dict(DEFAULT_SETTINGS)
    s.update(db.get_setting("money", {}) or {})
    return s


def auction_total(bid, s=None):
    """What a winning bid really costs: the bid plus the buyer's premium, plus sales tax on both."""
    if bid is None:
        return None
    s = s or settings()
    return round(bid * (1 + s["premium_pct"] / 100) * (1 + s["tax_pct"] / 100), 2)


def _sum(values):
    vals = [v for v in values if v is not None]
    return round(sum(vals), 2)


def totals(items):
    """Whole-house and per-room totals. `unpriced` counts planned items with no price yet, so a total is a floor."""
    def block(its):
        planned = [planned_cost(i) for i in its]
        mine = [i for i in its if i["source"] == "buy" and i["status"] != "dropped"]
        return {
            "planned": _sum(planned),
            "spent": _sum(spent_cost(i) for i in its),
            "left": _sum(line_cost(i) for i in mine if i["status"] in ("buy", "measure", "choose")),
            "unpriced": sum(1 for i in mine if planned_cost(i) is None),
            "gifts": _sum(line_cost(i) for i in its if i["source"] == "gift" and i["status"] != "dropped"),
            "counts": {s: sum(1 for i in its if i["status"] == s) for s in STATUSES},
        }
    by_room = {}
    for i in items:
        by_room.setdefault(i["room_id"], []).append(i)
    return {"house": block(items), "rooms": {rid: block(its) for rid, its in by_room.items()}}


# ── Reading ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _item(item_id):
    it = db.one("SELECT * FROM items WHERE id=?", (item_id,))
    if not it:
        raise NotFound("That item is gone. It may have been deleted on another device.")
    return it


def _room(room_id):
    r = db.one("SELECT * FROM rooms WHERE id=?", (room_id,))
    if not r:
        raise NotFound("That room is gone. It may have been deleted on another device.")
    return r


def get_item(item_id):
    it = _item(item_id)
    it["alternates"] = db.rows("SELECT * FROM alternates WHERE item_id=? ORDER BY sort, id", (item_id,))
    return it


def state():
    s = settings()
    rooms = db.rows("SELECT * FROM rooms ORDER BY sort, id")
    items = db.rows("SELECT * FROM items ORDER BY sort, id")
    alts = db.rows("SELECT * FROM alternates ORDER BY sort, id")
    by_item = {}
    for a in alts:
        by_item.setdefault(a["item_id"], []).append(a)
    for it in items:
        it["alternates"] = by_item.get(it["id"], [])
        it["in_cart"] = bool(it["in_cart"])
    auctions = db.rows("SELECT * FROM auctions ORDER BY CASE WHEN status IN ('watching','bid') THEN 0 ELSE 1 END, "
                       "COALESCE(closes_at, '9999'), id")
    for a in auctions:
        a["total_now"] = auction_total(a["current_bid"], s)
        a["total_at_max"] = auction_total(a["max_bid"], s)
    t = totals(items)
    for r in rooms:
        r["totals"] = t["rooms"].get(r["id"]) or totals([])["house"]
    return {
        "rev": db.rev(),
        "today": today(),
        "rooms": rooms,
        "items": items,
        "measures": db.rows("SELECT * FROM measures ORDER BY done_on IS NOT NULL, done_on DESC, id"),
        "decisions": db.rows("SELECT * FROM decisions ORDER BY date, id"),
        "auctions": auctions,
        "settings": s,
        "totals": t["house"],
        "statuses": [{"id": k, "label": STATUS_LABELS[k]} for k in STATUSES],
    }


# ── Rooms ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def add_room(name, notes=""):
    with db.Tx() as c:
        nxt = c.execute("SELECT COALESCE(MAX(sort), 0) + 1 FROM rooms").fetchone()[0]
        rid = c.execute("INSERT INTO rooms(name, notes, sort, added) VALUES(?,?,?,?)",
                        (name, notes, nxt, now())).lastrowid
    return _room(rid)


def patch_room(room_id, fields):
    _room(room_id)
    sets = {k: v for k, v in fields.items() if k in ("name", "notes")}
    if sets:
        with db.Tx() as c:
            c.execute(f"UPDATE rooms SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), room_id))
    return _room(room_id)


def order_rooms(ids):
    with db.Tx() as c:
        for n, rid in enumerate(ids):
            c.execute("UPDATE rooms SET sort=? WHERE id=?", (n + 1, rid))


def delete_room(room_id):
    _room(room_id)
    with db.Tx() as c:
        c.execute("DELETE FROM rooms WHERE id=?", (room_id,))


# ── Items ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _log(c, room_id, text, item_id=None, auto=True):
    return c.execute("INSERT INTO decisions(room_id, date, text, item_id, auto, added) VALUES(?,?,?,?,?,?)",
                     (room_id, today(), text, item_id, 1 if auto else 0, now())).lastrowid


def add_item(fields):
    _room(fields["room_id"])
    f = {"status": "choose", "source": "buy", "qty": 1, "price": None, "paid": None, "store": "", "link": "",
         "notes": ""} | {k: v for k, v in fields.items() if k in ITEM_FIELDS}
    f["status_date"] = f.get("status_date") or today()
    measures = fields.get("measures") or []
    with db.Tx() as c:
        nxt = c.execute("SELECT COALESCE(MAX(sort), 0) + 1 FROM items WHERE room_id=?", (f["room_id"],)).fetchone()[0]
        iid = c.execute(
            "INSERT INTO items(room_id, name, status, source, qty, price, paid, store, link, notes, status_date, sort,"
            " added, updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f["room_id"], f["name"], f["status"], f["source"], f["qty"], f["price"], f["paid"], f["store"],
             f["link"], f["notes"], f["status_date"], nxt, now(), now())).lastrowid
        for what in measures:
            c.execute("INSERT INTO measures(room_id, item_id, what, added) VALUES(?,?,?,?)",
                      (f["room_id"], iid, what, now()))
    return get_item(iid)


def patch_item(item_id, fields):
    """Partial update. Changing the status stamps status_date, takes the item out of the cart and, for a drop,
    writes a line in the room's decision log."""
    old = _item(item_id)
    sets = {k: v for k, v in fields.items() if k in ITEM_FIELDS}
    if "room_id" in sets:
        _room(sets["room_id"])
    log = None
    if "status" in sets and sets["status"] != old["status"]:
        sets.setdefault("status_date", today())
        if sets["status"] != "buy":
            sets["in_cart"] = 0
        if sets["status"] == "dropped":
            log = f"Dropped {fields.get('name') or old['name']}."
    if not sets:
        return get_item(item_id)
    sets["updated"] = now()
    with db.Tx() as c:
        c.execute(f"UPDATE items SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), item_id))
        if "room_id" in sets:
            c.execute("UPDATE measures SET room_id=? WHERE item_id=?", (sets["room_id"], item_id))
        if log:
            _log(c, sets.get("room_id", old["room_id"]), log, item_id)
    return get_item(item_id)


def delete_item(item_id):
    _item(item_id)
    with db.Tx() as c:
        c.execute("DELETE FROM items WHERE id=?", (item_id,))


def add_alternate(item_id, fields):
    _item(item_id)
    f = {"price": None, "store": "", "link": "", "notes": ""} | {k: v for k, v in fields.items() if k in ALT_FIELDS}
    with db.Tx() as c:
        nxt = c.execute("SELECT COALESCE(MAX(sort), 0) + 1 FROM alternates WHERE item_id=?", (item_id,)).fetchone()[0]
        c.execute("INSERT INTO alternates(item_id, name, price, store, link, notes, sort) VALUES(?,?,?,?,?,?,?)",
                  (item_id, f["name"], f["price"], f["store"], f["link"], f["notes"], nxt))
    return get_item(item_id)


def patch_alternate(alt_id, fields):
    a = db.one("SELECT * FROM alternates WHERE id=?", (alt_id,))
    if not a:
        raise NotFound("That option is gone.")
    sets = {k: v for k, v in fields.items() if k in ALT_FIELDS}
    if sets:
        with db.Tx() as c:
            c.execute(f"UPDATE alternates SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), alt_id))
    return get_item(a["item_id"])


def delete_alternate(alt_id):
    a = db.one("SELECT * FROM alternates WHERE id=?", (alt_id,))
    if not a:
        raise NotFound("That option is gone.")
    with db.Tx() as c:
        c.execute("DELETE FROM alternates WHERE id=?", (alt_id,))
    return get_item(a["item_id"])


def use_alternate(item_id, alt_id, status=None, remove_decision=None):
    """Swap the pick with one of its options; the old pick becomes an option, so nothing is lost. A choice still
    to be made becomes To buy, and the decision log records it. Calling it again with the same option (plus the
    returned decision and previous status) undoes it."""
    it = _item(item_id)
    alt = db.one("SELECT * FROM alternates WHERE id=? AND item_id=?", (alt_id, item_id))
    if not alt:
        raise NotFound("That option is gone.")
    prev_status = it["status"]
    new_status = status or ("buy" if it["status"] == "choose" else it["status"])
    decision = None
    with db.Tx() as c:
        c.execute("UPDATE items SET name=?, price=?, store=?, link=?, notes=?, status=?, status_date=?, in_cart=0,"
                  " updated=? WHERE id=?",
                  (alt["name"], alt["price"], alt["store"], alt["link"], alt["notes"], new_status,
                   today() if new_status != prev_status else it["status_date"], now(), item_id))
        c.execute("UPDATE alternates SET name=?, price=?, store=?, link=?, notes=? WHERE id=?",
                  (it["name"], it["price"], it["store"], it["link"], it["notes"], alt_id))
        if remove_decision:
            c.execute("DELETE FROM decisions WHERE id=? AND item_id=? AND auto=1", (remove_decision, item_id))
        else:
            decision = _log(c, it["room_id"], f"Picked {alt['name']} over {it['name']}.", item_id)
    return {"item": get_item(item_id), "prev_status": prev_status, "decision_id": decision}


# ── Decisions ──────────────────────────────────────────────────────────────────────────────────────────────────────

def add_decision(room_id, text, date=None, item_id=None):
    _room(room_id)
    with db.Tx() as c:
        did = c.execute("INSERT INTO decisions(room_id, date, text, item_id, auto, added) VALUES(?,?,?,?,0,?)",
                        (room_id, date or today(), text, item_id, now())).lastrowid
    return db.one("SELECT * FROM decisions WHERE id=?", (did,))


def patch_decision(dec_id, fields):
    if not db.one("SELECT id FROM decisions WHERE id=?", (dec_id,)):
        raise NotFound("That decision is gone.")
    sets = {k: v for k, v in fields.items() if k in ("text", "date")}
    if sets:
        with db.Tx() as c:
            c.execute(f"UPDATE decisions SET {', '.join(k + '=?' for k in sets)}, auto=0 WHERE id=?",
                      (*sets.values(), dec_id))
    return db.one("SELECT * FROM decisions WHERE id=?", (dec_id,))


def delete_decision(dec_id):
    if not db.one("SELECT id FROM decisions WHERE id=?", (dec_id,)):
        raise NotFound("That decision is gone.")
    with db.Tx() as c:
        c.execute("DELETE FROM decisions WHERE id=?", (dec_id,))


# ── Measures ───────────────────────────────────────────────────────────────────────────────────────────────────────

def add_measure(room_id, what, item_id=None):
    _room(room_id)
    if item_id is not None:
        it = _item(item_id)
        room_id = it["room_id"]
    with db.Tx() as c:
        mid = c.execute("INSERT INTO measures(room_id, item_id, what, added) VALUES(?,?,?,?)",
                        (room_id, item_id, what, now())).lastrowid
    return db.one("SELECT * FROM measures WHERE id=?", (mid,))


def patch_measure(measure_id, fields):
    """Writing a result marks the measure done (a blank result opens it again). When the last open measure of an
    item waiting on "Measure first" is done, the item moves to To buy; the reply says so, for an Undo."""
    m = db.one("SELECT * FROM measures WHERE id=?", (measure_id,))
    if not m:
        raise NotFound("That measurement is gone.")
    sets = {}
    if "what" in fields and fields["what"] is not None:
        sets["what"] = fields["what"]
    if "result" in fields and fields["result"] is not None:
        sets["result"] = fields["result"]
        sets["done_on"] = (fields.get("done_on") or today()) if fields["result"].strip() else None
    moved = None
    with db.Tx() as c:
        if sets:
            c.execute(f"UPDATE measures SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), measure_id))
        if m["item_id"] and sets.get("done_on"):
            it = c.execute("SELECT status FROM items WHERE id=?", (m["item_id"],)).fetchone()
            still_open = c.execute("SELECT count(*) FROM measures WHERE item_id=? AND done_on IS NULL",
                                   (m["item_id"],)).fetchone()[0]
            if it and it["status"] == "measure" and not still_open:
                c.execute("UPDATE items SET status='buy', status_date=?, updated=? WHERE id=?",
                          (today(), now(), m["item_id"]))
                moved = {"item_id": m["item_id"], "from": "measure", "to": "buy"}
    return {"measure": db.one("SELECT * FROM measures WHERE id=?", (measure_id,)), "moved": moved}


def delete_measure(measure_id):
    if not db.one("SELECT id FROM measures WHERE id=?", (measure_id,)):
        raise NotFound("That measurement is gone.")
    with db.Tx() as c:
        c.execute("DELETE FROM measures WHERE id=?", (measure_id,))


# ── Shopping list ──────────────────────────────────────────────────────────────────────────────────────────────────

def tick(item_id, in_cart):
    it = _item(item_id)
    if it["status"] != "buy" and in_cart:
        raise Invalid(f"{it['name']} is no longer on the shopping list.")
    with db.Tx() as c:
        c.execute("UPDATE items SET in_cart=?, updated=? WHERE id=?", (1 if in_cart else 0, now(), item_id))
    return get_item(item_id)


def finish_trip(store=None, date=None):
    """Every ticked item (at one store, or all) becomes Bought. Returns their ids for an Undo."""
    ticked = db.rows("SELECT id, store FROM items WHERE in_cart=1 AND status='buy'")
    ids = [i["id"] for i in ticked if store is None or store_key(i["store"]) == store_key(store)]
    if ids:
        with db.Tx() as c:
            c.executemany("UPDATE items SET status='bought', status_date=?, in_cart=0, updated=? WHERE id=?",
                          [(date or today(), now(), i) for i in ids])
    return ids


def undo_finish(ids):
    with db.Tx() as c:
        c.executemany("UPDATE items SET status='buy', in_cart=1, updated=? WHERE id=? AND status='bought'",
                      [(now(), i) for i in ids])


# ── Auctions ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _auction(aid):
    a = db.one("SELECT * FROM auctions WHERE id=?", (aid,))
    if not a:
        raise NotFound("That auction entry is gone.")
    s = settings()
    a["total_now"] = auction_total(a["current_bid"], s)
    a["total_at_max"] = auction_total(a["max_bid"], s)
    return a


def add_auction(fields):
    f = {"lot": "", "url": "", "house": "", "room_id": None, "item_id": None, "for_item": "", "closes_at": None,
         "current_bid": None, "max_bid": None, "status": "watching", "notes": ""} | \
        {k: v for k, v in fields.items() if k in AUCTION_FIELDS}
    with db.Tx() as c:
        aid = c.execute(
            "INSERT INTO auctions(title, lot, url, house, room_id, item_id, for_item, closes_at, current_bid, max_bid,"
            " status, notes, added, updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f["title"], f["lot"], f["url"], f["house"], f["room_id"], f["item_id"], f["for_item"], f["closes_at"],
             f["current_bid"], f["max_bid"], f["status"], f["notes"], now(), now())).lastrowid
    return _auction(aid)


def patch_auction(aid, fields):
    _auction(aid)
    sets = {k: v for k, v in fields.items() if k in AUCTION_FIELDS}
    if sets:
        sets["updated"] = now()
        with db.Tx() as c:
            c.execute(f"UPDATE auctions SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), aid))
    return _auction(aid)


def delete_auction(aid):
    _auction(aid)
    with db.Tx() as c:
        c.execute("DELETE FROM auctions WHERE id=?", (aid,))


def save_settings(fields):
    s = settings()
    s.update({k: float(v) for k, v in fields.items() if k in DEFAULT_SETTINGS and v is not None})
    db.set_setting("money", s)
    return s
