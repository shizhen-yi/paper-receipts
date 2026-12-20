"""Replay a human decision racing a receipt, with two independent ledgers."""

import argparse
import json
from pathlib import Path
import tempfile

from paper_receipts.fakes import Clock, CounterPrinter, Mailbox
from paper_receipts.model import StaleVersion
from paper_receipts.runner import Relay, Runner
from paper_receipts.store import Store

PAGE = Path(__file__).resolve().parents[1] / "race.html"
MARKER = '<script type="application/json" id="traces">'


def dispatch(relays, policy):
    if policy == "isolated":
        return Relay.round(relays)
    # Reproduce the former list comprehension. The outer driver records the
    # aborted round so the experiment can explicitly start another one.
    try:
        return [relay.sync() for relay in relays]
    except StaleVersion:
        return ["stale_version", "skipped"]


def replay(policy, decision):
    if policy not in ("isolated", "previous") or decision not in ("checked", "confirmed"):
        raise ValueError("unknown scenario")
    mail, printer, clock = Mailbox(), CounterPrinter(), Clock()
    mail.post("A")
    mail.post("B")
    printer.next_fault = "disconnect"
    frames = []

    def record(runner, result):
        a = runner.store.get("A1")
        frames.append({
            "step": len(frames) + 1, "results": result,
            "pending": list(a.pending), "paper": a.paper,
            "accepted": list(mail.accepted["A1"]),
            "a_calls": len(mail.receipt_calls), "a_sends": printer.calls["A1"],
            "b_sends": printer.calls["B1"], "a_released": a.released,
            "x_calls": len(x.mailbox.receipt_calls),
            "x_sends": x.printer.calls["X1"],
            "x_pending": list(x.store.get("X1").pending),
        })

    with tempfile.TemporaryDirectory() as directory, Store() as other:
        path = Path(directory) / "desk.sqlite"
        x = Runner(other, Mailbox(), CounterPrinter(), clock)
        x.mailbox.post("X")
        x.tick()
        with Store(path, create=True) as store, Store(path) as human:
            worker = Runner(store, mail, printer, clock)
            reader = Runner(human, mail, printer, clock)
            worker.tick()
            receipt = mail.receipt

            def while_waiting(item, state):
                receipt(item, state)
                reader.inspect(item.attempt, decision)

            mail.receipt = while_waiting
            try:
                record(worker, dispatch([worker.relay, x.relay], policy))
            finally:
                mail.receipt = receipt
            if worker.tick() != "held":
                raise ValueError("B advanced during the conflict")

        # Only the local connections reopen. The remote fake retains its state.
        with Store(path) as reopened:
            worker = Runner(reopened, mail, printer, clock)
            if list(reopened.active().pending) != frames[0]["pending"]:
                raise ValueError("pending list changed on reopen")
            record(worker, dispatch([worker.relay, x.relay], policy))
            if worker.tick() != "held":
                raise ValueError("B advanced before the decision was acknowledged")
            record(worker, dispatch([worker.relay, x.relay], policy))
            if not frames[-1]["a_released"] or worker.tick() != "sent_unconfirmed":
                raise ValueError("expected a separate send for B")
            record(worker, ["send_b"])
    return frames


def build():
    return {policy: {choice: replay(policy, choice) for choice in ("checked", "confirmed")}
            for policy in ("isolated", "previous")}


def render(source, data):
    head, marker, body = source.partition(MARKER)
    _, end, tail = body.partition("</script>")
    if not marker or not end:
        raise ValueError("missing trace block")
    return head + marker + json.dumps(data, separators=(",", ":")) + end + tail


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--write", action="store_true", help="refresh the offline replay")
    modes.add_argument("--json", action="store_true", help="print all four traces")
    options = parser.parse_args()
    data = build()
    if options.json:
        print(json.dumps(data, indent=2))
        return
    page = PAGE.read_text(encoding="utf-8")
    output = render(page, data)
    if options.write:
        PAGE.write_text(output, encoding="utf-8")
    elif output != page:
        raise SystemExit("Stale race.html. Run python3 -m checks.receipt_race --write")
    print("Policy      Step   A sends   A pending   X receipts   B sends")
    for policy, runs in data.items():
        for row in runs["checked"]:
            print(f"{policy:<11} {row['step']:>4} {row['a_sends']:>9} "
                  f"{len(row['pending']):>11} {row['x_calls']:>12} {row['b_sends']:>9}")


if __name__ == "__main__":
    main()
