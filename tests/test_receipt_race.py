"""Public replay data must match the SQLite and mailbox exercise."""

import unittest

from checks.receipt_race import PAGE, build, render


class ReceiptRace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = build()

    def test_preserve_order_and_do_not_reprint(self):
        for version, choices in self.data.items():
            for paper, rows in choices.items():
                with self.subTest(version=version, paper=paper):
                    self.assertEqual([r["pending"] for r in rows],
                                     [["output_unknown", paper], [paper], [], []])
                    self.assertEqual([r["accepted"] for r in rows],
                                     [["output_unknown"]] * 2 + [["output_unknown", paper]] * 2)
                    self.assertEqual([r["a_calls"] for r in rows], [1, 2, 3, 3])
                    self.assertEqual([r["a_released"] for r in rows], [False, False, True, True])
                    self.assertEqual([r["b_sends"] for r in rows], [0, 0, 0, 1])
                    for r in rows:
                        self.assertEqual((r["a_sends"], r["x_sends"], r["paper"]), (1, 1, paper))

    def test_other_desk_gets_its_turn(self):
        for version, first in (("previous", 0), ("isolated", 1)):
            for rows in self.data[version].values():
                self.assertEqual([r["x_calls"] for r in rows], [first, 1, 1, 1])
                self.assertEqual(rows[0]["x_pending"], [] if first else ["sent_unconfirmed"])
                self.assertEqual(rows[0]["results"], ["retry_receipt", "synced"] if first
                                 else ["stale_version", "skipped"])
                self.assertEqual(rows[1]["results"], ["synced", "idle" if first else "synced"])
                self.assertEqual(rows[2]["results"], ["synced", "idle"])

    def test_page_matches_fresh_results(self):
        source = PAGE.read_text(encoding="utf-8")
        self.assertEqual(source, render(source, self.data))
