# Your run-through of Tempo (about 20 minutes)

Do it in the chat UI that `rasa run --inspect` serves, or `rasa shell`. Type exactly what is in the **You type** column.
Tick a row when the **Expect** column is true. Anything that is not true: copy the whole chat into a message to me.

Pretend you know nothing about games for parts A to C. For part D, break things on purpose.

## A. First impression
| # | You type | Expect |
| - | --- | --- |
| A1 | (open the chat, type nothing) | Greeting from Tempo, says it is a bot, names jump, boss fight, dash, run, says what to type |
| A2 | `who are you?` | Short intro, says it is a bot, same friendly voice |
| A3 | `what can you do` | Same intro; ends with a clear next step |

## B. One full session per mechanic (the demo path)
**Jump** (floaty, with options)
| # | You type | Expect |
| - | --- | --- |
| B1 | `tune my jump` | Playful opener, then asks what feels off, with the choices spelled out |
| B2 | `too floaty` | Asks for three numbers, explains each in plain words, gives `Example: 420, 1, 600` |
| B3 | `420, 1, 600` | Peaks 90.0 uu (Unreal units explained) after 0.429s, hangs 0.857s, reach about 514.3 uu; asks for a target time below 0.429s |
| B4 | `0.3` | Asks if anything has to stay the same |
| B5 | `no` | Three numbered options: (1) height, Jump Z 600.0 / Gravity 2.041; (2) height and reach, speed 857.1; (3) gravity only, 1.429 |
| B6 | `1` | Confirms option 1, caveat about constant gravity; asks if you applied it |
| B7 | `yes` | Asks what you measured, with an example |
| B8 | `0.31, 88` | Time error +3.3%, height error -2.2%, within 10% |
| B9 | `skip` | Report, saved to history, offers next steps |

**Boss fight** (dies too fast)
| # | You type | Expect |
| - | --- | --- |
| B10 | `balance my boss fight` | Boss opener, asks what feels off |
| B11 | `the boss dies too fast` | Asks for health, damage per hit, hits per second |
| B12 | `2000, 25, 4` | 100.0 damage per second, 20.0s, 80 hits; asks for a target above 20.0s |
| B13 | `45`, then `no` | Options: health 4500, damage 11.1, hits per second 1.78 |
| B14 | `1`, `yes`, `43` | Time-to-kill error -4.4%, within 10% |

**Dash**: `tune my dash`, `too short`, `1200, 0.25, 1.5` (300 uu), `450`, `no`, `1` (dash speed 1800), `yes`, `445` (error -1.1%).
**Run**: `tune my run`, `sluggish`, `600, 800, 1200` (0.75s to top speed), `0.3`, `no`, `1` (acceleration 2000), `yes`, `0.32` (+6.7%).

## C. Zero-knowledge checks (the main point of the polish work)
| # | You type | Expect |
| - | --- | --- |
| C1 | `tune my run`, `sluggish`, then `idk` | Says what it needs, shows an example, no blame |
| C2 | `fast` | Different wording from C1 (not the same sentence), and now an exact reply to copy plus `back`/`menu` |
| C3 | paste the example it gave | Moves on |
| C4 | at any numbers question: `what is acceleration?` | Short plain answer, then the same question again |
| C5 | `what does uu mean?` | Explains Unreal units |
| C6 | `my character keeps falling through the floor` | Glossary-style explanation, no tuning session forced on you |
| C7 | Count every technical word | Each one is explained where it first appears |

## D. Break it on purpose
| # | You type | Expect |
| - | --- | --- |
| D1 | `tune my jump`, `too floaty`, `420, 0, 600` | Says gravity cannot be 0, shows the example |
| D2 | `420, 1` | Says it found 2 numbers and needs 3 |
| D3 | `420, 1, 600`, then `0.9` | Says to pick a time below the current 0.429s (wrong direction) |
| D4 | `back` | Goes back one step, says nothing else changed; asks the previous question again |
| D5 | `back` three more times | Ends at the very start with a friendly "nothing to go back to" |
| D6 | `menu` | Back at the menu, nothing carried over |
| D7 | `actually tune my boss fight` (mid-session) | Switches without starting over |
| D8 | at the confirm step: `no` | Keeps your values, asks for another target |
| D9 | at the confirm step: `actually damage is 50` (boss) | Recalculates, does not ask for the target again |
| D10 | `write my essay` | Kind refusal, says what it does, offers a way back |
| D11 | `what have I tuned?` | Lists saved sessions |
| D12 | mid-numbers: `what is dps?` | Answers and returns to the same question, session intact |

## E. Voice check (read your own transcript)
- [ ] Same character everywhere: fixed messages and AI-written explanations sound alike
- [ ] At most one game metaphor per message, never in the numbers
- [ ] No message is a wall of text; the question is always the last thing you read
- [ ] Never says "invalid input", never blames you
- [ ] Never says it did something it did not do (opens your project, measures anything)

## What to send me
Only failures. For each: the row number, what you typed, what Tempo said, and what you expected.
