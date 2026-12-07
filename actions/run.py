"""Pure run-acceleration maths and wording rules (no network, no Rasa).

Model: the character speeds up at a steady `acceleration` until it reaches `top_speed`, so
time to top speed = top_speed / acceleration. Braking works the same way in reverse.
Friction, input smoothing and slopes change what is actually measured.
"""
from __future__ import annotations

import math
import re

TOLERANCE = 0.10


def run_metrics(top_speed: float, acceleration: float, braking: float) -> dict[str, float]:
    return {
        "top_speed": top_speed, "acceleration": acceleration, "braking": braking,
        "time_to_top": top_speed / acceleration,
        "distance_to_top": top_speed ** 2 / (2 * acceleration),
        "stop_time": top_speed / braking,
        "stop_distance": top_speed ** 2 / (2 * braking),
    }


def solve_acceleration(top_speed: float, braking: float, target_time: float) -> dict[str, float]:
    """Keep the top speed and set the acceleration that reaches it in `target_time` seconds."""
    return run_metrics(top_speed, top_speed / target_time, braking)


def top_speed_for_target(acceleration: float, braking: float, target_time: float) -> dict[str, float]:
    """The other way: keep the acceleration and change the top speed (this changes how fast the character runs)."""
    return run_metrics(acceleration * target_time, acceleration, braking)


def split_change(top_speed: float, acceleration: float, braking: float, target_time: float) -> dict[str, float]:
    """Share the change: top speed and acceleration each move by the square root of the time ratio."""
    factor = math.sqrt(target_time / (top_speed / acceleration))
    return run_metrics(top_speed * factor, acceleration / factor, braking)


def verify_time(expected: dict[str, float], observed_time: float) -> dict[str, float | str]:
    error = (observed_time - expected["time_to_top"]) / expected["time_to_top"]
    if abs(error) <= TOLERANCE:
        diagnosis = "matched"
        advice = ("The measured time to top speed is within 10% of the target. Walk a corridor and a few tight turns "
                  "before you lock it in; acceleration also decides how turning feels.")
    elif error > 0:
        diagnosis = "too_slow"
        advice = ("Reaching top speed takes longer than predicted. Check ground friction, any braking that applies "
                  "while a key is held, a lower input scale (a half-pushed stick), and whether the character is "
                  "slowed by animation or an extra speed cap.")
    else:
        diagnosis = "too_fast"
        advice = ("Reaching top speed is faster than predicted. Check whether a higher acceleration is set "
                  "elsewhere (a movement mode or ability), and whether the measurement started after the character "
                  "was already moving.")
    return {"diagnosis": diagnosis, "time_error_percent": error * 100, "advice": advice}


_SLUGGISH = re.compile(
    r"\b(sluggish|heavy|laggy|slow\s+to\s+(?:start|speed|get\s+going|accelerate|react|respond)|"
    r"takes?\s+(?:forever|ages|too\s+long)|wades?|"
    r"too\s+(?:slow|heavy|sluggish|laggy))\b", re.I)
_SNAPPY = re.compile(
    r"\b(instant\w*|abrupt\w*|jerky|twitchy|snappy|on\s+rails|no\s+build-?up|"
    r"too\s+(?:snappy|quick|twitchy|sudden|abrupt|jerky|fast))\b", re.I)
_NEGATION = re.compile(r"\b(not|no|never|isn'?t|aren'?t|doesn'?t|don'?t|without)\b|n't", re.I)


def parse_symptom(text: str) -> str | None:
    """`too_sluggish` (slow to get going) / `too_snappy` (instant, abrupt), or None when negated, mixed or unrecognised."""
    sluggish, snappy = bool(_SLUGGISH.search(text)), bool(_SNAPPY.search(text))
    if sluggish == snappy or _NEGATION.search(re.sub(r"\bno\s+build-?up\b", "", text, flags=re.I)):
        return None
    return "too_sluggish" if sluggish else "too_snappy"
