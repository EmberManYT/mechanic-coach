"""Ways to hit a tuning target, and the constraints that decide between them (pure maths, no network).

A target (apex time, time to kill, dash distance) can be reached by changing different settings.
`build` generates every sensible way, drops the ones that break what the developer said must stay
(locks, "only change X", bounds such as a gap that must still be cleared), and returns either one
answer, a short list to choose from, or a conflict explanation. Which settings to fix is therefore
the developer's call, read from their own words, and never a silent assumption in the code.

Constraints look like {"locks": ["height"], "only": [], "bounds": {"min_reach": 400}, "uptime": 0.7}.
"""
from __future__ import annotations

import math
import re

from . import coach, combat, dash, run

UG = coach.UNREAL_GRAVITY

# Constraint variables per mechanic -> the setting each one is, or None for a derived quantity.
SETTING_OF = {
    "jump": {"jump_z": "jump_velocity", "gravity": "gravity_scale", "speed": "horizontal_speed",
             "height": None, "reach": None},
    "combat": {"health": "boss_health", "damage": "damage", "rate": "fire_rate"},
    "dash": {"speed": "dash_speed", "duration": "dash_duration", "cooldown": "cooldown"},
    "run": {"speed": "max_speed", "acceleration": "acceleration", "braking": "braking"},
}
BOUND_KEYS = ("min_reach", "max_height", "min_height", "max_duration")
FORMATS = {"gravity_scale": "{:.3f}", "dash_duration": "{:.3f}", "boss_health": "{:.0f}", "damage": "{:.1f}",
           "fire_rate": "{:.2f}", "dash_speed": "{:.0f}", "cooldown": "{:g}"}

_WORDS = {
    "jump": {
        "height": r"(?:apex\s*|jump\s*)?height",
        "reach": r"reach|(?:jump\s*)?distance|horizontal\s*distance",
        "jump_z": r"jump\s*z(?:\s*velocity)?|jump\s*velocity|launch\s*velocity",
        "gravity": r"gravity(?:\s*scale)?",
        "speed": r"(?:(?:horizontal|walk|run|move(?:ment)?)\s*)?speed",
    },
    "combat": {
        "health": r"(?:boss\s*)?(?:health|hp|hit\s*points)",
        "damage": r"(?:per[- ]hit\s*)?damage(?!\s*(?:per\s*second|output))|dmg",
        "rate": r"(?:fire|attack)\s*(?:rate|speed)|hits?\s*per\s*second|rate\s*of\s*fire",
        "dps": r"dps|damage\s*per\s*second|damage\s*output",
    },
    "dash": {
        "speed": r"(?:dash\s*)?speed",
        "duration": r"(?:dash\s*)?duration|animation(?:\s*length)?|dash\s*length",
        "cooldown": r"cooldown|recharge",
    },
    "run": {
        "speed": r"(?:(?:max(?:imum)?|top|run(?:ning)?|walk(?:ing)?)\s*)?speed",
        "acceleration": r"accel\w*",
        "braking": r"brak\w*(?:\s*deceleration)?|deceleration|stopping",
    },
}
_KEEP = (r"(?:keeps?|keeping|leave|hold|preserve|maintain|retain|stay\s+with|stick\s+(?:with|to))"
         r"|(?:don'?t|do\s+not|can'?t|cannot|won'?t|shouldn'?t|should\s+not|must\s+not|not\s+allowed\s+to)\s+"
         r"(?:\w+\s+){0,2}?(?:touch|change|alter|modify|adjust|move|lower|raise|reduce|increase|mess\s+with)")
_STAYS = (r"(?:is|are|must|should|has\s+to|have\s+to|needs?\s+to|can|will)?\s*"
          r"(?:stays?|remains?|(?:stay|remain)\s+(?:the\s+)?same|the\s+same|unchanged|fixed|locked|as[- ]is|already\s+(?:right|fine|good|perfect|correct)|"
          r"(?:right|fine|good|perfect|correct)\b)")
