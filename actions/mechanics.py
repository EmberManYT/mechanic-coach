"""The mechanic registry: everything the one generic tuning flow needs to know about a mechanic.

The flow (data/flows.yml) never mentions jumps or bosses. It asks the registry how to read the
settings, what the target means, how to calculate and verify, and what to say. Adding a mechanic
means adding one Mechanic here (plus its pure maths module); the flow, slots and actions are unchanged.
"""
from __future__ import annotations

import difflib
import random
import re
from dataclasses import dataclass
from typing import Callable

from . import coach, combat, dash, run

def pick(*options):
    """One of several equivalent phrasings, so repeated turns do not read as canned lines."""
    return random.choice(options)


_VALUE = r"\s*(?:is|are|was|=|:|of|at|to)?\s*(-?(?:\d+(?:\.\d+)?|\.\d+))"


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    high: float                      # exclusive-zero lower bound, inclusive upper bound
    pattern: str | None = None       # regex for a label ("jump z"); None means positional only
    default: float | None = None     # what "default"/"normal" means for this field


def parse_values(fields: tuple[Field, ...], text: str) -> tuple[float, ...] | None:
    """Labelled values win ("speed 600, jump z 420" in any order); otherwise bare numbers in field order."""
    found = [re.search(f.pattern + _VALUE, text, re.I) if f.pattern else None for f in fields]
    if any(found) and not all(found):
        return None          # some values labelled, some not: order is ambiguous, leave it to the grounded model
    values = tuple(float(m.group(1)) for m in found) if all(found) else tuple(coach.numbers(text))
    if len(values) != len(fields) or not all(0 < v <= f.high for v, f in zip(values, fields)):
        return None
    return values


def in_range(fields: tuple[Field, ...], values) -> bool:
    return len(values) == len(fields) and all(0 < v <= f.high for v, f in zip(values, fields))


@dataclass(frozen=True)
class Mechanic:
    key: str
    title: str                       # "jump arc"
    summary: str                     # one line for the router and greeting
    keywords: re.Pattern
    vocab: tuple[str, ...]           # words a misspelling is matched against ("jmup" -> jump)
    start_texts: tuple[str, ...]     # equivalent openings; one is chosen at random
    symptom_labels: dict[str, str]
    assumptions: str
    # symptom
    parse_symptom: Callable[[str], str | None]
    symptom_options: tuple[str, ...]
    symptom_instruction: str
    symptom_retry: str
    # settings the developer enters
    settings: tuple[Field, ...]
    settings_error: str
    settings_instruction: str
    # the one number the developer wants to change
    target_metric: str               # key in current_metrics
    target_max: float                # largest accepted value
    target_range: tuple[float, float]
    target_error: str
    target_range_error: str
    target_instruction: str
    directions: dict[str, tuple[str, str]]   # symptom -> ("below"/"above", message with {current})
    fmt_target: Callable[[float], str]
    # what the developer measures afterwards
    observed: tuple[Field, ...]
    observed_error: str
    observed_instruction: str
    hints: dict[str, str]
    tradeoff_fallback: str
    # maths and wording
    current: Callable[[dict], dict]
    describe_current: Callable[[dict, dict, str], str]
    propose: Callable[[dict, dict, float], dict]
    describe_proposal: Callable[[dict, dict, dict], str]
    verify: Callable[[dict, dict], dict]
    report: Callable[[dict, dict, dict, dict, dict, str], str]
    profile_line: Callable[[dict, dict, dict, dict, dict], str]

    @property
    def start_text(self) -> str:
        return random.choice(self.start_texts)

    def settings_dict(self, values) -> dict:
        return dict(zip((f.key for f in self.settings), values))

    def observed_dict(self, values) -> dict:
        return dict(zip((f.key for f in self.observed), values))


# --- jump arc -----------------------------------------------------------------------------------

def _calc(new, fallback):
    """The "Calculated" line of a report: the chosen option's own change when there is one."""
    if new.get("change_text"):
        return f"Calculated ({new['option_label'].lower()}): {new['change_text']}"
    return f"Calculated: {fallback}"


