"""Custom actions run directly against a rasa_sdk Tracker: no Rasa model, no network.

From the project directory: .venv/bin/python -m unittest discover -s tests -p test_actions.py
"""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rasa_sdk import Tracker
from rasa_sdk.executor import CollectingDispatcher
from actions import actions, ai, glossary
from actions.coach import arc_metrics, solve_preserving_height

OFFLINE = {'MECHANIC_COACH_OFFLINE': '1'}


def tracker(user_input='', intent='inform', **slots):
    return Tracker('test', {'user_input': user_input, **slots}, {'intent': {'name': intent}, 'text': user_input},
                   [], False, None, {}, None)


async def run(action, user_input='', **kwargs):
    """Run an action; returns (utterances, {slot: value})."""
    dispatcher = CollectingDispatcher()
    events = await action.run(dispatcher, tracker(user_input, **kwargs), {}) if _is_async(action) else action.run(dispatcher, tracker(user_input, **kwargs), {})
    return [m['text'] for m in dispatcher.messages], {e['name']: e['value'] for e in events}


def _is_async(action):
    import inspect
    return inspect.iscoroutinefunction(action.run)


class ActionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        ai.reset_client()
        patcher = patch.dict(os.environ, OFFLINE)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_greeting_and_restart_differ(self):
        said, slots = await run(actions.Start(), intent='greet')
        self.assertIn('boss fight', said[0])
        self.assertIn('Hey', said[0])
        self.assertTrue(all(value is None for key, value in slots.items() if key not in ('workflow_active', 'mechanic_known', 'symptom_known')))
        self.assertIs(slots['workflow_active'], True)
        self.assertIs(slots['mechanic_known'], False)        # nothing named a mechanic: the flow will ask
        said, _ = await run(actions.Start(), intent='new_test')
        self.assertNotIn('Hey', said[0])

    async def test_start_routes_the_opening_message_to_a_mechanic(self):
        for text, key in [('help me tune my jump', 'jump'), ('balance my boss fight', 'combat'),
                          ('my boss dies too fast', 'combat'), ('my jump feels floaty', 'jump')]:
            said, slots = await run(actions.Start(), text, intent='start_test')
            self.assertEqual((slots['mechanic'], slots['mechanic_known']), (key, True), text)
        said, slots = await run(actions.Start(), 'tune a jump for the boss fight', intent='start_test')
        self.assertEqual((slots['mechanic'], slots['mechanic_known']), (None, False))     # two mechanics named: ask

    async def test_pick_mechanic_by_keyword_and_retry(self):
        said, slots = await run(actions.PickMechanic(), 'the boss fight')
        self.assertEqual(slots, {'input_valid': True, 'mechanic': 'combat', 'mechanic_known': True, 'symptom': None,
                                 'symptom_known': False})
        self.assertIn('boss', said[0].lower())
        said, slots = await run(actions.PickMechanic(), 'banana')
        self.assertEqual(slots, {'input_valid': False})
        self.assertIn('which one you want', said[0])
        said, slots = await run(actions.PickMechanic(), 'what is dps?')
        self.assertEqual(slots, {'input_valid': False, 'full_menu': False})
        self.assertIn('Source: mechanic-coach glossary (Damage per second)', said[0])

    async def test_opening_message_with_the_problem_marks_the_symptom_as_known(self):
        said, slots = await run(actions.Start(), 'tune my jump, it feels too floaty', intent='start_test')
        self.assertEqual((slots['mechanic'], slots['symptom'], slots['symptom_known']), ('jump', 'too_floaty', True))
        said, slots = await run(actions.Start(), 'tune my jump', intent='start_test')
        self.assertFalse(slots['symptom_known'])
        said, slots = await run(actions.PickMechanic(), 'boss fight, it drags on')
        self.assertTrue(slots['symptom_known'])

    async def test_corrected_settings_keep_the_target_and_do_not_ask_for_a_new_one(self):
        settings = {'boss_health': 2000.0, 'damage': 50.0, 'fire_rate': 4.0}
        said, _ = await run(actions.CurrentArc(), mechanic='combat', symptom='too_short', settings=settings, fix='settings')
        self.assertIn("I'll keep your target.", said[0])
        self.assertNotIn('Pick a target', said[0])
        said, _ = await run(actions.CurrentArc(), mechanic='combat', symptom='too_short', settings=settings)
        self.assertIn('Pick a target', said[0])

    async def test_session_start_greets_before_the_user_speaks(self):
        dispatcher = CollectingDispatcher()
        events = actions.SessionStart().run(dispatcher, tracker(''), {})
        self.assertIn('Hey', dispatcher.messages[0]['text'])
        self.assertIn("'tune my jump'", dispatcher.messages[0]['text'])
        self.assertIn('boss fight', dispatcher.messages[0]['text'])
        self.assertEqual([e['event'] for e in events], ['session_started', 'action'])
        self.assertEqual(events[-1]['name'], 'action_listen')

    async def test_symptom_and_retry_wording(self):
        _, slots = await run(actions.Symptom(), 'the jump hangs too long', mechanic='jump')
        self.assertEqual(slots, {'input_valid': True, 'symptom': 'too_floaty'})
        said, slots = await run(actions.Symptom(), 'it feels weird', mechanic='jump')
        self.assertEqual(slots, {'input_valid': False})
        self.assertIn('one thing at a time', said[0])
        self.assertNotIn('demo', said[0].lower())

    async def test_settings_labelled_any_order(self):
        _, slots = await run(actions.Settings(), 'speed 600, jump z 420, gravity scale 1')
        self.assertEqual(slots['settings'], {'jump_velocity': 420, 'gravity_scale': 1, 'horizontal_speed': 600})

    async def test_confirmation_accepts_natural_answers(self):
        for text, decision in [('yes applied', 'applied'), ('yep, ready', 'applied'), ('no', 'declined')]:
            _, slots = await run(actions.Confirm(), text)
            self.assertEqual(slots['decision'], decision, text)
        said, slots = await run(actions.Confirm(), 'not yet')
        self.assertEqual(slots, {'input_valid': False})

    async def test_value_in_a_how_about_reply_is_not_a_question(self):
        current = arc_metrics(420, 1, 600)
        state = dict(current_metrics=current, symptom='too_floaty', mechanic='jump')
        _, slots = await run(actions.TargetTime(), 'how about 0.3', **state)
        self.assertEqual(slots['target_value'], 0.3)
        said, slots = await run(actions.TargetTime(), '300 ms', **state)
        self.assertEqual(slots['target_value'], 0.3)

    async def test_feedback_is_only_a_question_with_a_question_mark(self):
        state = dict(current_metrics=arc_metrics(420, 1, 600), proposed_metrics=solve_preserving_height(90, .3, 600),
                     verification={'diagnosis': 'matched'})
        _, slots = await run(actions.Feedback(), 'how snappy it feels now is great', **state)
        self.assertEqual(slots, {'input_valid': True, 'feedback': 'how snappy it feels now is great'})
        said, slots = await run(actions.Feedback(), 'how does this change the gaps?', **state)
        self.assertEqual(slots, {'input_valid': False, 'full_menu': False})

    async def test_side_question_does_not_advance(self):
        said, slots = await run(actions.Confirm(), 'why change both values?')
        self.assertEqual(slots, {'input_valid': False, 'full_menu': False})
        self.assertIn('Put the new values on your character', said[0])      # built-in explanation (offline)

    async def test_concept_question_uses_wikipedia(self):
        page = {'title': 'Frame rate', 'url': 'https://en.wikipedia.org/wiki/Frame_rate',
                'extract': 'Frame rate is a grace period after leaving a ledge. Players can still jump.'}
        with patch.object(actions.wiki, 'lookup', new=AsyncMock(return_value=page)) as lookup:
            said, slots = await run(actions.Symptom(), 'what is frame rate?')
        lookup.assert_awaited_once_with('frame rate')
        self.assertEqual(slots, {'input_valid': False, 'full_menu': False})
        self.assertIn('grace period after leaving a ledge', said[0])
        self.assertIn('Source: Wikipedia, Frame rate (https://en.wikipedia.org/wiki/Frame_rate)', said[0])

    async def test_glossary_answers_first_without_any_network_or_model(self):
        with patch.object(actions.wiki, 'lookup', new=AsyncMock()) as lookup, \
                patch.object(actions, 'explain', new=AsyncMock()) as model:
            said, slots = await run(actions.Symptom(), 'what is coyote time?')
        lookup.assert_not_awaited()
        model.assert_not_awaited()
        self.assertEqual(slots, {'input_valid': False, 'full_menu': False})
        self.assertIn('grace window after the character walks off a ledge', said[0])
        self.assertIn('Source: mechanic-coach glossary (Coyote time)', said[0])

    def test_glossary_matches_aliases_and_plurals_and_misses_unknown_terms(self):
        self.assertEqual(glossary.lookup('hitboxes')['title'], 'Hitbox')
        self.assertEqual(glossary.lookup('Input buffering')['title'], 'Jump buffering')
        self.assertEqual(glossary.lookup('short hop')['title'], 'Variable jump height')
        self.assertIsNone(glossary.lookup('enemy grace'))

    def test_every_glossary_file_has_a_title_and_a_definition(self):
        files = sorted(glossary.DOCS.glob('*.txt'))
        self.assertGreaterEqual(len(files), 10)
        for path in files:
            lines = path.read_text(encoding='utf-8').splitlines()
            self.assertTrue(lines[0].startswith('# '), path.name)
            self.assertIn('Also called:', path.read_text(encoding='utf-8'), path.name)
            self.assertGreater(len(glossary.lookup(lines[0][2:])['text']), 80, path.name)

    async def test_concept_question_without_a_source(self):
        with patch.object(actions.wiki, 'lookup', new=AsyncMock(return_value=None)):
            said, slots = await run(actions.Symptom(), 'what is zorbleflux')
        self.assertEqual(slots, {'input_valid': False, 'full_menu': False})
        self.assertIn('couldn’t find a reliable reference for “zorbleflux”', said[0])

    async def test_own_terms_skip_wikipedia(self):
        with patch.object(actions.wiki, 'lookup', new=AsyncMock()) as lookup:
            said, _ = await run(actions.Confirm(), 'what is time to apex?')
        lookup.assert_not_awaited()

    JUMP_STATE = dict(current_metrics=arc_metrics(420, 1, 600), mechanic='jump', target_value=0.3,
                      settings={'jump_velocity': 420.0, 'gravity_scale': 1.0, 'horizontal_speed': 600.0})

    async def test_no_constraints_offers_options_that_trade_different_things(self):
        said, slots = await run(actions.ProposeArc(), constraints={}, **self.JUMP_STATE)
        self.assertTrue(slots['needs_choice'])
        self.assertIsNone(slots['proposed_metrics'])
        self.assertIn('1) Keep the apex height', said[0])
        self.assertIn('Keep the height and the reach', said[0])
        self.assertIn('Change only Gravity Scale', said[0])
        self.assertEqual([o['key'] for o in slots['options']], ['height', 'height_reach', 'gravity_only'])

    async def test_a_lock_gives_one_answer_and_names_the_reason(self):
        said, slots = await run(actions.ProposeArc(), constraints={'locks': ['height']}, **self.JUMP_STATE)
        self.assertFalse(slots['needs_choice'])
        self.assertIn('Jump Z Velocity to 600.0 and Gravity Scale to 2.041', said[0])
        self.assertIn('keep the height', said[0])
        self.assertAlmostEqual(slots['proposed_metrics']['gravity_scale'], solve_preserving_height(90, .3, 600)['gravity_scale'])

    async def test_a_gap_bound_selects_the_option_that_still_clears_it(self):
        said, slots = await run(actions.ProposeArc(), constraints={'bounds': {'min_reach': 514}}, **self.JUMP_STATE)
        self.assertFalse(slots['needs_choice'])
        self.assertIn('horizontal speed to 857', said[0])
        self.assertIn('514-uu gap', said[0])

    async def test_impossible_constraints_are_explained_not_silently_dropped(self):
        said, slots = await run(actions.ProposeArc(), constraints={'locks': ['jump_z', 'gravity']}, **self.JUMP_STATE)
        self.assertTrue(slots['needs_choice'])
        self.assertIn("can't all hold", said[0])
        self.assertIn('but it changes', said[0])

    async def test_choosing_an_option_by_number_name_or_delegating(self):
        _, slots = await run(actions.ProposeArc(), constraints={}, **self.JUMP_STATE)
        for reply, key in [('2', 'height_reach'), ('b', 'height_reach'), ('the gravity one', 'gravity_only'),
                           ('you pick', 'height')]:
            said, chosen = await run(actions.ChooseOption(), reply, options=slots['options'], **self.JUMP_STATE)
            self.assertEqual(chosen['proposed_metrics']['option'], key, reply)
            self.assertFalse(chosen['needs_choice'])
        said, chosen = await run(actions.ChooseOption(), 'umm', options=slots['options'], **self.JUMP_STATE)
        self.assertEqual(chosen['input_valid'], False)
        self.assertIn('Say a number from 1 to 3', said[0])

    async def test_new_target_or_new_constraint_while_choosing_recalculates(self):
        _, slots = await run(actions.ProposeArc(), constraints={}, **self.JUMP_STATE)
        said, got = await run(actions.ChooseOption(), '0.25', options=slots['options'], **{**self.JUMP_STATE, 'symptom': 'too_floaty'})
        self.assertEqual((got['target_value'], got['fix']), (0.25, 'target'))
        said, got = await run(actions.ChooseOption(), "don't touch the gravity", options=slots['options'], **self.JUMP_STATE)
        self.assertEqual((got['constraints'], got['fix']), ({'locks': ['gravity']}, 'target'))

    async def test_constraints_are_read_from_what_was_already_said(self):
        tracker = Tracker('t', {}, {'text': 'it feels too sharp but the height is right'}, [
            {'event': 'user', 'text': 'tune my jump, it feels too sharp but the height is right'},
            {'event': 'action', 'name': 'action_start_test'}], False, None, {}, None)
        dispatcher = CollectingDispatcher()
        events = await actions.ReadConstraints().run(dispatcher, tracker, {})
        got = {e['name']: e['value'] for e in events}
        self.assertEqual(got['constraints'], {'locks': ['height']})
        self.assertTrue(got['constraints_known'])

    async def test_constraint_question_accepts_no_and_real_constraints(self):
        _, slots = await run(actions.RecordConstraints(), 'no', mechanic='jump')
        self.assertEqual(slots['constraints'], {})
        _, slots = await run(actions.RecordConstraints(), 'I need to clear a 400 gap', mechanic='jump')
        self.assertEqual(slots['constraints'], {'bounds': {'min_reach': 400.0}})
        said, slots = await run(actions.RecordConstraints(), '350', mechanic='jump')
        self.assertFalse(slots['input_valid'])

    async def test_boss_uptime_changes_the_health_not_the_target(self):
        state = dict(mechanic='combat', target_value=30.0, settings={'boss_health': 5000.0, 'damage': 10.0, 'fire_rate': 10.0},
                     current_metrics={'health': 5000, 'damage': 10, 'fire_rate': 10, 'dps': 100, 'ttk': 50, 'hits_to_kill': 500})
        _, slots = await run(actions.ProposeArc(), constraints={'uptime': 0.7, 'locks': ['damage', 'rate']}, **state)
        self.assertEqual(round(slots['proposed_metrics']['health']), 2100)
        self.assertEqual(slots['proposed_metrics']['ttk'], 30.0)

    async def test_question_outside_a_session_is_answered(self):
        page = {'title': 'Coyote time', 'url': 'https://en.wikipedia.org/wiki/Coyote_time',
                'extract': 'Coyote time is a grace period after leaving a ledge.'}
        action = actions.Answer()
        dispatcher = CollectingDispatcher()
        trk = Tracker('t', {}, {'intent': {'name': 'explain'}, 'text': 'what is frame rate?'}, [], False, None, {}, None)
        with patch.object(actions.wiki, 'lookup', new=AsyncMock(return_value=page)):
            await action.run(dispatcher, trk, {})
        self.assertIn('grace period', dispatcher.messages[0]['text'])
        self.assertIn("Say 'tune my jump'", dispatcher.messages[0]['text'])
        dispatcher = CollectingDispatcher()
        trk = Tracker('t', {}, {'intent': {'name': 'explain'}, 'text': 'help'}, [], False, None, {}, None)
        await action.run(dispatcher, trk, {})
        self.assertIn('game mechanics', dispatcher.messages[0]['text'])

    async def test_unrecognised_or_bare_message_outside_a_session_still_gets_a_reply(self):
        for text, expect in [('banana', 'game mechanics'), ('boss fight', 'sounds like the boss time to kill')]:
            dispatcher = CollectingDispatcher()
            trk = Tracker('t', {}, {'intent': {'name': 'inform'}, 'text': text}, [], False, None, {}, None)
            await actions.Answer().run(dispatcher, trk, {})
            self.assertIn(expect, dispatcher.messages[0]['text'], text)

    def test_navigation_rules(self):
        nav = actions.navigation
        for text in ['menu', 'Main menu', 'quit', 'go back to the menu', 'start over', 'cancel', 'stop.']:
            self.assertEqual(nav(text, 'jump'), 'menu', text)
        for text in ['back', 'go back', 'Back.', 'undo', 'previous step', 'can we go back', 'one step back']:
            self.assertEqual(nav(text, 'jump'), 'back', text)
        self.assertEqual(nav('actually tune my jump', 'combat'), 'jump')
        self.assertEqual(nav('nothing, I want to tune my jump', 'combat'), 'jump')
        self.assertEqual(nav('balance my boss fight', 'jump'), 'combat')
        for text, current in [('tune my jump', 'jump'), ('420, 1, 600', 'jump'), ('what is dps?', 'jump'),
                              ('the boss moves at 600', 'jump'), ('go back to normal speed', 'jump'), ('yes', 'combat')]:
            self.assertIsNone(nav(text, current), text)
        self.assertIsNone(nav('the boss fight feels great', 'jump', free_text=True))     # feedback, not a switch
        self.assertEqual(nav('actually balance my boss fight', 'jump', free_text=True), 'combat')
        self.assertIsNone(nav('boss fight', None, allow_switch=False))

    async def test_any_collect_step_can_leave_for_the_menu_or_another_mechanic(self):
        for action in (actions.Symptom(), actions.Settings(), actions.TargetTime(), actions.Confirm(),
                       actions.Observation(), actions.Feedback(), actions.PickMechanic()):
            _, slots = await run(action, 'menu', mechanic='jump')
            self.assertEqual(slots, {'input_valid': False, 'nav': 'menu'}, action.name())
        for action in (actions.Symptom(), actions.Settings(), actions.Confirm()):
            _, slots = await run(action, 'actually balance my boss fight', mechanic='jump')
            self.assertEqual(slots, {'input_valid': False, 'nav': 'combat'}, action.name())

    async def test_navigate_resets_state_and_goes_to_menu_or_mechanic(self):
        said, slots = await run(actions.Navigate(), nav='menu', mechanic='jump', settings={'a': 1})
        self.assertIn('menu', said[0].lower())
        self.assertEqual((slots['mechanic'], slots['mechanic_known'], slots['settings'], slots['nav']), (None, False, None, None))
        self.assertIs(slots['workflow_active'], True)
        said, slots = await run(actions.Navigate(), nav='combat', mechanic='jump')
        self.assertIn('boss', said[0].lower())
        self.assertEqual((slots['mechanic'], slots['mechanic_known'], slots['nav']), ('combat', True, None))

    async def test_finish_clears_the_active_flag(self):
        _, slots = await run(actions.Finish())
        self.assertEqual(slots, {'workflow_active': False})

    def test_every_action_has_a_unique_registered_name(self):
        from rasa_sdk import Action
        names = [cls().name() for cls in Action.__subclasses__() if cls.__module__ == actions.__name__]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(names), 22)
        self.assertNotIn('Collect', [cls.__name__ for cls in Action.__subclasses__()])


