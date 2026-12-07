from __future__ import annotations

import re
from rasa_sdk import Action
from rasa_sdk.events import ActionExecuted, SessionStarted, SlotSet

from . import coach, extract, glossary, mechanics, options, profiles, wiki
from .ai import explain
from .mechanics import pick

WORKFLOW_SLOTS = ("mechanic", "symptom", "settings", "current_metrics", "target_value", "proposed_metrics",
                  "decision", "observed", "verification", "feedback", "constraints")
STATE = ("user_input", "input_valid", "mechanic_known", "symptom_known", "nav", "fix", "profile_id", "constraints_known",
         "needs_choice", "options", "full_menu", *WORKFLOW_SLOTS)
BOT_NAME = "Tempo"

GREETING = (
    f"Hey, I'm {BOT_NAME}, a bot that fixes game mechanics that feel off: a floaty jump, a boss fight that drags, "
    "a dash that goes too far, a sluggish run. Say 'tune my jump' to start a quest, or ask me what any game term "
    "means. No game project? I'll hand you example numbers."
)
OUTSIDE_HINT = "Say 'tune my jump', 'balance my boss fight', 'tune my dash' or 'tune my run' to start a quest."
OUTSIDE_FALLBACK = (
    "That one's off my map! I tune game mechanics (jumps, boss fights, dashes and runs) and explain game terms, "
    "so I'd only be guessing here. " + OUTSIDE_HINT
)
INTRO = (
    f"I'm {BOT_NAME}, a bot, not a person, and a game-guide at heart. I fix game mechanics that feel off by checking "
    "the numbers behind them (a jump, a boss fight, a dash, a run) and explain game terms from a small glossary. "
    "If something is outside that, I'll say so instead of guessing. " + OUTSIDE_HINT
)
ABOUT = re.compile(
    r"^\s*(?:who\s+are\s+you|what(?:'s|\s+is)\s+your\s+name|what\s+are\s+you|are\s+you\s+(?:a\s+)?(?:bot|human|real|ai|person)|"
    r"what\s+can\s+you\s+do|what\s+do\s+you\s+do|help)\s*[?.!]*\s*$", re.I)
CHOOSE_AGAIN = ("I can tune a jump, a boss fight, a dash or a run, and I didn't catch which one you want. "
                "Try 'tune my jump', or ask what a term means.")
CORRECTION = re.compile(r"\b(actually|instead|change|make\s+it|how\s+about|let'?s\s+try|rather|no,?\s+i\s+meant)\b", re.I)
QUESTION_START = re.compile(r"^(why|how|what|whats|what's|explain|help|define|tell me about)\b", re.I)


def raw(tracker):
    return (tracker.get_slot("user_input") or "").strip()


def mechanic_of(tracker):
    return mechanics.get(tracker.get_slot("mechanic"))


def valid(**slots):
    return [SlotSet("input_valid", True), *[SlotSet(key, value) for key, value in slots.items()]]


def invalid():
    return [SlotSet("input_valid", False)]


def context(tracker):
    mech = mechanic_of(tracker)
    return {**{key: tracker.get_slot(key) for key in WORKFLOW_SLOTS}, "mechanic": mech.key,
            "mechanic_title": mech.title, "assumptions": mech.assumptions}


def is_question(text, *, needs_mark=False):
    """A side question, not an answer: 'how about 0.35' carries a value, 'how does that work' does not.

    Free-text steps set `needs_mark`, so "what a snappy jump" is feedback and only "?" asks.
    """
    if not QUESTION_START.match(text):
        return False
    return "?" in text or (not needs_mark and not re.search(r"\d", text))


async def concept_reply(question):
    """Answer for a general term ('what is coyote time'); None for any other question.

    Order: the curated offline glossary (free, instant), then Wikipedia, then the model's own knowledge.
    """
    term = wiki.concept_term(question)
    if term is None:
        return None
    entry = glossary.lookup(term)
    if entry:
        return f"{entry['text']}\n\nSource: mechanic-coach glossary ({entry['title']})"
    page = await wiki.lookup(term)
    if page and not wiki.is_gamedev(page):
        return (f"“{term}” isn't a game-design term I can help with, so I'll skip it. I know game terms like coyote time, "
                "damage per second or acceleration, and I tune jumps, boss fights, dashes and runs.")
    reply = await explain(
        "concept", {"term": term, "wikipedia_summary": page and wiki.shorten(page["extract"], sentences=4, limit=900)},
        wiki.shorten(page["extract"]) if page else None)
    if page:
        return f"{reply}\n\nSource: Wikipedia, {page['title']} ({page['url']})"
    return reply or f"I couldn’t find a reliable reference for “{term}”. Try rephrasing it, or carry on with the tuning."


