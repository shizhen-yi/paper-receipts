import json
import unittest

from checks.build_demo import build, HTML, render, START
from paper_receipts.lab import DAY, Lab, Ticket
from paper_receipts.model import Blocked
from paper_receipts.runner import Runner
from paper_receipts.store import Store


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.close)
        self.lab = Lab(self.store)
        self.box = self.lab.box
        self.tick = self.lab.runner.tick
        self.clock = self.lab.clock

    def test_Q11_target_and_explicit_opt_in(self):
        self.assertEqual(self.box.targets["K1"], self.box.targets["K2"])
        for name, consent in (("K2", True), ("", True), ("K1", 1), ("K1", False)):
            with self.assertRaises(Blocked):
                self.box.enable(name, consent=consent)
            self.assertEqual(self.tick(), "empty")
        self.lab.start()
        self.box.connected = "K2"
        self.assertEqual(self.tick(), "empty")
        self.assertFalse(self.box.downloads)
        self.box.connected = "K1"
        self.assertEqual(self.tick(), "sent_unconfirmed")
        self.assertEqual(self.lab.printer.calls, {"A1": 1})

    def test_Q11_earlier_scheduled_equal_time_resume(self):
        self.box.create("Scheduled", delay=10)
        self.box.enable("K1", consent=True)
        self.box.create("Equal")
        self.clock.advance(1)
        self.box.create("BeforePause")
        self.clock.advance(10)
        self.assertEqual(self.box.ready(self.clock.now), ["BeforePause"])
        self.box.pause()
        self.box.enable("K1", consent=True)
        self.assertEqual(self.tick(), "empty")
        self.assertFalse(self.box.downloads)

    def test_Q11_rotation_and_revocation_after_download(self):
        self.lab.start()
        original = self.box.download

        def revoke_at_download(name):
            original(name)
            self.box.revoke()

        self.box.download = revoke_at_download
        with self.assertRaises(Blocked):
            self.tick()
        self.assertFalse(self.lab.printer.calls)
        self.assertFalse(self.box.claims)
        self.box.generation += 1
        with self.assertRaises(Blocked):
            self.box.enable("K1", consent=True)

    def test_Q11_one_store_two_executors(self):
        self.lab.start()
        self.lab.printer.next_fault = "partial"
        self.assertEqual(self.tick(), "output_unknown")
        other = Runner(self.store, self.box, self.lab.printer, self.clock, owner="mobile")
        self.assertEqual(other.tick(), "held")
        with self.assertRaises(Blocked):
            self.lab.start()
        self.assertEqual(self.lab.printer.calls, {"A1": 1})

    def test_Q12_boundary_recovery_and_retirement(self):
        with self.assertRaisesRegex(Blocked, "expired"):
            Ticket(0, 1).exchange(600, 1, "first")
        ticket = Ticket(0, 1)
        self.assertEqual(ticket.exchange(599, 1, "first"), "bound")
        self.assertEqual(ticket.exchange(601, 1, "first"), "recovered")
        self.assertEqual(ticket.exchange(599 + DAY, 1, "first"), "recovered")
        for args in ((600 + DAY, 1, "first"), (601, 2, "first"), (601, 1, "second")):
            with self.assertRaises(Blocked):
                ticket.exchange(*args)
        ticket.revoked = True
        with self.assertRaises(Blocked):
            ticket.exchange(601, 1, "first")
        self.assertEqual(ticket.client, "first")

    def test_Q13_cancel_before_and_after_claim(self):
        self.lab.start()
        self.box.cancel("A")
        self.assertEqual(self.tick(), "sent_unconfirmed")
        self.assertEqual(self.box.downloads, {"B": 1})
        with self.assertRaises(Blocked):
            self.box.cancel("B")
        self.assertEqual(self.lab.printer.calls, {"B1": 1})

    def test_Q13_read_and_recipient_confirmation_are_independent(self):
        self.lab.start()
        self.tick()
        run = self.lab.runner
        run.relay.sync()
        run.inspect("A1", "confirmed")
        row = self.lab.snapshot()["rows"][1]
        self.assertFalse(row["opened"] or row["confirmed"])
        run.relay.sync()
        row = self.lab.snapshot()["rows"][1]
        self.assertFalse(row["opened"])
        self.assertTrue(row["confirmed"])

    def test_Q14_expiry_keeps_lock_and_deduplication(self):
        self.lab.start()
        self.box.create("Later", delay=DAY)
        self.box.envelopes["B"].saved = True
        self.tick()
        self.clock.advance(90 * DAY - 1)
        self.box.cleanup()
        self.assertTrue(self.box.envelopes["A"].retained)
        self.clock.advance(1)
        self.box.cleanup()
        self.box.create("A")
        self.assertFalse(self.box.envelopes["A"].retained)
        self.assertTrue(self.box.envelopes["B"].retained)
        self.assertTrue(self.box.envelopes["Later"].retained)
        self.assertEqual(self.tick(), "held")
        self.assertEqual(self.lab.printer.calls, {"A1": 1})


class ShowcaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = build()

    def test_embedded_trace_matches_live_replay(self):
        page = HTML.read_text(encoding="utf-8")
        embedded = json.loads(page.split(START)[1].split("</script>")[0])
        self.assertEqual(embedded, json.loads(json.dumps(self.data)))
        self.assertIn("connect-src 'none'", page)
        self.assertNotRegex(page, r"(?i)fetch\(|XMLHttpRequest|WebSocket|localStorage|https?://")
        with self.assertRaises(ValueError):
            render("<html></html>")

    def test_all_paths_hold_and_no_old_downloads(self):
        self.assertEqual(set(self.data["steps"]), {p.split("/")[-1] for p in self.data["nodes"]})
        for path, frame in self.data["nodes"].items():
            state = self.data["frames"][frame]
            old, a, b = state["rows"]
            with self.subTest(path=path):
                self.assertEqual(old["downloads"] + old["sends"], 0)
                self.assertLessEqual(max(a["sends"], b["sends"]), 1)
                if state["lock"] == "A":
                    self.assertEqual(b["sends"], 0)
                if a["confirmed"]:
                    self.assertEqual(a["phase"], "confirmed")
                if path.endswith("/sync"):
                    self.assertFalse(state["online"])
                    self.assertEqual((state["receipts"], a["sends"]), (2, 1))
                if path.endswith("/wait"):
                    self.assertEqual(a["phase"], "output_unknown")
                    self.assertFalse(a["confirmed"])
