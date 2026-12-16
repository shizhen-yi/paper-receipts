"""Run scripted synthetic cases or take the recipient's role at the terminal."""
import argparse
import json
from pathlib import Path

from .fakes import Clock, CounterPrinter, Mailbox
from .model import Blocked, StorageError
from .runner import Crash, Runner
from .store import Store

CASES = ("lost-receipt", "unknown-output", "claim-timeout", "backoff",
         "crash-after-send", "normal", "two-letters")
PHASE = {
    "queued": "待处理", "claiming": "领取中", "claim_unknown": "领取待核对",
    "refused": "未获领取", "claimed": "已领取", "sending": "发送中断",
    "sent_unconfirmed": "已发送，待查纸", "output_unknown": "结果未知",
    "confirmed": "已确认完整", "checked": "已查看，未确认完整", "closed": "已关闭",
}
WHY = {
    "sent_unconfirmed": "仅模拟发送返回，纸张待确认",
    "output_unknown": "可能没有出纸，也可能只出了一部分",
    "held": "上一张仍待核对或有回执未同步，B 保持等待",
    "claim_unknown": "未拿到确定答复，只允许核对原领取",
    "retry_receipt": "回执响应丢失，发送计数不变",
    "synced": "只同步队首回执，没有调用打印机",
    "cancelled": "取消重印，没有创建新尝试",
    "later": "本轮不作决定，下一封继续等待",
    "confirmed": "模拟收件人已确认纸张完整",
    "checked": "模拟收件人已检查，未确认完整",
    "recovered": "新执行者载入原记录，没有重新发送",
    "crash": "在发送返回后、结果写入前中止",
    "download_failed": "下载超时，30 秒后才可重试",
    "backoff": "未到重试时间，跳过下载",
    "offline": "打印机离线，仍可单独补回执",
    "idle": "当前没有待同步回执",
    "paused": "输出已暂停",
    "empty": "没有到期的新信",
}
LABEL = {
    "tick": "调度", "restart": "模拟重启", "sync": "补交回执",
    "inspect": "查纸", "reprint": "重印", "lookup": "同号核对",
    "offline": "模拟离线", "crash": "模拟崩溃", "wait": "推进时钟",
    "next": "继续处理 B",
}


def load_case(name):
    if name not in CASES:
        raise ValueError("unknown_case")
    return json.loads((Path(__file__).resolve().parents[1] / "cases" /
                       (name + ".json")).read_text(encoding="utf-8"))


def _next(active, online, retry_time, focus):
    if not active and focus == "B":
        return "两封模拟信均已处理"
    if not active and retry_time:
        return f"等待至模拟时间 {retry_time}，保持顺序"
    if not active and not online:
        return "回执已同步，等打印机上线"
    if not active:
        return "可处理下一封"
    if active.phase == "claim_unknown":
        return "按原尝试号核对领取"
    if active.phase in ("claiming", "claimed", "sending"):
        return "停止旧执行者后恢复记录"
    if active.pending:
        return "只补回执，不再发送"
    if active.phase == "refused":
        return "人工关闭被拒尝试"
    return "等走纸停止，收件人查纸"


def prompt(op):
    if op == "inspect":
        msg = "查纸  [1] 完整清楚  [2] 未出纸或不完整  [回车] 稍后再看  "
        choices = {"1": "confirmed", "2": "checked", "": "later"}
    else:
        msg = "已核对原纸张，另印一张 A2？  [y] 明确同意  [回车] 取消  "
        choices = {"y": True, "n": False, "": False}
    while True:
        try:
            answer = input(msg).strip().lower()
        except EOFError:
            answer = ""
        if answer in choices:
            return choices[answer]
        print("请使用括号内的选项。")