async def answer_side_question(dispatcher, tracker, hint, needs_mark=False):
    """Answer a question without advancing the flow; True when the message was one."""
    question = raw(tracker)
    if not is_question(question, needs_mark=needs_mark):
        return False
    dispatcher.utter_message(text=await concept_reply(question) or await explain(
        "explanation", {**context(tracker), "question": question, "current_step": hint}, hint))
    return True


# Requests that have nothing to do with tuning, and sign-offs: answered kindly without losing the step.
OFF_TOPIC = re.compile(
    r"\b(?:write|draft|compose|do|finish|solve)\b.{0,30}\b(?:essay|homework|assignment|poem|story|song|letter|email|code|report|paper|resume|cv)\b"
    r"|\b(?:my|an?)\s+(?:essay|homework|assignment)\b", re.I)
CLOSING = re.compile(r"^\s*(?:ok(?:ay)?[,. ]+)?(?:thanks?(?:\s+you)?|thx|ty|bye|goodbye|that'?s\s+(?:all|it)(?:\s+i\s+needed)?|i'?m\s+done)\b[^?]*$", re.I)
# "menu", "quit", "go back", "start over": leave whatever is running and return to the base menu.
MENU = re.compile(
    r"^\s*(?:please\s+)?(?:go\s+)?(?:back\s+to\s+(?:the\s+)?(?:main\s+)?menu|(?:main\s+)?menu|home|quit|exit|cancel|stop|"
    r"start\s+over|restart|(?:i\s+)?(?:want|need)\s+to\s+(?:quit|stop))\s*[.!]*\s*$", re.I)
BACK = re.compile(
    r"^\s*(?:please\s+|can\s+(?:i|we)\s+|let'?s\s+|i\s+(?:want|need)\s+to\s+)?(?:go\s+)?(?:back(?:\s+(?:a|one)\s+step)?|"
    r"previous(?:\s+step)?|undo(?:\s+that)?|redo(?:\s+that)?|step\s+back|one\s+step\s+back|oops|wait,?\s+go\s+back)\s*[.!?]*\s*$", re.I)
# The step each 'back' returns to (the flow step name) and the slots to forget so that step asks again.
BACK_TO = {
    "symptom": ("mechanic", ("mechanic", "mechanic_known", "symptom", "symptom_known")),
    "settings": ("symptom", ("symptom", "symptom_known", "settings", "current_metrics")),
    "target": ("settings", ("settings", "current_metrics", "target_value")),
    "constraints": ("target", ("target_value",)),
    "choice": ("target", ("target_value", "options", "needs_choice", "proposed_metrics")),
    "confirm": ("target", ("target_value", "options", "needs_choice", "proposed_metrics", "decision")),
    "observation": ("confirmation", ("decision", "observed")),
    "feedback": ("observation", ("observed", "verification")),
}
ASK_BEST = re.compile(r"\b(?:which|what)\b.{0,40}\b(?:best|better|recommend\w*)\b|\bwhat\s+would\s+you\b|\bshould\s+i\b", re.I)
EXAMPLES = {
    "jump": {"symptom": "too floaty", "settings": "420, 1, 600", "target": "0.3", "observation": "0.31, 88"},
    "combat": {"symptom": "the boss dies too fast", "settings": "2000, 25, 4", "target": "45", "observation": "43"},
    "dash": {"symptom": "too short", "settings": "1200, 0.25, 1.5", "target": "450", "observation": "445"},
    "run": {"symptom": "sluggish", "settings": "600, 2048, 2048", "target": "0.3", "observation": "0.32"},
}
GENERIC_EXAMPLES = {"mechanic": "tune my jump", "constraints": "no", "choice": "1", "confirm": "yes", "feedback": "skip"}
_FAILS: dict[tuple[str, str], int] = {}
# Free-text steps only switch mechanics on an explicit verb, so feedback that mentions a boss is still feedback.
SWITCH = re.compile(r"\b(actually|instead|switch|change|tune|balance|let'?s|want to)\b", re.I)


def navigation(text, current, *, free_text=False, allow_switch=True):
    """'menu', another mechanic's key, or None when the message is an ordinary answer to the current step."""
    if MENU.match(text):
        return "menu"
    if BACK.match(text):
        return "back"
    if not allow_switch or is_question(text, needs_mark=free_text):
        return None
    found = mechanics.route(text)
    if found and found != current and not re.search(r"\d", text) and (not free_text or SWITCH.search(text)):
        return found
    return None


