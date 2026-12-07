"""Pure-logic checks: parsing, physics, OpenAI and Wikipedia plumbing (all network mocked).

From the project directory: .venv/bin/python -m unittest discover -s tests -p 'test_*.py' -k logic
or simply:                  .venv/bin/python -m unittest discover -s tests -p test_logic.py
"""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from actions import ai, extract, wiki
from actions.coach import (arc_metrics, numbers, parse_decision, parse_observation, parse_positive,
                           parse_settings, parse_symptom, solve_preserving_height, speed_for_same_reach,
                           verify_observation)

ONLINE = {'OPENAI_API_KEY': 'test', 'MECHANIC_COACH_OFFLINE': '0'}


def fake_openai(content):
    """Patch ai.AsyncOpenAI with a client whose chat completion returns `content` (or raises it)."""
    create = AsyncMock(side_effect=content if isinstance(content, Exception) else None,
                       return_value=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))]))
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    return patch.object(ai, 'AsyncOpenAI', return_value=client), create


class PhysicsTests(unittest.TestCase):
    def test_parsing(self):
        self.assertEqual(parse_settings('420, 1, 600'), (420, 1, 600))
        self.assertEqual(parse_settings('Jump Z 420 gravity scale 1 speed 600'), (420, 1, 600))
        for value in ['420, 1', '420, 0, 600', '-420, 1, 600', 'banana']:
            self.assertIsNone(parse_settings(value))
        self.assertEqual(parse_positive('.30', maximum=10), .30)
        self.assertIsNone(parse_positive('0.3 and 0.4', maximum=10))
        self.assertEqual(parse_observation('0.31 seconds, 88 units'), (.31, 88))
        self.assertIsNone(parse_observation('0.31'))

    def test_labelled_settings_in_any_order(self):
        self.assertEqual(parse_settings('speed 600, jump z velocity 420, gravity scale 1.5'), (420, 1.5, 600))
        self.assertEqual(parse_settings('Max walk speed is 500, gravity = 2, jump z: 700'), (700, 2, 500))

    def test_milliseconds(self):
        self.assertEqual(numbers('310ms, 88 units'), [0.31, 88])
        self.assertEqual(parse_observation('310 ms and 88'), (0.31, 88))
        self.assertEqual(parse_positive('300 milliseconds', maximum=10), 0.3)
        self.assertEqual(numbers('0.31s, 88 msg'), [0.31, 88])

    def test_symptom(self):
        self.assertEqual(parse_symptom('it feels too floaty'), 'too_floaty')
        self.assertEqual(parse_symptom('the jump hangs too long'), 'too_floaty')
        self.assertEqual(parse_symptom('too sharp and fast'), 'too_sharp')
        self.assertIsNone(parse_symptom('the arc changes shape'))       # "change" must not read as "hang"
        self.assertIsNone(parse_symptom('not floaty, but sharp'))       # negation: leave it to the model
        self.assertIsNone(parse_symptom('floaty and sharp'))
        self.assertIsNone(parse_symptom('it feels weird'))

    def test_decision(self):
        for text, expected in [('yes', 'applied'), ('yes applied', 'applied'), ('ready!', 'applied'),
                               ('no', 'declined'), ('nope, stop', 'declined'), ('not yet', None),
                               ('yes no', None), ('banana', None)]:
            self.assertEqual(parse_decision(text), expected, text)

    def test_current_arc(self):
        metrics = arc_metrics(420, 1, 600)
        self.assertAlmostEqual(metrics['apex_time'], 0.428571, places=5)
        self.assertAlmostEqual(metrics['height'], 90, places=6)
        self.assertAlmostEqual(metrics['airtime'], 0.857142, places=5)
        self.assertAlmostEqual(metrics['horizontal_reach'], 514.2857, places=3)

    def test_solve_preserves_height(self):
        proposal = solve_preserving_height(90, .30, 600)
        self.assertAlmostEqual(proposal['jump_velocity'], 600)
        self.assertAlmostEqual(proposal['gravity_scale'], 2.040816, places=5)
        self.assertAlmostEqual(proposal['height'], 90)
        self.assertAlmostEqual(proposal['horizontal_reach'], 360)
        rebuilt = arc_metrics(proposal['jump_velocity'], proposal['gravity_scale'], 600)
        self.assertAlmostEqual(rebuilt['height'], 90)
        self.assertAlmostEqual(rebuilt['apex_time'], .30)

    def test_speed_for_same_reach(self):
        old, new = arc_metrics(420, 1, 600), solve_preserving_height(90, .30, 600)
        speed = speed_for_same_reach(old['horizontal_reach'], new['airtime'])
        self.assertAlmostEqual(speed * new['airtime'], old['horizontal_reach'])
        self.assertAlmostEqual(speed, 857.142857, places=5)

    def test_verification_branches(self):
        expected = solve_preserving_height(90, .30, 600)
        self.assertEqual(verify_observation(expected, .31, 88)['diagnosis'], 'matched')
        self.assertEqual(verify_observation(expected, .40, 90)['diagnosis'], 'timing_mismatch')
        self.assertEqual(verify_observation(expected, .30, 65)['diagnosis'], 'height_mismatch')
        self.assertEqual(verify_observation(expected, .45, 65)['diagnosis'], 'both_mismatch')


