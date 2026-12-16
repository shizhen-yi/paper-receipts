"""Real, isolated SQLite files. Simulated interruptions, never a physical device."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest

from paper_receipts.fakes import Clock, CounterPrinter, Mailbox
from paper_receipts.model import Blocked, StorageError
from paper_receipts.runner import Crash, Runner
from paper_receipts.store import Store


class Durability(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "synthetic.sqlite"
        self.clock, self.m, self.p = Clock(), Mailbox(), CounterPrinter()
        self.m.post("A")
        self.m.post("B")

    def runner(self, store):
        return Runner(store, self.m, self.p, self.clock)

    def test_Q02_two_independent_connections_compete(self):
        with Store(self.path, create=True):
            pass
        gate = threading.Barrier(2, timeout=5)

        def execute(worker):
            with Store(self.path) as s:
                r = Runner(s, self.m, self.p, self.clock, worker)
                gate.wait()
                try:
                    return r.deliver("A", worker).phase
                except Blocked as exc:
                    return str(exc)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(execute, ["first", "second"]))
        self.assertCountEqual(results, ["sent_unconfirmed", "paper_or_receipt_pending"])
        self.assertEqual(sum(self.p.calls.values()), 1)
        self.assertEqual(sum(self.m.claim_calls.values()), 1)

    def test_Q02_identical_request_issued_twice(self):
        with Store(self.path, create=True):
            pass
        gate = threading.Barrier(2, timeout=5)

        def replay(_):
            with Store(self.path) as s:
                gate.wait()
                return self.runner(s).deliver("A", "A1").attempt

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(replay, range(2))), ["A1", "A1"])
        self.assertEqual(self.p.calls, {"A1": 1})
        self.assertEqual(self.m.claim_calls, {"A1": 1})

    def test_Q04_four_crash_windows_and_two_cold_reopens(self):
        windows = [
            ("after_intent", "claiming", "claim_unknown", 0),
            ("after_claim", "claimed", "claim_unknown", 0),
            ("before_send", "sending", "output_unknown", 0),
            ("after_send", "sending", "output_unknown", 1),
        ]
        for cut, before, after, calls in windows:
            with self.subTest(cut=cut):
                file = self.path.with_name(cut + ".sqlite")
                printer, mailbox = CounterPrinter(), Mailbox()
                mailbox.post("A")
                mailbox.post("B")
                with Store(file, create=True) as s:
                    r = Runner(s, mailbox, printer, self.clock)
                    with self.assertRaises(Crash):
                        r.tick(crash=cut)
                    self.assertEqual(s.active().phase, before)
                    with self.assertRaises(Blocked):
                        r.tick()
                self.assertEqual(printer.calls["A1"], calls)
                for _ in range(2):
                    with Store(file) as s:
                        r = Runner(s, mailbox, printer, self.clock)
                        self.assertEqual(r.recover().phase, after)
                        self.assertEqual(r.tick(), "held")
                        r.deliver("A", "A1")
                        self.assertEqual(printer.calls["A1"], calls)
                        self.assertEqual(printer.calls["B1"], 0)

    def test_Q06_pending_ack_survives_database_reopen(self):
        with Store(self.path, create=True) as s:
            r = self.runner(s)
            r.tick()
            self.m.lose_receipts = 2
            r.relay.sync()
        self.p.online = False
        with Store(self.path) as s:
            r = self.runner(s)
            self.assertEqual(r.recover().pending, ("sent_unconfirmed",))
            self.assertEqual(r.relay.sync(), "retry_receipt")
            self.assertEqual(r.relay.sync(), "synced")
            self.assertEqual(len(self.m.receipt_calls), 3)
            self.assertEqual(self.p.calls, {"A1": 1})
            self.assertTrue(s.active())

    def test_Q10_write_failure_before_intent(self):
        with Store(self.path, create=True) as s:
            s._conn.execute("CREATE TEMP TRIGGER no_insert BEFORE INSERT ON attempts "
                            "BEGIN SELECT RAISE(ABORT,'injected'); END")
            with self.assertRaises(StorageError):
                self.runner(s).tick()
            with self.assertRaises(StorageError):
                s.active()
        self.assertEqual(self.p.calls, {})
        self.assertEqual(self.m.claim_calls, {})
        with Store(self.path) as s:
            self.assertIsNone(s.active())

    def test_Q10_write_failure_on_send_marker_or_result(self):
        for version, expected, calls in [(3, "claim_unknown", 0), (4, "output_unknown", 1)]:
            with self.subTest(version=version):
                path = self.path.with_name(str(version) + ".sqlite")
                with Store(path, create=True) as s:
                    s._conn.execute("CREATE TEMP TRIGGER no_write BEFORE UPDATE ON attempts "
                                    f"WHEN NEW.version={version} "
                                    "BEGIN SELECT RAISE(ABORT,'injected'); END")
                    with self.assertRaises(StorageError):
                        self.runner(s).tick()
                with Store(path) as s:
                    r = self.runner(s)
                    self.assertEqual(r.recover().phase, expected)
                    self.assertEqual(r.tick(), "held")
                    self.assertEqual(self.p.calls["A1"], calls)

    def test_Q10_cannot_replace_or_recreate_missing_ledger(self):
        with self.assertRaises(StorageError):
            Store(self.path)
        self.assertFalse(self.path.exists())
        with Store(self.path, create=True) as s:
            self.runner(s).tick()
            with self.assertRaises(StorageError):
                Store(self.path, create=True)
            self.path.rename(self.path.with_suffix(".saved"))
            with self.assertRaises(StorageError):
                self.runner(s).tick()
        with self.assertRaises(StorageError):
            Store(self.path)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.p.calls, {"A1": 1})

    def test_Q10_corrupt_file_preserved(self):
        bad = b"synthetic broken database"
        self.path.write_bytes(bad)
        with self.assertRaises(StorageError):
            Store(self.path)
        self.assertEqual(self.path.read_bytes(), bad)

    def test_Q10_damaged_row_and_lost_history_fail_closed(self):
        for failure in ("UPDATE attempts SET body='{}'", "DELETE FROM attempts",
                        "UPDATE attempts SET held=0"):
            with self.subTest(failure=failure):
                file = self.path.with_name(str(len(failure)) + ".sqlite")
                with Store(file, create=True) as store:
                    self.runner(store).tick()
                conn = sqlite3.connect(file)
                try:
                    conn.execute(failure)
                    conn.commit()
                finally:
                    conn.close()
                before = file.read_bytes()
                with self.assertRaises(StorageError):
                    Store(file)
                self.assertEqual(file.read_bytes(), before)