def session_text(tracker, limit=8):
    """What the developer has said since this tuning session began, the opening message included."""
    events = list(getattr(tracker, "events", None) or [])
    start = 0
    for i, event in enumerate(events):
        if event.get("event") == "action" and event.get("name") in ("action_start_test", "action_navigate"):
            start = i
    opening_at = next((i for i in range(start, -1, -1) if events[i].get("event") == "user"), start) if events else 0
    texts = [e.get("text") or "" for e in events[opening_at:] if e.get("event") == "user"]
    return " . ".join(t for t in texts[-limit:] if t)


async def resolve_navigation(text, current, *, free_text=False, allow_switch=True):
    """navigation(), plus a model check when a message names two mechanics and the keywords cannot tell which one wins."""
    target = navigation(text, current, free_text=free_text, allow_switch=allow_switch)
    if target or not allow_switch or is_question(text, needs_mark=free_text) or re.search(r"\d", text):
        return target
    if len(mechanics.hits(text)) >= 2 and (not free_text or SWITCH.search(text)):
        found = await extract.intended_mechanic(text)
        if found and found != current:
            return found
    return None


def opening(text):
    """(mechanic, symptom) read from an opening message: 'my boss dies too fast' gives both at once."""
    key = mechanics.route(text)
    return key, (mechanics.get(key).parse_symptom(text) if key else None)


def noted(key, symptom):
    """A short acknowledgement when the opening message already said what feels wrong."""
    if not symptom:
        return ""
    return pick(" Noted: {}.", " Got it, {}.", " I'll take it as {}.").format(mechanics.get(key).symptom_labels[symptom])


def suggest_target(mech, tracker):
    """A target that `target_problem` is guaranteed to accept (about a fifth past the current value), or None."""
    try:
        current = tracker.get_slot("current_metrics")[mech.target_metric]
        way, _ = mech.directions[tracker.get_slot("symptom")]
    except (KeyError, TypeError):
        return None
    low, high = mech.target_range
    for factor in ((0.8, 0.9, 0.7) if way == "below" else (1.25, 1.1, 1.5)):
        value = float(f"{current * factor:.2g}")
        if low <= value <= high and ((way == "below" and value < current) or (way == "above" and value > current)):
            return value
    return None


def target_problem(mech, tracker, value):
    """Why `value` is not an acceptable target here, or None."""
    current = tracker.get_slot("current_metrics")[mech.target_metric]
    way, message = mech.directions[tracker.get_slot("symptom")]
    if (way == "below" and value >= current) or (way == "above" and value <= current):
        hint = suggest_target(mech, tracker)
        return message.format(current=mech.fmt_target(current)) + (f" For example, try {hint:g}." if hint is not None else "")
    if not mech.target_range[0] <= value <= mech.target_range[1]:
        return mech.target_range_error
    return None


def settings_problem(mech, text):
    """What was wrong with a settings reply, in terms of what was actually understood."""
    numbers = coach.numbers(text)
    if not numbers:
        return "I couldn't find any numbers in that."
    if len(numbers) != len(mech.settings):
        shown = ", ".join(f"{n:g}" for n in numbers)
        return f"I found {len(numbers)} number{'' if len(numbers) == 1 else 's'} ({shown}) but I need {len(mech.settings)}."
    bad = [f"{f.label} can't be {v:g}" for f, v in zip(mech.settings, numbers) if not 0 < v <= f.high]
    if bad:
        return "Those numbers are almost right, but " + " and ".join(bad) + " (it has to be above zero and realistic)."
    return "I couldn't tell which number is which."


def settings_fix(mech, settings, text):
    """The settings with any labelled corrections applied ('actually damage is 30'), or None when it names none."""
    updates = {}
    for field in mech.settings:
        match = field.pattern and re.search(r"(?<![a-z])" + field.pattern + mechanics._VALUE, text, re.I)
        if match:
            value = float(match.group(1))
            if not 0 < value <= field.high:
                return None
            updates[field.key] = value
    return {**(settings or {}), **updates} if updates else None


