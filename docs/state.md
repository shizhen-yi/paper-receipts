# 一张纸，两种进度

一封信有一个消息编号。每次明确的打印意图有一个新的尝试编号，例如 A1 和 A2。另有发信方的 `client` 编号，同一配对内重复提交相同编号时，模拟信箱返回原消息。每份 SQLite 记录库代表一个逻辑出口。

## 哪些动作可以重试

| 事件 | 模拟器的规则 | 反例 |
|---|---|---|
| 下载失败 F1 | 到期前保持队首，记录重试时间。空轮询和重启都不能缩短 30 秒的等待 | 第二次扫描忘记比较时间，导致连续下载 |
| 领取响应丢失 F2 | 记录 `claim_unknown`，只用原尝试号查询。原领取成立也先进入待查状态 | 恢复时另起一次领取并自动发送 |
| 首封未决 F3 | 同一出口仅允许一个未结束尝试，收到发送回执后仍须等人决定 | 每轮只发一张，下一轮却继续发第二张 |
| 回执响应丢失 | 按同一尝试、同一事件补交。对端按顺序去重 | 把补回执误当成重打一张 |
| 确认不完整 | 人查看后记录 `checked`。同步完、明确同意、新尝试号和正确前序号齐备才能重印 | “没打好”按钮直接触发重印 |

```mermaid
stateDiagram-v2
    [*] --> claiming
    claiming --> claimed: 领取成功
    claiming --> claim_unknown: 答复丢失或恢复
    claimed --> claim_unknown: 恢复
    claiming --> refused: 拒绝
    claim_unknown --> refused: 确认未受理
    refused --> closed: 人工关闭
    claimed --> sending: 先提交发送标记
    sending --> sent_unconfirmed: 调用返回
    sending --> output_unknown: 中断或恢复
    claim_unknown --> output_unknown: 查到原领取
    sent_unconfirmed --> confirmed: 人确认完整
    sent_unconfirmed --> checked: 人检查后未确认完整
    output_unknown --> confirmed: 人确认完整
    output_unknown --> checked: 人检查后未确认完整
```

**纸面结果和回执同步分开。** `outcome` 保留原始发送结果。`phase` 记录当前阶段，`paper` 只在收件人选择后出现。`pending` 是有序待同步事件。例如用户在首个回执仍未同步时选择“完整”，序列为 `[output_unknown, confirmed]`。本机显示用户已经选择，出口仍锁定。先提交未知，再提交确认。迟到的旧回执无权改写人工结论或更新新的尝试。

**出口放行条件**　`confirmed`、`checked` 或已确认未受理且人工关闭的 `closed`，同时 `pending` 为空。`closed` 没有纸面结论。选择稍后查看不会解锁。新一封还需输出已启用、模拟打印机可用且已到期。常规调度按投递时间和消息编号排序。显式重印是单独入口。

## 为什么重启不重打

| 人为中止点 | 已提交状态 | 恢复后 | 进入过发送函数的次数 |
|---|---|---|---:|
| `after_intent` | claiming | claim_unknown | 0 |
| `after_claim` | claimed | claim_unknown | 0 |
| `before_send` | sending | output_unknown | 0 |
| `after_send` | sending | output_unknown | 1 |

最后两行在数据库里无法区分。硬件可能还未动作，也可能只出了一部分。此时自动重打会丢失这一区别。恢复只允许核对和补回执。独立测试 `checks.cold_restart` 用单独的计数文件观察这两条路径，执行器不会读该文件作决策。

## 持久化和并发

1. `reserve` 在 `BEGIN IMMEDIATE` 事务里分配唯一尝试号，数据库的条件唯一索引限制一个占用者。相同意图重放只返回快照，不返回动作。
2. `transition(snapshot, event)` 只处理合法版本、角色与阶段。`apply` 按尝试号和旧版本做条件更新。事务提交后，首次从 `claimed` 到 `sending` 的调用者才能消费一次 `send` 动作。动作本身不会写进可重放的日志。
3. 发送后同时写入输出结果和待交回执。若用户在补交期间作决定，旧版本的确认更新会被拒，已保存的序列保留，下一次按原键幂等同步。
4. 每次事务检查记录数量、内容摘要、当前占用及同一消息的前序链。失败后停止使用该连接。示例每次检查整张小表，未做大规模吞吐优化。
5. 热路径下只允许一个受控的发送执行者。多个连接可竞争同一事务。恢复前须保证先前执行者已退出，不能用超时推断它已经停止。