def _jump_current_text(s, m, symptom):
    direction = "below" if symptom == "too_floaty" else "above"
    return (f"{pick('Here is your jump as it stands:', 'Checkpoint! Your jump right now:', 'Your jump, worked out with constant gravity:')} "
            f"it peaks {m['height']:.1f} uu (Unreal units) high after {m['apex_time']:.3f}s, hangs in the air {m['airtime']:.3f}s, "
            f"and at speed {s['horizontal_speed']:g} carries you about {m['horizontal_reach']:.1f} uu forward. "
            f"Pick a target time to reach the peak, {direction} {m['apex_time']:.3f}s.")


def _jump_proposal_text(s, old, new):
    speed = s["horizontal_speed"]
    delta = new["horizontal_reach"] - old["horizontal_reach"]
    return (f"{pick('Set', 'Try setting', 'Here is the change:')} Jump Z Velocity to {new['jump_velocity']:.1f} and Gravity Scale to {new['gravity_scale']:.3f}. "
            f"That preserves predicted apex height at {new['height']:.1f} uu while changing time to apex "
            f"from {old['apex_time']:.3f}s to {new['apex_time']:.3f}s. Total airtime becomes {new['airtime']:.3f}s. "
            f"At the same horizontal speed, predicted airtime reach changes from {old['horizontal_reach']:.1f} to "
            f"{new['horizontal_reach']:.1f} uu ({delta:+.1f}, {delta / old['horizontal_reach'] * 100:+.1f}%). "
            f"To keep the original reach, horizontal speed would need to be about "
            f"{coach.speed_for_same_reach(old['horizontal_reach'], new['airtime']):.0f} instead of {speed:g}.")


def _jump_verify(new, observed):
    result = coach.verify_observation(new, observed["apex_time"], observed["height"])
    result["summary"] = f"time error {result['time_error_percent']:+.1f}%; height error {result['height_error_percent']:+.1f}%"
    return result


def _jump_report(s, old, new, observed, check, feedback):
    return (
        "Arc-tuning report\n"
        f"Original: Jump Z {s['jump_velocity']:g}, Gravity Scale {s['gravity_scale']:g}; "
        f"predicted height {old['height']:.1f} uu, apex {old['apex_time']:.3f}s, reach {old['horizontal_reach']:.1f} uu.\n"
        f"{_calc(new, f'Jump Z {new['jump_velocity']:.1f}, Gravity Scale {new['gravity_scale']:.3f}')}; "
        f"predicted height {new['height']:.1f} uu, apex {new['apex_time']:.3f}s, reach {new['horizontal_reach']:.1f} uu.\n"
        f"Observed: height {observed['height']:g} uu, apex {observed['apex_time']:g}s; "
        f"diagnosis {check['diagnosis']}.\nFeedback: {feedback or 'Not supplied'}.")