class Collect:
    """A collect-step handler: answer side questions, otherwise parse the reply via `parse`.

    A plain mixin rather than an Action subclass, because the action server registers every
    Action subclass it finds and a nameless base class would break registration.
    """
    step = ""                # key into the mechanic's hints
    free_text = False       # True: only a "?" marks a side question
    allow_switch = True     # False where the mechanic is being chosen anyway

    def hint_for(self, tracker):
        return mechanic_of(tracker).hints.get(self.step, "Answer the question above, or ask what a term means.")

    def example(self, tracker):
        """A reply that this step is guaranteed to accept (used when the developer keeps getting stuck)."""
        return EXAMPLES.get(tracker.get_slot("mechanic") or "", {}).get(self.step) or GENERIC_EXAMPLES.get(self.step, "menu")

    async def run(self, dispatcher, tracker, domain):
        target = await resolve_navigation(raw(tracker), tracker.get_slot("mechanic"), free_text=self.free_text,
                                          allow_switch=self.allow_switch)
        if target == "back":
            return self.go_back(dispatcher)
        if target:
            return [SlotSet("input_valid", False), SlotSet("nav", target)]
        if ABOUT.match(raw(tracker)):
            dispatcher.utter_message(text=INTRO)
            return invalid()
        if OFF_TOPIC.search(raw(tracker)):
            dispatcher.utter_message(text=pick(
                "That one's outside my quest list, sorry! I only tune game mechanics and explain game terms, so let's get back to yours.",
                "Ha, I can't help with that one. Game mechanics are my thing, so let's finish yours."))
            return invalid()
        if CLOSING.match(raw(tracker)) and not re.search(r"\d", raw(tracker)):
            dispatcher.utter_message(text=pick(
                "Anytime! Your progress is safe. Answer the question below to keep going, or say 'menu' to stop here.",
                "Happy to help! We can pick up right where we left off, or say 'menu' to stop here."))
            return invalid()
        if await answer_side_question(dispatcher, tracker, self.hint_for(tracker), self.free_text):
            return [*invalid(), SlotSet("full_menu", False)]
        result = await self.parse(dispatcher, tracker, raw(tracker))
        key = (getattr(tracker, "sender_id", "") or "", self.step)
        if any(e.get("name") == "input_valid" and e.get("value") is False for e in result):
            _FAILS[key] = _FAILS.get(key, 0) + 1
            if _FAILS[key] >= 2:
                dispatcher.utter_message(text=self.stuck_text(tracker))
        else:
            for stale in [k for k in _FAILS if k[0] == key[0]]:
                del _FAILS[stale]
        return result

    def stuck_text(self, tracker):
        way_back = "say 'back' to redo the previous step, or " if self.step in BACK_TO else ""
        return pick(
            f"Still stuck? That's on me, not you. Copy this and it will work: {self.example(tracker)}. Or {way_back}say 'menu' to start over.",
            f"Let's get you moving again. Send exactly this: {self.example(tracker)}. You can also {way_back}say 'menu' to start over.")

    def go_back(self, dispatcher):
        if self.step not in BACK_TO:
            dispatcher.utter_message(text="You're already at the starting line, so there's nothing to go back to. Pick a quest (jump, boss fight, dash or run), or ask what a term means.")
            return invalid()
        return [SlotSet("input_valid", False), SlotSet("nav", "back"), SlotSet("resume_at", self.step)]


class SessionStart(Action):
    """Greets as soon as a chat opens (Rasa runs this when a session begins), before the user says anything."""
    def name(self): return "action_session_start"
    def run(self, dispatcher, tracker, domain):
        dispatcher.utter_message(text=GREETING)
        return [SessionStarted(), ActionExecuted("action_listen")]


class Start(Action):
    """Begins a session and routes the opening message to a mechanic when it names exactly one."""
    def name(self): return "action_start_test"
    def run(self, dispatcher, tracker, domain):
        message = tracker.latest_message or {}
        found, symptom = opening(message.get("text") or "")
        if found:
            text = mechanics.get(found).start_text + noted(found, symptom)
        elif (message.get("intent") or {}).get("name") == "greet":
            text = GREETING
        else:
            text = "Quest time! Which mechanic should we tune: a jump, a boss fight, a dash or a run?"
        dispatcher.utter_message(text=text)
        return [*[SlotSet(key, None) for key in STATE], SlotSet("workflow_active", True),
                SlotSet("mechanic", found), SlotSet("mechanic_known", bool(found)), SlotSet("symptom", symptom),
                SlotSet("symptom_known", bool(symptom))]