_NUM = r"(\d+(?:\.\d+)?)"
_UNITS = r"(?:\s*(?:uu|units?|unreal\s+units?))?"
_BOUNDS = {
    "jump": (
        ("min_reach", (r"(?:gap|chasm|pit|gaps)\w*[^.\d]{0,25}?" + _NUM, _NUM + _UNITS + r"[- ]*(?:wide\s+|long\s+)?(?:gap|chasm|pit)s?\b",
                       r"clear\w*\s+(?:a|an|the)?\s*" + _NUM + _UNITS + r"\s*(?:wide\s+)?(?:gap|chasm|pit)")),
        ("max_height", (r"ceiling\w*[^.\d]{0,25}?" + _NUM, _NUM + _UNITS + r"[- ]*(?:tall\s+|high\s+)?ceiling",
                        r"(?:max(?:imum)?|no\s+(?:higher|taller)\s+than|at\s+most|under|below)\s*(?:apex\s*|jump\s*)?(?:height\s*)?(?:of\s+)?" + _NUM + _UNITS + r"\s*(?:high|tall|height|tall)")),
        ("min_height", (r"(?:min(?:imum)?\s*(?:apex\s*|jump\s*)?height|at\s+least)\s*(?:of\s+)?" + _NUM + _UNITS + r"\s*(?:high|tall|height)?",
                        r"clear\w*\s+(?:a|an|the)?\s*" + _NUM + _UNITS + r"[- ]*(?:tall\s+|high\s+)?(?:wall|ledge|step|obstacle|platform|crate)")),
    ),
    "dash": (
        ("max_duration", (r"(?:animation|anim)\w*[^.\d]{0,25}?" + _NUM + r"\s*(?:s\b|sec)",
                          r"(?:no\s+longer\s+than|at\s+most|max(?:imum)?|under)\s*" + _NUM + r"\s*(?:s\b|sec)")),
    ),
}
_UPTIME = (
    r"(?:hit|land|connect|attack|uptime|accuracy)\w*[^.\d]{0,30}?(\d{1,3})\s*%",
    r"(\d{1,3})\s*%[^.]{0,25}?(?:uptime|accuracy|hit\s*rate|of\s+the\s+time|of\s+(?:their\s+|the\s+)?(?:hits|shots|attacks))",
)
_MISS = r"miss\w*[^.\d]{0,25}?(\d{1,3})\s*%"
_ONLY = r"(?:only|just)\s+(?:change|adjust|touch|tweak|modify|edit|use)\s+(?:the\s+|my\s+)?(.+?)(?:[.,;!?]|$|\s+(?:and|but|because)\b)"
SKIP = re.compile(r"^\s*(?:no|nope|none|nothing|nah|skip|not\s+really|no\s+constraints?|no\s+thanks|nothing\s+special|n/?a|"
                  r"i\s+don'?t\s+(?:have|think)\s+(?:any|so)|there\s+aren'?t\s+any)\W*$", re.I)
HINT = re.compile(r"\b(keep|must|need\w*|still|can'?t|cannot|don'?t|only|gap|ceiling|clear|stay|same|fixed|without|"
                  r"shouldn'?t|limit\w*|animation|accuracy|miss\w*|land\w*|right|fine)\b", re.I)


def _expand(key, mech):
    return ("damage", "rate") if mech == "combat" and key == "dps" else (key,)


def read_constraints(text: str, mech: str) -> dict:
    """What the developer said must stay or hold, read deterministically ({} when nothing)."""
    text = text or ""
    found: dict = {}
    locks: list[str] = []
    for var, words in _WORDS.get(mech, {}).items():
        patterns = (rf"(?:{_KEEP})\W+(?:\w+\W+){{0,3}}?(?:{words})\b",
                    rf"\b(?:{words})\W+(?:\w+\W+){{0,2}}?{_STAYS}")
        if any(re.search(p, text, re.I) for p in patterns):
            locks.extend(_expand(var, mech))
    only_match = re.search(_ONLY, text, re.I)
    only: list[str] = []
    if only_match:
        for var, words in _WORDS.get(mech, {}).items():
            if re.search(rf"\b(?:{words})\b", only_match.group(1), re.I):
                only.extend(_expand(var, mech))
    if only:
        found["only"] = sorted(set(only) & {k for k, v in SETTING_OF[mech].items() if v})
        locks = [lock for lock in locks if lock not in found["only"]]
    if locks:
        found["locks"] = sorted(set(locks))
    bounds = {}
    for name, patterns in _BOUNDS.get(mech, ()):
        for pattern in patterns:
            match = re.search(pattern, text, re.I)
            if match and float(match.group(1)) > 0:
                bounds[name] = float(match.group(1))
                break
    if bounds:
        found["bounds"] = bounds
    if mech == "combat":
        for pattern in _UPTIME:
            match = re.search(pattern, text, re.I)
            if match and 10 <= float(match.group(1)) <= 100:
                found["uptime"] = float(match.group(1)) / 100
                break
        else:
            match = re.search(_MISS, text, re.I)
            if match and 0 <= float(match.group(1)) <= 90:
                found["uptime"] = 1 - float(match.group(1)) / 100
    return found


