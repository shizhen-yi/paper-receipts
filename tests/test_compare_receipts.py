from contextlib import redirect_stdout
import io
import unittest
from unittest.mock import patch

from checks.build_demo import HTML
from checks.compare_receipts import compare, main
from paper_receipts.demo import replay


class ComparisonTests(unittest.TestCase):
    def test_same_cutoff_and_distinct_call_counts(self):
        data = compare(HTML.read_text(encoding="utf-8"))
        self.assertEqual(data, {
            "lost": (1, 2), "send_sync": (2, 3), "check": (2, 3),
            "paper_sync": (3, 4), "sends_a": (1, 1), "sends_b": (0, 0),
            "b_receipts": (4, 5),
        })

    def test_stale_browser_snapshot_is_rejected(self):
        page = HTML.read_text(encoding="utf-8")
        damaged = page.replace('"receipts":1}', '"receipts":8}', 1)
        self.assertNotEqual(page, damaged)
        with self.assertRaisesRegex(ValueError, "Stale demo"):
            compare(damaged)

    def test_local_confirmation_must_still_be_pending(self):
        rows = list(replay("lost-receipt"))
        next(r for r in rows if r["result"] == "confirmed")["pending"] = []
        with patch("checks.compare_receipts.replay", return_value=rows):
            with self.assertRaisesRegex(ValueError, "local check"):
                compare(HTML.read_text(encoding="utf-8"))

    def test_invalid_send_or_sync_counts_stop_the_comparison(self):
        for key, invalid in [("receipt_calls", 0), ("receipt_calls", 999),
                             ("A1", 99), ("A2", 1), ("B1", 1)]:
            with self.subTest(key=key, invalid=invalid):
                rows = list(replay("lost-receipt"))
                target = rows[-1] if key == "receipt_calls" else rows[-1]["calls"]
                target[key] = invalid
                with patch("checks.compare_receipts.replay", return_value=rows):
                    with self.assertRaisesRegex(ValueError, "count in CLI"):
                        compare(HTML.read_text(encoding="utf-8"))

    def test_output_in_both_languages(self):
        for args, label, tail in [([], "查纸结果已同步", "第 5 次"),
                                  (["--lang", "en"], "Paper check synced", "paper check #5")]:
            with self.subTest(args=args), redirect_stdout(io.StringIO()) as output:
                main(args)
                self.assertRegex(output.getvalue(), r"3\s+/\s+4\s+" + label)
                self.assertIn(tail, output.getvalue())