if __name__ == '__main__':
    unittest.main()


class BackAndStuckTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        ai.reset_client()
        patcher = patch.dict(os.environ, {'MECHANIC_COACH_OFFLINE': '1'})
        patcher.start()
        self.addCleanup(patcher.stop)
        actions._FAILS.clear()

    async def test_back_at_each_step_names_the_step_to_return_to(self):
        for action, step in [(actions.Symptom(), 'symptom'), (actions.Settings(), 'settings'), (actions.TargetTime(), 'target'),
                             (actions.RecordConstraints(), 'constraints'), (actions.ChooseOption(), 'choice'),
                             (actions.Confirm(), 'confirm'), (actions.Observation(), 'observation'), (actions.Feedback(), 'feedback')]:
            _, slots = await run(action, 'back', mechanic='jump')
            self.assertEqual(slots, {'input_valid': False, 'nav': 'back', 'resume_at': step}, action.name())

    async def test_back_at_the_first_step_explains_instead_of_doing_nothing(self):
        said, slots = await run(actions.PickMechanic(), 'back')
        self.assertIn("already at the start", said[0])
        self.assertEqual(slots, {'input_valid': False})

    async def test_navigate_back_forgets_exactly_what_the_returned_step_needs(self):
        for origin, forgotten in [('settings', {'symptom', 'symptom_known', 'settings', 'current_metrics'}),
                                  ('target', {'settings', 'current_metrics', 'target_value'}),
                                  ('confirm', {'target_value', 'options', 'needs_choice', 'proposed_metrics', 'decision'}),
                                  ('observation', {'decision', 'observed'})]:
            said, slots = await run(actions.Navigate(), nav='back', resume_at=origin, mechanic='jump')
            self.assertEqual({k for k, v in slots.items() if v is None} - {'nav'}, forgotten, origin)
            self.assertIn('step', said[0].lower())
        _, slots = await run(actions.Navigate(), nav='back', resume_at='symptom', mechanic='jump')
        self.assertFalse(slots['mechanic_known'])

    async def test_second_failure_in_a_row_shows_a_reply_that_works_and_the_way_out(self):
        said, _ = await run(actions.Settings(), 'banana', mechanic='jump')
        self.assertFalse(any('Copy this' in m or 'exactly this' in m for m in said))
        said, _ = await run(actions.Settings(), 'banana', mechanic='jump')
        self.assertTrue(any('420, 1, 600' in m and "'menu'" in m and "'back'" in m for m in said), said)

    async def test_a_good_answer_resets_the_stuck_counter(self):
        await run(actions.Settings(), 'banana', mechanic='jump')
        await run(actions.Settings(), '420, 1, 600', mechanic='jump')
        said, _ = await run(actions.Settings(), 'banana', mechanic='jump')
        self.assertFalse(any('Copy this' in m or 'exactly this' in m for m in said))

    async def test_every_example_is_accepted_by_its_own_step(self):
        for key in actions.mechanics.MECHANICS:
            mech = actions.mechanics.get(key)
            ex = actions.EXAMPLES[key]
            self.assertIsNotNone(mech.parse_symptom(ex['symptom']), (key, 'symptom'))
            settings = mech.settings_dict(actions.coach.numbers(ex['settings']))
            self.assertTrue(mechanics_in_range(mech, settings), (key, 'settings'))
            self.assertTrue(0 < float(ex['target']) <= mech.target_max, (key, 'target'))
            self.assertTrue(0 < actions.coach.numbers(ex['observation'])[0], (key, 'observation'))


    async def test_settings_errors_say_what_was_understood_and_what_is_needed(self):
        said, _ = await run(actions.Settings(), 'banana', mechanic='jump')
        self.assertIn("couldn't find any numbers", said[0])
        self.assertIn('420, 1, 600', said[0])
        said, _ = await run(actions.Settings(), '420, 1', mechanic='jump')
        self.assertIn('I found 2 numbers (420, 1) but I need 3', said[0])
        self.assertIn('Jump Z Velocity', said[0])
        said, _ = await run(actions.Settings(), '420, 0, 600', mechanic='jump')
        self.assertIn("Gravity Scale can't be 0", said[0])


