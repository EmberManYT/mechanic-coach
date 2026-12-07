"""Pure parsing and constant-gravity jump-arc calculations (no network, no Rasa)."""
from __future__ import annotations

import re

UNREAL_GRAVITY = 980.0

# A number, optionally followed by a millisecond unit ("310ms", "310 milliseconds").
_NUMBER = re.compile(r"([-+]?(?:\d+(?:\.\d+)?|\.\d+))(?:\s*(ms|msec|milliseconds?)\b)?", re.I)


def numbers(text: str) -> list[float]:
    """Every number in the text, with millisecond values converted to seconds."""
    return [float(value) / (1000 if unit else 1) for value, unit in _NUMBER.findall(text)]


# --- labelled settings ("Jump Z 420, gravity scale 1, speed 600") ---------------------------

_VALUE = r"\s*(?:is|are|was|=|:|of|at|to)?\s*(-?(?:\d+(?:\.\d+)?|\.\d+))"
_SETTING_LABELS = {
    "jump_velocity": r"(?:jump(?:\s*z)?(?:\s*velocity)?|velocity)",
    "gravity_scale": r"gravity(?:\s*scale)?",
    "horizontal_speed": r"(?:(?:horizontal|walk|run|move(?:ment)?|max(?:imum)?(?:\s*walk)?)\s*speed|speed)",
}
_SETTING_PATTERNS = {key: re.compile(label + _VALUE, re.I) for key, label in _SETTING_LABELS.items()}


def settings_in_range(velocity: float, gravity_scale: float, horizontal_speed: float) -> bool:
    return 0 < velocity <= 100000 and 0 < gravity_scale <= 100 and 0 < horizontal_speed <= 100000


def observation_in_range(apex_time: float, height: float) -> bool:
    return 0 < apex_time <= 30 and 0 < height <= 100000


def parse_settings(text: str) -> tuple[float, float, float] | None:
    """Return Jump Z Velocity, Gravity Scale and horizontal speed.

    Labelled values win ("speed 600, jump z 420, gravity 1" in any order); otherwise exactly
    three bare numbers are read in the documented order.
    """
    found = {key: pattern.search(text) for key, pattern in _SETTING_PATTERNS.items()}
    if all(found.values()):
        values = tuple(float(found[key].group(1)) for key in _SETTING_LABELS)
    else:
        values = tuple(numbers(text))
    if len(values) != 3 or not settings_in_range(*values):
        return None
    return values  # type: ignore[return-value]


def parse_positive(text: str, *, maximum: float = 100000) -> float | None:
    values = numbers(text)
    if len(values) != 1 or not 0 < values[0] <= maximum:
        return None
    return values[0]


def parse_observation(text: str) -> tuple[float, float] | None:
    """Return observed time to apex in seconds and apex height in Unreal units."""
    values = numbers(text)
    if len(values) != 2:
        return None
    return tuple(values) if observation_in_range(*values) else None  # type: ignore[return-value]


# --- plain-language answers ------------------------------------------------------------------

_FLOATY = re.compile(r"\b(float\w*|slow\w*|sluggish|hang\w*|drift\w*|moon\w*|laggy)\b", re.I)
_SHARP = re.compile(r"\b(sharp|fast|snappy|quick\w*|heavy|stiff|abrupt|harsh|rushed)\b", re.I)
_NEGATION = re.compile(r"\b(not|no|never|isn'?t|aren'?t|doesn'?t|don'?t|without)\b|n't", re.I)
_YES = {"yes", "y", "yep", "yeah", "sure", "ok", "okay", "applied", "done", "ready", "continue"}
_NO = {"no", "n", "nope", "stop", "cancel"}


def parse_symptom(text: str) -> str | None:
    """`too_floaty` / `too_sharp`, or None when the text is negated, mixed or unrecognised."""
    floaty, sharp = bool(_FLOATY.search(text)), bool(_SHARP.search(text))
    if floaty == sharp or _NEGATION.search(text):
        return None
    return "too_floaty" if floaty else "too_sharp"


def parse_decision(text: str) -> str | None:
    """`applied` / `declined`, or None when the answer is neither (or contradicts itself)."""
    words = set(re.findall(r"[a-z']+", text.lower()))
    yes, no = bool(words & _YES), bool(words & _NO)
    if yes == no:
        return None
    return "applied" if yes else "declined"


# --- arc maths ----------------------------------------------------------------------------------

def arc_metrics(jump_velocity: float, gravity_scale: float, horizontal_speed: float) -> dict[str, float]:
    gravity = UNREAL_GRAVITY * gravity_scale
    apex_time = jump_velocity / gravity
    height = jump_velocity**2 / (2 * gravity)
    airtime = 2 * apex_time
    return {
        "effective_gravity": gravity,
        "apex_time": apex_time,
        "height": height,
        "airtime": airtime,
        "horizontal_reach": horizontal_speed * airtime,
    }


def solve_preserving_height(height: float, target_apex_time: float, horizontal_speed: float) -> dict[str, float]:
    """Solve v and g from desired height h and ascent time t: g=2h/t², v=2h/t."""
    gravity = 2 * height / target_apex_time**2
    velocity = gravity * target_apex_time
    airtime = 2 * target_apex_time
    return {
        "jump_velocity": velocity,
        "gravity_scale": gravity / UNREAL_GRAVITY,
        "effective_gravity": gravity,
        "apex_time": target_apex_time,
        "height": height,
        "airtime": airtime,
        "horizontal_reach": horizontal_speed * airtime,
    }


def speed_for_same_reach(reach: float, airtime: float) -> float:
    """Horizontal speed that keeps `reach` after the airtime changes."""
    return reach / airtime


def verify_observation(expected: dict[str, float], observed_time: float, observed_height: float) -> dict[str, float | str]:
    time_error = (observed_time - expected["apex_time"]) / expected["apex_time"]
    height_error = (observed_height - expected["height"]) / expected["height"]
    time_ok, height_ok = abs(time_error) <= 0.10, abs(height_error) <= 0.10
    if time_ok and height_ok:
        diagnosis = "matched"
        advice = "The measured arc is within 10% of both targets. Judge feel and retest the affected gaps."
    elif height_ok:
        diagnosis = "timing_mismatch"
        advice = "Height is preserved but timing is off. Check effective world gravity and whether custom gravity changes during the jump."
    elif time_ok:
        diagnosis = "height_mismatch"
        advice = "Timing matches but height does not. Check variable-jump input release, Jump Z assignment, and extra vertical forces."
    else:
        diagnosis = "both_mismatch"
        advice = "Both measurements miss the prediction. Confirm the settings are on the active character, then check custom gravity or vertical-force code."
    return {
        "diagnosis": diagnosis,
        "time_error_percent": time_error * 100,
        "height_error_percent": height_error * 100,
        "advice": advice,
    }
