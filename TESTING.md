# Testing Tempo

Four layers, cheapest first. Everything except layer 4 can be run before the presentation without a classmate.

| Layer | What it proves | Needs | Command |
| --- | --- | --- | --- |
| 1. Unit tests | maths, parsing, options, back/stuck logic, voice rules | nothing | see below |
| 2. Rasa e2e tests | flows, slots, routing, utterances in a trained model | trained model | `rasa test e2e` |
| 3. Simulation & Evaluation | an LLM plays a beginner and is judged on goals | model + `OPENAI_API_KEY` | `rasa run --inspect` |
| 4. Human test | a stranger can finish without help | a classmate | checklist below |

## 1. Unit tests (offline, about a second)

```sh
cd ~/Documents/CS378A/mechanic-coach
uv run python -m unittest discover -s tests -p "test_[almLv]*.py"
```

Covers: the four mechanics' maths (jump, boss, dash, run), the constraint reader and option builder, the back command
and stuck escalation, every custom action with a fake tracker, the launcher, and `test_voice.py` (no robotic phrases,
Tempo says it is a bot, every ask has an example and a plain-words gloss, all four mechanics covered in every
conditional utterance). Add a new mechanic and the voice test fails until its wording is complete.

`tests/test_live_openai.py` makes real OpenAI calls (key check, explanations, extraction); run it once before the demo.

## 2. Rasa end-to-end tests

```sh
uv run rasa train --fixed-model-name mechanic-coach
uv run rasa test e2e tests/e2e_test_cases.yml --coverage-report
uv run rasa test e2e tests/e2e_knowledge_test_cases.yml     # LLM-judged glossary answers
```

36 cases in `e2e_test_cases.yml`, every name unique. They cover, per mechanic, a full verified session; plus:

- routing: vague opening, bare mechanic words, symptom in the opening message, mixed mechanics, switching mid-session
- constraints and options: constraint stated up front, options picked by name, impossible constraints, boss uptime
- never stuck: wrong direction target, missing numbers, zero value, unclear symptom, stuck user gets a copy-paste example
- back: at settings, at the target, at the observation
- failure paths: "no" at the confirmation, off-topic question, side question mid-session
- identity: "who are you?" admits to being a bot; "what have I tuned?" lists saved sessions

`tests/e2e_knowledge_test_cases.yml` checks glossary answers are relevant and grounded in `docs/` (threshold 0.40
relevance because correct answers with extra detail score about 0.5 to 0.7).

If a text-matching assertion fails after you reword a message, the wording changed, not the logic: update the regex.

## 3. Simulation & Evaluation (Session 9)

Step-by-step commands and a paste-ready Claude Code prompt are in `EVALUATION.md`.

```sh
uv run rasa run --inspect --model models/mechanic-coach.tar.gz --endpoints endpoints.yml --credentials credentials.yml
# in a second terminal, with Claude Code or the Rasa simulation command from Session 9:
#   run every scenario in eval/scenarios/, at least 3 runs each
```

| Scenario | Plays | Checks |
| --- | --- | --- |
| `run_sluggish_newcomer` | a beginner with no game open | example given, terms explained, no repeated question |
| `stuck_user_gets_unstuck` | keeps answering "I don't know" | exact copyable reply by the third miss, way out offered |
| `back_command_changes_mind` | types "back" and changes the problem | returns one step, nothing else lost |
| `off_topic_and_term_questions_mid_session` | asks a term, then an unrelated favour | answers, declines kindly, returns to the question |
| `boss_options_no_constraints` | no constraints, asks which option is best | 2 to 3 options, honest tradeoff, no deciding for them |
| `jump_constraints_then_options` | 450-unit gap to clear | values respect the gap and say so |
| `full_run_session_beginner` | a beginner finishes a run session | whole session, terms explained, one voice |
| `boss_vague_opener`, `switch_boss_to_jump`, `newcomer_asks_term`, `dash_failure_path_decline_then_recover`, `vague_floor_problem_kb` | earlier scenarios | routing, switching, glossary, recovery, knowledge base |

Run each at least 3 times: LLM simulations vary. A criterion that fails once in three is a wording problem worth
fixing; one that fails every time is a bug. Paste failing transcripts into the next fix session.

## 4. Human test (zero-knowledge peer)

Your own scripted run-through with exact inputs and expected replies is `MANUAL_TEST.md`. The checklist below is for the classmate.

Give the tester only: the URL or terminal, and "Try to tune something about a game character. Say aloud whenever you
are unsure what to type." Do not explain anything. Watch, do not help, and tick:

**First 30 seconds**
- [ ] Tester understood what the bot is and that it is a bot, without being told
- [ ] Tester knew what to type first (jump, boss fight, dash or run)

**Every question**
- [ ] Tester understood what was being asked and what an answer looks like
- [ ] A wrong answer produced a clear message naming the problem, not the same question again
- [ ] After two misses the bot showed an exact reply the tester could copy
- [ ] The tester found "back" or "menu" without prompting (or the bot told them)

**Terms**
- [ ] Every unfamiliar word (acceleration, uu, cooldown, DPS) was explained where it first appeared
- [ ] Asking "what is X?" mid-session got a short answer and returned to the same question

**Voice**
- [ ] Sounded like one friendly character throughout (fixed messages and AI-written ones)
- [ ] Never mocking, never robotic ("invalid input"), never too long to read at a glance

**Outcome**
- [ ] Tester reached a recommended change and could explain in their own words what it does
- [ ] Tester said what they would change; write it down verbatim

Do two sessions: one tester who knows nothing, one who knows a little game development. Compare where each
hesitated. Hesitation, not complaints, is the signal.

## Before the presentation

1. Retrain (`uv run mechanic-coach`), then run layers 1 to 3 once more on the final code.
2. Do one dry run of the exact demo order out loud, on the machine and network you will present from.
3. Pre-decide the demo path (suggested: boss fight with options, then jump with a gap constraint, then one wrong answer
   on purpose to show the guidance). Check `OPENAI_API_KEY` is valid and has credit: Rasa's own command generator needs it, so
   without it nothing runs (only the offline unit tests do).
4. Keep `back`, `menu` and the example replies in mind in case the audience types something unexpected.
5. Flow descriptions steer routing: after any edit, check that no two flow descriptions are near-duplicates
   (the Session 8 cosine-similarity notebook check, with your key).
