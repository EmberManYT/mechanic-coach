"""Tempo's voice: one consistent playful game-guide, plain words, honest about being a bot (Session 12 persona)."""
import re
import unittest
from pathlib import Path

import yaml

from actions import actions, ai, mechanics

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = yaml.safe_load((ROOT / "domain.yml").read_text())
BANNED = re.compile(r"enter exactly|invalid input|error:|exception|traceback|demo\b|prototype|trial version|"
                    r"as an ai|i'm just|unable to process|undefined|null\b", re.I)


def all_bot_texts():
    for name, variants in DOMAIN["responses"].items():
        for variant in variants:
            yield name, variant["text"]
    for key, mech in mechanics.MECHANICS.items():
        for text in (*mech.start_texts, mech.symptom_retry, mech.settings_error, mech.target_error,
                     mech.target_range_error, mech.observed_error, *(m for _, m in mech.directions.values()),
                     *mech.hints.values(), mech.tradeoff_fallback):
            yield f"{key}", text
    for text in (actions.GREETING, actions.INTRO, actions.OUTSIDE_FALLBACK, actions.OUTSIDE_HINT, actions.CHOOSE_AGAIN):
        yield "constant", text


class VoiceTests(unittest.TestCase):
    def test_no_robotic_or_off_brand_phrases_anywhere(self):
        for name, text in all_bot_texts():
            self.assertIsNone(BANNED.search(text), f"{name}: {text}")

    def test_the_bot_has_a_name_and_says_it_is_a_bot(self):
        self.assertIn("Tempo", actions.GREETING)
        self.assertIn("bot", actions.GREETING)
        self.assertIn("Tempo", actions.INTRO)
        self.assertRegex(actions.INTRO, r"\bbot\b")

    def test_first_message_is_short_open_and_says_what_it_can_do(self):
        self.assertLess(len(actions.GREETING), 330)
        for word in ("jump", "boss fight", "dash", "run"):
            self.assertIn(word, actions.GREETING)
        self.assertIn("tune my jump", actions.GREETING)

    def test_persona_prompt_pins_one_concrete_adjective(self):
        self.assertIn("Tempo", ai.SYSTEM)
        self.assertIn("playful", ai.SYSTEM)
        self.assertIn("never mocking", ai.SYSTEM)
        for key in mechanics.MECHANICS:
            self.assertIn(mechanics.get(key).title.split()[0], ai.SYSTEM + " jump boss dash run")

    def test_each_response_varies_or_covers_every_mechanic(self):
        for name, variants in DOMAIN["responses"].items():
            conditional = [v for v in variants if v.get("condition")]
            plain = [v for v in variants if not v.get("condition")]
            if name in ("utter_ask_symptom", "utter_ask_settings", "utter_ask_target_time", "utter_ask_constraints",
                        "utter_ask_confirmation", "utter_ask_observation"):
                covered = {c["condition"][0]["value"] for c in conditional}
                self.assertEqual(covered, set(mechanics.MECHANICS), name)
                self.assertTrue(plain, f"{name} needs a default")
            else:
                self.assertGreaterEqual(len(variants), 2, name)

    def test_every_mechanic_text_has_variations_and_an_example(self):
        for key, mech in mechanics.MECHANICS.items():
            self.assertGreaterEqual(len(mech.start_texts), 2, key)
            self.assertRegex(mech.settings_error, r"Example: [\d., ]+\.", key)
            self.assertIn("No game open", mech.settings_error, key)
            self.assertRegex(mech.target_error, r"like [\d.]+\.", key)

    def test_jargon_in_asks_is_explained_in_plain_words(self):
        asks = {v["text"] for v in DOMAIN["responses"]["utter_ask_settings"]}
        text = " ".join(asks)
        for gloss in ("how hard the jump launches you", "how hard the world pulls you down", "how quickly you speed up",
                      "seconds before you can dash again"):
            self.assertIn(gloss, text)

    def test_every_ask_tells_a_first_timer_what_to_say(self):
        for name in ("utter_ask_symptom", "utter_ask_settings", "utter_ask_target_time", "utter_ask_observation"):
            for variant in DOMAIN["responses"][name]:
                if variant.get("condition"):
                    self.assertTrue(re.search(r"\d|floaty|sharp|fast|drag|short|far|sluggish|abrupt", variant["text"]), variant["text"])


if __name__ == "__main__":
    unittest.main()