JUMP = Mechanic(
    key="jump", title="jump arc",
    summary="an Unreal jump whose height is right but whose arc feels too floaty or too sharp",
    keywords=re.compile(r"\b(jump\w*|hop\w*|apex|airtime|gravity|floaty|floating)\b", re.I),
    vocab=("jump", "jumping", "gravity", "apex", "airtime", "floaty"),
    start_texts=(
        "Quest accepted: tune that jump! I'll work out how it behaves now, ask what has to stay put, lay out the "
        "options, and check the result against what you measure.",
        "Jump tuning, let's go. I'll check the arc you have, ask what must stay the same, show what each choice "
        "changes, and verify it against your measurements.",
        "Nice, a jump to fix. I'll crunch where it stands, work out which values can change, and check it "
        "against what you see in your game.",
    ),
    symptom_labels={"too_floaty": "too floaty", "too_sharp": "too sharp"},
    assumptions=("constant gravity and a full jump; variable jump height, collisions, root motion, air control, "
                 "custom gravity or other vertical forces can change measured behavior"),
    parse_symptom=coach.parse_symptom,
    symptom_options=("too_floaty", "too_sharp"),
    symptom_instruction=("too_floaty: the jump hangs, floats or feels slow. too_sharp: it feels fast, snappy, abrupt or "
                         "heavy. Negations flip the meaning. unclear if it is neither or the height is the complaint."),
    symptom_retry=("Hmm, I couldn't tell which. I fix one thing at a time: a jump that feels floaty (hangs in the air, "
                   "slow) or sharp (snappy, drops fast). Which one is yours?"),
    settings=(
        Field("jump_velocity", "Jump Z Velocity", 100000, r"(?:jump(?:\s*z)?(?:\s*velocity)?|velocity)"),
        Field("gravity_scale", "Gravity Scale", 100, r"gravity(?:\s*scale)?", default=1.0),
        Field("horizontal_speed", "horizontal speed", 100000,
              r"(?:(?:horizontal|walk|run|move(?:ment)?|max(?:imum)?(?:\s*walk)?)\s*speed|speed)"),
    ),
    settings_error=("I need three numbers in this order: Jump Z Velocity (how hard the jump launches you), Gravity Scale "
                    "(how hard the world pulls you down) and horizontal speed (how fast you move sideways). "
                    "Example: 420, 1, 600. No game open? The example works fine."),
    settings_instruction=("Fields: Unreal CharacterMovement Jump Z Velocity, Gravity Scale (1.0 if the message says it is "
                          "the default or normal), and horizontal movement speed."),
    target_metric="apex_time", target_max=10, target_range=(0.05, 3),
    target_error="I need one number: the time in seconds the jump should take to reach its peak, like 0.3.",
    target_range_error="That's outside what I can work with. Try a time between 0.05 and 3 seconds.",
    target_instruction="Field: the desired time from takeoff to jump apex.",
    directions={
        "too_floaty": ("below", "To fix a floaty jump, the peak has to come sooner. Pick a time shorter than the current {current}."),
        "too_sharp": ("above", "To soften a sharp jump, the peak has to come later. Pick a time longer than the current {current}."),
    },
    fmt_target=lambda v: f"{v:.3f}s",
    observed=(Field("apex_time", "time to apex (s)", 30), Field("height", "apex height (uu)", 100000)),
    observed_error=("I need two numbers: how long the jump took to reach its peak (seconds), then how high it went "
                    "(Unreal units). Example: 0.31, 88."),
    observed_instruction="Fields: measured time from takeoff to apex, and measured apex height in Unreal units.",
    hints={
        "symptom": "Tell me if the jump feels floaty (slow, hangs in the air) or sharp (fast, snappy).",
        "settings": "Send Jump Z Velocity, Gravity Scale and horizontal speed, in that order.",
        "target": "The target is how long the jump takes to reach its peak. A smaller time feels sharper; a bigger one, floatier.",
        "confirm": "Put the new values on your character, compile, and say 'yes'. Or say 'no' to keep the old ones.",
        "observation": "Time the jump from takeoff to peak, then measure how high it went. Time first, height second.",
    },
    tradeoff_fallback=("These values solve the constant-gravity equations. Variable jump height, custom gravity, "
                       "collisions, and air control can make measured results differ."),
    current=lambda s: coach.arc_metrics(s["jump_velocity"], s["gravity_scale"], s["horizontal_speed"]),
    describe_current=_jump_current_text,
    propose=lambda s, old, target: coach.solve_preserving_height(old["height"], target, s["horizontal_speed"]),
    describe_proposal=_jump_proposal_text,
    verify=_jump_verify,
    report=_jump_report,
    profile_line=lambda s, old, new, observed, check: (
        f"{new.get('change_text') or 'Jump Z {:g} -> {:.1f}, gravity {:g} -> {:.3f}'.format(s['jump_velocity'], new['jump_velocity'], s['gravity_scale'], new['gravity_scale'])}"
        f", apex {old['apex_time']:.3f}s -> {observed['apex_time']:g}s ({check['diagnosis']})"),
)


# --- boss time to kill ----------------------------------------------------------------------------

