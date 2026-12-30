import sqlite3
import json
import os

DB_PATH = os.getenv("DB_PATH", "workout_tracker.db")

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    
    # 1. User Profile & Active Goals (Triathlon, Snowboard, etc.)
    c.execute('''
        CREATE TABLE IF NOT EXISTS user_profile (
            id INTEGER PRIMARY KEY,
            active_goals JSON,  -- e.g., ["snowboarding", "triathlon", "core_rehab"]
            fitness_level TEXT
        )
    ''')
    
    # Insert default profile if it doesn't exist
    c.execute('SELECT count(*) FROM user_profile')
    if c.fetchone()[0] == 0:
        default_goals = json.dumps(["snowboarding", "triathlon", "posture_restoration"])
        c.execute('INSERT INTO user_profile (id, active_goals, fitness_level) VALUES (1, ?, ?)', (default_goals, "intermediate"))
    
    # 2. Master Exercise Library: created and filled by library.build() below

    # 3. Daily Logs & Symptom Tracking (Auto-Regulation)
    c.execute('''
        CREATE TABLE IF NOT EXISTS daily_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT,
            workout_type TEXT,
            completed BOOLEAN,
            rpe INTEGER,
            pelvic_floor_tightness INTEGER, -- 1-10 scale
            kidney_flank_pain INTEGER,      -- 1-10 scale
            notes TEXT,
            executed_workout JSON
        )
    ''')
    
    conn.commit()
    conn.close()

    # Set-by-set history and today's auto-saved draft
    import history
    history.ensure_schema(DB_PATH)

    # Merge the exercise databases (skipped when nothing changed since the last start). A failure here must not
    # stop the add-on: the library built last time stays in the database and is used as it is.
    import library
    try:
        library.build(DB_PATH)
    except Exception as e:
        print(f"Exercise library: not rebuilt this time ({type(e).__name__}: {e}); keeping the last one.", flush=True)

def get_last_log(on=None):
    """The session of the most recent day (up to the date `on`): its date, effort, symptoms and the workout that was
    done. By day, not by when it was typed in: a ski day added a week late is not how you feel now."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT rpe, pelvic_floor_tightness, kidney_flank_pain, executed_workout, date FROM daily_logs "
              "WHERE date <= ? ORDER BY date DESC, id DESC LIMIT 1", (on or "9999-12-31",))
    row = c.fetchone()
    conn.close()
    if not row:
        return {"date": None, "rpe": 5, "pelvic_floor_tightness": 1, "kidney_flank_pain": 1, "executed_workout": {}}
    try:
        executed_workout = json.loads(row[3] or "{}")
    except ValueError:
        executed_workout = {}
    return {"date": row[4], "rpe": row[0], "pelvic_floor_tightness": row[1], "kidney_flank_pain": row[2],
            "executed_workout": executed_workout}

if __name__ == "__main__":
    init_db()
    print("Database ready: goals, symptom tracking and exercise library.")
