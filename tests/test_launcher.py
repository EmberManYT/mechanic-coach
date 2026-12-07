"""The launcher trains, then opens Rasa Inspector (subprocess mocked: nothing is started).

From the project directory: .venv/bin/python -m unittest discover -s tests -p test_launcher.py
"""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import mechanic_coach


class LauncherTests(unittest.TestCase):
    def run_main(self, *argv, env=None, returncodes=(0, 0)):
        env = {'RASA_LICENSE': 'test', 'OPENAI_API_KEY': 'test-key', 'MECHANIC_COACH_OFFLINE': '0', **(env or {})}
        results = iter(returncodes)
        with patch.dict(os.environ, env), patch.object(mechanic_coach, 'load_dotenv'), \
                patch.object(mechanic_coach.subprocess, 'run') as run:
            run.side_effect = lambda *a, **k: type('Done', (), {'returncode': next(results)})()
            code = None
            try:
                mechanic_coach.main(list(argv))
            except SystemExit as exit_:
                code = exit_.code
        return [call.args[0] for call in run.call_args_list], code

    def test_trains_then_opens_inspector(self):
        commands, code = self.run_main()
        self.assertIsNone(code)
        self.assertEqual([c[3] for c in commands], ['train', 'run'])
        self.assertIn('--inspect', commands[1])
        self.assertEqual(commands[1][commands[1].index('--credentials') + 1], 'credentials.yml')
        self.assertEqual(commands[0][-2:], ['--fixed-model-name', 'mechanic-coach'])
        inspect = commands[1]
        self.assertEqual(inspect[inspect.index('--model') + 1], str(ROOT / 'models' / 'mechanic-coach.tar.gz'))
        self.assertEqual(inspect[inspect.index('--endpoints') + 1], 'endpoints.yml')
        self.assertEqual(inspect[inspect.index('--interface') + 1], '127.0.0.1')    # API never on the LAN
        self.assertNotIn('--port', inspect)
        self.assertNotIn('shell', [part for command in commands for part in command])

    def test_port_and_skip_train(self):
        with patch.object(Path, 'exists', return_value=True):
            commands, _ = self.run_main('--skip-train', '--port', '5008')
        self.assertEqual(len(commands), 1)
        self.assertEqual(commands[0][3], 'run')
        self.assertEqual(commands[0][-2:], ['--port', '5008'])

    def test_skip_train_without_a_model_stops(self):
        with patch.object(Path, 'exists', return_value=False):
            commands, code = self.run_main('--skip-train')
        self.assertEqual(commands, [])
        self.assertIn('No trained model', code)

    def test_failed_training_does_not_open_inspector(self):
        commands, code = self.run_main(returncodes=(2,))
        self.assertEqual(code, 2)
        self.assertEqual(len(commands), 1)

    def test_offline_flag_and_missing_license(self):
        with patch.dict(os.environ, {'RASA_LICENSE': 'test', 'MECHANIC_COACH_OFFLINE': '0', 'OPENAI_API_KEY': 'test-key'}), \
                patch.object(mechanic_coach, 'load_dotenv'), patch.object(mechanic_coach.subprocess, 'run') as run:
            run.return_value.returncode = 0
            mechanic_coach.main(['--offline'])
            self.assertEqual(os.environ['MECHANIC_COACH_OFFLINE'], '1')
        _, code = self.run_main(env={'RASA_LICENSE': ''})
        self.assertIn('RASA_LICENSE is missing', code)

    def test_training_needs_an_openai_key_for_the_glossary_embeddings(self):
        commands, code = self.run_main(env={'OPENAI_API_KEY': ''})
        self.assertEqual(commands, [])
        self.assertIn('OPENAI_API_KEY is missing', code)
        with patch.object(Path, 'exists', return_value=True):
            commands, code = self.run_main('--skip-train', env={'OPENAI_API_KEY': ''})
        self.assertEqual(len(commands), 1)      # reusing a trained model needs no key at launch


if __name__ == '__main__':
    unittest.main()
