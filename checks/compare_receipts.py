"""Compare mailbox calls at the same milestones in the two lost-reply demos."""
import argparse
import json

from checks.build_demo import HTML, START, render
from paper_receipts.demo import replay


def browser_path(page):
    """Read the embedded snapshots only after checking them against the model."""
    if render(page) != page:
        raise ValueError("Stale demo.html. Run python3 -m checks.build_demo")
    trace = json.loads(page.split(START, 1)[1].split("</script>", 1)[0])
    path = "home/start"
    for action in ("lost", "sync", "confirm", "release", "next", "finish"):
        path += "/" + action
        yield trace["frames"][trace["nodes"][path]]


def check_cli(rows):
    # The scripted run dispatches A once, then only sync can call the mailbox.
    calls = 0
    for row in rows:
        if row["event"] == "sync":
            calls += 1
        if row["receipt_calls"] != calls:
            raise ValueError("Unexpected mailbox call count in CLI replay")
        if row["calls"] != {"A1": 1, "A2": 0, "B1": 0}:
            raise ValueError("Unexpected send count in CLI replay")


def compare(page):
    lost, synced, checked, reported, next_letter, done = browser_path(page)
    rows = list(replay("lost-receipt"))
    check_cli(rows)
    retries = [r for r in rows if r["result"] == "retry_receipt"]
    send_sync, paper_sync = [r for r in rows if r["result"] == "synced"]
    check, = [r for r in rows if r["result"] == "confirmed"]

    # A confirmation on the device is still pending until the mailbox answers.
    def letter(frame, name):
        return next(r for r in frame["rows"] if r["name"] == name)

    if not (lost["pending"] == 1 and lost["receipts"] == 1 and not synced["pending"]):
        raise ValueError("Expected one lost reply before the browser backfill")
    count = lost["receipts"]
    for frame, delta, b_sends in [(synced, 1, 0), (checked, 0, 0), (reported, 1, 0),
                                  (next_letter, 1, 1), (done, 1, 1)]:
        count += delta
        if (frame["receipts"] != count or letter(frame, "A")["sends"] != 1
                or letter(frame, "B")["sends"] != b_sends):
            raise ValueError("Unexpected call counts in browser replay")
    if not (checked["pending"] and not letter(checked, "A")["confirmed"]
            and not reported["pending"] and letter(reported, "A")["confirmed"]
            and check["pending"] == ["confirmed"] and not paper_sync["pending"]):
        raise ValueError("Expected a local check followed by a separate sync")
    if letter(next_letter, "B")["confirmed"] or not letter(done, "B")["confirmed"]:
        raise ValueError("Expected a separate send and paper check for B")

    # Pairs compare (browser, CLI) through A. The last pair follows B in the browser.
    return {
        "lost": (lost["receipts"], len(retries)),
        "send_sync": (synced["receipts"], send_sync["receipt_calls"]),
        "check": (checked["receipts"], check["receipt_calls"]),
        "paper_sync": (reported["receipts"], paper_sync["receipt_calls"]),
        "sends_a": (letter(reported, "A")["sends"],
                    paper_sync["calls"]["A1"] + paper_sync["calls"]["A2"]),
        "sends_b": (letter(reported, "B")["sends"], paper_sync["calls"]["B1"]),
        "b_receipts": (next_letter["receipts"], done["receipts"]),
    }


LABELS = {
    "en": ("Browser / CLI    Lost receipt for A",
           "Replies lost", "Send record synced", "Paper checked locally",
           "Paper check synced", "Send calls for A", "Send calls for B",
           "Continue in the browser only. B · send record #{}, paper check #{}."),
    "zh": ("浏览器 / 命令行    A 的回执丢失演练",
           "丢失答复", "发送记录已同步", "本地查纸", "查纸结果已同步",
           "A 的发送次数", "B 的发送次数",
           "继续操作浏览器，B 的发送记录是第 {} 次回执调用，查纸结果是第 {} 次。"),
}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lang", choices=LABELS, default="zh")
    args = parser.parse_args(argv)
    data = compare(HTML.read_text(encoding="utf-8"))
    title, *labels, continuation = LABELS[args.lang]
    print(title)
    for k, label in zip(("lost", "send_sync", "check", "paper_sync", "sends_a", "sends_b"), labels):
        if k == "send_sync":
            print("\nCumulative mailbox calls" if args.lang == "en" else "\n累计回执调用次数")
        if k == "sends_a":
            print()
        browser, cli = data[k]
        print(f"{browser:>5}   / {cli:<5}  {label}")
    print("\n" + continuation.format(*data["b_receipts"]))


if __name__ == "__main__":
    main()
