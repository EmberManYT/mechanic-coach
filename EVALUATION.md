# Running the agent evaluation (Session 9)

An LLM plays a developer from each scenario in `eval/scenarios/`, talks to the running bot over REST, and a judge
scores the criteria and assertions. It runs from Claude Code in this folder through the `rasa-tools` MCP server
(already configured in `.mcp.json`).

## 1. Start the bot with the REST channel (first terminal, leave it running)
```sh
cd ~/Documents/CS378A/mechanic-coach
uv run rasa train --fixed-model-name mechanic-coach        # only if you changed anything since the last train
uv run rasa run --inspect --model models/mechanic-coach.tar.gz --endpoints endpoints.yml --credentials credentials.yml
```
Check: `curl -s localhost:5005/` answers. Your 16 November run failed with 404 because this server was not running
with the REST channel; `credentials.yml` has `rest:` so it works when started like this.

## 2. Run the evaluation (second terminal)
```sh
cd ~/Documents/CS378A/mechanic-coach
claude
```
Paste this prompt:

> Use the rasa-tools MCP server. First call validate_scenario on every file in eval/scenarios/ and tell me about any
> errors. Then generate one experiment timestamp with datetime.now().strftime('%Y-%m-%d_%H-%M-%S') and call
> evaluate_agent for every scenario file with run_count=3, rasa_server_url=http://localhost:5005 and
> show_tracker_events=true, all with that same timestamp. When done, read eval/results/<timestamp>/summary.txt and
> every failed run_N.txt. Give me a table of scenario, passes out of 3, and for each failure the exact criterion
> that failed, the judge's rationale, and the two bot messages around it. Do not change any code.

12 scenarios x 3 runs takes about 10 to 15 minutes.

## 3. Send me the output
Paste the summary table and the failures into the chat. I will separate wording problems (fix the message) from
logic problems (fix the code) from scenario problems (the simulated user did something unreasonable).

## What counts as passing
- Every scenario at least 2 of 3 is acceptable for a presentation. LLM simulations vary.
- 3 of 3 failing means a bug or a bad scenario. Send it.
- Criteria about voice ("one friendly, playful guide") failing once in three is noise; failing twice is a real
  inconsistency.

## Scenarios
| File | What it checks |
| --- | --- |
| `full_run_session_beginner` | A beginner completes a whole run session; terms explained; one voice |
| `run_sluggish_newcomer` | No-game-open user gets an example; no repeated question |
| `stuck_user_gets_unstuck` | Copyable reply by the third miss; way out offered |
| `back_command_changes_mind` | `back` returns one step, nothing else lost |
| `off_topic_and_term_questions_mid_session` | Term answered, off-topic declined kindly, session kept |
| `boss_options_no_constraints` | 2 to 3 honest options; "which is best" answered without deciding for you |
| `jump_constraints_then_options` | Gap constraint respected and stated |
| `boss_vague_opener` | Vague opener moves to a concrete boss health value |
| `switch_boss_to_jump` | Switching mechanic mid-session without starting over |
| `newcomer_asks_term` | Glossary answer, then points to the four mechanics |
| `dash_failure_path_decline_then_recover` | Declining does not end the session |
| `vague_floor_problem_kb` | Falling through the floor: grounded explanation, no invented specifics |
