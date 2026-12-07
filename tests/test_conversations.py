"""Run trained Rasa NLU, FlowPolicy, slots, and real custom actions offline."""
import asyncio
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['MECHANIC_COACH_OFFLINE'] = '1'

from rasa.core.agent import Agent
from rasa.core.config.configuration import Configuration
from rasa.utils.endpoints import EndpointConfig

CASES = [
    [
        ('hi', 'boss fight', 'Which mechanic'),
        ('my jump', 'jump', 'What feels wrong'),
        ('the height is right but it feels too floaty', 'Jump Z Velocity'),
        ('420, 1, 600', 'apex height 90.0', 'time to apex 0.429', 'reach is about 514.3', 'target apex time'),
        ('0.30', 'Jump Z Velocity to 600.0', 'Gravity Scale to 2.041', 'reach 514 to 360', 'keep the height', 'Apply both'),
        ('why change both values?', 'Gravity changes the arc timing', 'preserve the original apex height', 'Apply both'),
        ('yes', 'Measure the new jump'),
        ('0.31, 88', 'time error +3.3%', 'height error -2.2%', 'within 10%', 'How does'),
        ('it feels snappier but my longest gap no longer works', 'representative short and long gaps', 'Arc-tuning report'),
        ('new test', 'Which mechanic'),
    ],
    [
        ('help me tune my jump', 'What feels wrong'),
        ('it feels weird', 'one precise problem'),
        ('it is too sharp but the height is good', 'Jump Z Velocity'),
        ('420, 0, 600', 'exactly three positive'),
        ('420, 1, 600', 'target apex time'),
        ('0.30', 'softer arc', '0.429'),
        ('0.55', 'Jump Z Velocity to 327.3', 'Gravity Scale to 0.607'),
        ('no', 'nothing has changed', 'What time to apex'),
        ('menu', 'Which mechanic'),
    ],
    [
        ('calculate my jump arc', 'What feels wrong'),
        ('too floaty but height is right', 'Jump Z Velocity'),
        ('420 1 600', 'target apex time'), ('0.3', 'Gravity Scale to 2.041'),
        ('yes', 'Measure the new jump'), ('0.40, 90', 'time error +33.3%', 'Height is preserved but timing is off'),
        ('skip', 'Arc-tuning report', 'diagnosis timing_mismatch', 'Session complete'),
    ],
    [   # side questions, free-order labelled values, natural confirmation, milliseconds, default ending
        ('hi', 'boss fight', 'Which mechanic'),
        ('what is coyote time?', 'grace window after the character walks off a ledge', 'Which mechanic'),
        ('jump arc', 'jump', 'What feels wrong'),
        ('too sharp', 'Jump Z Velocity'),
        ('speed 600, jump z 420, gravity scale 1', 'target apex time'),
        ('0.6', 'Before I calculate'),
        ('no', '1) Keep the apex height', 'Which one'),
        ('1', 'Jump Z Velocity to 300.0', 'Gravity Scale to 0.510', 'Apply both'),
        ('yes applied', 'Measure the new jump'),
        ('620 ms, 91', 'time error +3.3%', 'height error +1.1%', 'within 10%'),
        ('skip', 'Arc-tuning report', 'Session complete'),
    ],
    [   # the same flow, a different mechanic: boss time to kill
        ('balance my boss fight', 'What feels wrong with the boss fight'),
        ('the boss melts', 'boss health, damage per hit, hits per second'),
        ('2000, 25, 4', 'player DPS 100.0', 'time to kill 20.0s', 'time to kill above 20.0s', 'What time to kill'),
        ('10', 'choose a time above the current 20.0s'),
        ('what is dps?', 'Source: mechanic-coach glossary (Damage per second)', 'What time to kill'),
        ('45', 'Before I calculate'),
        ('no', '1) Change the boss', 'Which one'),
        ('1', 'boss health to 4500', '20.0s to 45.0s', 'Apply the calculated boss health'),
        ('yes', 'Time a real run'),
        ('43', 'time-to-kill error -4.4%', 'within 10%', 'How does it feel'),
        ('tense but fair', 'Boss time-to-kill report', 'Session complete'),
        ('tune my jump', 'jump', 'What feels wrong'),     # same session, other mechanic
    ],
]


async def main():
    Configuration.initialise_endpoints(ROOT / 'endpoints.yml')
    agent = Agent.load(str(ROOT / 'models/mechanic-coach.tar.gz'),
                       action_endpoint=EndpointConfig(actions_module='actions.actions'))
    turns = 0
    for index, case in enumerate(CASES):
        sender = f'arc-regression-{index}'
        for message, *expected in case:
            responses = await agent.handle_text(message, sender_id=sender)
            text = '\n'.join(response.get('text', '') for response in responses)
            assert all(part in text for part in expected), (index, message, expected, text)
            assert 'anything else' not in text.lower(), (index, message, text)   # Rasa's default completion prompt
            print(f'PASS {message!r} → {text}', flush=True)
            turns += 1
    print(f'PASS: {len(CASES)} conversations, {turns} turns', flush=True)


if __name__ == '__main__':
    asyncio.run(main())