def _boss_current_text(s, m, symptom):
    direction = "below" if symptom == "too_long" else "above"
    return (f"{pick('Here is your boss fight as it stands:', 'Checkpoint! Your fight right now:', 'Your fight, worked out at a steady damage rate:')} "
            f"you deal {m['dps']:.1f} damage per second (DPS: {s['damage']:g} damage x {s['fire_rate']:g} hits a second), "
            f"so the boss falls in {m['ttk']:.1f}s, after {m['hits_to_kill']} hits. "
            f"Pick a target time to kill, {direction} {m['ttk']:.1f}s.")


def _boss_proposal_text(s, old, new):
    change = (new["ttk"] - old["ttk"]) / old["ttk"] * 100
    alternative = combat.damage_for_target(old["health"], s["fire_rate"], new["ttk"])
    return (f"{pick('Set', 'Try setting', 'Here is the change:')} boss health to {new['health']:.0f} and keep {s['damage']:g} damage x {s['fire_rate']:g} hits/s "
            f"= {new['dps']:.1f} DPS. Predicted time to kill goes from {old['ttk']:.1f}s to {new['ttk']:.1f}s "
            f"({change:+.1f}%), and the kill takes {new['hits_to_kill']} hits instead of {old['hits_to_kill']}. "
            f"If you would rather leave health at {old['health']:.0f}, set damage per hit to about {alternative:.1f} instead.")


def _boss_verify(new, observed):
    result = combat.verify_ttk(new, observed["ttk"])
    result["summary"] = f"time-to-kill error {result['ttk_error_percent']:+.1f}%"
    return result


def _boss_report(s, old, new, observed, check, feedback):
    return (
        "Boss time-to-kill report\n"
        f"Original: health {s['boss_health']:g}, {s['damage']:g} damage x {s['fire_rate']:g} hits/s = {old['dps']:.1f} DPS; "
        f"time to kill {old['ttk']:.1f}s ({old['hits_to_kill']} hits).\n"
        f"{_calc(new, f'health {new['health']:.0f} at the same DPS')}; predicted time to kill {new['ttk']:.1f}s "
        f"({new['hits_to_kill']} hits).\n"
        f"Observed: time to kill {observed['ttk']:g}s; diagnosis {check['diagnosis']}.\n"
        f"Feedback: {feedback or 'Not supplied'}.")


