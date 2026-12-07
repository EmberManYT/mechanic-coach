"""Guards for the Rasa e2e files, run offline. The e2e runner finds a step by its user text, so a case that repeats
the same user message asserts against the wrong turn; these checks catch that and other typos before a long run."""
import collections
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
FILES = [ROOT / "tests" / "e2e_test_cases.yml", ROOT / "tests" / "e2e_knowledge_test_cases.yml"]
DOMAIN = yaml.safe_load((ROOT / "domain.yml").read_text())
FLOWS = yaml.safe_load((ROOT / "data" / "flows.yml").read_text())["flows"]
ACTIONS = set(DOMAIN["actions"])


def cases():
    for path in FILES:
        for case in yaml.safe_load(path.read_text())["test_cases"]:
            yield path.name, case


class E2eLintTests(unittest.TestCase):
    def test_case_names_are_unique(self):
        names = [c["test_case"] for _, c in cases()]
        self.assertEqual([n for n, k in collections.Counter(names).items() if k > 1], [])

    def test_no_case_repeats_a_user_message(self):
        for _, case in cases():
            texts = [s["user"] for s in case["steps"]]
            self.assertEqual([t for t, k in collections.Counter(texts).items() if k > 1], [], case["test_case"])

    def test_assertions_refer_to_things_that_exist(self):
        slots = set(DOMAIN["slots"])
        for _, case in cases():
            for step in case["steps"]:
                for assertion in step.get("assertions", []):
                    for kind, value in assertion.items():
                        if kind == "bot_uttered":
                            if "utter_name" in value:
                                self.assertIn(value["utter_name"], DOMAIN["responses"], case["test_case"])
                            if "text_matches" in value:
                                re.compile(value["text_matches"])
                        elif kind in ("slot_was_set", "slot_was_not_set"):
                            for slot in value:
                                self.assertIn(slot["name"], slots, case["test_case"])
                        elif kind in ("flow_started", "flow_completed"):
                            flow = value["flow_id"] if isinstance(value, dict) else value
                            self.assertIn(flow, FLOWS, case["test_case"])
                        elif kind == "action_executed":
                            self.assertIn(value, ACTIONS, case["test_case"])

    def test_every_flow_next_target_and_slot_exists(self):
        flow = FLOWS["tune_mechanic"]["steps"]
        ids = {s["id"] for s in flow if "id" in s}
        slots = set(DOMAIN["slots"])
        for step in flow:
            nxt = step.get("next")
            for branch in (nxt if isinstance(nxt, list) else [{"then": nxt}] if nxt else []):
                target = branch.get("then") or branch.get("else")
                if isinstance(target, str) and target not in ("END",):
                    self.assertIn(target, ids, step)
                for name in re.findall(r"slots\.(\w+)", branch.get("if", "")):
                    self.assertIn(name, slots, step)


if __name__ == "__main__":
    unittest.main()
