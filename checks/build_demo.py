"""Replay every branch from a fresh store, then embed only snapshots in demo.html."""
import json
from pathlib import Path
import sys

from paper_receipts.lab import DAY, Lab
from paper_receipts.model import Blocked
from paper_receipts.store import Store

# node -> heading, explanation, outgoing edges (button, destination)
STEPS = {
    "home": ("先选对收信设备", "两台模拟设备都叫「白桦」。当前连着 K1。绑定后默认暂停，启用只接收此后新建且到期的信。",
             [("授权 K1，接收新信", "start"), ("试选同名 K2", "wrong"), ("暂不授权", "paused")]),
    "wrong": ("同名设备，编号不符", "选择了 K2，实际连接 K1。拒绝授权，也不会改选另一台。", []),
    "paused": ("保持暂停", "没有主动授权，旧信留在信箱。模拟器没有下载任何内容。", []),
    "start": ("A 和 B 刚刚到达", "旧信不参加自动发送。A 比 B 早一秒到达，选一次正常发送，或给这段流程加一个故障。",
              [("正常发送 A", "ok"), ("模拟出纸中断", "partial"), ("模拟回执丢失", "lost"),
               ("模拟发送后崩溃", "crash"), ("模拟下载失败", "delay"), ("撤销授权", "revoke"),
               ("先撤回 A", "cancel"), ("查看保存期限", "save")]),
    "ok": ("数据已发送，纸张待查", "设备返回正常。寄件人尚未看到拆阅或纸面确认。这三个事实各自独立。",
           [("收件人拆阅", "read"), ("纸张完整，确认", "confirm"), ("尝试撤回 A", "late_cancel")]),
    "late_cancel": ("领取后不能撤回", "A 已被领取，系统拒绝撤回。下一封仍在等人核对。",
                    [("纸张完整，确认", "confirm")]),
    "read": ("只点亮拆阅", "收件人打开了信，纸面结果依旧待查。先看看打印机旁边的纸张。",
             [("纸张完整，确认", "confirm"), ("没出纸或不完整", "check")]),
    "partial": ("A 的结果未知，B 暂停", "模拟发送中断，可能没有出纸，也可能只出了一半。不会自动重试。等走纸停止后再作决定。",
                [("稍后再看", "wait"), ("没出纸或不完整", "check"), ("纸张完整，确认", "confirm"),
                 ("让时间过去 91 天", "aged")]),
    "wait": ("再轮询一次，B 仍是 0", "还没有查纸。暂停不会因等待而解除，A 保持一次发送。",
             [("没出纸或不完整", "check"), ("纸张完整，确认", "confirm")]),
    "crash": ("执行者重开，保留未知", "在发送调用返回后、写入结果前中断。用同一账本重建执行者，恢复不会再发 A。",
              [("再次尝试下一封", "wait"), ("没出纸或不完整", "check"), ("纸张完整，确认", "confirm")]),
    "check": ("已检查，未确认完整", "这次选择不会点亮确认标记，也不会重印 A。先同步查纸结论，才能继续。",
              [("同步结论", "release")]),
    "confirm": ("收件人确认了纸张", "本地已记录完整。查纸结论还在队列里，寄件人要等回执同步后才能看到确认标记。",
                [("同步结论", "release")]),
    "release": ("A 已处理，B 可继续", "现在可以处理下一封。回执同步本身不会发纸。看看 A 的计数有没有变。",
                [("处理下一封 B", "next")]),
    "next": ("B 也要等人查纸", "B 已发一次。核对 B 后才能释放它的输出锁。",
             [("B 完整，确认并同步", "finish")]),
    "finish": ("本次核查完成", "输出锁已释放。即使纸张已确认，没打开过信也不会显示已拆阅。", []),
    "lost": ("回执答复丢了", "A 已发一次。模拟信箱已收回执，但执行者没收到答复。现在让打印机离线，再补一次回执。",
             [("离线补回执", "sync")]),
    "sync": ("回执补齐，A 仍只发一次", "打印机仍离线。传输结果同步不需要设备在线，也不能代替查纸。",
             [("恢复在线，查纸完整", "confirm")]),
    "delay": ("下载失败，等待 30 秒", "还没有领取 A。退避期间不重复下载，也不越过 A 处理 B。",
              [("过 29 秒再试", "early")]),
    "early": ("还差 1 秒", "A 的下载次数保持 1，两个发送计数都为 0。", [("再过 1 秒", "retry")]),
    "retry": ("时间到了，只重试下载", "第二次下载成功，A 首次进入发送。待收件人核查后继续。",
              [("纸张完整，确认", "confirm")]),
    "revoke": ("设备已撤销", "模拟撤销发生在领取前，两封均未下载。撤销不能收回已经发给设备的数据。",
               [("再用原绑定尝试", "retired")]),
    "retired": ("旧绑定被拒绝", "即使还是原设备，撤销也优先于找回绑定结果。", []),
    "cancel": ("A 已撤回", "发信人在领取前撤回了 A。A 永远不再下载，B 可以继续。", [("处理 B", "next")]),
    "save": ("只收藏 B", "寿命从投递时间算起。这里仅用标记模拟内容是否保留，没有任何信件正文。",
             [("过 91 天，执行清理", "expired")]),
    "expired": ("未收藏内容已过期", "仅 B 的保留标记仍在。重投同一编号 A 仍只返回原记录，不能重新生成内容。", []),
    "aged": ("内容过期，锁仍保留", "查纸状态与内容分开。A 的内容标记已清除，不能靠过期解除未决状态。",
             [("核对为不完整并同步", "closed")]),
    "closed": ("过期信不再下发", "只提交查纸结论。B 也已过期，两个编号都不会触发新发送。", []),
}


