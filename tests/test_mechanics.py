"""The mechanic registry and the boss time-to-kill maths. No Rasa, no network.

From the project directory: .venv/bin/python -m unittest discover -s tests -p test_mechanics.py
"""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rasa_sdk import Tracker
from rasa_sdk.executor import CollectingDispatcher
from actions import actions, ai, combat, extract, mechanics
from actions import run as run_maths
from actions.mechanics import BOSS, JUMP

BOSS_SETTINGS = {'boss_health': 2000.0, 'damage': 25.0, 'fire_rate': 4.0}


def tracker(user_input='', **slots):
    return Tracker('test', {'user_input': user_input, **slots}, {'intent': {'name': 'inform'}, 'text': user_input},
                   [], False, None, {}, None)


async def run(action, user_input='', **slots):
    dispatcher = CollectingDispatcher()
    result = action.run(dispatcher, tracker(user_input, **slots), {})
    events = await result if hasattr(result, '__await__') else result
    return [m['text'] for m in dispatcher.messages], {e['name']: e['value'] for e in events}


class CombatMathTests(unittest.TestCase):
    def test_current_fight(self):
        m = combat.ttk_metrics(2000, 25, 4)
        self.assertEqual((m['dps'], m['ttk'], m['hits_to_kill']), (100, 20, 80))

    def test_solve_health_keeps_dps(self):
        new = combat.solve_health(25, 4, 45)
        self.assertEqual((new['health'], new['dps'], new['ttk'], new['hits_to_kill']), (4500, 100, 45, 180))

    def test_damage_alternative_hits_the_same_target(self):
        damage = combat.damage_for_target(2000, 4, 45)
        self.assertAlmostEqual(combat.ttk_metrics(2000, damage, 4)['ttk'], 45)

    def test_partial_hit_still_counts_as_a_hit(self):
        self.assertEqual(combat.hits_needed(100, 30), 4)

    def test_verification_branches(self):
        expected = combat.solve_health(25, 4, 40)
        self.assertEqual(combat.verify_ttk(expected, 43)['diagnosis'], 'matched')
        self.assertAlmostEqual(combat.verify_ttk(expected, 43)['ttk_error_percent'], 7.5)
        self.assertEqual(combat.verify_ttk(expected, 60)['diagnosis'], 'too_slow')
        self.assertEqual(combat.verify_ttk(expected, 20)['diagnosis'], 'too_fast')

    def test_symptoms(self):
        for text, want in [('the boss melts', 'too_short'), ('it dies too fast', 'too_short'),
                           ('bullet sponge', 'too_long'), ('the fight drags on', 'too_long'),
                           ('it takes too long', 'too_long'), ('not a sponge, dies too quickly', None),
                           ('too short but also a slog', None), ('banana', None)]:
            self.assertEqual(combat.parse_symptom(text), want, text)