BOSS = Mechanic(
    key="combat", title="boss time to kill",
    summary="a boss fight that ends too fast or drags on, balanced by time to kill",
    keywords=re.compile(r"\b(boss\w*|time[- ]to[- ]kill|ttk|dps|damage|health|hp|hit\s*points|enem\w*|fights?|encounters?)\b", re.I),
    vocab=("boss", "bosses", "health", "damage", "enemy", "encounter", "fight"),
    start_texts=(
        "Boss fight balancing, here we go! I'll work out how long the boss lasts now, ask what has to stay put, "
        "show the ways to hit your target, and check a real run afterward.",
        "Let's balance that boss. I'll calculate how long it takes to beat now, ask what you can't change, "
        "show the options, and check a real run afterward.",
        "Boss time! I'll figure out how long the fight lasts, work out whether health, damage or attack "
        "speed should change, and verify it with a timed run.",
    ),
    symptom_labels={"too_short": "too short", "too_long": "dragging on"},
    assumptions=("a steady damage-per-second rate with every hit landing; misses, dodging, phases, invulnerability, "
                 "armor and healing make real fights longer"),
    parse_symptom=combat.parse_symptom,
    symptom_options=("too_short", "too_long"),
    symptom_instruction=("too_short: the boss dies too fast, melts, or the fight is over too quickly or feels trivial. "
                         "too_long: the boss is a bullet sponge, the fight drags or is a slog. Negations flip the "
                         "meaning. unclear if it is neither."),
    symptom_retry=("Hmm, I couldn't tell which. I fix one thing at a time: a boss that dies too fast, or a fight that "
                   "drags on too long. Which one is yours?"),
    settings=(
        Field("boss_health", "boss health", 100000000, r"(?:boss\s*)?(?:health|hp|hit\s*points)"),
        Field("damage", "damage per hit", 10000000, r"(?:damage|dmg)(?:\s*per\s*(?:hit|shot|bullet|attack))?"),
        Field("fire_rate", "hits per second", 1000,
              r"(?:fire\s*rate|rate\s*of\s*fire|attack\s*speed|(?:hits?|shots?|attacks?)\s*per\s*second)"),
    ),
    settings_error=("I need three numbers in this order: boss health, damage per hit, hits per second. "
                    "Example: 2000, 25, 4. No game open? Make some up or use the example."),
    settings_instruction=("Fields: the boss's total health, the player's damage per hit, and the player's hits per second "
                          "(fire rate or attack speed)."),
    target_metric="ttk", target_max=3600, target_range=(2, 900),
    target_error="I need one number: how many seconds the fight should last, like 45.",
    target_range_error="That's outside what I can work with. Try a time between 2 and 900 seconds.",
    target_instruction="Field: the desired time to kill the boss, in seconds.",
    directions={
        "too_short": ("above", "To make the fight last longer, pick a time above the current {current}."),
        "too_long": ("below", "To shorten a fight that drags, pick a time below the current {current}."),
    },
    fmt_target=lambda v: f"{v:.1f}s",
    observed=(Field("ttk", "time to kill (s)", 3600),),
    observed_error="I need one number: how many seconds the real fight took, like 43.",
    observed_instruction="Field: the measured time it took to kill the boss, in seconds.",
    hints={
        "symptom": "Tell me if the boss dies too fast, or the fight drags on.",
        "settings": "Send boss health, damage per hit and hits per second, in that order.",
        "target": "The target is how many seconds the fight should last. A bigger number is a longer fight.",
        "confirm": "Put the new values in your game, play the fight, and say 'yes'. Or say 'no' to keep the old ones.",
        "observation": "Time a real run from the first hit to the kill, and tell me the seconds.",
    },
    tradeoff_fallback=("These values assume every hit lands for the whole fight. Misses, dodging, phase transitions and "
                       "invulnerability windows make real fights longer, so check the number against a real run."),
    current=lambda s: combat.ttk_metrics(s["boss_health"], s["damage"], s["fire_rate"]),
    describe_current=_boss_current_text,
    propose=lambda s, old, target: combat.solve_health(s["damage"], s["fire_rate"], target),
    describe_proposal=_boss_proposal_text,
    verify=_boss_verify,
    report=_boss_report,
    profile_line=lambda s, old, new, observed, check: (
        f"{new.get('change_text') or 'boss health {:g} -> {:.0f}'.format(s['boss_health'], new['health'])}, time to kill {old['ttk']:.1f}s -> "
        f"{observed['ttk']:g}s ({check['diagnosis']})"),
)


# --- dash distance ------------------------------------------------------------------------------------

def _dash_current_text(s, m, symptom):
    direction = "above" if symptom == "too_short" else "below"
    return (f"{pick('Here is your dash as it stands:', 'Checkpoint! Your dash right now:', 'Your dash, worked out at a steady speed:')} "
            f"{s['dash_speed']:g} uu/s (Unreal units per second) for {s['dash_duration']:g}s carries you {m['distance']:.0f} uu, "
            f"and you can dash about {m['dashes_per_minute']:.1f} times a minute. "
            f"Pick a target distance, {direction} {m['distance']:.0f} uu.")


def _dash_proposal_text(s, old, new):
    change = (new["distance"] - old["distance"]) / old["distance"] * 100
    alternative = dash.duration_for_target(old["speed"], new["distance"])
    return (f"{pick('Set', 'Try setting', 'Here is the change:')} dash speed to {new['speed']:.0f} uu/s and keep the "
            f"{s['dash_duration']:g}s duration and {s['cooldown']:g}s cooldown. Predicted distance goes from "
            f"{old['distance']:.0f} uu to {new['distance']:.0f} uu ({change:+.1f}%), and the dash rate stays at "
            f"{new['dashes_per_minute']:.1f} per minute. If you would rather leave the speed at {old['speed']:.0f} uu/s, "
            f"set the dash duration to about {alternative:.2f}s instead (that also changes how often you can dash).")


def _dash_verify(new, observed):
    result = dash.verify_distance(new, observed["distance"])
    result["summary"] = f"distance error {result['distance_error_percent']:+.1f}%"
    return result


