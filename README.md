# 纸上见 · Paper Receipts

[English README](README.en.md)

**第一封只印出半张纸。第二封要继续发吗？**

在模拟信箱里，A 已发送一次，纸面还没人确认。选“稍后再看”，观察 B 的发送次数。再试一次回执丢失，看看多出来的那次调用去了哪里。

**[打开模拟器，选「K1 出纸中断」 →](https://shizhen-yi.github.io/shizhen-yi/receipts/)** · **[English simulator →](https://shizhen-yi.github.io/shizhen-yi/receipts/en.html)**

[![选择稍后再看后的模拟记录。A 发送一次，结果未知。B 等待上一张，发送零次。两封均未确认纸面。](docs/ledger-zh.png)](https://shizhen-yi.github.io/shizhen-yi/receipts/)

两条快捷入口会复现已经选好 K1 的场景。全程使用虚构信件，不连接打印机。也可以从头试试选错同名设备会怎样。

## A 的回执晚了，独立工位 X 也得等吗？

**[打开双工位实验](https://shizhen-yi.github.io/shizhen-yi/receipts/race.html?lang=zh)** · [离线页面](race.html) · [Python 对照代码](checks/receipt_race.py)

在第 1 轮切换「修复前」和「修复后」。独立工位 X 的回执调用从 0 次变成 1 次。B 与 A 共用打印机，这时仍须等待，发送次数保持 0。

信箱收下了 A 的发送结果，回复到达前，收件人在本地登记了查纸结论。旧回复不能清掉新记录。原先的循环遇到冲突就中止，连 X 的回执也没同步。现在 A 按顺序保留两条待办，X 在当轮就能同步。重开账本，补交发送结果，再同步查纸结论。此后才可单独发送 B，A 全程只发 1 次。

```sh
python3 -B -m checks.receipt_race
python3 -B -m checks.receipt_race --json
```

第一条命令在临时 SQLite 文件中重跑两种处理方式，并校验网页回放数据。第二条输出完整和不完整两种查纸结论下的全部记录。网页可以保存截至当前步骤的 JSON。实验只重开本地连接，模拟信箱保留在内存中。

## 走完整条流程

**[下载项目 ZIP](https://github.com/shizhen-yi/paper-receipts/archive/refs/heads/main.zip) · [互动演示源码](demo.html)**　下载后双击 `demo.html`，无需安装任何软件包。网页仓库中的源码预览不会执行脚本。页面使用内嵌记录，不会联网、读取文件或调用打印机。

1. 试选同名的 K2。连接的是 K1，授权被拒，两封信的发送次数均为 0。
2. 回到授权选择，允许 K1，选择“模拟出纸中断”，再选“稍后再看”。A 的结果未知，B 保持 0。
3. 选“没出纸或不完整”，同步结论后处理 B。A 的发送计数仍是 1，纸面确认标记保持空白。
4. 选“重选场景”，再试“模拟回执丢失”。打印机离线时也能补回执。选择“查看保存期限”可观察 91 天后的保留标记。

在[英文模拟器](https://shizhen-yi.github.io/shizhen-yi/receipts/en.html)里，授权 K1 后展开 **More paths**，再选 **Simulate a lost receipt**。补发回执时，看看信有没有重发。

每种选择沿着预计算分支前进。每条路径由 [Python 实验代码](paper_receipts/lab.py) 和 [生成器](checks/build_demo.py) 从空账本重放。返回上一步仅浏览其他情况，无法逆转真实发送。想现场执行 Python，可用下面的命令。

## 回执调了三次还是四次，A 发了几次？

点「K1 回执丢失」，离线补回执，确认纸张，再同步结果。先停在处理 B 之前。网页丢了一次答复，第 3 次调用才同步 A 的查纸结果。命令行 `lost-receipt` 丢了两次答复，要到第 4 次。两边都只模拟发送了 A 一次。

在解压后的项目目录用带 SQLite 的 Python 3.9 或更新版本运行下面的命令。它会用本地模型校验网页内嵌记录，再把两条路径并排列出来。

```sh
python3 -B -m checks.compare_receipts
```

查纸本身只改变本地状态。继续在网页里处理 B，信箱的累计回执调用会变成 4 次、5 次，A 的发送次数仍是 1。

## 终端互动

试着替收件人做一次决定。第一封 A 发送中断，第二封 B 排在后面。先选“稍后再看”，再运行一次选“未出纸或不完整”。观察 B 的计数何时从 0 变成 1。

```sh
python3 -B -m paper_receipts.demo two-letters --interactive
```

这是一个离线 Python 样例。使用含 SQLite 的 Python 3.9 或更高版本，在本目录运行即可，无需安装依赖、联网、账号、打印机或后台服务。A、B 只有合成编号。演示在内存中运行，退出即清空。发送计数记录调用次数，不能据此判断物理出纸。

## 两个一分钟实验

```sh
python3 -B -m paper_receipts.demo lost-receipt
python3 -B -m paper_receipts.demo unknown-output
```

**丢回执**　设备发送返回，服务端收到了回执，但前两次答复都丢了。执行者重开后，模拟打印机已离线。第三次补交才收到答复，直到人查纸之前，都只能标为“已发送，待查纸”。

| 观察点 | A1 发送 | 回执调用累计 | 收件人结论 |
|---|---:|---:|---|
| 首次发送返回 | 1 | 0 | 待查 |
| 两次响应丢失 | 1 | 2 | 待查 |
| 第三次回执成功 | 1 | 3 | 待查 |
| 人选完整并同步 | 1 | 4 | 已确认完整 |

**结果未知**　脚本先模拟部分输出，再暂停 B。收件人查看后选“未确认完整”，先取消一次重印，再明确同意。摘录中的 A2 代表新尝试。

```text
结果未知，B 暂停           A1 ×1   A2 ×0   B1 ×0
已检查，回执待同步         A1 ×1   A2 ×0   B1 ×0
取消重印                   A1 ×1   A2 ×0   B1 ×0
明确同意另印一张           A1 ×1   A2 ×1   B1 ×0
```

加 `--interactive` 自己选择。按 `1` 表示完整，`2` 表示未出纸或不完整，回车表示暂不决定。仅在 `unknown-output` 选 `2` 后会询问是否另印一张，必须输入 `y`。没有输入时不会确认或重印。省略互动参数时，人的动作均由演示剧本预设。

## 七个可复现实验

终端默认中文，七个场景都可追加 `--lang en` 切到英文。比如运行 `python3 -B -m paper_receipts.demo lost-receipt --lang en`，最后应看到发送 1 次、回执调用 4 次。最后一次回执记录了查纸结果。JSON 中只有 `next` 的提示文字切换语言，阶段、事件和计数保持不变。

运行 `python3 -B -m paper_receipts.demo 场景名`。使用 `--json` 获取每步操作前后的状态、动作、模拟时间、待同步序列和计数。`--json` 和 `--interactive` 二选一。

| 场景名 | 观察重点 | 可互动 |
|---|---|---|
| [two-letters](cases/two-letters.json) | A 等待查纸或回执时，B 一直为 0。同步后才可继续 | 是 |
| [lost-receipt](cases/lost-receipt.json) | 两次丢响应，补回执不重复发送 | 是 |
| [unknown-output](cases/unknown-output.json) | 人工检查、取消和明确重印 | 是 |
| [normal](cases/normal.json) | 正常发送与查纸确认分开 | 是 |
| [claim-timeout](cases/claim-timeout.json) | 领取结果不明，同号查询恢复后仍不自动发纸 | 预设 |
| [crash-after-send](cases/crash-after-send.json) | 发送后中止，两次重开均保持未知 | 预设 |
| [backoff](cases/backoff.json) | 1000 秒下载失败，1030 秒才再次下载 | 预设 |

## 验收

```sh
python3 -B -m unittest discover -s tests -v
python3 -B -m checks.cold_restart
python3 -B -m checks.build_demo
```

第一条运行合成契约、SQLite 并发与故障测试、脚本与互动测试。第二条可选，在测试专用临时目录里依次启动短时前台子进程。模拟执行者在四个位置直接退出，每个位置再开两个新进程读取记录。正常会看到四行 `PASS`。测试退出自动回收临时文件，日常演示不运行子进程。第三条重新计算每条互动路径并校验页面数据，成功显示 `PASS demo.html`。开发时若有意修改模拟规则，使用 `python3 -B -m checks.build_demo --write` 更新页面中的数据块，再跑全部检查。

## 从哪里读代码

- [状态与恢复规则](docs/state.md) 给出四个崩溃窗口、当前策略和反例，含状态图。
- [纯状态机](paper_receipts/model.py) 判断事件和角色，[事务存储](paper_receipts/store.py) 决定谁得到本次发送权。
- [执行与补回执](paper_receipts/runner.py) 中，`Relay` 没有打印机引用。[合成设备](paper_receipts/fakes.py) 在进入发送函数时就计数。
- [测试矩阵](docs/tests.md) 将 Q01–Q14 映射到断言。[边界与故障处理](docs/limitations.md) 说明为何结果未知时应先停下来。

候选版本 `0.2.0a2`。只用于合成事件与失效模式演示。请先阅读 [来源与许可状态](NOTICE.md)。
