"""Public Q01-Q10 acceptance scenarios, entirely synthetic."""
from collections import Counter
from dataclasses import replace
import unittest

from paper_receipts.fakes import Clock, CounterPrinter, Mailbox
from paper_receipts.model import Attempt, Blocked, Event, transition
from paper_receipts.runner import Relay, Runner
from paper_receipts.store import Store


class Contract(unittest.TestCase):
    def setUp(self):
        self.s = Store()
        self.addCleanup(self.s.close)
        self.m, self.p, self.clock = Mailbox(), CounterPrinter(), Clock()
        self.m.post("B")
        self.m.post("A")  # tie on time, sort on stable ID
        self.r = Runner(self.s, self.m, self.p, self.clock)

    def sync(self):
        self.assertEqual(self.r.relay.sync(), "synced")

    def checked(self):
        self.r.tick()
        self.sync()
        self.r.inspect("A1", "checked")
        self.sync()

    def test_Q01_human_decision_is_separate(self):
        self.assertEqual(self.r.tick(), "sent_unconfirmed")
        self.assertEqual(self.s.active().outcome, "sent_unconfirmed")
        self.sync()
        self.assertFalse(self.s.active().paper)
        self.assertEqual(self.r.inspect("A1", "confirmed").paper, "confirmed")
        self.assertTrue(self.s.active())
        self.sync()
        self.assertIsNone(self.s.active())
        self.assertEqual(self.m.projections["A"], ("A1", "confirmed"))
        self.assertEqual(self.p.calls, {"A1": 1})

    def test_Q02_client_id_scope_and_duplicate_delivery(self):
        self.assertEqual(self.m.post("other", client="A"), "A")
        self.assertEqual(self.m.post("other", client="A", pair="other"), "other")
        self.r.tick()
        for _ in range(4):
            self.assertEqual(self.r.deliver("A", "A1"), self.s.active())
        with self.assertRaises(Blocked):
            Runner(self.s, self.m, self.p, self.clock, "second").deliver("A", "A1")
        with self.assertRaises(Blocked):
            self.r.deliver("B", "A1")
        self.assertEqual(self.p.calls, {"A1": 1})
        self.assertEqual(self.m.claim_calls, {"A1": 1})

    def test_Q02_version_and_owner_must_match(self):
        item = self.s.reserve("A", "A1", "w").after
        with self.assertRaisesRegex(Blocked, "wrong_owner"):
            self.s.apply("A1", Event("acquired", "x", item.version))
        event = Event("acquired", "w", item.version)
        self.s.apply("A1", event)
        with self.assertRaisesRegex(Blocked, "stale_version"):
            self.s.apply("A1", event)
        with self.assertRaises(Blocked):
            transition(replace(item, phase="fiction"), event)
        with self.assertRaises(Blocked):
            transition(item, Event("fiction", "w", 1))

    def test_Q03_not_accepted_does_not_retry_itself(self):
        self.m.claim_fault = "before"
        self.assertEqual(self.r.tick(), "claim_unknown")
        self.assertEqual(self.r.reconcile().phase, "refused")
        self.assertEqual(self.r.tick(), "held")
        with self.assertRaises(Blocked):
            self.r.inspect("A1", "confirmed")
        self.r.inspect("A1", "close")
        self.assertFalse(self.s.active())
        self.assertEqual(self.p.calls, {})
        self.assertEqual(self.m.claim_calls["A1"], 1)

    def test_Q03_explicit_rejection_requires_human_close(self):
        self.m.claim_fault = "refused"
        self.assertEqual(self.r.tick(), "refused")
        with self.assertRaises(Blocked):
            self.r.inspect("A1", "close", actor="device")
        self.r.inspect("A1", "close")
        self.assertEqual(self.p.calls["A1"], 0)

    def test_Q03_lookup_cannot_trigger_send(self):
        self.m.claim_fault = "after"
        self.m.lookup_failures = 1
        self.assertEqual(self.r.tick(), "claim_unknown")
        self.assertEqual(self.r.reconcile().phase, "claim_unknown")
        self.assertEqual(self.r.tick(), "held")
        self.assertEqual(self.r.reconcile().phase, "output_unknown")
        self.sync()
        self.assertEqual(self.r.tick(), "held")
        self.assertEqual(self.p.calls, {})
        self.assertEqual(self.m.lookups["A1"], 2)
        self.assertEqual(self.m.claim_calls["A1"], 1)

    def test_Q05_interrupted_or_cancelled_is_unknown(self):
        for cause in ("partial", "cancel", "disconnect"):
            with self.subTest(cause), Store() as store:
                p = CounterPrinter()
                p.next_fault = cause
                r = Runner(store, self.m, p, self.clock)
                self.assertEqual(r.tick(), "output_unknown")
                r.inspect("A1", "later")
                self.assertEqual(r.tick(), "held")
                r.inspect("A1", "checked")
                self.assertEqual(p.calls, {"A1": 1})
                self.assertEqual(store.active().pending, ("output_unknown", "checked"))

    def test_Q06_lost_receipts_relay_offline(self):
        self.r.tick()
        self.p.online = False
        self.m.lose_receipts = 2
        self.assertEqual(self.r.relay.sync(), "retry_receipt")
        r = Runner(self.s, self.m, self.p, self.clock)
        r.recover()
        self.assertEqual(r.relay.sync(), "retry_receipt")
        self.assertEqual(r.relay.sync(), "synced")
        self.assertEqual(r.relay.sync(), "idle")
        self.assertEqual(self.m.receipt_calls, [("A1", "sent_unconfirmed")] * 3)
        self.assertEqual(self.m.accepted["A1"], ["sent_unconfirmed"])
        self.assertEqual(self.s.active().paper, "")
        self.assertEqual(self.p.calls, {"A1": 1})

    def test_Q06_lost_first_does_not_starve_other_ledgers(self):
        with Store() as other:
            second = Runner(other, Mailbox(), CounterPrinter(), Clock())
            second.mailbox.post("X")
            second.tick()
            self.r.tick()
            self.m.lose_receipts = 2
            self.assertEqual(Relay.round([self.r.relay, second.relay]),
                             ["retry_receipt", "synced"])
            self.assertEqual(second.mailbox.projections["X"], ("X1", "sent_unconfirmed"))

    def test_Q07_human_authority_and_non_regression(self):
        self.r.tick()
        for role in ("sender", "device", "worker"):
            with self.assertRaises(Blocked):
                self.r.inspect("A1", "confirmed", actor=role)
        decision = self.r.inspect("A1", "confirmed")
        self.assertEqual(self.r.inspect("A1", "confirmed"), decision)
        with self.assertRaises(Blocked):
            self.r.inspect("A1", "checked")
        with self.assertRaisesRegex(Blocked, "out_of_order"):
            self.s.apply("A1", Event("ack", "relay", decision.version, "confirmed"))
        step = self.s.apply("A1", Event("result", "worker", decision.version, "output_unknown"))
        self.assertEqual(step.after, decision)
        self.sync()
        self.sync()
        self.m.receipt(decision, "output_unknown")
        self.assertEqual(self.m.projections["A"], ("A1", "confirmed"))

    def test_Q07_decision_while_sync_is_in_flight(self):
        self.r.tick()
        send = self.m.receipt

        def concurrent_decision(item, state):
            send(item, state)
            self.r.inspect("A1", "checked")

        self.m.receipt = concurrent_decision
        with self.assertRaisesRegex(Blocked, "stale_version"):
            self.r.relay.sync()
        self.assertEqual(self.s.active().pending, ("sent_unconfirmed", "checked"))
        self.m.receipt = send
        self.sync()
        self.sync()
        self.assertEqual(self.m.accepted["A1"], ["sent_unconfirmed", "checked"])
        self.assertEqual(self.p.calls, {"A1": 1})

    def test_Q08_reprint_requires_new_id_consent_and_sync(self):
        self.r.tick()
        self.r.inspect("A1", "checked")
        self.sync()
        with self.assertRaises(Blocked):
            self.r.reprint("A", "A1", "A2", approved=True)
        self.sync()
        self.assertEqual(self.r.reprint("A", "A1", "A2", approved=False), "cancelled")
        self.assertIsNone(self.s.get("A2"))
        with self.assertRaises(Blocked):
            self.r.reprint("A", "A1", "A1", approved=True)
        with self.assertRaises(Blocked):
            self.r.deliver("A", "A2")
        with self.assertRaises(Blocked):
            self.r.reprint("A", "bad", "A2", approved=True)
        old = self.s.get("A1")
        self.assertEqual(self.r.reprint("A", "A1", "A2", approved=True), "sent_unconfirmed")
        self.sync()
        self.m.receipt(old, "checked")
        self.assertEqual(self.m.projections["A"], ("A2", "sent_unconfirmed"))
        self.assertEqual(self.s.get("A1"), old)
        self.assertEqual(self.s.active().previous, "A1")
        self.assertEqual(self.p.calls, {"A1": 1, "A2": 1})

    def test_Q09_block_next_until_decision_synced(self):
        for failure in ("", "cancel"):
            with self.subTest(failure=failure), Store() as s:
                m, p = Mailbox(), CounterPrinter()
                m.post("A")
                m.post("B")
                p.next_fault = failure
                r = Runner(s, m, p, self.clock)
                r.tick()
                m.lose_receipts = 1
                for action in (r.relay.sync, r.relay.sync, lambda: r.inspect("A1", "checked")):
                    action()
                    self.assertEqual(r.tick(), "held")
                    with self.assertRaises(Blocked):
                        r.deliver("B", "B1")
                    self.assertEqual(p.calls, {"A1": 1})
                r.relay.sync()
                r.enabled = False
                self.assertEqual(r.tick(), "paused")
                r.enabled = True
                self.assertEqual(r.tick(), "sent_unconfirmed")
                self.assertEqual(p.calls, {"A1": 1, "B1": 1})

    def test_Q09_due_order_and_later_delivery(self):
        self.m.post("Z", due=999)
        self.m.post("D", due=1001)
        with self.assertRaises(Blocked):
            self.r.deliver("D", "D1")
        self.r.tick()
        self.assertEqual(self.p.calls, {"Z1": 1})
        self.assertEqual(self.m.ready(1000), ["Z", "A", "B"])
        self.assertEqual(self.m.ready(1001), ["Z", "A", "B", "D"])

    def test_Q10_backoff_survives_restart_and_empty_poll(self):
        self.m.fail_downloads["A"] = 1
        self.assertEqual(self.r.tick(), "download_failed")
        self.assertEqual(self.s.retry_time("A"), 1030)
        self.assertEqual(self.r.tick(), "backoff")
        saved, self.m.messages = self.m.messages, {}
        self.assertEqual(self.r.tick(), "empty")
        self.m.messages = saved
        r = Runner(self.s, self.m, self.p, self.clock)
        self.clock.advance(29)
        self.assertEqual(r.tick(), "backoff")
        self.assertEqual(self.m.downloads, Counter(A=1))
        self.assertEqual(self.p.calls, {})
        self.clock.advance(1)
        self.assertEqual(r.tick(), "sent_unconfirmed")
        self.assertEqual(self.m.downloads, Counter(A=2))
        self.assertEqual(self.p.calls, {"A1": 1})