def _dash_report(s, old, new, observed, check, feedback):
    return (
        "Dash-distance report\n"
        f"Original: {s['dash_speed']:g} uu/s for {s['dash_duration']:g}s = {old['distance']:.0f} uu "
        f"({old['dashes_per_minute']:.1f} dashes/min).\n"
        f"{_calc(new, f'{new['speed']:.0f} uu/s for the same {s['dash_duration']:g}s')} = {new['distance']:.0f} uu.\n"
        f"Observed: {observed['distance']:g} uu; diagnosis {check['diagnosis']}.\n"
        f"Feedback: {feedback or 'Not supplied'}.")


DASH = Mechanic(
    key="dash", title="dash distance",
    summary="a dash that covers too little or too much ground, tuned by its distance",
    keywords=re.compile(r"\b(dash\w*|dodge\s*roll|blink|lunge)\b", re.I),
    vocab=("dash", "dashing", "dodge", "blink"),
    start_texts=(
        "Dash tuning, let's roll! I'll work out how far it goes now, ask what has to stay put, show the ways to "
        "hit your target distance, and check a real measurement afterward.",
        "Let's fix that dash. I'll calculate the distance you get today, find the settings that reach your "
        "target, and verify it against what you measure.",
    ),
    symptom_labels={"too_short": "too short", "too_far": "going too far"},
    assumptions=("constant dash speed for the whole duration; friction, braking, slopes, collisions and carried "
                 "momentum change the measured distance"),
    parse_symptom=dash.parse_symptom,
    symptom_options=("too_short", "too_far"),
    symptom_instruction=("too_short: the dash barely moves the character, feels weak or covers too little ground. "
                         "too_far: it overshoots, feels like a teleport or covers too much ground. Negations flip "
                         "the meaning. unclear if it is neither."),
    symptom_retry=("Hmm, I couldn't tell which. I fix one thing at a time: a dash that covers too little ground, or "
                   "one that carries you too far. Which one is yours?"),
    settings=(
        Field("dash_speed", "dash speed", 100000, r"(?:dash\s*)?speed"),
        Field("dash_duration", "dash duration", 60, r"(?:dash\s*)?(?:duration|time|length)"),
        Field("cooldown", "cooldown", 600, r"(?:dash\s*)?cooldown"),
    ),
    settings_error=("I need three numbers in this order: dash speed, how long the dash lasts (seconds), and the "
                    "cooldown (seconds before you can dash again). Example: 1200, 0.25, 1.5. No game open? The example works fine."),
    settings_instruction=("Fields: the dash speed in Unreal units per second, how long the dash lasts in seconds, and "
                          "the cooldown between dashes in seconds."),
    target_metric="distance", target_max=100000, target_range=(10, 10000),
    target_error="I need one number: how far the dash should go, in Unreal units, like 450.",
    target_range_error="That's outside what I can work with. Try a distance between 10 and 10000 uu.",
    target_instruction="Field: the desired dash distance in Unreal units.",
    directions={
        "too_short": ("above", "To make the dash go further, pick a distance above the current {current}."),
        "too_far": ("below", "To rein in a dash that goes too far, pick a distance below the current {current}."),
    },
    fmt_target=lambda v: f"{v:.0f} uu",
    observed=(Field("distance", "dash distance (uu)", 100000),),
    observed_error="I need one number: how far the dash really went, in Unreal units, like 280.",
    observed_instruction="Field: the measured distance the dash covered, in Unreal units.",
    hints={
        "symptom": "Tell me if the dash covers too little ground, or carries you too far.",
        "settings": "Send dash speed, how long it lasts, and the cooldown, in that order.",
        "target": "The target is how far the dash should go. A bigger number is a longer dash.",
        "confirm": "Put the new values in your game, test a dash, and say 'yes'. Or say 'no' to keep the old ones.",
        "observation": "Measure from where the dash starts to where it ends, in Unreal units.",
    },
    tradeoff_fallback=("These values assume the dash holds a constant speed for its whole duration. Friction, braking, "
                       "slopes and collisions shorten it, so check the number against a real dash."),
    current=lambda s: dash.dash_metrics(s["dash_speed"], s["dash_duration"], s["cooldown"]),
    describe_current=_dash_current_text,
    propose=lambda s, old, target: dash.solve_speed(s["dash_duration"], s["cooldown"], target),
    describe_proposal=_dash_proposal_text,
    verify=_dash_verify,
    report=_dash_report,
    profile_line=lambda s, old, new, observed, check: (
        f"{new.get('change_text') or 'dash speed {:g} -> {:.0f}'.format(s['dash_speed'], new['speed'])}, distance {old['distance']:.0f} uu -> "
        f"{observed['distance']:g} uu ({check['diagnosis']})"),
)


