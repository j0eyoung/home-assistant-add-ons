"""AI Coach: runs the Claude Code CLI with the user's subscription token (no API fees)."""
import datetime
import json
import os
import sqlite3
import re
import shutil
import subprocess
import threading
import time

import history
import planner
import safety
from db import DB_PATH

def persona(sports=("skiing", "snowboarding", "triathlon")):
    """Who the coach says it is, following the sports ticked in Settings."""
    roles = ["Physical Therapist", "Strength Coach"]
    if "triathlon" in sports:
        roles.append("Triathlon Coach")
    if {"skiing", "snowboarding"} & set(sports):
        roles.append("Ski and Snowboard Conditioning Coach")
    roles.append("Biomechanics Expert")
    text = f"You are an elite {', '.join(roles[:-1])} and {roles[-1]}. "
    if sports:
        text += "The user is training for: " + ", ".join(sports) + ". Do not coach any sport that is not in this list. "
    else:
        text += "The user is not training for a specific sport right now: keep to general strength, mobility and recovery. "
    return text


SYSTEM_INSTRUCTION = (
    "{persona}"
    "You have the 'gym-bro', 'physical-therapy-rehab-plan', and 'movement-systems' frameworks. "
    "1. PT HARD SAFETY GATE: Before planning anything, you must run a safety screen on the user's two daily symptom scores "
    "(1-10, logged as symptom_1 and symptom_2). "
    f"If symptom score 1 is > {safety.RECOVERY_ABOVE_1} or symptom score 2 is > {safety.RECOVERY_ABOVE_2}, you must issue a HARD STOP, refuse exercise progression, and enforce a pure recovery/breathing day. "
    f"If symptom score 2 is > {safety.RECOVERY_ABOVE_2}, you MUST ALSO tell the user to check in with their physical therapist or another qualified clinician. "
    "2. BIOMECHANICAL ANALYSIS (movement-systems): When prescribing any exercise, you must explain the movement system mechanics to ensure no compensatory spinal compression or asymmetric torque occurs. "
    "3. CRITICAL COMMAND OVERRIDE: The user uses Garmin, NOT Strava. DO NOT attempt to run `endurance-coach auth` or sync Strava. "
    "Instead, use the TRAINING DATA given below (Garmin resting heart rate, logged effort and symptoms, completed sets). "
    "Never run commands or open files: you cannot, and everything you need is in this message. "
    "If a section says no data, say so plainly. "
    "4. TRAINING CONSTRAINTS: NO heavy axial (spinal) load, NO asymmetric torque, and limit high-impact running. "
    "5. EXPLAINABLE PLANNING: When you propose or alter a workout, you must explain exactly which past verified data points or PT constraints led to that decision. "
    "6. CORE FIRST: the daily core and breathing routine and the exercises from the user's PT are the "
    "foundation of the plan, not extras. Look at how often they were done before suggesting harder lifts or more cardio, "
    "keep the PT's exercises and doses as they are (suggest asking the PT instead of changing them), and never suggest "
    "crunches, sit-ups, straining or breath holds. "
    "Keep answers short and easy to read on a phone."
)

REPORT_INSTRUCTION = (
    "You are an expert AI data analyst. Using the TRAINING DATA below, generate a beautiful, portable, single-file HTML "
    "dashboard summarizing the user's progress, effort (RPE) trends, symptoms, weights lifted and Garmin data. "
    "Output only the raw HTML (starting with <!doctype html>), nothing else. You cannot run commands or open files."
)


def _table(conn, sql, params=()):
    try:
        cur = conn.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    except sqlite3.Error:
        return None  # table missing


