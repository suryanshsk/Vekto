import unittest
from unittest.mock import patch

from core.router import classify_intent, classify_local_intent
from core.security import ALLOWED_BROWSER_SHORTCUTS


class InstantRouterTests(unittest.TestCase):
    def test_scroll_commands_bypass_model(self):
        cases = {
            "scroll up": 3,
            "please scroll down a bit please": -2,
            "scroll down 5 notches": -5,
        }
        with patch("core.router.ask_llm", side_effect=AssertionError("unexpected model call")):
            for command, amount in cases.items():
                with self.subTest(command=command):
                    decision = classify_intent(command)
                    self.assertEqual((decision.route, decision.action, decision.amount), ("local_os", "scroll", amount))

    def test_simple_browser_controls_use_only_allowed_shortcuts(self):
        cases = {
            "next tab": "next_tab",
            "switch to previous tab": "previous_tab",
            "open a new tab": "new_tab",
            "press cmd+t": "new_tab",
        }
        with patch("core.router.ask_llm", side_effect=AssertionError("unexpected model call")):
            for command, shortcut in cases.items():
                with self.subTest(command=command):
                    decision = classify_intent(command)
                    self.assertEqual(decision.action, "browser_shortcut")
                    self.assertEqual(decision.value, shortcut)
                    self.assertIn(decision.value, ALLOWED_BROWSER_SHORTCUTS)

    def test_ambiguous_scroll_phrase_falls_through_to_model(self):
        with patch("core.router.lookup_installed_app", return_value=None):
            decision = classify_local_intent("scroll down after searching")
        self.assertIsNone(decision)


if __name__ == "__main__":
    unittest.main()