def merge(old: dict | None, new: dict | None) -> dict:
    """Combine two constraint dicts; later bounds and uptime override, lock lists accumulate."""
    old, new = old or {}, new or {}
    merged = {**old, **{k: v for k, v in new.items() if k not in ("locks", "only", "bounds")}}
    for key in ("locks", "only"):
        items = sorted({*old.get(key, []), *new.get(key, [])})
        if items:
            merged[key] = items
    bounds = {**old.get("bounds", {}), **new.get("bounds", {})}
    if bounds:
        merged["bounds"] = bounds
    return merged


def sanitize(raw: dict | None, mech: str, text: str, grounded) -> dict:
    """Constraints proposed by the model, kept only where they use this mechanic's variables and the
    user's own numbers (`grounded(value, text)` says whether a number appears in what they wrote)."""
    if not raw:
        return {}
    allowed = set(SETTING_OF[mech]) | ({"dps"} if mech == "combat" else set())
    found: dict = {}
    for key in ("locks", "only"):
        items = [v for item in (raw.get(key) or []) if item in allowed for v in _expand(item, mech)]
        if key == "only":
            items = [v for v in items if SETTING_OF[mech].get(v)]
        if items:
            found[key] = sorted(set(items))
    bounds = {}
    for name in BOUND_KEYS:
        value = raw.get(name)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 and grounded(value, text) \
                and name in {n for n, _ in _BOUNDS.get(mech, ())}:
            bounds[name] = float(value)
    if bounds:
        found["bounds"] = bounds
    percent = raw.get("uptime_percent")
    if mech == "combat" and isinstance(percent, (int, float)) and not isinstance(percent, bool) \
            and 10 <= percent <= 100 and grounded(percent, text):
        found["uptime"] = percent / 100
    return found


# --- building the options -----------------------------------------------------------------------------

def _option(key, label, aliases, changes, keeps, metrics, effects):
    return {"key": key, "label": label, "aliases": list(aliases), "changes": changes, "keeps": list(keeps),
            "metrics": metrics, "effects": effects}


def _jump_options(s, old, target, cons):
    v0, gs0, sp0 = s["jump_velocity"], s["gravity_scale"], s["horizontal_speed"]
    h0, t0, reach0 = old["height"], old["apex_time"], old["horizontal_reach"]
    base = coach.solve_preserving_height(h0, target, sp0)

    def metrics(v, gs, sp):
        m = coach.arc_metrics(v, gs, sp)
        return {**m, "jump_velocity": v, "gravity_scale": gs, "horizontal_speed": sp}

    def effects(m):
        return (f"Apex {t0:.3f}s to {target:.3f}s, height {h0:.1f} to {m['height']:.1f} uu, "
                f"reach {reach0:.0f} to {m['horizontal_reach']:.0f} uu.")

    m1 = {**base, "horizontal_speed": sp0}
    speed2 = reach0 / (2 * target)
    m2 = {**base, "horizontal_speed": speed2, "horizontal_reach": speed2 * 2 * target}
    gs3 = v0 / target / UG
    m3 = metrics(v0, gs3, sp0)
    v4 = UG * gs0 * target
    m4 = metrics(v4, gs0, sp0)
    return [
        _option("height", "Keep the apex height", ["height", "first", "default"],
                {"jump_velocity": m1["jump_velocity"], "gravity_scale": m1["gravity_scale"]}, ["height"], m1, effects(m1)),
        _option("height_reach", "Keep the height and the reach", ["reach", "both", "distance", "height and reach", "speed"],
                {"jump_velocity": m2["jump_velocity"], "gravity_scale": m2["gravity_scale"], "horizontal_speed": speed2},
                ["height", "reach"], m2, effects(m2)),
        _option("gravity_only", "Change only Gravity Scale", ["gravity", "gravity only", "just gravity"],
                {"gravity_scale": gs3}, [], m3, effects(m3)),
        _option("jump_z_only", "Change only Jump Z Velocity", ["jump z", "jump velocity", "velocity", "jump z only"],
                {"jump_velocity": v4}, [], m4, effects(m4)),
    ]


