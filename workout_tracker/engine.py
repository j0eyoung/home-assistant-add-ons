import collections
import datetime
import hashlib
import json
import random
import re

import safety

# Starting minutes for each cardio type, all at an easy pace (Zone 2)
CARDIO_BASE_MINUTES = {"recovery": 15, "swim": 20, "bike": 30, "run": 20, "walk": 20, "row": 10}
CARDIO_MIN_MINUTES = 10
CARDIO_MAX_MINUTES = 45
# Running is impact, and it can come up several days a week, so it stops growing sooner
CARDIO_CAPS = {"run": 30}
# Add at most 5 minutes per week
PROGRESSION_DAYS = 7
# Longer than this since the last session of a type: repeat it before adding minutes. After LAYOFF_DAYS, start over.
CARDIO_FRESH_DAYS = 14
LAYOFF_DAYS = 28

CARDIO_TEXT = {
    "recovery": "Recovery: light walking or easy swimming (no running or biking)",
    "swim": "Swimming. Easy laps, or 10 x 50 m with 30 s rest. Symmetrical breathing, avoid aggressive torso rotation",
    "bike": "Cycling at low resistance and high cadence (85-95 rpm). Or swap for a backwards incline walk of the same length",
    "run": "Running in Zone 2, high cadence to minimize ground reaction force. If your heart rate drifts above Zone 2, alternate 2 min running / 1 min walking",
    "walk": "Treadmill incline walk",
    "row": "Water rower: easy, smooth strokes at a low water level. Push with the legs, keep the belly soft and breathe out on the drive; no sprints",
}

# Extra exercises drawn from the exercise library each day: (goal tag, why it is in the plan)
ACCESSORY_SLOTS = [
    ("legs", "Snowboard legs: edge control and quad endurance"),
    ("upper back", "Posture and swim pulling strength"),
    ("core", "Core control without crunching"),
    ("mobility", "Mobility"),
]
RECOVERY_SLOTS = [("mobility", "Recovery-day stretch"), ("mobility", "Recovery-day stretch")]
RECOVERY_MUSCLES = {"glutes", "hamstrings", "adductors", "abductors", "hip flexors", "quads", "lower back"}


SNOW_SPORTS = {"skiing", "snowboarding"}


def accessory_slots(goals):
    """Daily extras. Snow sports bias the legs slot and add a balance slot (edge, ankle and single-leg control)."""
    snow = SNOW_SPORTS & set(goals)
    if not snow:
        return [s for s in ACCESSORY_SLOTS if s[0] != "legs"] + [("legs", "Leg strength and endurance")]
    name = {"skiing"}.issuperset(snow) and "Ski" or ({"snowboarding"}.issuperset(snow) and "Snowboard" or "Ski and snowboard")
    slots = [("legs", f"{name} legs: quad endurance and control")] + [s for s in ACCESSORY_SLOTS if s[0] != "legs"]
    slots.insert(1, ("balance", f"{name} balance: single-leg, ankle and hip control"))
    return slots


# Muscle-group themes from the weekly plan: each strength day works a different group, and the groups rotate each week.
THEME_SLOTS = {
    # Core activation gets the most attention, so every strength day has two core slots
    "legs": [("legs", "Quads and glutes"), ("legs", "Single-leg and hip strength"), ("core", "Core activation"),
             ("core", "Core stability")],
    "back": [("upper back", "Upper back and posture"), ("upper back", "Pulling strength"), ("core", "Core activation"),
             ("core", "Core stability"), ("mobility", "Chest and spine mobility")],
    "hips": [("balance", "Balance and ankle control"), ("legs", "Glutes and hips"), ("core", "Core activation"),
             ("core", "Core stability"), ("mobility", "Hip mobility")],
    "core": [("core", "Core activation"), ("core", "Deep core control"), ("core", "Core stability"),
             ("mobility", "Rib and pelvic mobility")],
    "full": [("legs", "Legs"), ("upper back", "Upper back"), ("core", "Core activation"), ("core", "Core stability")],
}


def _leave_room(slots, pt_core):
    """Slots with as many core ones taken out (from the end) as the PT's own core exercises fill today."""
    out = list(slots)
    for _ in range(pt_core):
        i = next((i for i in range(len(out) - 1, -1, -1) if out[i][0] == "core"), None)
        if i is None:
            break
        out.pop(i)
    return out


# Cardio days add one short piece of work for a group that isn't trained that day
CARDIO_THEME_SLOTS = {"core_add": [("core", "Core activation")], "mobility": [("mobility", "Hip and spine mobility")]}


def theme_slots(theme, goals, season_phase=None):
    slots = list(THEME_SLOTS[theme])
    if theme == "legs" and SNOW_SPORTS & set(goals):
        slots[0] = ("legs", "Snow legs: quad endurance and control")
        if season_phase in ("Ski prep", "Sharpen"):
            slots.insert(1, ("balance", "Edge and balance control for the slopes"))
    return slots