class Navigate(Action):
    """Leaves the current step for the base menu ('menu') or straight into another mechanic."""
    def name(self): return "action_navigate"
    def run(self, dispatcher, tracker, domain):
        target = tracker.get_slot("nav")
        if target == "back":
            origin = tracker.get_slot("resume_at")           # the step 'back' was said at
            forget = BACK_TO.get(origin, ("", ()))[1]
            dispatcher.utter_message(text=pick("Okay, one step back. Nothing else changes.", "Rewinding one step, no harm done."))
            return [SlotSet("nav", None), SlotSet("input_valid", False), *[SlotSet(key, None) for key in forget],
                    *([SlotSet("mechanic_known", False)] if origin == "symptom" else [])]
        known = target in mechanics.MECHANICS
        symptom = mechanics.get(target).parse_symptom(raw(tracker)) if known else None
        dispatcher.utter_message(text=(mechanics.get(target).start_text + noted(target, symptom)) if known else
                                 pick("Okay, back to the menu. Nothing was changed.", "Back at the menu, and nothing was changed."))
        return [*[SlotSet(key, None) for key in STATE], SlotSet("workflow_active", True), SlotSet("resume_at", None),
                SlotSet("mechanic", target if known else None), SlotSet("mechanic_known", known), SlotSet("symptom", symptom), SlotSet("symptom_known", bool(symptom)),
                SlotSet("full_menu", target == "menu")]


class PickMechanic(Collect, Action):
    step = "mechanic"
    allow_switch = False
    def name(self): return "action_pick_mechanic"
    def hint_for(self, tracker): return CHOOSE_AGAIN
    async def parse(self, dispatcher, tracker, text):
        found = await extract.mechanic(text)
        if found is None:
            dispatcher.utter_message(text=CHOOSE_AGAIN)
            return invalid()
        symptom = mechanics.get(found).parse_symptom(text)
        dispatcher.utter_message(text=mechanics.get(found).start_text + noted(found, symptom))
        return valid(mechanic=found, mechanic_known=True, symptom=symptom, symptom_known=bool(symptom))


class Symptom(Collect, Action):
    step = "symptom"
    def name(self): return "action_record_symptom"
    async def parse(self, dispatcher, tracker, text):
        mech = mechanic_of(tracker)
        found = await extract.symptom(text, mech)
        if found:
            return valid(symptom=found)
        dispatcher.utter_message(text=f"{mech.symptom_retry} For example: '{EXAMPLES[mech.key]['symptom']}'.")
        return invalid()


class Settings(Collect, Action):
    step = "settings"
    def name(self): return "action_record_settings"
    async def parse(self, dispatcher, tracker, text):
        mech = mechanic_of(tracker)
        parsed = await extract.settings(text, mech)
        if parsed is None:
            dispatcher.utter_message(text=settings_problem(mech, text) + " " + mech.settings_error)
            return invalid()
        return valid(settings=mech.settings_dict(parsed))


class CurrentArc(Action):
    """Calculates where the mechanic stands now (named for the first mechanic; it serves all of them)."""
    def name(self): return "action_calculate_current_arc"
    def run(self, dispatcher, tracker, domain):
        mech, settings = mechanic_of(tracker), tracker.get_slot("settings")
        metrics = mech.current(settings)
        text = mech.describe_current(settings, metrics, tracker.get_slot("symptom"))
        if tracker.get_slot("fix") == "settings":      # a corrected value keeps the target, so there is nothing to pick
            text = re.sub(r"\s*Pick a target.*$", " I'll keep your target.", text)
        dispatcher.utter_message(text=text)
        return [SlotSet("current_metrics", metrics), SlotSet("fix", None if tracker.get_slot("fix") != "settings" else "settings")]


class TargetTime(Collect, Action):
    step = "target"
    def name(self): return "action_record_target_time"
    def example(self, tracker):
        hint = suggest_target(mechanic_of(tracker), tracker)
        return f"{hint:g}" if hint is not None else super().example(tracker)

    async def parse(self, dispatcher, tracker, text):
        mech = mechanic_of(tracker)
        fixed = settings_fix(mech, tracker.get_slot("settings"), text)
        if fixed:      # "actually damage is 30": the settings were wrong, not the target
            dispatcher.utter_message(text=pick("Got it, updating those values and recalculating.", "Okay, I'll use those values instead and recalculate."))
            return valid(settings=fixed, fix="early")
        value = await extract.target_time(text, mech)
        if value is None:
            dispatcher.utter_message(text=mech.target_error)
            return invalid()
        problem = target_problem(mech, tracker, value)
        if problem:
            dispatcher.utter_message(text=problem)
            return invalid()
        return valid(target_value=value)