# --- run acceleration ---------------------------------------------------------------------------------

def _run_current_text(s, m, symptom):
    direction = "below" if symptom == "too_sluggish" else "above"
    return (f"{pick('Here is your run as it stands:', 'Checkpoint! Your run right now:', 'Your run, worked out at a steady build-up:')} "
            f"you reach top speed ({m['top_speed']:g} uu/s, Unreal units per second) in {m['time_to_top']:.2f}s, after {m['distance_to_top']:.0f} uu, "
            f"and stopping from full speed takes {m['stop_time']:.2f}s and {m['stop_distance']:.0f} uu. "
            f"Pick a target time to reach top speed, {direction} {m['time_to_top']:.2f}s.")


def _run_proposal_text(s, old, new):
    return (f"Set max acceleration to {new['acceleration']:.0f} uu/s² and keep the {s['max_speed']:g} uu/s top speed. "
            f"Time to top speed goes from {old['time_to_top']:.2f}s to {new['time_to_top']:.2f}s.")


def _run_verify(new, observed):
    result = run.verify_time(new, observed["time_to_top"])
    result["summary"] = f"time to top speed error {result['time_error_percent']:+.1f}%"
    return result


def _run_report(s, old, new, observed, check, feedback):
    return (
        "Run-acceleration report\n"
        f"Original: top speed {s['max_speed']:g} uu/s, acceleration {s['acceleration']:g} uu/s²; "
        f"time to top speed {old['time_to_top']:.2f}s.\n"
        f"{_calc(new, f'acceleration {new['acceleration']:.0f} uu/s²')}; predicted time to top speed {new['time_to_top']:.2f}s.\n"
        f"Observed: time to top speed {observed['time_to_top']:g}s; diagnosis {check['diagnosis']}.\n"
        f"Feedback: {feedback or 'Not supplied'}.")


