"""Pure boss-fight time-to-kill maths and wording rules (no network, no Rasa).

Model: the player deals a steady `damage x fire_rate` damage per second and every hit lands, so
time to kill = boss health / DPS. Misses, dodging, phases and invulnerability make real fights longer.
"""
from __future__ import annotations

import math
import re

TOLERANCE = 0.10


def hits_needed(health: float, damage: float) -> int:
    return math.ceil(round(health / damage, 9))


def ttk_metrics(health: float, damage: float, fire_rate: float) -> dict[str, float]:
    dps = damage * fire_rate
    return {"health": health, "damage": damage, "fire_rate": fire_rate, "dps": dps,
            "ttk": health / dps, "hits_to_kill": hits_needed(health, damage)}


def solve_health(damage: float, fire_rate: float, target_ttk: float) -> dict[str, float]:
    """Keep the player's DPS and set boss health so the fight lasts `target_ttk` seconds."""
    return ttk_metrics(target_ttk * damage * fire_rate, damage, fire_rate)


def damage_for_target(health: float, fire_rate: float, target_ttk: float) -> float:
    """The other way to hit the same target: keep boss health and fire rate, change damage per hit."""
    return health / (target_ttk * fire_rate)


def verify_ttk(expected: dict[str, float], observed_ttk: float) -> dict[str, float | str]:
    error = (observed_ttk - expected["ttk"]) / expected["ttk"]
    if abs(error) <= TOLERANCE:
        diagnosis = "matched"
        advice = ("The measured time to kill is within 10% of the target. Judge the pacing across phases "
                  "and retest with a weaker and a stronger build.")
    elif error > 0:
        diagnosis = "too_slow"
        advice = ("The fight runs longer than predicted, so real DPS is below damage x hit rate. Check misses, "
                  "dodge and downtime, boss invulnerability windows, armor or resistances, and healing.")
    else:
        diagnosis = "too_fast"
        advice = ("The fight ends sooner than predicted. Check crits, damage buffs or stacking effects, "
                  "damage over time, weak points, and any health the boss skips between phases.")
    return {"diagnosis": diagnosis, "ttk_error_percent": error * 100, "advice": advice}


_SHORT = re.compile(
    r"\b(melt\w*|shred\w*|evaporat\w*|trivial|squishy|fragile|pushover|"
    r"(?:dies|die|dying|dead|over|ends?|ended)\s+(?:way\s+|much\s+|far\s+)?(?:too\s+)?(?:fast|quick\w*|early|soon)|"
    r"too\s+(?:easy|short|quick|fast|weak|squishy))\b", re.I)
_LONG = re.compile(
    r"\b(sponge|spongy|slog\w*|drag\w*|tedious|tanky|forever|endless|grind\w*|boring|"
    r"too\s+(?:long|tanky|tough|slow|hard|beefy)|takes\s+(?:too\s+)?(?:long|ages))\b", re.I)
_NEGATION = re.compile(r"\b(not|no|never|isn'?t|aren'?t|doesn'?t|don'?t|without)\b|n't", re.I)


def parse_symptom(text: str) -> str | None:
    """`too_short` (fight ends too fast) / `too_long` (drags), or None when negated, mixed or unrecognised."""
    short, long_ = bool(_SHORT.search(text)), bool(_LONG.search(text))
    if short == long_ or _NEGATION.search(text):
        return None
    return "too_short" if short else "too_long"