class EvalFixTests(unittest.IsolatedAsyncioTestCase):
    """Regressions found by the agent evaluation (looping targets, loose option picks, off-topic and closing lines)."""
    STATE = dict(current_metrics=arc_metrics(420, 1, 600), mechanic='jump', symptom='too_floaty', target_value=0.3,
                 settings={'jump_velocity': 420.0, 'gravity_scale': 1.0, 'horizontal_speed': 600.0})

    def setUp(self):
        ai.reset_client()
        patcher = patch.dict(os.environ, {'MECHANIC_COACH_OFFLINE': '1'})
        patcher.start()
        self.addCleanup(patcher.stop)
        actions._FAILS.clear()

    async def test_the_target_hint_and_stuck_example_are_always_accepted(self):
        for key, mech in actions.mechanics.MECHANICS.items():
            numbers = actions.coach.numbers(actions.EXAMPLES[key]['settings'])
            settings = mech.settings_dict(numbers)
            for symptom in mech.directions:
                state = dict(mechanic=key, symptom=symptom, settings=settings, current_metrics=mech.current(settings))
                example = actions.TargetTime().example(tracker('', **state))
                self.assertIsNone(actions.target_problem(mech, tracker('', **state), float(example)), (key, symptom, example))
                said, got = await run(actions.TargetTime(), example, **state)
                self.assertTrue(got['input_valid'], (key, symptom, example))

    def test_option_picks_in_a_sentence(self):
        opts = [{'aliases': []}, {'aliases': []}, {'aliases': []}]
        for text, index in [('Number 1 works for me', 0), ('Option 3 works for me', 2), ("let's go with 2", 1),
                            ("I'll take option 3", 2), ('the second one', 1), ('2', 1)]:
            self.assertEqual(actions.options.pick_option(text, opts), index, text)
        for text in ['pick 2.5', 'take 25 damage', 'go with 0.3']:
            self.assertIsNone(actions.options.pick_option(text, opts), text)

    async def test_which_is_best_gets_a_reason_and_leaves_the_choice(self):
        _, slots = await run(actions.ProposeArc(), constraints={}, **{**self.STATE})
        said, got = await run(actions.ChooseOption(), 'which is best for a first boss?', options=slots['options'], **self.STATE)
        self.assertFalse(got['input_valid'])
        self.assertNotIn("I'd go with", said[0])
        self.assertIn('Your call', said[0])

    async def test_a_constraint_that_clashes_with_a_requirement_is_explained_once(self):
        state = {**self.STATE, 'current_metrics': arc_metrics(400, 2, 750), 'constraints': {'bounds': {'min_reach': 450}},
                 'settings': {'jump_velocity': 400.0, 'gravity_scale': 2.0, 'horizontal_speed': 750.0}}
        _, slots = await run(actions.ProposeArc(), **state)
        said, got = await run(actions.ChooseOption(), 'keep the reach', options=slots['options'], **state)
        self.assertFalse(got['input_valid'])
        self.assertNotIn('constraints', got)
        self.assertIn('clash', said[0])

    async def test_essay_and_thanks_get_a_kind_answer_without_losing_the_step(self):
        said, got = await run(actions.Settings(), 'can you write my essay for me?', mechanic='jump')
        self.assertEqual(got, {'input_valid': False})
        self.assertRegex(said[0], r"outside my quest list|Game mechanics are my thing")
        said, got = await run(actions.Settings(), "Thanks, that's all I needed", mechanic='jump')
        self.assertEqual(got, {'input_valid': False})
        self.assertIn("'menu'", said[0])

    async def test_a_wikipedia_hit_that_is_not_about_games_is_declined(self):
        page = {'title': 'Full moon', 'url': 'https://en.wikipedia.org/wiki/Full_moon',
                'extract': "The full moon is the lunar phase when the Moon appears fully illuminated from Earth's perspective."}
        with patch.object(actions.wiki, 'lookup', new=AsyncMock(return_value=page)):
            reply = await actions.concept_reply('what is a full moon?')
        self.assertIn("isn't a game-design term", reply)
        self.assertNotIn('Source: Wikipedia', reply)


def mechanics_in_range(mech, settings):
    return all(0 < settings[f.key] <= f.high for f in mech.settings)