def training_data(days=21):
    """Recent data, read here so the coach never needs to run a database command (the CLI can't ask for approval)."""
    try:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    except sqlite3.Error:
        return "TRAINING DATA: the database could not be opened."
    since = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    logs = _table(conn, "SELECT id, date, rpe, kidney_flank_pain AS symptom_1, pelvic_floor_tightness AS symptom_2, notes FROM daily_logs "
                        "WHERE date >= ? ORDER BY id DESC LIMIT 30", (since,))
    sets = _table(conn, "SELECT date, exercise, set_number, weight_lbs, reps FROM workout_sets WHERE date >= ? AND done = 1 "
                        "ORDER BY id DESC LIMIT 150", (since,))
    garmin = (_table(conn, "SELECT date, resting_hr, hrv_avg, sleep_secs, body_battery, latest_activity_type, duration_secs, "
                           "avg_hr, max_hr FROM garmin_metrics ORDER BY id DESC LIMIT 14")
              or _table(conn, "SELECT date, resting_hr, latest_activity_type, duration_secs, avg_hr, max_hr FROM garmin_metrics "
                              "ORDER BY id DESC LIMIT 14"))  # older databases have no hrv/sleep columns
    bio = _table(conn, "SELECT date, data, unit, notes FROM biofeedback ORDER BY date DESC LIMIT 6")
    body = _table(conn, "SELECT ts, kind, v1, v2, v3 FROM body_metrics WHERE date >= ? ORDER BY ts DESC LIMIT 30", (since,))
    water = _table(conn, "SELECT date, SUM(oz) AS oz FROM water_log WHERE date >= ? GROUP BY date ORDER BY date DESC", (since,))
    asked = _table(conn, "SELECT asked_on, text, answer FROM pt_questions WHERE asked_on IS NOT NULL ORDER BY asked_on DESC LIMIT 10")
    conn.close()
    import insights  # late import, like library below: only the coach's prompts need it
    import library
    today = datetime.date.fromisoformat(history.local_today())
    routine, counted = insights.routine_summary(DB_PATH, (today - datetime.timedelta(days=days - 1)).isoformat(), today.isoformat())
    pt = [{"name": p["name"], "dose": p.get("dose") or "as shown", "days": ", ".join(planner.DAY_NAMES[d] for d in p.get("days") or [])
           or "every day", "part_of": "strength" if p.get("section") == "strength" else "daily routine"}
          for p in library.load_settings().get("pt_exercises") or []]

    steps = [{"name": n, "step": s["step"], "since": s["since"]}
             for n, s in sorted((library.load_settings().get("core_steps") or {}).items()) if s.get("step")]

    def section(title, rows, empty):
        if not rows:
            return f"{title}: {empty}"
        return f"{title} ({len(rows)} rows, newest first):\n" + "\n".join(json.dumps(r, default=str) for r in rows)

    return "TRAINING DATA (last %d days)\n" % days + "\n\n".join([
        section("Logged workouts (effort and the two symptom scores, 1-10)", logs, "no workouts logged in this period."),
        section("Completed sets", sets, "no sets logged in this period."),
        section(f"Daily core and breathing routine: days each was ticked, of the {counted} days with anything "
                "ticked in this period", routine, "nothing ticked in this period."),
        section("Exercises from the user's PT", pt, "none added."),
        section("Core moves on a harder step (reps stay in the dose; the user taps to go up a step: 1 slower, 2 one more "
                "set, 3 with a pause; for holds 1 is one more hold)", steps, "none: every core move is at its starting dose."),
        section("Garmin metrics", garmin, "none. The Garmin sync has not stored anything yet, so tell the user the Garmin "
                                           "connection still needs setting up (do not guess their heart rate)."),
        section("Biofeedback readings from physio sessions, about every two weeks (data keys: resting = "
                "resting tone, peak = max contraction, hold = endurance seconds, relax = seconds to return to rest, quick = "
                "quick contractions in 10 s, rest_end = resting tone after down-training). The muscle tends to be tight, so "
                "falling resting tone and faster relaxing are the main signs of progress", bio, "none logged yet."),
        section("Weight and blood pressure (kind weight: v1 = lb; kind bp: v1 = systolic, v2 = diastolic, v3 = pulse)",
                body, "none logged."),
        section("Water drunk per day (oz)", water, "not tracked."),
        section("Questions the user asked their PT, with the answers", asked, "none yet."),
    ])