# --- What may fill a slot ---------------------------------------------------------------------------------------
# The library tags an exercise by every muscle it touches, so a push-up counts as "core" and a reverse curl as "legs".
# That is fine for browsing, not for a plan that keeps the same moves for four weeks.

# Core control: the trunk stays still while an arm or leg moves (or a cable pulls), like the base heel slides and
# deadbugs. One family per word, so a day gets different kinds.
DEEP_CORE = re.compile(r"(dead ?bug|bird[- ]?dog|pallof|heel (?:slide|tap))", re.I)

PRESSING = {"chest", "triceps"}

LIFT_MUSCLES = {   # goal -> (at least one of these, none of these)
    "legs": ({"quads", "glutes", "hamstrings"},
             {"abs", "obliques", "chest", "shoulders", "traps", "biceps", "triceps", "forearms"}),
    "upper back": ({"upper back", "lats"}, {"abs", "chest", "quads", "glutes", "hamstrings"}),
}
_NOT_A_LIFT = re.compile(r"\bpose\b|warrior|downward|wall sit|shrug|upright (?:cable )?row|lateral raise|side lateral", re.I)
# Weights that go up in steps. A kettlebell is left out: with one or two at home there is no next weight to go to.
_STEP_WEIGHTS = {"dumbbell", "cable", "machine", "ez bar", "plates"}
ROTATING = {"mobility"}      # new stretches every day; everything else stays for four weeks so it can progress


def _prefer(options, test):
    return [e for e in options if test(e)] or options


def core_family(name):
    m = DEEP_CORE.search(name or "")
    return re.sub(r"[- ]", "", m.group(1).lower()) if m else None


def slot_options(options, goal, taken=(), weighted=False):
    """The candidates worth picking for a goal, best kind first. `taken` is what the day already has from the library,
    and `weighted` asks for a lift whose weight can go up. A core slot stays empty rather than hold a push-up."""
    if goal == "core":
        options = [e for e in options if core_family(e["name"])] or [e for e in options if not PRESSING & set(e["muscles"])]
    elif goal in LIFT_MUSCLES:
        need, avoid = LIFT_MUSCLES[goal]
        options = _prefer(options, lambda e: need & set(e["muscles"]) and not avoid & set(e["muscles"])
                          and not _NOT_A_LIFT.search(e["name"]))
    elif goal == "balance":      # an easy one matters more than a picture, now that it stays for weeks
        options = _prefer(options, lambda e: e["level"] == "beginner")
    # Prefer exercises with pictures and written steps
    options = ([e for e in options if e["images"] and e["instructions"]] or [e for e in options if e["images"]] or options)
    if goal == "core":
        # Weak TVA: stay with beginner-level core work, and a different kind from what the day already has
        options = _prefer(options, lambda e: e["level"] == "beginner")
        families = {core_family(n) for n in taken}
        options = _prefer(options, lambda e: core_family(e["name"]) not in families)
    elif weighted and goal in LIFT_MUSCLES:
        options = _prefer(options, lambda e: e["equipment"] in _STEP_WEIGHTS)
    return options


def pick_accessories(library, equipment, today, recovery, exclude, goals=("snowboarding", "triathlon"), slots=None, seed="",
                     lifts_from=None):
    """Safe library exercises for today's open slots.

    Stretches change every day. Lifts, core and balance stay the same for the four weeks that began on `lifts_from`
    (planner.lifts_from), so each comes back every week and can progress; the first leg and back move of a day is one
    whose weight can go up. Each name is ranked by a hash of the block and slot, not by its place in the list, so
    pausing one exercise or a library update changes only that slot."""
    rng = random.Random(f"{today.isoformat()}{seed}")
    pool = [e for e in library if e["safe"] and e["equipment"] in equipment and e["name"] not in exclude]
    slots = RECOVERY_SLOTS if recovery else (slots if slots is not None else accessory_slots(goals))
    picks, nth = {}, collections.Counter()
    # the steady ones choose first, so a stretch that happens to share a name can't push a lift out for a day
    for i, (goal, why) in sorted(enumerate(slots), key=lambda s: s[1][0] in ROTATING):
        taken = {p["name"] for p in picks.values()}
        options = [e for e in pool if goal in e["goal_tags"] and e["name"] not in taken]
        if recovery:
            options = [e for e in options if RECOVERY_MUSCLES & set(e["muscles"])]
        options = slot_options(options, goal, taken, weighted=nth[goal] == 0)
        if options:
            if goal in ROTATING:
                e = rng.choice(sorted(options, key=lambda x: x["name"]))
            else:
                key = f"{lifts_from or today}|{seed}|{goal}|{nth[goal]}|"
                e = min(options, key=lambda x: hashlib.sha256((key + x["name"]).encode()).hexdigest())
            picks[i] = {"name": e["name"], "why": why, "goal": goal}
        nth[goal] += 1
    return [picks[i] for i in sorted(picks)]


