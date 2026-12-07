# Mechanic coach (Tempo)

**Persona:** Tempo, a *playful game-guide* for people who have never opened a game engine. One voice everywhere (fixed
messages, the OpenAI system prompt, error texts): plain words, a little game flavour (at most one metaphor per reply),
every term explained the first time it appears, never mocking. It always says it is a bot, works from calculations and a
small glossary in `docs/`, and says so when something is outside that instead of guessing.
**Never stuck:** every question says what to type and shows an example; a wrong answer names what was wrong ("I found 2
numbers but I need 3"); after a second miss Tempo shows an exact reply to copy; `back` undoes one step; `menu` restarts.

**Mechanics (one data-driven flow, `tune_mechanic`):** jump arc, boss time to kill, dash distance, run acceleration. Say "menu" at any
point to return to the menu; name another mechanic to switch. "Actually damage is 50" corrects settings mid-flow, a plain
new number at the confirmation changes the target, and "no" at the confirmation loops back to choose another target.
**Constraints and options:** after the target, Tempo reads what must stay put from what you already said ("the height is
right", "I still need to clear a 400 gap", "players only land about 70% of hits") and only asks "anything that has to stay
as it is?" if it found nothing. One clear constraint gives one answer with the reason; none gives 2-3 numbered options
that trade different things (keep height vs keep height and reach vs change only gravity); impossible constraints are
explained instead of ignored. The maths is code (`actions/options.py`); OpenAI only reads vague constraints and words the tradeoff.
Finished sessions are saved to a local SQLite history (`data/profiles.db`, ask "what have I tuned?").

**Run:** `uv run mechanic-coach` (trains, then `rasa run --inspect` so the REST channel for simulations exists).
**Test:** `uv run rasa test e2e tests --coverage-report`; unit tests: `uv run python -m unittest discover -s tests -p 'test_[almLv]*.py'`.


A Rasa Pro and OpenAI chatbot that helps tune game mechanics (Unreal terms by default).
One generic, data-driven tuning flow (`tune_mechanic`) runs every mechanic in the registry
(`actions/mechanics.py`); the opening message picks the mechanic ("tune my jump", "balance my
boss fight"), and the bot asks when it is unclear.

| Mechanic | Problem | You enter | You choose | The bot keeps / solves | You measure |
| --- | --- | --- | --- | --- | --- |
| Jump arc | too floaty or too sharp, height is right | Jump Z Velocity, Gravity Scale, horizontal speed | time to apex | keeps height; solves Jump Z and gravity | apex time, apex height |
| Boss time to kill | boss dies too fast or fight drags | boss health, damage per hit, hits per second | time to kill | keeps your DPS; solves boss health (and shows the damage alternative) | time to kill |
| Dash distance | dash is too short or too long | dash speed, duration, cooldown | distance | options: change speed, duration or both | distance |
| Run acceleration | sluggish to get going, or too abrupt | top speed, acceleration, braking | time to top speed | options: change acceleration, top speed or both | time to top speed |

Adding a mechanic means adding one `Mechanic` entry (its settings, symptoms, maths, wording) to the
registry: the flow, slots and actions do not change.

For a jump, the bot reads the current `Jump Z Velocity`, `Gravity Scale`, and horizontal
speed, calculates the current arc, then derives new Jump Z and gravity values
for a chosen time to apex while preserving the original height. It also exposes
the resulting airtime and horizontal-reach tradeoff. After the user measures the
changed jump, it diagnoses mismatches between predicted and observed behavior.

For a boss, DPS = damage x hits per second and time to kill = boss health / DPS. Given a target time to kill it
keeps your DPS and sets boss health = target x DPS (2000 HP at 100 DPS is 20 s; a 45 s target needs 4500 HP).
A real run within 10% of the target is treated as verified; slower points at misses, dodge downtime,
invulnerability or healing, faster at crits, buffs or damage over time.

Replies can be messy: `speed 600, jump z 420, gravity 1`, `310 ms, 88`, "yes applied", or
"my jump z is 420 and gravity is default, I run at 600". Ask about a general term at any step
("what is coyote time?") and the bot looks it up on Wikipedia, answers briefly and shows the source.

## Run

```sh
cd ~/Documents/CS378A/mechanic-coach
uv run mechanic-coach
```

This trains the current project, then opens it in Rasa Inspector in your browser (served
on `127.0.0.1` only). After training, skip the retrain with:

```sh
uv run mechanic-coach --skip-train
```

Inspector uses Rasa's default port 5005; pass `--port 5008` if it is taken. `Ctrl-C` stops
the server. `--offline` runs with built-in wording only (no OpenAI, no Wikipedia).

## Menu and switching

At any step, say `back` (or `undo`, `go back`) to redo just the previous step; nothing else changes. Say `menu` (also `quit`, `start over`) to drop the current session and return to the base menu,
or name the other mechanic (`actually tune my jump`) to switch straight into it. Nothing is carried over between
mechanics. Questions (`what is dps?`) never leave the step.

## Tests

```sh
uv run python -m unittest discover -s tests -p "test_[almLv]*.py"   # offline unit tests, no Rasa needed
uv run rasa test e2e tests/e2e_test_cases.yml                       # Rasa end-to-end (needs a trained model)
uv run rasa test e2e tests/e2e_test_cases.yml --coverage-report     # adds a flow-step coverage report
uv run rasa test e2e tests/e2e_knowledge_test_cases.yml             # LLM-judged glossary answers (OpenAI)
```

See `TESTING.md` for the full test plan (automated suites, simulations, and the manual checklist for peer testers).

## Happy-path demo (jump)

Enter these messages one at a time:

```text
hi
the height is right but it feels too floaty
420, 1, 600
0.30
why change both values?
yes
0.31, 88
it feels snappier but my longest gap no longer works
```

For the boss mechanic: `balance my boss fight`, `the boss melts`, `2000, 25, 4`, `45`, `yes`, `43`.

Side questions never lose your place. Try these at any step, then answer the pending question:

```text
what is coyote time?
why change both values?
```

The useful result appears before the user applies anything:

- Current predicted arc: 90 uu high, 0.429 seconds to apex, 0.857 seconds total airtime.
- Current simple airtime reach at speed 600: 514.3 uu.
- Calculated settings for a 0.30-second apex while preserving 90 uu height:
  `Jump Z Velocity = 600.0`, `Gravity Scale = 2.041`.
- New predicted airtime: 0.600 seconds.
- New predicted simple airtime reach: 360 uu, a 30% reduction.

The values come from the constant-gravity relationships:

```text
height = velocity² / (2 × gravity)
time to apex = velocity / gravity
gravity = 2 × height / target_time²
velocity = 2 × height / target_time
```

The user then measures the result. If the time and height are both within 10%,
the bot treats the physics estimate as verified. A timing-only mismatch points
toward effective/custom gravity. A height-only mismatch points toward variable
jump input, Jump Z assignment, or extra vertical forces. If both miss, it first
checks whether the settings reached the active character.

## Knowledge lookup order

"What is X?" questions are answered from the cheapest, most trustworthy source first:

1. **Curated glossary** (`docs/*.txt`, one file per term). With no session running, Rasa's
   `EnterpriseSearchPolicy` retrieves from a FAISS index of these files (OpenAI embeddings, built at
   training time; models configured under `model_groups` in `endpoints.yml`) and phrases the answer.
   During a session, the actions match the same files by exact term or alias with no API call.
2. **Wikipedia**, when the glossary has no relevant answer (`pattern_cannot_handle` in `data/flows.yml`
   continues into `action_answer_question`).
3. **The model's own knowledge**, only for game-dev terms it is confident about; otherwise it says the
   question is outside what the bot covers.

To add a term, create `docs/<term>.txt` with a `# Title` line, an `Also called: a, b` line and a short
definition, then retrain (`uv run mechanic-coach`). Training needs `OPENAI_API_KEY` for the embeddings.

## Responsibility split

- **Rasa:** controls the conversation, validates inputs, preserves the active
  step during questions, and branches on symptoms, decisions, and verification.
- **Local Python:** performs all physics calculations and mismatch diagnosis, and reads
  replies deterministically first (labelled values in any order, bare numbers, `ms`,
  yes/no phrasing).
- **OpenAI:** explains calculated tradeoffs and interprets qualitative feedback against the
  fixed numbers. When a reply is too messy to parse, it also returns structured JSON
  (strict schema) for the value. Python accepts that only if every number appears in the
  user's own text (the model can reformat a value but not invent one) and passes the same
  range checks. It cannot alter settings, math, slots, or branches.
- **Wikipedia REST API:** summaries for general terms ("coyote time", "hitbox"). A search
  fallback is trusted only if the article mentions every significant word of the term. The
  answer always ends with a source link. Terms the bot already explains from your numbers
  (apex, gravity scale, reach...) never go to Wikipedia.

If OpenAI or Wikipedia is unavailable, the same useful calculations and diagnoses remain;
only the conversational wording and lookups degrade. `--offline` (or `MECHANIC_COACH_OFFLINE=1`)
turns both off.

## Credentials

The Rasa license is read from `RASA_LICENSE`. For OpenAI, enter a key privately:

```sh
read -rs 'OPENAI_API_KEY?Paste OpenAI API key: '; echo
export OPENAI_API_KEY
.venv/bin/python tests/test_live_openai.py
```

You can instead copy `.env.example` to `.env`. `.env` is ignored by Git. The
default model is `gpt-4.1-mini`; `OPENAI_MODEL` can override it.

## Tests

```sh
.venv/bin/python -m unittest discover -s tests -p test_logic.py
.venv/bin/python -m unittest discover -s tests -p test_actions.py
.venv/bin/python -m unittest discover -s tests -p test_launcher.py
.venv/bin/rasa train --fixed-model-name mechanic-coach
.venv/bin/python tests/test_conversations.py
```

`test_logic.py` verifies parsing, arc equations, height preservation, all four measurement
diagnoses, OpenAI plumbing and extraction guardrails, and Wikipedia lookups (network mocked).
`test_actions.py` runs every custom action against a Rasa SDK tracker without a model.
`test_launcher.py` checks the train-then-inspect commands without starting anything.
The conversation suite uses the actual trained Rasa model and real custom actions with
network calls disabled. `tests/test_live_openai.py` makes real OpenAI requests to check the
key, explanations and extraction.

## Scope and physical assumptions

This happy path assumes Unreal's default world gravity magnitude of 980 uu/s²,
multiplied by CharacterMovement `Gravity Scale`. It models a full jump under
constant gravity on level takeoff and landing surfaces. The horizontal reach is
`horizontal speed × total airtime`, so it is a comparison estimate rather than
a guarantee of player displacement.

Variable jump height, early button release, air acceleration, braking, root
motion, slopes, collisions, custom gravity, and other vertical forces can change
the observed arc. The verification step exists to detect those differences.
The bot does not edit Unreal settings or measure the game automatically.