def replay(name, *, choose=None):
    """Yield machine-readable observations. Each run uses a new memory store."""
    case = load_case(name)
    mailbox, printer, clock = Mailbox(), CounterPrinter(), Clock()
    mailbox.post("A")
    mailbox.post("B")
    mailbox.lose_receipts = case.get("lost_replies", 0)
    mailbox.claim_fault = case.get("claim_fault", "")
    mailbox.lookup_failures = case.get("lookup_failures", 0)
    mailbox.fail_downloads["A"] = case.get("download_failures", 0)
    printer.next_fault = case.get("printer_fault", "")
    with Store() as store:
        runner = Runner(store, mailbox, printer, clock)
        focus = "A"
        number = 0
        for event in case["events"]:
            if choose and event == ["reprint", False]:
                continue
            number += 1
            op, *args = event
            if op == "next":
                focus = "B"
            previous = store.latest(focus)
            if op in ("tick", "next"):
                result = runner.tick()
            elif op == "sync":
                result = runner.relay.sync()
            elif op == "restart":
                runner.stopped = True
                runner = Runner(store, mailbox, printer, clock)
                runner.recover()
                result = "recovered"
            elif op == "offline":
                printer.online = False
                result = "offline"
            elif op == "lookup":
                result = runner.reconcile().phase
            elif op == "wait":
                clock.advance(args[0])
                result = runner.tick()
            elif op == "crash":
                try:
                    runner.tick(crash=args[0])
                except Crash:
                    result = "crash"
                else:
                    raise RuntimeError("fault_not_reached")
            elif op == "inspect":
                choice = choose(op) if choose else args[0]
                item = runner.inspect(previous.attempt, choice)
                result = "later" if choice == "later" else item.phase
            elif op == "reprint":
                # In interactive mode, never suggest an extra copy after success.
                if choose and previous.phase == "confirmed":
                    break
                approved = choose(op) if choose else args[0]
                result = runner.reprint("A", "A1", "A2", approved=approved)
            else:
                raise ValueError("unrecognized_event")
            current, active = store.latest(focus), store.active()
            yield dict(step=number, event=op, result=result, time=clock.now,
                       before=previous.phase if previous else "queued",
                       phase=current.phase if current else "queued",
                       attempt=current.attempt if current else focus + "1",
                       pending=list(active.pending) if active else [],
                       calls={a: printer.calls[a] for a in ("A1", "A2", "B1")},
                       receipt_calls=len(mailbox.receipt_calls),
                       downloads=mailbox.downloads["A"], held=bool(active),
                       next=_next(active, printer.online, store.retry_time(focus), focus))
            if choose and result in ("later", "cancelled"):
                break


def main(argv=None):
    parser = argparse.ArgumentParser(description="纸上见 · 离线模拟，不连接设备")
    parser.add_argument("case", choices=CASES, nargs="?", default="lost-receipt")
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--json", action="store_true", help="输出逐步 JSON")
    options.add_argument("--interactive", action="store_true", help="由你扮演收件人")
    args = parser.parse_args(argv)
    if args.interactive and args.case not in ("lost-receipt", "unknown-output", "normal", "two-letters"):
        parser.error("互动请选 lost-receipt、unknown-output、two-letters 或 normal")
    if not args.json:
        print("纸上见   /   模拟输出   ·   " + load_case(args.case)["title"])
        print("你来选择模拟纸面结果。回车跳过或取消。" if args.interactive else
              "按预设剧本模拟收件人。使用 --interactive 亲自选择。")
        print("A1 是首印，A2 是手动重印，B1 是下一封。计数只代表调用次数。")
    rows = []
    try:
        for row in replay(args.case, choose=prompt if args.interactive else None):
            rows.append(row)
            if not args.json:
                label = LABEL[row["event"]]
                calls = "  ".join(f"{k} ×{v}" for k, v in row["calls"].items())
                print(f"\n{row['step']:02}  {label}  ·  {WHY[row['result']]}")
                print(f"    {row['attempt']} {PHASE[row['phase']]}   |   {calls}"
                      f"   |   待同步 {len(row['pending'])}   →   {row['next']}")
    except (Blocked, StorageError) as error:
        parser.exit(2, f"已停止，保留原记录。原因 {error}\n")
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        last = rows[-1]
        print(f"\n模拟结束   发送调用 {sum(last['calls'].values())} 次"
              f"   ·   回执调用 {last['receipt_calls']} 次   ·   {last['next']}")
        print("本次演示使用内存，退出后清空。没有真实纸张。")


if __name__ == "__main__":
    main()