class ReadConstraints(Action):
    """Reads constraints the developer already gave (opening message, symptom) so the question is only asked if needed."""
    def name(self): return "action_read_constraints"
    async def run(self, dispatcher, tracker, domain):
        mech, text = mechanic_of(tracker), session_text(tracker)
        before = tracker.get_slot("constraints")       # None until this session has settled its constraints
        found = options.read_constraints(text, mech.key)
        if not found and before is None and options.HINT.search(text):
            found = await extract.constraints(text, mech)
        merged = options.merge(before, found)
        return [SlotSet("constraints", merged), SlotSet("constraints_known", bool(merged) or before is not None)]


class RecordConstraints(Collect, Action):
    step = "constraints"
    free_text = True
    def name(self): return "action_record_constraints"
    def hint_for(self, tracker):
        return "Tell me anything the new values must keep working or leave unchanged, or say no if there is nothing."
    async def parse(self, dispatcher, tracker, text):
        mech = mechanic_of(tracker)
        if options.SKIP.match(text):
            dispatcher.utter_message(text=pick("No constraints, so I'll show you the options.", "Fine, then nothing is off the table."))
            return valid(constraints={})
        found = options.read_constraints(text, mech.key)
        if not found and (re.search(r"\d", text) or options.HINT.search(text)):
            found = await extract.constraints(text, mech)
        if not found and re.search(r"\d", text):
            dispatcher.utter_message(text="I see a number, but I can't tell what it limits. Add a word, like 'must clear a 400 gap', or just say no.")
            return invalid()
        if found:
            dispatcher.utter_message(text=pick("Got it, I'll respect that.", "Understood, that stays in the calculation."))
        return valid(constraints=found)


class ProposeArc(Action):
    def name(self): return "action_propose_arc"
    async def run(self, dispatcher, tracker, domain):
        mech, settings, old = mechanic_of(tracker), tracker.get_slot("settings"), tracker.get_slot("current_metrics")
        target = tracker.get_slot("target_value")
        plan = options.build(mech.key, settings, old, target, tracker.get_slot("constraints"), mech.settings)
        if plan["mode"] != "single":
            dispatcher.utter_message(text=options.menu(plan, settings, mech.settings, mech.fmt_target(target), mech.key))
            return [SlotSet("proposed_metrics", None), SlotSet("options", plan["options"]),
                    SlotSet("needs_choice", True), SlotSet("fix", None)]
        chosen = plan["options"][0]
        text = options.describe(chosen, settings, mech.settings, lead=pick("Set", "Try setting", "Here is the change:"))
        if plan["why"]:
            text += f" That respects what you asked: {plan['why']}."
        if plan["others"]:
            text += " Other ways exist (" + "; ".join(o.lower() for o in plan["others"]) + "); say so if you want one of them."
        dispatcher.utter_message(text=text)
        dispatcher.utter_message(text=await explain("tradeoff", {
            **context(tracker), "calculated_proposal": chosen["metrics"],
            "constraint": "explain the tradeoff of the calculated change without changing values",
        }, mech.tradeoff_fallback))
        return [SlotSet("proposed_metrics", chosen["metrics"]), SlotSet("options", None),
                SlotSet("needs_choice", False), SlotSet("fix", None)]


