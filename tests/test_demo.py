from contextlib import redirect_stdout
import io
import json
import unittest
from unittest.mock import patch

from paper_receipts.demo import CASES, load_case, main, replay


class DemoTests(unittest.TestCase):
    def test_every_case_matches_trace_and_forbidden_actions(self):
        for name in CASES:
            with self.subTest(name=name):
                case = load_case(name)
                steps = list(replay(name))
                self.assertEqual(steps, list(replay(name)))
                self.assertEqual([row["result"] for row in steps], case["expect"])
                for key, value in case["final"].items():
                    self.assertEqual(steps[-1][key], value)
                for event, row in zip(case["events"], steps):
                    for rule in case["forbidden"]:
                        if rule == "resend":
                            self.assertLessEqual(max(row["calls"].values()), 1)
                        elif rule == "send_next":
                            self.assertEqual(row["calls"]["B1"], 0)
                        elif rule == "automatic_confirmation":
                            if row["phase"] == "confirmed" and row["before"] != "confirmed":
                                self.assertEqual(event, ["inspect", "confirmed"])
                        elif rule == "silent_reprint":
                            if row["calls"]["A2"]:
                                self.assertIn(["reprint", True], case["events"][:row["step"]])
                        else:
                            self.fail("unknown contract rule")

    def test_json_mode_includes_intermediate_counts(self):
        stream = io.StringIO()
        with redirect_stdout(stream):
            main(["lost-receipt", "--json"])
        rows = json.loads(stream.getvalue())
        self.assertEqual(rows[6]["receipt_calls"], 3)
        self.assertEqual(rows[6]["phase"], "sent_unconfirmed")
        self.assertEqual(rows[6]["calls"]["A1"], 1)
        self.assertTrue(rows[6]["held"])

    def test_interactive_safe_exit_and_explicit_reprint(self):
        for answers, count, phase in [
            (["later"], 0, "output_unknown"),
            (["confirmed"], 0, "confirmed"),
            (["checked", False], 0, "checked"),
            (["checked", True, "confirmed"], 1, "confirmed"),
        ]:
            with self.subTest(answers=answers):
                it = iter(answers)
                end = list(replay("unknown-output", choose=lambda _: next(it)))[-1]
                self.assertEqual(end["phase"], phase)
                self.assertEqual(end["calls"], {"A1": 1, "A2": count, "B1": 0})

    def test_eof_never_confirms_or_reprints(self):
        stream = io.StringIO()
        with patch("builtins.input", side_effect=EOFError), redirect_stdout(stream):
            main(["unknown-output", "--interactive"])
        self.assertIn("本轮不作决定", stream.getvalue())
        self.assertNotIn("A2 ×1", stream.getvalue())

    def test_two_letter_progress_waits_for_first_decision(self):
        steps = list(replay("two-letters"))
        self.assertEqual([r["calls"]["B1"] for r in steps], [0]*6 + [1]*4)
        self.assertEqual(steps[5]["held"], False)
        self.assertEqual(steps[6]["attempt"], "B1")
        stopped = list(replay("two-letters", choose=lambda _: "later"))
        self.assertEqual(stopped[-1]["calls"]["B1"], 0)
        self.assertTrue(stopped[-1]["held"])

    def test_no_path_argument(self):
        with self.assertRaises(ValueError):
            load_case("../private")