def _combat_options(s, old, target, cons):
    h0, d0, r0 = s["boss_health"], s["damage"], s["fire_rate"]
    u = cons.get("uptime") or 1.0
    ttk0 = h0 / (d0 * r0 * u)
    note = f" (assuming {u:.0%} of hits land)" if u < 1 else ""

    def make(health, damage, rate):
        m = combat.ttk_metrics(health, damage, rate)
        return {**m, "ttk": target, "uptime": u}

    def effects(m):
        return (f"Time to kill {ttk0:.1f}s to {target:.1f}s{note}; the kill takes {m['hits_to_kill']} hits "
                f"at {m['dps']:.1f} DPS.")

    h1 = target * d0 * r0 * u
    d2 = h0 / (target * r0 * u)
    r3 = h0 / (target * d0 * u)
    m1, m2, m3 = make(h1, d0, r0), make(h0, d2, r0), make(h0, d0, r3)
    return [
        _option("health", "Change the boss's health", ["health", "hp", "first", "default"],
                {"boss_health": h1}, ["dps"], m1, effects(m1)),
        _option("damage", "Change damage per hit", ["damage", "dmg"], {"damage": d2}, [], m2, effects(m2)),
        _option("rate", "Change attack speed", ["rate", "attack speed", "fire rate", "hits per second"],
                {"fire_rate": r3}, [], m3, effects(m3)),
    ]


def _dash_options(s, old, target, cons):
    v0, dur0, cd = s["dash_speed"], s["dash_duration"], s["cooldown"]
    d0 = old["distance"]

    def effects(m):
        return (f"Distance {d0:.0f} to {target:.0f} uu, {m['speed']:.0f} uu/s for {m['duration']:.3f}s, "
                f"about {m['dashes_per_minute']:.1f} dashes a minute.")

    m1 = dash.solve_speed(dur0, cd, target)
    m2 = dash.dash_metrics(v0, dash.duration_for_target(v0, target), cd)
    f = math.sqrt(target / d0)
    m3 = dash.dash_metrics(v0 * f, dur0 * f, cd)
    return [
        _option("speed", "Change the dash speed", ["speed", "first", "default"], {"dash_speed": m1["speed"]}, [], m1, effects(m1)),
        _option("duration", "Change the dash duration", ["duration", "animation", "length", "time"],
                {"dash_duration": m2["duration"]}, [], m2, effects(m2)),
        _option("both", "Split it between speed and duration", ["both", "split", "middle", "balance", "half"],
                {"dash_speed": m3["speed"], "dash_duration": m3["duration"]}, [], m3, effects(m3)),
    ]


def _run_options(s, old, target, cons):
    v0, a0, b = s["max_speed"], s["acceleration"], s["braking"]
    t0 = old["time_to_top"]

    def effects(m):
        note = ""
        if m["top_speed"] < 0.85 * v0 or m["top_speed"] > 1.15 * v0:
            note = f" Heads up: the character will run {'slower' if m['top_speed'] < v0 else 'faster'} than before."
        return (f"Time to top speed {t0:.2f}s to {target:.2f}s, top speed {v0:.0f} to {m['top_speed']:.0f} uu/s, "
                f"stopping distance {m['stop_distance']:.0f} uu.{note}")

    m1 = run.solve_acceleration(v0, b, target)
    m2 = run.top_speed_for_target(a0, b, target)
    m3 = run.split_change(v0, a0, b, target)
    return [
        _option("acceleration", "Change the acceleration", ["acceleration", "accel", "first", "default"],
                {"acceleration": m1["acceleration"]}, [], m1, effects(m1)),
        _option("speed", "Change the top speed", ["speed", "top speed"], {"max_speed": m2["top_speed"]}, [], m2, effects(m2)),
        _option("both", "Split it between speed and acceleration", ["both", "split", "middle", "balance", "half"],
                {"max_speed": m3["top_speed"], "acceleration": m3["acceleration"]}, [], m3, effects(m3)),
    ]