class ChooseOption(Collect, Action):
    step = "choice"
    free_text = True
    def name(self): return "action_choose_option"
    def hint_for(self, tracker):
        return "Pick one of the numbered options, say 'you pick', or give a different target."
    async def parse(self, dispatcher, tracker, text):
        mech, settings = mechanic_of(tracker), tracker.get_slot("settings")
        opts = tracker.get_slot("options") or []
        added = options.read_constraints(text, mech.key)
        before = tracker.get_slot("constraints") or {}
        merged = options.merge(before, added)
        if added and merged != before:      # "keep the reach", "don't touch gravity": a constraint, so recalculate with it
            trial = options.build(mech.key, settings, tracker.get_slot("current_metrics"), tracker.get_slot("target_value"),
                                  merged, mech.settings)
            if trial["mode"] == "conflict" and opts and not any(o["breaks"] for o in opts):
                # The new constraint would clash with what is already required: say so once instead of looping on a conflict menu.
                dispatcher.utter_message(text=(
                    f"Keeping that would clash with what you already told me ({options._why(before)}). "
                    f"All {len(opts)} options above already respect it, so the real difference is what else they change. "
                    f"Say a number from 1 to {len(opts)}, or 'you pick'."))
                return invalid()
            dispatcher.utter_message(text=pick("Got it, recalculating with that.", "Okay, adding that constraint and recalculating."))
            return valid(constraints=merged, fix="target")
        if ASK_BEST.search(text) and opts:
            dispatcher.utter_message(text=(
                f"Depends on what you'd rather keep. Option 1 changes the fewest settings, so it is the least to redo in your game; "
                f"the notes on each option say what it gives up. "
                f"Your call: say a number from 1 to {len(opts)}, or 'you pick' and I'll take option 1."))
            return invalid()
        index = options.pick_option(text, opts)
        if index is None:
            numbers = coach.numbers(text)
            if len(numbers) == 1 and coach.parse_decision(text) is None:
                problem = target_problem(mech, tracker, numbers[0])
                if problem:
                    dispatcher.utter_message(text=problem)
                    return invalid()
                dispatcher.utter_message(text=pick("Sure, recalculating for that target.", "No problem, new target, new options."))
                return valid(target_value=numbers[0], fix="target")
            if opts:
                key = await extract._choice("option_choice", "option", tuple(o["key"] for o in opts),
                                            "Which numbered option does the developer choose? " +
                                            " ".join(f"{o['key']}: {o['label']}." for o in opts), text)
                index = next((i for i, o in enumerate(opts) if o["key"] == key), None)
        if index is None:
            dispatcher.utter_message(text=f"Say a number from 1 to {len(opts)}, a name like 'keep the reach', or 'you pick'.")
            return invalid()
        chosen = opts[index]
        lead = "I'd go with this one, it changes the fewest settings." if re.search(r"pick|choose|recommend|call|best|any|default", text, re.I) and index == 0 else "Good choice."
        dispatcher.utter_message(text=f"{lead} " + options.describe(chosen, settings, mech.settings))
        dispatcher.utter_message(text=await explain("tradeoff", {
            **context(tracker), "calculated_proposal": chosen["metrics"],
            "constraint": "explain the tradeoff of the calculated change without changing values",
        }, mech.tradeoff_fallback))
        return valid(proposed_metrics=chosen["metrics"], needs_choice=False, fix=None)


class Confirm(Collect, Action):
    step = "confirm"
    def name(self): return "action_confirm_applied"
    async def parse(self, dispatcher, tracker, text):
        mech = mechanic_of(tracker)
        fixed = settings_fix(mech, tracker.get_slot("settings"), text)
        if fixed:
            dispatcher.utter_message(text=pick("Got it, updating those values and recalculating.", "Okay, I'll use those values instead and recalculate."))
            return valid(settings=fixed, fix="settings")
        added = options.read_constraints(text, mech.key) if coach.parse_decision(text) is None else {}
        if added:      # "actually keep the reach": the answer changes, so recompute with the new constraint
            dispatcher.utter_message(text=pick("Got it, recalculating with that constraint.", "Okay, adding that constraint and recalculating."))
            return valid(constraints=options.merge(tracker.get_slot("constraints"), added), fix="target")
        numbers = coach.numbers(text)
        if len(numbers) == 1 and (CORRECTION.search(text) or coach.parse_decision(text) is None):
            problem = target_problem(mech, tracker, numbers[0])      # a new target, stated plainly or as a correction
            if problem:
                dispatcher.utter_message(text=problem)
                return invalid()
            dispatcher.utter_message(text=pick("Sure, switching the target and recalculating.", "No problem, recalculating for that target."))
            return valid(target_value=numbers[0], fix="target")
        answer = await extract.decision(text)
        if answer == "declined":
            dispatcher.utter_message(text=pick(
                "No problem, nothing has changed. Give me a different target, or say 'menu' to stop.",
                "Okay, we'll leave those values alone. Pick another target, or say 'menu' to stop."))
        elif answer is None:
            dispatcher.utter_message(text="I didn't catch that. Say 'yes' once the new values are in your game, 'no' to keep the old ones, or give me a different target number.")
            return invalid()
        return valid(decision=answer)


class Observation(Collect, Action):
    step = "observation"
    def name(self): return "action_record_observation"
    async def parse(self, dispatcher, tracker, text):
        mech = mechanic_of(tracker)
        parsed = await extract.observation(text, mech)
        if parsed is None:
            dispatcher.utter_message(text=mech.observed_error)
            return invalid()
        return valid(observed=mech.observed_dict(parsed))


class Verify(Action):
    def name(self): return "action_verify_arc"
    def run(self, dispatcher, tracker, domain):
        result = mechanic_of(tracker).verify(tracker.get_slot("proposed_metrics"), tracker.get_slot("observed"))
        dispatcher.utter_message(text=f"{pick('Verification:', 'Checking your measurement:', 'Result:')} {result['summary']}. {result['advice']}")
        return [SlotSet("verification", result)]


