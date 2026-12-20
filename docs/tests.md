# 验证指南

在项目根目录运行。只需要 Python 标准库。

```sh
python3 -B -m unittest discover -s tests -v
python3 -B -m checks.cold_restart
python3 -B -m paper_receipts.demo claim-timeout --json
```

| 编号 | 可定位的测试 | 关键断言 |
|---|---|---|
| Q01 | test_contract · human_decision | 首印一次，补交设备结果后仍等人 |
| Q02 | test_contract · client_id、version / test_durability · independent_connections、identical_request | 两连接只允许一次调用，同号回放不获新许可 |
| Q03 | test_contract · not_accepted、explicit_rejection、lookup | 领取前失败、受理后丢响应、同号查询超时都不发纸 |
| Q04 | test_durability · four_crash_windows / checks.cold_restart | 四个窗口依次为 0、0、0、1。各重开两次发送增量为 0 |
| Q05 | test_contract · interrupted_or_cancelled | 部分输出、取消、掉线都保留未知。暂不决定时 B 继续等待 |
| Q06 | test_contract · lost_receipts、lost_first / test_durability · pending_ack | 两次丢回执响应，第三次成功。回执调用 3 次、发送 1 次。其他记录库可继续同步 |
| Q07 | test_contract · human_authority、decision_while_sync，test_round，test_receipt_race | 拒绝越权和相反决定，旧版本不能擦掉新决定 |
| Q08 | test_contract · reprint_requires | 取消、未同步、旧尝试号、错误前序号全部不新增发送 |
| Q09 | test_contract · block_next、due_order / test_demo · two_letter | 等待查纸、回执未同步、手动暂停均不能下发下一张 |
| Q10 | test_contract · backoff / test_durability · write_failure、missing、corrupt、damaged | 重试时间跨执行者保存，数据库故障停机，损坏数据不覆盖 |
| Q11 | test_lab · target、earlier、rotation、two_executors | 同名设备须匹配编号。拒绝默认授权、边界同秒、旧预约和失效绑定。两执行者共用一份账本 |
| Q12 | test_lab · boundary_recovery | 未兑换满 600 秒拒绝。已成功兑换的原模拟身份可在 24 小时内复核，撤销或更换关系优先拒绝 |
| Q13 | test_lab · cancel、read_and_recipient | 领取前撤回不会下载，领取后拒绝撤回。拆阅、查纸、寄件人收到确认互相独立 |
| Q14 | test_lab · expiry、all_paths | 投递满 90 天后清除未收藏标记。未决和旧编号保留，已收藏及未满期记录继续保留 |

`tests/test_lab.py` 的展示测试会重算每条路径，并把所有状态和按钮与 `demo.html` 的内嵌数据对比。可以单独运行 `python3 -B -m checks.build_demo`。该检查只验证分支和数据，不启动浏览器。页面脚本或样式变更后，可在窄屏和宽屏浏览器各走一遍 README 的四步，同时检查返回、重新选择和重置。

`tests/test_demo.py` 还会读回所有案例，比较两轮逐步轨迹、期望状态与禁止动作。交互模式覆盖回车、取消、检查与重印。`--json` 输出合成时间、动作前后状态和发送计数，不包含信件内容。可以用 `python3 -B -m unittest discover -s tests -k Q04 -v` 定位单组。

## 新增案例

`cases/` 是可读的合成事件表。`events` 每一步给出动作与有限参数，`expect` 逐步记录期望结果，`final` 是终局断言，`forbidden` 声明整段不得发生的动作。加入内置案例时同步修改 `paper_receipts/demo.py` 的 `CASES`，扩展断言并跑全套测试。不要加入可执行脚本、真实内容或机器标识。测试以异常和非零退出表示失败，发现回归先停在模拟层。