_BUILDERS = {"jump": _jump_options, "combat": _combat_options, "dash": _dash_options, "run": _run_options}
SHOWN = 3


def _breaks(mech, opt, cons):
    """Reasons this option violates the constraints (empty when it is allowed)."""
    reasons = []
    mapping = SETTING_OF[mech]
    for lock in cons.get("locks", []):
        setting = mapping.get(lock)
        if setting and setting in opt["changes"]:
            reasons.append(f"it changes the {lock.replace('_', ' ')} you want to keep")
        elif setting is None and lock in mapping and lock not in opt["keeps"]:
            reasons.append(f"it does not keep the {lock}")
    allowed = [mapping[v] for v in cons.get("only", []) if mapping.get(v)]
    if allowed and not set(opt["changes"]) <= set(allowed):
        reasons.append("it changes more than the setting you want to change")
    m, bounds = opt["metrics"], cons.get("bounds", {})
    if "min_reach" in bounds and m.get("horizontal_reach", bounds["min_reach"]) < bounds["min_reach"] - 1e-9:
        reasons.append(f"reach {m['horizontal_reach']:.0f} uu would not clear your {bounds['min_reach']:g}-uu gap")
    if "max_height" in bounds and m.get("height", 0) > bounds["max_height"] + 1e-9:
        reasons.append(f"apex height {m['height']:.1f} uu would hit your {bounds['max_height']:g}-uu ceiling")
    if "min_height" in bounds and m.get("height", bounds["min_height"]) < bounds["min_height"] - 1e-9:
        reasons.append(f"apex height {m['height']:.1f} uu is below the {bounds['min_height']:g} uu you need")
    if "max_duration" in bounds and m.get("duration", 0) > bounds["max_duration"] + 1e-9:
        reasons.append(f"duration {m['duration']:.3f}s is longer than your {bounds['max_duration']:g}s limit")
    return reasons


def _why(cons):
    parts = [f"keep the {lock.replace('_', ' ')}" for lock in cons.get("locks", [])]
    if cons.get("only"):
        parts.append("change only " + " and ".join(v.replace("_", " ") for v in cons["only"]))
    bounds = cons.get("bounds", {})
    if "min_reach" in bounds:
        parts.append(f"still clear your {bounds['min_reach']:g}-uu gap")
    if "max_height" in bounds:
        parts.append(f"stay under your {bounds['max_height']:g}-uu ceiling")
    if "min_height" in bounds:
        parts.append(f"reach at least {bounds['min_height']:g} uu high")
    if "max_duration" in bounds:
        parts.append(f"stay within {bounds['max_duration']:g}s")
    return " and ".join(parts)


def change_text(mech_settings, settings, changes):
    """'Jump Z Velocity 420 to 600.0, Gravity Scale 1 to 2.041' for the settings an option changes."""
    out = []
    for field in mech_settings:
        if field.key in changes:
            new = FORMATS.get(field.key, "{:.1f}").format(changes[field.key])
            out.append(f"{field.label} {settings[field.key]:g} to {new}")
    return ", ".join(out)