class Feedback(Collect, Action):
    step = "feedback"
    hint = "Describe how it feels and whether it still works in play, or say skip."
    free_text = True
    def hint_for(self, tracker): return self.hint
    def name(self): return "action_record_feedback"
    async def parse(self, dispatcher, tracker, text):
        if not text or len(text) > 1000:
            dispatcher.utter_message(text="That's a lot! Keep it under 1000 characters, or say 'skip'.")
            return invalid()
        feedback = None if text.lower() == "skip" else text
        if feedback:
            dispatcher.utter_message(text=await explain("qualitative_result", {
                **context(tracker), "developer_feedback": feedback,
                "instruction": "interpret against the calculated change and verification; suggest one next test",
            }, "Confirm the measurement, then test it in representative situations because real play adds effects the calculation leaves out."))
        return valid(feedback=feedback)


class Report(Action):
    def name(self): return "action_report"
    def run(self, dispatcher, tracker, domain):
        dispatcher.utter_message(text=mechanic_of(tracker).report(
            tracker.get_slot("settings"), tracker.get_slot("current_metrics"), tracker.get_slot("proposed_metrics"),
            tracker.get_slot("observed"), tracker.get_slot("verification"), tracker.get_slot("feedback")))
        return []


class SaveProfile(Action):
    """Keeps the finished session as a profile; never raises, and says so when it could not save."""
    def name(self): return "action_save_profile"
    def run(self, dispatcher, tracker, domain):
        mech = mechanic_of(tracker)
        settings, old, new = tracker.get_slot("settings"), tracker.get_slot("current_metrics"), tracker.get_slot("proposed_metrics")
        observed, check = tracker.get_slot("observed"), tracker.get_slot("verification")
        try:
            summary = mech.profile_line(settings, old, new, observed, check)
            saved = profiles.save(mech.key, settings, new, observed, check["diagnosis"], tracker.get_slot("feedback"), summary)
        except (KeyError, TypeError):
            saved = None
        if saved is None:
            dispatcher.utter_message(text="I couldn't save this one to your history (a glitch on my side), but the report above is complete.")
        else:
            dispatcher.utter_message(text=f"Saved as profile #{saved}. Ask 'what have I tuned?' any time to see your history.")
        return [SlotSet("profile_id", float(saved) if saved is not None else None)]


class ShowProfiles(Action):
    def name(self): return "action_show_profiles"
    def run(self, dispatcher, tracker, domain):
        rows = profiles.recent(5)
        if not rows:
            dispatcher.utter_message(text="Your history is empty so far. Finish a quest and I'll save it here for you.")
            return []
        lines = [f"#{r['id']} ({r['date']}) {mechanics.get(r['mechanic']).title}: {r['summary']}" for r in rows]
        dispatcher.utter_message(text="Your latest quests:\n" + "\n".join(lines) + "\n\n" + OUTSIDE_HINT)
        return []


class NextSteps(Action):
    """After a definition, say what to do next unless the last message already did."""
    def name(self): return "action_next_steps"
    def run(self, dispatcher, tracker, domain):
        last = next((e.get("text") or "" for e in reversed(tracker.events) if e.get("event") == "bot"), "")
        if "Say 'tune my jump'" not in last:
            dispatcher.utter_message(text=pick(
                "Want to put that to work? " + OUTSIDE_HINT, "Happy to apply that to your game. " + OUTSIDE_HINT))
        return []


class Answer(Action):
    """A question asked while no tuning session is running."""
    def name(self): return "action_answer_question"
    async def run(self, dispatcher, tracker, domain):
        question = ((tracker.latest_message or {}).get("text") or "").strip()
        reply = INTRO if ABOUT.match(question) else await concept_reply(question)
        if reply is None and (found := mechanics.route(question)):
            reply = f"That sounds like the {mechanics.get(found).title}."
        if reply is None and not is_question(question):
            reply = OUTSIDE_FALLBACK
        if reply is None:
            reply = await explain("explanation", {**context(tracker), "question": question,
                                                  "current_step": "No tuning session is running yet."}, OUTSIDE_FALLBACK)
        dispatcher.utter_message(text=f"{reply}\n\n{OUTSIDE_HINT}" if OUTSIDE_HINT not in reply else reply)
        return []


class Finish(Action):
    def name(self): return "action_finish"
    def run(self, dispatcher, tracker, domain):
        return [SlotSet("workflow_active", False)]