class AITests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        ai.reset_client()

    async def test_missing_key_and_offline_use_fallback(self):
        with patch.dict(os.environ, {'OPENAI_API_KEY': '', 'MECHANIC_COACH_OFFLINE': '0'}), patch.object(ai, 'AsyncOpenAI') as client:
            self.assertEqual(await ai.explain('arc_tradeoff', {}, 'Fallback'), 'Fallback')
            self.assertIsNone(await ai.extract('x', {}, '', 'text'))
            client.assert_not_called()
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'test', 'MECHANIC_COACH_OFFLINE': '1'}), patch.object(ai, 'AsyncOpenAI') as client:
            self.assertEqual(await ai.explain('arc_tradeoff', {}, 'Fallback'), 'Fallback')
            client.assert_not_called()

    async def test_sdk_request_success_and_client_reuse(self):
        patcher, create = fake_openai('The shorter arc reduces gap reach.')
        with patch.dict(os.environ, ONLINE), patcher as client_class:
            self.assertEqual(await ai.explain('arc_tradeoff', {'height': 90}, 'Fallback'), 'The shorter arc reduces gap reach.')
            await ai.explain('arc_tradeoff', {'height': 90}, 'Fallback')
        self.assertIn('90', create.call_args.kwargs['messages'][1]['content'])
        self.assertEqual(client_class.call_count, 1)    # one client for both turns

    async def test_extract_sends_strict_schema_and_parses(self):
        patcher, create = fake_openai('{"symptom": "too_sharp"}')
        with patch.dict(os.environ, ONLINE), patcher:
            data = await ai.extract('jump_symptom', {'symptom': {'type': 'string'}}, 'Field: symptom.', 'x' * 900)
        self.assertEqual(data, {'symptom': 'too_sharp'})
        fmt = create.call_args.kwargs['response_format']['json_schema']
        self.assertTrue(fmt['strict'])
        self.assertEqual(fmt['schema']['required'], ['symptom'])
        self.assertFalse(fmt['schema']['additionalProperties'])
        self.assertEqual(len(create.call_args.kwargs['messages'][1]['content']), ai.MAX_INPUT_CHARS)

    async def test_extract_rejects_bad_json(self):
        for reply in ['not json', '[1, 2]']:
            patcher, _ = fake_openai(reply)
            with patch.dict(os.environ, ONLINE), patcher:
                self.assertIsNone(await ai.extract('x', {}, '', 'text'))

    async def test_http_error_is_private(self):
        def respond(request):
            return httpx.Response(403, json={'error': {'message': 'secret-detail', 'type': 'test', 'code': 'denied'}})
        client = ai.AsyncOpenAI(api_key='test', max_retries=0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)))
        with patch.dict(os.environ, ONLINE), patch.object(ai, 'AsyncOpenAI', return_value=client):
            _, reason = await ai.ask('arc_tradeoff', {})
        self.assertIn('HTTP 403', reason)
        self.assertNotIn('secret-detail', reason)


class ExtractTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        ai.reset_client()

    async def test_deterministic_path_never_calls_the_model(self):
        with patch.dict(os.environ, ONLINE), patch.object(ai, 'extract', new=AsyncMock()) as model:
            self.assertEqual(await extract.settings('420, 1, 600'), (420, 1, 600))
            self.assertEqual(await extract.observation('0.31, 88'), (.31, 88))
            self.assertEqual(await extract.target_time('0.3'), .3)
            self.assertEqual(await extract.symptom('too floaty'), 'too_floaty')
            self.assertEqual(await extract.decision('yes'), 'applied')
        model.assert_not_called()

    async def test_model_reads_messy_settings(self):
        text = 'my jump z is 420 and gravity is default, I run at 600'
        reply = {'jump_velocity': 420, 'gravity_scale': 1.0, 'horizontal_speed': 600}
        with patch.object(ai, 'extract', new=AsyncMock(return_value=reply)):
            self.assertEqual(await extract.settings(text), (420, 1.0, 600))

    async def test_model_cannot_invent_values(self):
        text = 'my jump z is 420 and I run at 600'
        invented = {'jump_velocity': 420, 'gravity_scale': 1.0, 'horizontal_speed': 600}   # "default" never said
        with patch.object(ai, 'extract', new=AsyncMock(return_value=invented)):
            self.assertIsNone(await extract.settings(text))
        with patch.object(ai, 'extract', new=AsyncMock(return_value={'jump_velocity': 420, 'gravity_scale': 1, 'horizontal_speed': 900})):
            self.assertIsNone(await extract.settings('420, gravity default, 600'))

    async def test_model_output_still_range_checked(self):
        with patch.object(ai, 'extract', new=AsyncMock(return_value={'jump_velocity': 420, 'gravity_scale': 0, 'horizontal_speed': 600})):
            self.assertIsNone(await extract.settings('jump 420, gravity zero 0, run 600 uu'))

    async def test_model_handles_units_and_nulls(self):
        with patch.object(ai, 'extract', new=AsyncMock(return_value={'apex_time': 0.31, 'height': 88})):
            self.assertEqual(await extract.observation('apex took 310 milliseconds and rose 88 units, maybe'), (.31, 88))
        with patch.object(ai, 'extract', new=AsyncMock(return_value={'apex_time': None, 'height': 88})):
            self.assertIsNone(await extract.observation('about 88 units high'))

    async def test_model_choices(self):
        with patch.object(ai, 'extract', new=AsyncMock(return_value={'symptom': 'too_sharp'})):
            self.assertEqual(await extract.symptom('not floaty, it is too punchy'), 'too_sharp')
        with patch.object(ai, 'extract', new=AsyncMock(return_value={'symptom': 'unclear'})):
            self.assertIsNone(await extract.symptom('it feels weird'))
        with patch.object(ai, 'extract', new=AsyncMock(return_value={'decision': 'applied'})):
            self.assertEqual(await extract.decision('all compiled, go ahead'), 'applied')
        with patch.object(ai, 'extract', new=AsyncMock(return_value={'decision': 'maybe'})):
            self.assertIsNone(await extract.decision('hmm'))

    async def test_offline_degrades_to_none(self):
        with patch.dict(os.environ, {'OPENAI_API_KEY': '', 'MECHANIC_COACH_OFFLINE': '0'}):
            self.assertIsNone(await extract.settings('jump z is four twenty'))
            self.assertIsNone(await extract.symptom('it feels weird'))