class RegistryTests(unittest.TestCase):
    def test_parse_values_labelled_any_order_and_positional(self):
        self.assertEqual(mechanics.parse_values(BOSS.settings, 'damage 25, hp 2000, fire rate 4'), (2000, 25, 4))
        self.assertIsNone(mechanics.parse_values(BOSS.settings, 'damage 25, hp 2000, 4 hits per second'))   # half labelled
        self.assertEqual(mechanics.parse_values(BOSS.settings, '2000, 25, 4'), (2000, 25, 4))
        self.assertEqual(mechanics.parse_values(BOSS.settings, 'boss health 2000, damage per hit 25, fire rate 4'), (2000, 25, 4))
        self.assertIsNone(mechanics.parse_values(BOSS.settings, '2000, 25'))
        self.assertIsNone(mechanics.parse_values(BOSS.settings, '2000, 0, 4'))
        self.assertEqual(mechanics.parse_values(BOSS.observed, 'it took 43 seconds'), (43,))
        self.assertEqual(mechanics.parse_values(JUMP.observed, '0.31, 88'), (0.31, 88))

    def test_routing(self):
        cases = {'tune my jump': 'jump', 'my jump is floaty': 'jump', 'balance my boss fight': 'combat',
                 'tune boss time to kill': 'combat', 'hello': None, 'new test': None,
                 'jump and boss': None}
        for text, key in cases.items():
            self.assertEqual(mechanics.route(text), key, text)

    def test_every_mechanic_is_complete_and_round_trips(self):
        for mech in mechanics.MECHANICS.values():
            self.assertTrue(mech.start_text and mech.assumptions and mech.hints.keys() >= {'symptom', 'settings', 'target', 'confirm', 'observation'})
            self.assertEqual(set(mech.directions), set(mech.symptom_options))
            self.assertEqual(mechanics.get(mech.key), mech)
        self.assertIs(mechanics.get(None), JUMP)

    def test_boss_texts(self):
        old = BOSS.current(BOSS_SETTINGS)
        self.assertIn('100.0 damage per second', BOSS.describe_current(BOSS_SETTINGS, old, 'too_short'))
        self.assertIn('time to kill, above 20.0s', BOSS.describe_current(BOSS_SETTINGS, old, 'too_short'))
        new = BOSS.propose(BOSS_SETTINGS, old, 45)
        text = BOSS.describe_proposal(BOSS_SETTINGS, old, new)
        for part in ('boss health to 4500', '20.0s to 45.0s', '+125.0%', '180 hits instead of 80', 'damage per hit to about 11.1'):
            self.assertIn(part, text)
        check = BOSS.verify(new, {'ttk': 43})
        self.assertEqual(check['summary'], 'time-to-kill error -4.4%')
        report = BOSS.report(BOSS_SETTINGS, old, new, {'ttk': 43}, check, None)
        self.assertIn('Boss time-to-kill report', report)
        self.assertIn('Feedback: Not supplied.', report)


class SameFlowTwoMechanicsTests(unittest.IsolatedAsyncioTestCase):
    """The identical actions, in the identical order, drive both mechanics."""

    def setUp(self):
        ai.reset_client()
        patcher = patch.dict(os.environ, {'MECHANIC_COACH_OFFLINE': '1'})
        patcher.start()
        self.addCleanup(patcher.stop)

    async def walk(self, mechanic, symptom, settings, target, observed):
        state = {'mechanic': mechanic}
        _, slots = await run(actions.Symptom(), symptom, **state)
        state['symptom'] = slots['symptom']
        said, slots = await run(actions.Settings(), settings, **state)
        state['settings'] = slots['settings']
        said, slots = await run(actions.CurrentArc(), **state)
        state['current_metrics'] = slots['current_metrics']
        said, slots = await run(actions.TargetTime(), target, **state)
        self.assertTrue(slots['input_valid'], said)
        state['target_value'] = slots['target_value']
        _, slots = await run(actions.RecordConstraints(), 'no', **state)
        state['constraints'] = slots['constraints']
        said, slots = await run(actions.ProposeArc(), **state)
        self.assertTrue(slots['needs_choice'])           # no constraints: the developer chooses
        said, slots = await run(actions.ChooseOption(), '1', options=slots['options'], **state)
        state['proposed_metrics'] = slots['proposed_metrics']
        _, slots = await run(actions.Confirm(), 'yes', **state)
        self.assertEqual(slots['decision'], 'applied')
        said, slots = await run(actions.Observation(), observed, **state)
        state['observed'] = slots['observed']
        said_verify, slots = await run(actions.Verify(), **state)
        state['verification'] = slots['verification']
        state['feedback'] = None
        report, _ = await run(actions.Report(), **state)
        return said_verify[0], report[0]

    async def test_jump_and_boss_use_the_same_actions(self):
        verify, report = await self.walk('jump', 'too floaty', '420, 1, 600', '0.30', '0.31, 88')
        self.assertIn('time error +3.3%', verify)
        self.assertIn('Arc-tuning report', report)
        verify, report = await self.walk('combat', 'the boss melts', '2000, 25, 4', '45', '43')
        self.assertIn('time-to-kill error -4.4%', verify)
        self.assertIn('within 10%', verify)
        self.assertIn('Boss time-to-kill report', report)

    async def test_target_direction_follows_the_mechanic_and_symptom(self):
        state = {'mechanic': 'combat', 'symptom': 'too_short', 'current_metrics': BOSS.current(BOSS_SETTINGS)}
        said, slots = await run(actions.TargetTime(), '10', **state)
        self.assertEqual(slots, {'input_valid': False})
        self.assertIn('pick a time above the current 20.0s', said[0])
        state['symptom'] = 'too_long'
        said, slots = await run(actions.TargetTime(), '30', **state)
        self.assertIn('pick a time below the current 20.0s', said[0])
        said, slots = await run(actions.TargetTime(), '1', **state)
        self.assertIn('between 2 and 900 seconds', said[0])
        said, slots = await run(actions.TargetTime(), 'soon', **state)
        self.assertIn('like 45', said[0])

    async def test_each_mechanic_gets_its_own_error_and_hint_wording(self):
        said, _ = await run(actions.Settings(), '2000, 25', mechanic='combat')
        self.assertIn('boss health, damage per hit, hits per second', said[0])
        said, _ = await run(actions.Settings(), '2000, 25', mechanic='jump')
        self.assertIn('Jump Z Velocity', said[0])
        said, slots = await run(actions.Observation(), 'what is time to kill?', mechanic='combat')
        self.assertEqual(slots, {'input_valid': False, 'full_menu': False})
        self.assertIn('glossary (Time to kill)', said[0])

    async def test_extract_helpers_take_the_mechanic(self):
        self.assertEqual(await extract.settings('2000, 25, 4', BOSS), (2000, 25, 4))
        self.assertEqual(await extract.symptom('it is a sponge', BOSS), 'too_long')
        self.assertEqual(await extract.target_time('45', BOSS), 45)
        self.assertIsNone(await extract.target_time('4000', BOSS))
        self.assertEqual(await extract.observation('43', BOSS), (43,))
        self.assertEqual(await extract.mechanic('boss fight'), 'combat')
        self.assertIsNone(await extract.mechanic('banana'))


