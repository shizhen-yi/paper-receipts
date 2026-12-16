"""Optional cold-start probe. Only the synthetic child exits without cleanup."""
from pathlib import Path
import subprocess
import sys
import tempfile

# Only the parent creates the temporary directory. No CLI path or live endpoint.
_SETUP = """
from pathlib import Path
import os
import sys

from paper_receipts.store import Store
from paper_receipts.fakes import Clock, CounterPrinter, Mailbox
from paper_receipts.runner import Crash, Runner

base = Path(sys.argv[1])
mail = Mailbox()
mail.post('A')
mail.post('B')

class Witness(CounterPrinter):
    def send(self, attempt):
        with (base / 'calls').open('ab') as log:
            log.write(attempt.encode() + bytes([10]))
            log.flush()
            os.fsync(log.fileno())
        super().send(attempt)
"""

_WRITER = _SETUP + """
store = Store(base / 'sim.sqlite', create=True)
runner = Runner(store, mail, Witness(), Clock())
try:
    runner.tick(crash=sys.argv[2])
except Crash:
    os._exit(37)
raise RuntimeError('injection missed')
"""

_READER = _SETUP + """
with Store(base / 'sim.sqlite') as store:
    runner = Runner(store, mail, Witness(), Clock())
    print(runner.recover().phase, runner.tick())
"""

WINDOWS = (
    ("after_intent", "claim_unknown", 0),
    ("after_claim", "claim_unknown", 0),
    ("before_send", "output_unknown", 0),
    ("after_send", "output_unknown", 1),
)


def main():
    root = Path(__file__).resolve().parents[1]
    command = [sys.executable, "-B", "-S", "-E", "-c"]
    for point, phase, count in WINDOWS:
        with tempfile.TemporaryDirectory(prefix="receipt-check-") as tmp:
            calls = Path(tmp) / "calls"
            calls.write_bytes(b"")
            writer = subprocess.run(command + [_WRITER, tmp, point],
                                    cwd=root, timeout=15, check=False)
            if writer.returncode != 37:
                raise RuntimeError("unexpected writer exit")
            for _ in range(2):
                row = subprocess.check_output(command + [_READER, tmp], cwd=root,
                                              timeout=15, text=True).strip()
                if row != phase + " held" or calls.read_bytes() != b"A1\n" * count:
                    raise RuntimeError("unsafe recovery at " + point)
            print(f"PASS  {point:<15}  {phase:<15}  reopens=2  A1={count}  B1=0")


if __name__ == "__main__":
    main()
