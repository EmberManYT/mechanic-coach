"""Free text in, validated values out.

Every field is read deterministically first. OpenAI structured extraction is only asked when
that fails, and its answer is accepted only if each number also appears in the user's own text
(so the model can reformat what was said but never invent a value) and passes the same range checks.
"""
import re

from . import ai, options
from .coach import numbers, parse_decision
from .mechanics import JUMP, MECHANICS, in_range, parse_values

_RAW_NUMBER = re.compile(r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)")
_DEFAULTISH = re.compile(r"\b(default|normal|standard|unchanged|stock)\b", re.I)
_NUMBER_OR_NULL = {"type": ["number", "null"]}


def _grounded(value, text, allowed=()):
    candidates = [*numbers(text), *(float(raw) for raw in _RAW_NUMBER.findall(text)), *allowed]
    return any(abs(value - known) <= 1e-6 * max(1.0, abs(known)) for known in candidates)


async def _model_numbers(name, fields, instruction, text, defaults=None):
    """Numbers proposed by the model, one per field, or None unless all are stated in `text`."""
    data = await ai.extract(name, {field: _NUMBER_OR_NULL for field in fields}, instruction, text)
    if not data:
        return None
    defaults = defaults if _DEFAULTISH.search(text) else {}
    values = []
    for field in fields:
        value = data.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        if not _grounded(value, text, [defaults[field]] if field in defaults else []):
            return None
        values.append(float(value))
    return values


async def _values(fields, name, instruction, text):
    """Values for `fields` in order: read from the text, else proposed by the model and checked."""
    parsed = parse_values(fields, text)
    if parsed:
        return parsed
    values = await _model_numbers(
        name, tuple(f.key for f in fields), instruction, text,
        defaults={f.key: f.default for f in fields if f.default is not None})
    return tuple(values) if values and in_range(fields, values) else None


async def settings(text, mech=JUMP):
    """The mechanic's settings as a tuple in field order (jump: Jump Z Velocity, Gravity Scale, speed), or None."""
    return await _values(mech.settings, f"{mech.key}_settings", mech.settings_instruction, text)


async def observation(text, mech=JUMP):
    """What the developer measured, as a tuple in field order (jump: apex seconds, height uu), or None."""
    return await _values(mech.observed, f"{mech.key}_observation", mech.observed_instruction, text)


async def target_time(text, mech=JUMP):
    """The target value in seconds, or None."""
    values = numbers(text)
    if len(values) == 1 and 0 < values[0] <= mech.target_max:
        return values[0]
    found = await _model_numbers(f"{mech.key}_target_time", ("target_seconds",), mech.target_instruction, text)
    return found[0] if found and 0 < found[0] <= mech.target_max else None


async def _choice(name, field, options, instruction, text):
    data = await ai.extract(name, {field: {"type": "string", "enum": [*options, "unclear"]}}, instruction, text)
    value = data.get(field) if data else None
    return value if value in options else None


async def symptom(text, mech=JUMP):
    """The mechanic's symptom id (jump: `too_floaty` / `too_sharp`), or None."""
    return mech.parse_symptom(text) or await _choice(
        f"{mech.key}_symptom", "symptom", mech.symptom_options, mech.symptom_instruction, text)


async def decision(text):
    """`applied` or `declined`, or None."""
    return parse_decision(text) or await _choice(
        "jump_decision", "decision", ("applied", "declined"),
        "applied: the developer applied the new settings and is ready to measure. declined: they want to stop.", text)


async def mechanic(text):
    """Which registered mechanic the developer means (keywords first, then the model), or None."""
    from .mechanics import route
    found = route(text)
    if found:
        return found
    listing = " ".join(f"{m.key}: {m.summary}." for m in MECHANICS.values())
    return await _choice("mechanic_choice", "mechanic", tuple(MECHANICS),
                         f"Which game mechanic does the developer want to tune? {listing}", text)


async def intended_mechanic(text):
    """For a message naming several mechanics: the one the developer wants to work on now, or None."""
    listing = " ".join(f"{m.key}: {m.summary}." for m in MECHANICS.values())
    return await _choice("mechanic_now", "mechanic", tuple(MECHANICS),
                         "The message mentions more than one mechanic. Which one does the developer want to work on "
                         f"right now (not one they put off or dismiss)? {listing}", text)


_VARIABLES = {
    "jump": "height (apex height), reach (horizontal distance covered in one jump), jump_z (Jump Z Velocity), gravity (Gravity Scale), speed (horizontal speed)",
    "combat": "health (boss health), damage (per hit), rate (hits per second or attack speed), dps (damage output: damage and rate together)",
    "dash": "speed (dash speed), duration (how long the dash lasts, including its animation length), cooldown",
    "run": "speed (top speed), acceleration, braking (braking deceleration)",
}


async def constraints(text, mech=JUMP):
    """What the developer says must stay or hold, as validated constraints ({} when nothing or no model)."""
    schema = {
        "locks": {"type": "array", "items": {"type": "string"}},
        "only": {"type": "array", "items": {"type": "string"}},
        "min_reach": _NUMBER_OR_NULL, "max_height": _NUMBER_OR_NULL, "min_height": _NUMBER_OR_NULL,
        "max_duration": _NUMBER_OR_NULL, "uptime_percent": _NUMBER_OR_NULL,
    }
    instruction = (
        f"The developer is tuning a {mech.title}. Variables: {_VARIABLES[mech.key]}. "
        "locks: variables they want kept unchanged, including ones they call right, fine or already good. "
        "only: if they say to change only some variables, those. min_reach: a gap the jump must still clear. "
        "max_height: a ceiling the jump must stay under. min_height: an obstacle height the jump must reach. "
        "max_duration: the longest the dash may last, in seconds. uptime_percent: the share of hits that land, "
        "0 to 100. Use empty lists and null for anything not stated. ")
    data = await ai.extract(f"{mech.key}_constraints", schema, instruction, text)
    return options.sanitize(data, mech.key, text, lambda value, source: _grounded(value, source))