if __name__ == '__main__':
    unittest.main()


class RunMathTests(unittest.TestCase):
    def test_current_run(self):
        m = run_maths.run_metrics(600, 800, 1200)
        self.assertEqual((m['time_to_top'], m['distance_to_top'], m['stop_time'], m['stop_distance']), (0.75, 225, 0.5, 150))

    def test_solved_acceleration_hits_the_target(self):
        new = run_maths.solve_acceleration(600, 1200, 0.3)
        self.assertAlmostEqual(new['time_to_top'], 0.3)
        self.assertAlmostEqual(new['acceleration'], 2000)

    def test_lowering_top_speed_hits_the_target_too(self):
        new = run_maths.top_speed_for_target(800, 1200, 0.3)
        self.assertAlmostEqual(new['time_to_top'], 0.3)
        self.assertAlmostEqual(new['top_speed'], 240)

    def test_split_changes_both_and_hits_the_target(self):
        new = run_maths.split_change(600, 800, 1200, 0.3)
        self.assertAlmostEqual(new['time_to_top'], 0.3)
        self.assertLess(new['top_speed'], 600)
        self.assertGreater(new['acceleration'], 800)

    def test_verification_branches(self):
        expected = run_maths.solve_acceleration(600, 1200, 0.3)
        self.assertEqual(run_maths.verify_time(expected, 0.32)['diagnosis'], 'matched')
        self.assertEqual(run_maths.verify_time(expected, 0.5)['diagnosis'], 'too_slow')
        self.assertEqual(run_maths.verify_time(expected, 0.1)['diagnosis'], 'too_fast')

    def test_symptoms(self):
        for text, want in [('the character feels sluggish', 'too_sluggish'), ('it takes forever to get going', 'too_sluggish'),
                           ('too heavy', 'too_sluggish'), ('way too snappy', 'too_snappy'), ('it is instant, no buildup', 'too_snappy'),
                           ('not sluggish', None), ('sluggish but also twitchy', None), ('banana', None)]:
            self.assertEqual(run_maths.parse_symptom(text), want, text)