class WikiTests(unittest.IsolatedAsyncioTestCase):
    def test_concept_term(self):
        self.assertEqual(wiki.concept_term('what is coyote time?'), 'coyote time')
        self.assertEqual(wiki.concept_term("What's a hitbox"), 'hitbox')
        self.assertEqual(wiki.concept_term('define variable jump height'), 'variable jump height')
        self.assertEqual(wiki.concept_term('tell me about root motion.'), 'root motion')
        for own in ['what is time to apex', 'explain horizontal reach', 'what is gravity scale?', 'what is this',
                    'explain why that changes', 'how does this preserve height', 'why change both values?']:
            self.assertIsNone(wiki.concept_term(own), own)

    def test_shorten(self):
        text = 'First sentence. Second one here. Third is dropped.'
        self.assertEqual(wiki.shorten(text), 'First sentence. Second one here.')
        self.assertTrue(wiki.shorten('word ' * 300).endswith('…'))
        self.assertLessEqual(len(wiki.shorten('word ' * 300)), 451)

    @staticmethod
    def transport(pages, hits=()):
        """pages: {title: summary json}; hits: (key, title, excerpt-html) search results."""
        def respond(request):
            path = request.url.path
            if path.startswith('/api/rest_v1/page/summary/'):
                title = path.rsplit('/', 1)[1]
                return httpx.Response(200, json=pages[title]) if title in pages else httpx.Response(404, json={})
            if path == '/w/rest.php/v1/search/page':
                return httpx.Response(200, json={'pages': [{'key': key, 'title': title, 'excerpt': excerpt}
                                                           for key, title, excerpt in hits]})
            return httpx.Response(500)
        return httpx.MockTransport(respond)

    @staticmethod
    def page(title, extract, kind='standard'):
        return {'type': kind, 'title': title, 'extract': extract,
                'content_urls': {'desktop': {'page': f'https://en.wikipedia.org/wiki/{title.replace(" ", "_")}'}}}

    async def lookup(self, term, pages, hits=()):
        with patch.dict(os.environ, {'MECHANIC_COACH_OFFLINE': '0'}):
            return await wiki.lookup(term, transport=self.transport(pages, hits))

    async def test_direct_hit(self):
        pages = {'Hitbox': self.page('Hitbox', 'A hitbox is an invisible shape used for collision detection.')}
        result = await self.lookup('hitbox', pages)
        self.assertEqual(result['title'], 'Hitbox')
        self.assertEqual(result['url'], 'https://en.wikipedia.org/wiki/Hitbox')

    async def test_search_hit_must_contain_the_whole_phrase(self):
        pages = {'Coyote': self.page('Coyote', 'The coyote is a species of canine native to North America.'),
                 'Coyote_time': self.page('Coyote time', 'Coyote time is a grace period in platform games after leaving a ledge.')}
        wrong = await self.lookup('coyote time', {'Coyote': pages['Coyote']},
                                  hits=[('Coyote', 'Coyote', 'The <span>coyote</span> is a species of canine')])
        right = await self.lookup('coyote time', pages,
                                  hits=[('Coyote', 'Coyote', 'The coyote is a species of canine'),
                                        ('Coyote_time', 'Coyote time', 'Coyote time is a grace period')])
        self.assertIsNone(wrong)
        self.assertEqual(right['title'], 'Coyote time')

    async def test_redirect_into_unrelated_page_falls_back_to_the_matching_excerpt(self):
        # Live: "coyote time" redirects into the video-game glossary, whose summary never mentions it.
        # "hitbox" redirects into Collision detection. Both have a matching passage in the full-text search.
        glossary = self.page('Glossary of video game terms', 'This is a glossary of terms used in video games.')
        excerpt = 'Coyote time A game mechanic that grants players the ability to jump for a <span>brief</span> period'
        result = await self.lookup('coyote time', {'Coyote_time': glossary, 'Glossary_of_video_game_terms': glossary},
                                   hits=[('Coyote_vs._Acme', 'Coyote vs. Acme', 'Coyote vs. Acme is a 2026 comedy film'),
                                         ('Glossary_of_video_game_terms', 'Glossary of video game terms', excerpt)])
        self.assertEqual(result['title'], 'Glossary of video game terms')
        self.assertTrue(result['extract'].startswith('Coyote time A game mechanic that grants'))
        self.assertNotIn('<', result['extract'])
        self.assertEqual(result['url'], 'https://en.wikipedia.org/wiki/Glossary_of_video_game_terms')

    async def test_no_matching_passage_means_no_source(self):
        glossary = self.page('Glossary of video game terms', 'This is a glossary of terms used in video games.')
        self.assertIsNone(await self.lookup('coyote time', {'Coyote_time': glossary},
                                            hits=[('Wile_E._Coyote', 'Wile E. Coyote', 'cartoon characters first appearing in 1949')]))

    async def test_disambiguation_missing_and_errors(self):
        pages = {'Mercury': self.page('Mercury', 'Mercury may refer to:', kind='disambiguation')}
        self.assertIsNone(await self.lookup('mercury', pages))
        self.assertIsNone(await self.lookup('nothing here', {}))
        def boom(request):
            raise httpx.ConnectError('down')
        with patch.dict(os.environ, {'MECHANIC_COACH_OFFLINE': '0'}):
            self.assertIsNone(await wiki.lookup('hitbox', transport=httpx.MockTransport(boom)))

    async def test_offline_skips_network(self):
        def fail(request):
            raise AssertionError('network used in offline mode')
        with patch.dict(os.environ, {'MECHANIC_COACH_OFFLINE': '1'}):
            self.assertIsNone(await wiki.lookup('hitbox', transport=httpx.MockTransport(fail)))


if __name__ == '__main__':
    unittest.main()