RUN = Mechanic(
    key="run", title="run acceleration",
    summary="a run that is slow to get going or too abrupt, tuned by how long it takes to reach top speed",
    keywords=re.compile(r"\b(sprint\w*|accelerat\w*|sluggish|top\s*speed|"
                        r"(?:run|running|walk|walking|movement)\s*(?:speed|acceleration|feel)|(?:my|the)\s+run(?:ning)?)\b", re.I),
    vocab=("sprint", "sprinting", "accelerate", "acceleration", "sluggish"),
    start_texts=(
        "Run tuning, on your marks! I'll work out how long your character takes to reach full speed, ask what has "
        "to stay put, show the ways to hit your target, and check a real measurement afterward.",
        "Let's fix that run. I'll calculate how quickly it builds up speed, find the settings that reach your "
        "target, and verify it against what you measure.",
    ),
    symptom_labels={"too_sluggish": "sluggish to get going", "too_snappy": "too abrupt"},
    assumptions=("constant acceleration up to a fixed top speed; ground friction, input smoothing, slopes and "
                 "animation blending change the measured time"),
    parse_symptom=run.parse_symptom,
    symptom_options=("too_sluggish", "too_snappy"),
    symptom_instruction=("too_sluggish: slow to get going, heavy, takes too long to reach full speed. too_snappy: "
                         "instant, abrupt, twitchy, no build-up. Negations flip the meaning. unclear if it is neither."),
    symptom_retry=("Hmm, I couldn't tell which. I fix one thing at a time: a run that is sluggish to get going, or "
                   "one that is too abrupt (full speed instantly). Which one is yours?"),
    settings=(
        Field("max_speed", "top speed", 100000, r"(?:max(?:imum)?\s*)?(?:walk(?:ing)?\s*|run(?:ning)?\s*|top\s*)?speed"),
        Field("acceleration", "max acceleration", 10000000, r"(?:max(?:imum)?\s*)?accel\w*"),
        Field("braking", "braking deceleration", 10000000, r"brak\w*(?:\s*deceleration)?|deceleration"),
    ),
    settings_error=("I need three numbers in this order: top speed, max acceleration (how quickly you speed up) and "
                    "braking deceleration (how quickly you stop). Example: 600, 2048, 2048. No game open? The example works fine."),
    settings_instruction=("Fields: top speed in Unreal units per second, max acceleration in units per second squared, "
                          "and braking deceleration in units per second squared."),
    target_metric="time_to_top", target_max=60, target_range=(0.02, 10),
    target_error="I need one number: how many seconds it should take to reach top speed, like 0.4.",
    target_range_error="That's outside what I can work with. Try a time between 0.02 and 10 seconds.",
    target_instruction="Field: the desired time to reach top speed in seconds.",
    directions={
        "too_sluggish": ("below", "To make the run quicker off the mark, pick a time shorter than the current {current}."),
        "too_snappy": ("above", "To make the run build up more gradually, pick a time longer than the current {current}."),
    },
    fmt_target=lambda v: f"{v:.2f}s",
    observed=(Field("time_to_top", "time to top speed (s)", 60),),
    observed_error="I need one number: how many seconds the character took to reach top speed, like 0.4.",
    observed_instruction="Field: the measured seconds from standing still to top speed.",
    hints={
        "symptom": "Tell me if the run is sluggish to get going, or too abrupt.",
        "settings": "Send top speed, max acceleration and braking deceleration, in that order.",
        "target": "The target is how long it takes to reach top speed. A smaller time feels snappier.",
        "confirm": "Put the new values on your character, run around, and say 'yes'. Or say 'no' to keep the old ones.",
        "observation": "Hold the move key from standing still and time how long until the character stops speeding up.",
    },
    tradeoff_fallback=("These values assume steady acceleration up to a fixed top speed. Ground friction, slopes and "
                       "animation blending change the feel, so check the number in motion."),
    current=lambda s: run.run_metrics(s["max_speed"], s["acceleration"], s["braking"]),
    describe_current=_run_current_text,
    propose=lambda s, old, target: run.solve_acceleration(s["max_speed"], s["braking"], target),
    describe_proposal=_run_proposal_text,
    verify=_run_verify,
    report=_run_report,
    profile_line=lambda s, old, new, observed, check: (
        f"{new.get('change_text') or 'acceleration {:g} -> {:.0f}'.format(s['acceleration'], new['acceleration'])}, "
        f"time to top speed {old['time_to_top']:.2f}s -> {observed['time_to_top']:g}s ({check['diagnosis']})"),
)


MECHANICS = {m.key: m for m in (JUMP, BOSS, DASH, RUN)}


def get(key) -> Mechanic:
    return MECHANICS.get(key) or JUMP


_POSTPONE = re.compile(r"\b(can\s+wait|later|afterwards?|for\s+now|another\s+time|next\s+time|not\s+now|never\s*mind)\b", re.I)


def hits(text: str) -> list[str]:
    """Every mechanic the text names, by keyword or by a close misspelling of one."""
    words = [w for w in re.findall(r"[a-z]+", (text or "").lower()) if len(w) >= 4]
    return [m.key for m in MECHANICS.values()
            if m.keywords.search(text or "") or any(difflib.get_close_matches(w, m.vocab, n=1, cutoff=0.85) for w in words)]


def route(text: str) -> str | None:
    """The mechanic a plain-language request is about, or None when it names none or several.

    When two are named, one the developer postpones ("the boss fight can wait") is dropped.
    """
    found = hits(text)
    if len(found) > 1:
        postponed = {key for clause in re.split(r"[.;!?]|\bbut\b|\band\b|,", text) if _POSTPONE.search(clause)
                     for key in hits(clause)}
        found = [key for key in found if key not in postponed]
    return found[0] if len(found) == 1 else None