def build(mech: str, settings: dict, current: dict, target: float, cons: dict | None, mech_settings) -> dict:
    """mode 'single' (one clear answer), 'choose' (a few options) or 'conflict' (constraints cannot all hold)."""
    cons = cons or {}
    options = _BUILDERS[mech](settings, current, target, cons)
    for opt in options:
        opt["breaks"] = _breaks(mech, opt, cons)
        opt["metrics"] = {**opt["metrics"], "option": opt["key"], "option_label": opt["label"],
                          "change_text": change_text(mech_settings, settings, opt["changes"])}
    allowed = [o for o in options if not o["breaks"]]
    directive = bool(cons.get("locks") or cons.get("only") or cons.get("bounds"))
    others = []
    if not allowed:
        ranked = sorted(options, key=lambda o: (len(o["breaks"]), len(o["changes"])))
        return {"mode": "conflict", "options": ranked[:SHOWN], "why": _why(cons), "others": []}
    if directive:
        fewest = min(len(o["changes"]) for o in allowed)
        best = [o for o in allowed if len(o["changes"]) == fewest]
        if len(best) == 1:
            others = [o["label"] for o in allowed if o is not best[0]]
            return {"mode": "single", "options": best, "why": _why(cons), "others": others}
    return {"mode": "choose", "options": allowed[:SHOWN], "why": _why(cons), "others": []}


def describe(opt: dict, settings: dict, mech_settings, *, lead="Set") -> str:
    """One option in full: what to set, what it does."""
    parts = [f"{f.label} to {FORMATS.get(f.key, '{:.1f}').format(opt['changes'][f.key])}"
             for f in mech_settings if f.key in opt["changes"]]
    sets = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    return f"{lead} {sets}. {opt['effects']}"


KEEP_EXAMPLE = {"jump": "keep the reach", "combat": "keep the health", "dash": "keep the speed", "run": "keep the top speed"}


def menu(plan: dict, settings: dict, mech_settings, target_text: str, mech: str = "jump") -> str:
    """The numbered list shown when the developer has to choose."""
    if plan["mode"] == "conflict":
        head = (f"Those constraints can't all hold at {target_text}"
                + (f" ({plan['why']})" if plan["why"] else "") + ". The closest ways to get there, and what each gives up:")
    else:
        head = (f"There are a few ways to reach {target_text}" + (f" that {plan['why']}" if plan["why"] else "")
                + ", and they trade different things:")
    lines = []
    for i, opt in enumerate(plan["options"], 1):
        line = f"{i}) {opt['label']}: {describe(opt, settings, mech_settings, lead='set')}"
        if opt["breaks"]:
            line += " (but " + "; ".join(opt["breaks"]) + ")"
        lines.append(line)
    tail = (f"Which one? Say its number, tell me what to keep (like '{KEEP_EXAMPLE.get(mech, 'keep the height')}'), "
            "say 'you pick', or give me a different target.")
    return head + "\n" + "\n".join(lines) + "\n" + tail


def pick_option(text: str, options: list[dict]) -> int | None:
    """Index of the option the reply selects ("2", "option b", "keep the reach"), or None when unclear."""
    clean = (text or "").strip().lower()
    match = re.match(r"^(?:option\s*|number\s*|#\s*)?([1-9])\s*[).]?\s*(?:please|pls|thanks)?\s*$", clean) \
        or re.match(r"^(?:option\s*)?([a-c])\s*[).]?\s*$", clean)
    if not match:       # "number 1 works for me", "let's go with 2", "I'll take option 3", "the second one"
        match = re.search(r"\b(?:option|number|no\.?|#|go\s+with|take|pick|choose)\s*([1-9])\b(?![.,]?\d)(?!\s*(?:uu|s\b|sec|%|units?))", clean)
    if not match:
        ordinal = re.search(r"\bthe\s+(first|second|third)\s+one\b", clean)
        if ordinal:
            index = ("first", "second", "third").index(ordinal.group(1))
            return index if index < len(options) else None
    if match:
        token = match.group(1)
        index = int(token) - 1 if token.isdigit() else ord(token) - ord("a")
        return index if 0 <= index < len(options) else None
    if re.search(r"\b(you\s+pick|you\s+choose|your\s+call|recommend\w*|whichever|any\s*(?:one)?|best|default)\b", clean):
        return 0
    scores = []
    for opt in options:
        scores.append(sum(1 for alias in opt["aliases"] if alias not in ("first", "default")
                          and re.search(rf"\b{re.escape(alias)}\b", clean)))
    best = max(scores, default=0)
    if best and scores.count(best) == 1:
        return scores.index(best)
    return None