class RunSessionTests(unittest.IsolatedAsyncioTestCase):
    """A whole run session through the real actions, offline."""

    def setUp(self):
        ai.reset_client()
        patcher = patch.dict(os.environ, {'MECHANIC_COACH_OFFLINE': '1'})
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_full_run_session(self):
        state = {'mechanic': 'run'}
        _, slots = await run(actions.Symptom(), 'my character feels sluggish', **state)
        self.assertEqual(slots['symptom'], 'too_sluggish')
        state['symptom'] = slots['symptom']
        _, slots = await run(actions.Settings(), '600, 800, 1200', **state)
        state['settings'] = slots['settings']
        said, slots = await run(actions.CurrentArc(), **state)
        self.assertIn('Unreal units per second', said[0])
        self.assertIn('below 0.75s', said[0])
        state['current_metrics'] = slots['current_metrics']
        said, slots = await run(actions.TargetTime(), '1.0', **state)
        self.assertFalse(slots['input_valid'])          # wrong direction for "sluggish"
        self.assertIn('shorter than the current 0.75s', said[0])
        said, slots = await run(actions.TargetTime(), '0.3', **state)
        state['target_value'] = slots['target_value']
        _, slots = await run(actions.RecordConstraints(), 'no', **state)
        state['constraints'] = slots['constraints']
        said, slots = await run(actions.ProposeArc(), **state)
        self.assertTrue(slots['needs_choice'])
        self.assertEqual([o['key'] for o in slots['options']], ['acceleration', 'speed', 'both'])
        self.assertIn('will run slower', said[0])           # the top-speed options warn about the side effect
        said, slots = await run(actions.ChooseOption(), 'keep the top speed', options=slots['options'], **state)
        self.assertEqual(slots['constraints'], {'locks': ['speed']})   # a stated constraint, so recalculate
        state.update(constraints=slots['constraints'], fix=slots['fix'])
        said, slots = await run(actions.ProposeArc(), **state)
        self.assertFalse(slots['needs_choice'])
        self.assertEqual(slots['proposed_metrics']['acceleration'], 2000)
        self.assertEqual(slots['proposed_metrics']['top_speed'], 600)

    async def test_bad_settings_get_a_plain_explanation_and_an_example(self):
        said, slots = await run(actions.Settings(), 'fast', mechanic='run')
        self.assertFalse(slots['input_valid'])
        self.assertIn('No game open', said[0])
        said, slots = await run(actions.Settings(), '600, 0, 1200', mechanic='run')
        self.assertFalse(slots['input_valid'])
        self.assertIn("can't be 0", said[0])


class DashAndRoutingTests(unittest.TestCase):
    def test_dash_metrics_and_solutions(self):
        from actions import dash
        self.assertAlmostEqual(dash.dash_metrics(1200, 0.25, 1.5)['distance'], 300)
        self.assertAlmostEqual(dash.solve_speed(0.25, 1.5, 450)['speed'], 1800)
        self.assertAlmostEqual(dash.duration_for_target(1200, 450), 0.375)
        target = {'distance': 450}
        self.assertEqual(dash.verify_distance(target, 445)['diagnosis'], 'matched')
        self.assertEqual(dash.verify_distance(target, 300)['diagnosis'], 'too_short')
        self.assertEqual(dash.verify_distance(target, 600)['diagnosis'], 'too_far')

    def test_routing_picks_the_mechanic_wanted_now(self):
        from actions import mechanics
        self.assertEqual(mechanics.route("I'd rather tune my jump instead. The boss fight can wait."), 'jump')
        self.assertEqual(mechanics.route('tune my dash'), 'dash')
        self.assertEqual(mechanics.route('bos fight'), 'combat')
        self.assertIsNone(mechanics.route('the dash and the boss'))
        self.assertIsNone(mechanics.route('what is the weather'))


class ProfileTests(unittest.TestCase):
    def test_save_and_recent_round_trip_and_never_raise(self):
        import os, tempfile
        from actions import profiles
        with tempfile.TemporaryDirectory() as d:
            os.environ['MECHANIC_COACH_DB'] = os.path.join(d, 'p.db')
            try:
                pid = profiles.save('jump', {'a': 1}, {'b': 2}, {'c': 3}, 'matched', 'ok', 'summary text')
                self.assertEqual(profiles.recent(5)[0]['id'], pid)
                self.assertEqual(profiles.recent(5, mechanic='dash'), [])
            finally:
                del os.environ['MECHANIC_COACH_DB']
        os.environ['MECHANIC_COACH_DB'] = '/nonexistent-dir/x/p.db'
        try:
            self.assertIsNone(profiles.save('jump', {}, {}, {}, 'x', None, 's'))
            self.assertEqual(profiles.recent(), [])
        finally:
            del os.environ['MECHANIC_COACH_DB']