def pt_questions(context):
    """3 to 5 questions for the user to ask at their next PT visit, from their data. Returns (list of strings, error)."""
    prompt = (
        "You help the user get ready for their next physical therapy visit. From the data below, "
        "suggest 3 to 5 short, specific questions for them to ask their PT: symptoms that changed, exercises that bothered "
        "them, what their biofeedback readings mean and what to work on next, when and how to progress their PT exercises, and "
        "anything in their sport prep that could affect their symptom scores. Write them in the user's voice "
        "('Should I...', 'Is it OK to...'), each under 25 words, grounded in the numbers below. Do not repeat a question they "
        "already have or have already asked. You cannot run commands or open files. "
        "Output only a JSON array of strings, nothing else.\n\n" + context + "\n\n" + training_data(days=30))
    reply, error = _run(prompt, timeout=240)
    if error:
        return [], error
    start, end = reply.find("["), reply.rfind("]")
    try:
        items = json.loads(reply[start:end + 1]) if start >= 0 < end else []
    except ValueError:
        items = []
    items = [" ".join(str(q).split())[:300] for q in items if str(q).strip()][:5]
    return items, None if items else "The coach didn't return any questions. Try again."


# Sign-in happens inside the app (same flow as the Trading Terminal): `claude auth login --claudeai`
# prints a link, the user approves it in a browser and pastes the code back. The login lives in
# CLAUDE_CONFIG_DIR (/data/claude in the add-on) so it survives updates.
CONFIG_DIR = os.getenv("CLAUDE_CONFIG_DIR", "")
_status_cache = (0.0, {})
_login = None


def binary():
    return shutil.which("claude")


def _env():
    env = dict(os.environ, DISABLE_AUTOUPDATER="1", BROWSER="none", NO_COLOR="1")
    env.pop("ANTHROPIC_API_KEY", None)  # an API key would override the subscription login
    if CONFIG_DIR:
        env["CLAUDE_CONFIG_DIR"] = CONFIG_DIR
    # A saved (possibly expired) Configuration-tab token beats the in-app login, so drop it once signed in
    if signed_in():
        env.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
    return env


def status(max_age=600):
    """`claude auth status` as a dict ({} if the CLI is missing or fails); cached because it starts a program."""
    global _status_cache
    if time.time() - _status_cache[0] < max_age:
        return _status_cache[1]
    result = {}
    if binary():
        try:
            env = dict(os.environ, NO_COLOR="1")
            env.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
            if CONFIG_DIR:
                env["CLAUDE_CONFIG_DIR"] = CONFIG_DIR
            out = subprocess.run([binary(), "auth", "status"], capture_output=True, text=True, timeout=20,
                                 env=env, stdin=subprocess.DEVNULL).stdout
            result = json.loads(out[out.find("{"):]) if "{" in out else {}
        except Exception:
            result = {}
    _status_cache = (time.time(), result)
    return result


def forget_status():
    global _status_cache
    _status_cache = (0.0, {})


def signed_in():
    s = status()
    return bool(s.get("loggedIn")) and s.get("authMethod") in ("claude.ai", "oauth_token", "claude_ai")


def has_token():
    """True when the coach has some way to sign in: the in-app login or a Configuration-tab token."""
    return signed_in() or bool(os.getenv("CLAUDE_CODE_OAUTH_TOKEN"))


def logout():
    if binary():
        subprocess.run([binary(), "auth", "logout"], capture_output=True, text=True, timeout=20, env=_env(),
                       stdin=subprocess.DEVNULL)
    forget_status()


class Login:
    """One run of `claude auth login --claudeai`, driven from the web page."""

    def __init__(self):
        self.output = ""
        self.started = time.time()
        self.proc = subprocess.Popen([binary(), "auth", "login", "--claudeai"], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
                                     env=_env())
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            self.output += _ANSI.sub("", line)

    @property
    def url(self):
        m = re.search(r"https://\S+", self.output)
        return m.group(0) if m else None

    @property
    def done(self):
        return self.proc.poll() is not None

    @property
    def result(self):
        lines = [ln.strip() for ln in self.output.splitlines() if ln.strip() and "http" not in ln]
        return lines[-1] if lines else ""

    def send_code(self, code):
        if not self.done:
            self.proc.stdin.write("".join(code.split()) + "\n")
            self.proc.stdin.flush()

    def cancel(self):
        if not self.done:
            self.proc.kill()


def login_state():
    """What the page needs to draw the connect card."""
    global _login
    if _login and not _login.done and time.time() - _login.started > 600:
        _login.cancel()
    if _login and _login.done:
        forget_status()
    return {"signed_in": signed_in(), "cli": binary() is not None,
            "login": None if not _login else {"url": _login.url, "done": _login.done, "result": _login.result}}


