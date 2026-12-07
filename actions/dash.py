"""Pure dash-distance maths and wording rules (no network, no Rasa).

Model: a dash moves the character at a steady `speed` for `duration` seconds, so distance = speed x duration.
Friction, braking, slopes and collisions change what is actually measured.
"""
from __future__ import annotations

import re

TOLERANCE = 0.10


def dash_metrics(speed: float, duration: float, cooldown: float) -> dict[str, float]:
    return {"speed": speed, "duration": duration, "cooldown": cooldown, "distance": speed * duration,
            "dashes_per_minute": 60 / (duration + cooldown)}


def solve_speed(duration: float, cooldown: float, target_distance: float) -> dict[str, float]:
    """Keep the dash's timing (duration and cooldown) and set the speed that covers `target_distance`."""
    return dash_metrics(target_distance / duration, duration, cooldown)


def duration_for_target(speed: float, target_distance: float) -> float:
    """The other way to hit the same distance: keep the speed and change how long the dash lasts."""
    return target_distance / speed


def verify_distance(expected: dict[str, float], observed_distance: float) -> dict[str, float | str]:
    error = (observed_distance - expected["distance"]) / expected["distance"]
    if abs(error) <= TOLERANCE:
        diagnosis = "matched"
        advice = ("The measured dash is within 10% of the target distance. Check it against your tightest gaps "
                  "and a few attack ranges before you lock it in.")
    elif error < 0:
        diagnosis = "too_short"
        advice = ("The dash covers less than predicted, so something is cutting it short. Check ground friction "
                  "and braking deceleration, collisions or step-ups, and whether the dash ends early on input.")
    else:
        diagnosis = "too_far"
        advice = ("The dash covers more than predicted. Check for momentum carried in from before the dash, "
                  "slopes, stacked impulses, or braking that only starts after the dash ends.")
    return {"diagnosis": diagnosis, "distance_error_percent": error * 100, "advice": advice}


_SHORT = re.compile(
    r"\b(barely\s+move\w*|stubby|stumpy|tiny|underpowered|weak|"
    r"too\s+(?:short|weak|small|little|slow))\b", re.I)
_FAR = re.compile(
    r"\b(teleport\w*|overshoot\w*|flies|flying|rockets?|"
    r"too\s+(?:far|long|strong|powerful|fast|much))\b", re.I)
_NEGATION = re.compile(r"\b(not|no|never|isn'?t|aren'?t|doesn'?t|don'?t|without)\b|n't", re.I)


def parse_symptom(text: str) -> str | None:
    """`too_short` (dash barely moves) / `too_far` (dash overshoots), or None when negated, mixed or unrecognised."""
    short, far = bool(_SHORT.search(text)), bool(_FAR.search(text))
    if short == far or _NEGATION.search(text):
        return None
    return "too_short" if short else "too_far"