def drop_an_extra(workout):
    """One fewer extra on an easy or lighter day. Core goes last: it is the part to keep."""
    extras = workout.get("accessories") or []
    if not extras:
        return
    out = next((a for a in reversed(extras) if a.get("goal") != "core"), extras[-1])
    extras.remove(out)
    if out["name"] in workout["strength"]:
        workout["strength"].remove(out["name"])


BASE_CORE = ["Supine Heel Slides", "Wall-Push Deadbugs"]      # every strength and cardio day starts with these
DAILY_WARMUP = ["Gut-Motility Primer", "360-Degree Rib Breathing", "Core Canister Breathing (Leaky Can)",
                "TVA Adductor Hack"]


class WorkoutEngine:
    def __init__(self, db_path="workout_tracker.db"):
        self.db_path = db_path

    def generate_next_workout(self, last_log, today=None, library=None, equipment=None, goals=None,
                              focus=None, cardio_type=None, theme=None, season_phase=None, last_cardio=None,
                              machines=None, lifts_from=None, pt_core=0):
        """
        Dynamically builds the next workout based on active goals
        (skiing, snowboarding, triathlon) and the current symptom scores.
        `focus` comes from the weekly plan: "rest" and "recovery" make a recovery day, "cardio" keeps the strength part
        to base core work. Symptoms always win: a high score (safety.py) forces a recovery day whatever the week says.
        `cardio_type` is the week's planned cardio, used only when it is safe for today's symptom score 2.
        `last_cardio(kind)` gives the last session of that type (history.last_cardio), `machines` is readiness.status(),
        `lifts_from` is the start of the four weeks the lifts are kept for, and `pt_core` is how many core exercises
        the user's PT has them doing today: those take the place of library ones.
        """
        active_goals = list(goals) if goals is not None else ["snowboarding", "triathlon"]
        self.goals = active_goals
        pf_tightness = last_log.get("pelvic_floor_tightness") or 1
        kidney_pain = last_log.get("kidney_flank_pain") or 1
        rpe = last_log.get("rpe") or 5
        today = today or datetime.date.today()
        self.lifts_from = lifts_from
        self.last_cardio = last_cardio or (lambda kind: None)

        workout_plan = {
            "warmup": list(DAILY_WARMUP),
            "strength": [],
            "cardio": ""
        }

        # --- SYMPTOM AUTO-REGULATION ---
        if safety.recovery_needed(kidney_pain, pf_tightness) or focus in ("rest", "recovery"):
            # A symptom score is high (or the week says rest): recovery day, no twisting, lots of breathing
            workout_plan["strength"].append("Supported Butterfly Pose (3 mins)")
            workout_plan["strength"].append("Child's Pose (Focus on left rib expansion)")
            self._add_accessories(workout_plan, library, equipment, today, recovery=True)
            self._set_cardio(workout_plan, "recovery", rpe, kidney_pain, pf_tightness, machines, today)
            return workout_plan

        # --- STRENGTH PROGRAMMING ---
        # Base core stability is always included
        workout_plan["strength"].extend(BASE_CORE)

        if focus == "cardio":
            # Cardio day: base core work plus one short piece for a group that isn't trained today
            self._add_accessories(workout_plan, library, equipment, today, recovery=False,
                                  slots=_leave_room(CARDIO_THEME_SLOTS.get(theme, []), pt_core), seed=f"c{theme}")
        else:
            if ("snowboarding" in active_goals or "skiing" in active_goals) and theme in (None, "legs"):
                # Inject lateral edge control and quad endurance (Zero spinal load) on leg days
                workout_plan["strength"].extend(["Wall Sits (45s)", "Banded Lateral Walks", "Wall Tibialis Raises"])
            slots = theme_slots(theme, active_goals, season_phase) if theme in THEME_SLOTS else accessory_slots(active_goals)
            self._add_accessories(workout_plan, library, equipment, today, recovery=False,
                                  slots=_leave_room(slots, pt_core), seed=f"t{theme}")

        # --- CARDIO & TRIATHLON PROGRAMMING ---
        if "triathlon" in active_goals:
            # Decide between Swim, Bike, or Run based on symptom score 2
            if pf_tightness >= 7:
                # High impact (running) or saddle pressure (biking) can flare symptoms.
                # Force Swimming: zero impact, plenty of cardio, no saddle.
                auto_type = "swim"
            elif pf_tightness >= 4:
                # Moderate score: Biking is okay if saddle pressure is managed. While the Peloton is locked, walk.
                auto_type = "bike" if safety.cardio_ok("bike", pf_tightness, machines) else "walk"
            else:
                # Score is low: Safe to train running impact
                auto_type = "run"
        else:
            auto_type = "walk"
        # The week's plan may ask for a different type, but only one that is safe at today's symptom score 2
        if cardio_type not in CARDIO_TEXT or cardio_type == "recovery" or not safety.cardio_ok(cardio_type, pf_tightness, machines):
            cardio_type = auto_type
        self._set_cardio(workout_plan, cardio_type, rpe, kidney_pain, pf_tightness, machines, today)

        return workout_plan

    def _add_accessories(self, workout_plan, library, equipment, today, recovery, slots=None, seed=""):
        if not library:
            return
        picks = pick_accessories(library, set(equipment or []), today, recovery, set(workout_plan["strength"]),
                                 getattr(self, "goals", ("snowboarding", "triathlon")), slots=slots, seed=seed,
                                 lifts_from=self.lifts_from)
        workout_plan["strength"].extend(p["name"] for p in picks)
        workout_plan["accessories"] = picks

    def _set_cardio(self, workout_plan, cardio_type, rpe, kidney_pain, pf_tightness, machines, today):
        # the Peloton and the rower have their own build-up (readiness.py): never past the minutes it allows
        cap = min(CARDIO_CAPS.get(cardio_type, CARDIO_MAX_MINUTES),
                  (machines or {}).get(cardio_type, {}).get("minutes") or CARDIO_MAX_MINUTES)
        minutes, progressed_on, note = self._cardio_minutes(cardio_type, rpe, kidney_pain, pf_tightness, cap, today)
        workout_plan["cardio"] = (
            f"{minutes} min: {self._cardio_label(cardio_type)}. "
            "Easy pace (you can talk in full sentences); the first 5 min are your warm-up."
        )
        workout_plan["cardio_type"] = cardio_type
        workout_plan["cardio_minutes"] = minutes
        workout_plan["cardio_progressed_on"] = progressed_on
        workout_plan["cardio_note"] = note

    def _cardio_label(self, cardio_type):
        """Cardio description; only called Triathlon Prep when triathlon is one of your sports."""
        text = CARDIO_TEXT[cardio_type]
        if "triathlon" in getattr(self, "goals", []) and cardio_type in ("swim", "bike", "run"):
            text = "Triathlon Prep: " + text
        return text

    def _cardio_minutes(self, cardio_type, rpe, kidney_pain, pf_tightness, cap, today):
        """Returns (minutes, date the minutes last changed, why), following on from the last session of the same type,
        whatever was done in between. `rpe` is the effort of the last workout of any kind: minutes only go up when
        that felt easy too."""
        base = CARDIO_BASE_MINUTES[cardio_type]
        if cardio_type == "recovery":
            return base, None, "Recovery day: keep it short and easy."
        last = self.last_cardio(cardio_type)
        if not last:
            return min(base, cap), today.isoformat(), "Starting length for this type of cardio."

        # what was really done can be a two-hour walk or a two-minute one: the plan stays inside its own limits
        prev = min(max(last["minutes"], CARDIO_MIN_MINUTES), cap)
        progressed_on = last.get("progressed_on") or today.isoformat()
        effort = last.get("rpe") or 5
        if effort >= 8:
            minutes = min(max(CARDIO_MIN_MINUTES, round(prev * 0.75 / 5) * 5), cap)
            return minutes, today.isoformat(), f"Cut back from {prev} min: that day's effort was {effort}/10."

        easy = effort <= 6 and rpe <= 6 and kidney_pain <= 3 and pf_tightness <= 6
        settled = (today - datetime.date.fromisoformat(progressed_on)).days >= PROGRESSION_DAYS
        recent = (today - datetime.date.fromisoformat(last["date"])).days <= CARDIO_FRESH_DAYS
        if easy and settled and recent and prev < cap:
            minutes = min(prev + 5, cap)
            return minutes, today.isoformat(), (f"Up {minutes - prev} min from {prev}: last time felt easy ({effort}/10) "
                                                "and symptoms stayed low.")
        if last["minutes"] > prev:
            return prev, progressed_on, f"{prev} min is the most the plan goes to for now (you did {last['minutes']} last time)."
        if last["minutes"] < prev:
            return prev, progressed_on, f"{prev} min (last time was {last['minutes']})."
        return prev, progressed_on, f"Same as last time ({prev} min)."

# Example execution
if __name__ == "__main__":
    engine = WorkoutEngine()

    # Simulate user logging a high symptom score 2 after a hard week
    recent_log = {
        "pelvic_floor_tightness": 8,
        "kidney_flank_pain": 2
    }

    todays_workout = engine.generate_next_workout(recent_log)
    print("DYNAMIC WORKOUT GENERATED:")
    print(json.dumps(todays_workout, indent=2))
