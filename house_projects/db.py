"""SQLite storage for House Projects. One file in the add-on's own config folder (/config/house_projects.db)."""
import json
import os
import sqlite3

DB_PATH = os.getenv("DB_PATH", "house_projects.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS rooms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    sort INTEGER NOT NULL DEFAULT 0,
    added TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'choose',     -- choose / measure / buy / ordered / bought / installed / dropped
    source TEXT NOT NULL DEFAULT 'buy',        -- buy / gift (someone else buys it) / have (already own it)
    qty INTEGER NOT NULL DEFAULT 1,
    price REAL,                                -- unit price; NULL = not known yet
    paid REAL,                                 -- what was actually paid in all; NULL = use price x qty
    store TEXT NOT NULL DEFAULT '',
    link TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    status_date TEXT,                          -- YYYY-MM-DD of the last status change
    in_cart INTEGER NOT NULL DEFAULT 0,        -- ticked on the shopping list until the trip is finished
    sort INTEGER NOT NULL DEFAULT 0,
    added TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alternates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    price REAL,
    store TEXT NOT NULL DEFAULT '',
    link TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    sort INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS measures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    item_id INTEGER REFERENCES items(id) ON DELETE CASCADE,   -- NULL = a check for the room, not one item
    what TEXT NOT NULL,
    result TEXT NOT NULL DEFAULT '',
    done_on TEXT,                                            -- NULL = still to measure
    added TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    text TEXT NOT NULL,
    item_id INTEGER REFERENCES items(id) ON DELETE SET NULL,
    auto INTEGER NOT NULL DEFAULT 0,                         -- 1 = written by the app (picked an option, dropped an item)
    added TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS auctions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    lot TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    house TEXT NOT NULL DEFAULT '',
    room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
    item_id INTEGER REFERENCES items(id) ON DELETE SET NULL,
    for_item TEXT NOT NULL DEFAULT '',
    closes_at TEXT,                                          -- local time YYYY-MM-DDTHH:MM
    current_bid REAL,
    max_bid REAL,
    status TEXT NOT NULL DEFAULT 'watching',                 -- watching / bid / won / lost / passed
    notes TEXT NOT NULL DEFAULT '',
    added TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE INDEX IF NOT EXISTS items_room ON items(room_id);
CREATE INDEX IF NOT EXISTS measures_room ON measures(room_id);
CREATE INDEX IF NOT EXISTS decisions_room ON decisions(room_id);
"""

# Columns added after the first release go here: (table, column, definition)
MIGRATIONS = []

_keeper = None   # one connection held open so the WAL files are not created and deleted on every query


def connect():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    global _keeper
    conn = connect()
    conn.execute("PRAGMA journal_mode=WAL")      # persistent; fewer eMMC writes than a rollback journal
    conn.executescript(SCHEMA)
    for table, col, ddl in MIGRATIONS:
        if col not in [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
    conn.commit()
    conn.close()
    if _keeper is None:
        _keeper = sqlite3.connect(DB_PATH, check_same_thread=False)
        _keeper.execute("SELECT count(*) FROM sqlite_master").fetchall()


def rows(sql, args=()):
    conn = connect()
    try:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


def one(sql, args=()):
    r = rows(sql, args)
    return r[0] if r else None


class Tx:
    """with db.Tx() as c: c.execute(...)  -- one transaction, one fsync; bumps the change counter on success."""
    def __enter__(self):
        self.conn = connect()
        return self.conn

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self.conn.execute("INSERT INTO settings(key,value) VALUES('rev','1') "
                                  "ON CONFLICT(key) DO UPDATE SET value=CAST(value AS INTEGER)+1")
                self.conn.commit()
            else:
                self.conn.rollback()
        finally:
            self.conn.close()
        return False


def rev():
    r = one("SELECT value FROM settings WHERE key='rev'")
    return int(r["value"]) if r else 0


def get_setting(key, default=None):
    r = one("SELECT value FROM settings WHERE key=?", (key,))
    return json.loads(r["value"]) if r else default


def set_setting(key, value):
    with Tx() as c:
        c.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (key, json.dumps(value)))


if __name__ == "__main__":
    init_db()
    print("Database ready.")
