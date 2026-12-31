"""The symptom rules, in one place, so the plan, the coach, the cool-down and the second session all follow the same
ones. Scores run from 1 (fine) to 10 (worst).

These limits are a starting point, not medical advice: the user's PT has the final say. Change them here only."""

RECOVERY_ABOVE_1 = 5      # symptom score 1 above this: a recovery day
RECOVERY_ABOVE_2 = 7      # symptom score 2 above this: a recovery day

# Cardio that needs a low symptom score 2: running is impact, the bike is saddle pressure, the rower is bracing
_BELOW_2 = {"run": 4, "bike": 7, "row": 7}


def recovery_needed(score_1, score_2):
    """True when either score is high enough that today is recovery and breathing only."""
    return (score_1 or 0) > RECOVERY_ABOVE_1 or (score_2 or 0) > RECOVERY_ABOVE_2


LOW_SCORE = 3             # both scores at or below this: a good day to try something harder


def low_scores(score_1, score_2):
    return (score_1 or 0) <= LOW_SCORE and (score_2 or 0) <= LOW_SCORE


def cardio_ok(kind, score_2, machines=None):
    """Is this type of cardio all right today? `machines` is readiness.status(): a locked Peloton or rower is not."""
    if (score_2 or 0) >= _BELOW_2.get(kind, 11):
        return False
    return (machines or {}).get(kind, {}).get("ok", True)
