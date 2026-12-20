"""Regression tests for the bounded exception handling in ``Relay.round``."""

from pathlib import Path
import tempfile
import unittest

from paper_receipts.fakes import Clock, CounterPrinter, Mailbox
from paper_receipts.model import Blocked, StorageError
from paper_receipts.runner import Relay, Runner
from paper_receipts.store import Store


class RelayRound(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.mailbox = Mailbox()
        self.printer = CounterPrinter()
        self.mailbox.post("A")
        self.mailbox.post("B")

    def test_stale_ack_is_retry_and_does_not_starve_other_ledger(self):
        with Store() as store, Store() as other_store:
            runner = Runner(store, self.mailbox, self.printer, self.clock)
            other_mailbox, other_printer = Mailbox(), CounterPrinter()
            other_mailbox.post("X")
            other = Runner(other_store, other_mailbox, other_printer, self.clock)
            runner.tick()
            other.tick()

            receipt = self.mailbox.receipt

            def receipt_then_human_update(item, state):
                receipt(item, state)
                runner.inspect("A1", "checked")

            self.mailbox.receipt = receipt_then_human_update

            self.assertEqual(
                Relay.round([runner.relay, other.relay]),
                ["retry_receipt", "synced"],
            )
            self.assertEqual(store.active().pending, ("sent_unconfirmed", "checked"))
            self.assertEqual(other_mailbox.projections["X"], ("X1", "sent_unconfirmed"))
            self.assertEqual(self.printer.calls, {"A1": 1})
            self.assertEqual(other_printer.calls, {"X1": 1})
            self.assertEqual(self.mailbox.receipt_calls, [("A1", "sent_unconfirmed")])
            self.assertEqual(runner.tick(), "held")

    def test_retry_survives_sqlite_reconnect_with_same_fake_mailbox(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ledger.sqlite"
            with Store(path, create=True) as store:
                runner = Runner(store, self.mailbox, self.printer, self.clock)
                runner.tick()
                receipt = self.mailbox.receipt

                def receipt_then_human_update(item, state):
                    receipt(item, state)
                    runner.inspect("A1", "checked")

                self.mailbox.receipt = receipt_then_human_update
                with self.assertRaisesRegex(Blocked, "stale_version"):
                    runner.relay.sync()
                self.assertEqual(store.active().pending, ("sent_unconfirmed", "checked"))

            # Keep the in-memory mailbox (including its accepted receipt) while
            # reconnecting a fresh Relay to the same durable ledger.
            with Store(path) as store:
                resumed = Runner(store, self.mailbox, self.printer, self.clock)
                self.mailbox.receipt = receipt
                self.assertEqual(resumed.relay.sync(), "synced")
                self.assertEqual(resumed.relay.sync(), "synced")
                self.assertEqual(resumed.relay.sync(), "idle")
                self.assertIsNone(store.active())
                self.assertEqual(self.printer.calls, {"A1": 1})
                self.assertEqual(
                    self.mailbox.receipt_calls,
                    [("A1", "sent_unconfirmed"),
                     ("A1", "sent_unconfirmed"),
                     ("A1", "checked")],
                )

    def test_mailbox_stale_version_is_not_mistaken_for_ack_conflict(self):
        with Store() as store:
            runner = Runner(store, self.mailbox, self.printer, self.clock)
            runner.tick()

            def mailbox_conflict(_item, _state):
                raise Blocked("stale_version")

            self.mailbox.receipt = mailbox_conflict
            with self.assertRaisesRegex(Blocked, "stale_version"):
                Relay.round([runner.relay])
            self.assertEqual(store.active().pending, ("sent_unconfirmed",))

    def test_unrelated_blocked_and_storage_failures_still_propagate(self):
        with Store() as store:
            runner = Runner(store, self.mailbox, self.printer, self.clock)
            runner.tick()

            def unrelated_block(_item, _state):
                raise Blocked("bad_receipt")

            self.mailbox.receipt = unrelated_block
            with self.assertRaisesRegex(Blocked, "bad_receipt"):
                Relay.round([runner.relay])

            class BrokenStore:
                def active(self):
                    raise StorageError("preserve_store_and_stop")

            broken = Relay(BrokenStore(), Mailbox())
            with self.assertRaisesRegex(StorageError, "preserve_store_and_stop"):
                Relay.round([broken])


if __name__ == "__main__":
    unittest.main()