def expect(actual, expected):
    if actual != expected:
        raise ValueError((actual, expected))


def act(lab, action):
    run, box, clock = lab.runner, lab.box, lab.clock
    if action in ("wrong", "retired", "late_cancel"):
        try:
            if action == "wrong":
                box.enable("K2", consent=True)
            elif action == "retired":
                box.ticket.exchange(clock.now, box.generation, "demo")
            else:
                box.cancel("A")
        except Blocked as error:
            expect(str(error), {"wrong": "consent_or_target", "retired": "retired",
                                "late_cancel": "already_claimed"}[action])
            return
        raise RuntimeError("guard missing")
    if action == "start":
        lab.start()
    elif action == "paused":
        expect(run.tick(), "empty")
    elif action in ("ok", "partial", "lost", "crash", "retry", "next"):
        if action == "partial":
            lab.printer.next_fault = "partial"
        if action == "retry":
            clock.advance(1)
        if action == "lost":
            box.lose_receipts = 1
        phase = lab.crash() if action == "crash" else run.tick()
        expect(phase, "output_unknown" if action in ("partial", "crash") else "sent_unconfirmed")
        expect(lab.runner.relay.sync(), "retry_receipt" if action == "lost" else "synced")
        if action == "lost":
            lab.printer.online = False
    elif action == "sync":
        expect(run.relay.sync(), "synced")
    elif action == "wait":
        run.inspect("A1", "later")
        expect(run.tick(), "held")
    elif action in ("check", "confirm"):
        lab.printer.online = True
        run.inspect("A1", "checked" if action == "check" else "confirmed")
        expect(run.tick(), "held")
    elif action == "release":
        expect(run.relay.sync(), "synced")
    elif action == "finish":
        run.inspect("B1", "confirmed")
        expect(run.relay.sync(), "synced")
    elif action == "read":
        box.envelopes["A"].opened = True
    elif action == "revoke":
        box.revoke()
        expect(run.tick(), "empty")
    elif action == "cancel":
        box.cancel("A")
    elif action == "delay":
        box.fail_downloads["A"] = 1
        expect(run.tick(), "download_failed")
    elif action == "early":
        clock.advance(29)
        expect(run.tick(), "backoff")
    elif action == "save":
        box.envelopes["B"].saved = True
    elif action in ("expired", "aged"):
        clock.advance(91 * DAY)
        box.cleanup()
        box.create("A")
        if action == "aged":
            expect(run.tick(), "held")
        else:
            expect(box.ready(clock.now), ["B"])
    elif action == "closed":
        run.inspect("A1", "checked")
        expect(run.relay.sync(), "synced")
        expect(run.tick(), "empty")
    else:
        raise ValueError(action)


def build():
    # Deduplicate equal frames. A key includes the entire breadcrumb.
    frames, indices, nodes = [], {}, {}

    def visit(path):
        name = path[-1]
        with Store() as store:
            lab = Lab(store)
            for action in path[1:]:
                act(lab, action)
            frame = lab.snapshot()
        token = json.dumps(frame, sort_keys=True)
        if token not in indices:
            indices[token] = len(frames)
            frames.append(frame)
        nodes["/".join(path)] = indices[token]
        for _, dest in STEPS[name][2]:
            if dest in path:
                raise ValueError("cycle")
            visit(path + [dest])
    visit(["home"])
    return dict(steps=STEPS, nodes=nodes, frames=frames)


START = '<script type="application/json" id="traces">'
HTML = Path(__file__).resolve().parents[1] / "demo.html"


def render(page):
    body = json.dumps(build(), ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    prefix, marker, rest = page.partition(START)
    _, end, tail = rest.partition("</script>")
    if not marker or not end:
        raise ValueError("demo data block missing")
    return prefix + marker + body + end + tail


if __name__ == "__main__":
    source = HTML.read_text(encoding="utf-8")
    result = render(source)
    if sys.argv[1:] == ["--write"]:
        HTML.write_text(result, encoding="utf-8")
    elif sys.argv[1:]:
        raise SystemExit("Use --write to refresh demo.html or no arguments to check.")
    elif result != source:
        raise SystemExit("Stale demo.html")
    print("PASS demo.html")