def start_login():
    global _login
    if _login:
        _login.cancel()
    _login = Login() if binary() else None
    return login_state()


def send_code(code):
    if _login:
        _login.send_code(code)
        time.sleep(3)  # give the CLI a moment to finish before the page asks again
    return login_state()


def cancel_login():
    global _login
    if _login:
        _login.cancel()
    _login = None
    return login_state()


_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_AUTH_WORDS = ("authenticate", "oauth", "log in", "login", "not logged", "unauthorized", "401")


def _run(prompt, timeout=300):
    """Returns (reply, error)."""
    try:
        # No stdin: otherwise the CLI waits for piped input and prints a warning instead of answering
        result = subprocess.run(["claude", "-p", prompt], capture_output=True, text=True, check=True,
                                timeout=timeout, stdin=subprocess.DEVNULL, env=_env())
        return result.stdout.strip(), None
    except subprocess.CalledProcessError as e:
        # The Claude CLI prints most errors to stdout; stderr is mostly warnings
        detail = _ANSI.sub("", (e.stdout or "").strip() or (e.stderr or "").strip()) or f"exit code {e.returncode}"
        print(f"Claude CLI failed (exit {e.returncode}): {detail}", flush=True)
        if any(w in detail.lower() for w in _AUTH_WORDS):
            global _status_cache  # `claude auth status` can still say logged in after the login expires
            _status_cache = (time.time() + 3600, {"loggedIn": False})
            return None, "Claude sign-in expired or invalid. Reconnect in the Coach tab."
        return None, detail
    except (subprocess.TimeoutExpired, OSError) as e:
        print(f"Claude CLI did not run: {e}", flush=True)
        return None, str(e)


def ask(message, recent=(), plan_context="", season="", sports=("skiing", "snowboarding", "triathlon")):
    """One coach reply. `recent` is the last few chat turns, for continuity."""
    conversation = "\n".join(f"{'User' if m.get('role') == 'user' else 'Coach'}:{m.get('content', '')}"
                             for m in list(recent)[-6:])
    prompt = SYSTEM_INSTRUCTION.replace("{persona}", persona(sports))
    import library  # late import: library is heavy and only the coach needs the notes
    prompt += "\n\nEquipment available at home: " + ", ".join(library.selected_equipment()) + ".\n" + \
        library.load_settings().get("gear_notes", library.DEFAULT_GEAR_NOTES)
    prompt += "\n\n" + training_data()
    if season:
        prompt += f"\n\nSki or snowboard season starts: {season}. Plan the build-up to it."
    if plan_context:
        prompt += "\n\n" + plan_context
    if conversation:
        prompt += f"\n\nConversation so far:\n{conversation}"
    prompt += f"\n\nUser Update: {message}"
    return _run(prompt)


def meditation_script(minutes, focus=""):
    """A short spoken meditation script (the phone's browser reads it aloud)."""
    words = int(minutes) * 110  # slow speaking pace
    prompt = (
        f"Write a guided meditation script of about {words} words (it will be read aloud slowly, about {minutes} minutes). "
        "For someone who needs to stay relaxed and soft through the trunk. "
        "Use slow breathing with LONG, soft exhales, relaxed belly and jaw, no breath holds and no bearing down. "
        "Do not ask them to clench, squeeze or hold tension anywhere. Plain spoken language, short sentences, "
        "pauses written as '...' and a new paragraph for each phase (settle, breath, body, focus, close). "
        f"{'Theme: ' + focus.strip()[:200] + '. ' if focus and focus.strip() else ''}"
        "Output only the script, with no title, notes or stage directions."
    )
    return _run(prompt, timeout=240)


def report():
    os.makedirs("/config/workout_tracker", exist_ok=True)
    html, error = _run(REPORT_INSTRUCTION + "\n\n" + training_data(days=90), timeout=600)
    if error:
        return None, error
    start = html.lower().find("<!doctype")
    html = html[start:] if start >= 0 else html
    with open("/config/workout_tracker/progress_report.html", "w", encoding="utf-8") as f:
        f.write(html)
    return html, None
