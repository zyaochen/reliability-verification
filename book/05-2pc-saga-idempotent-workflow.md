# VER-05｜形式化状态机｜2PC 阻塞窗、Saga 补偿顺序与持久化工作流崩溃重入

> 跨微服务的扣款与库存预占放弃两阶段提交（2PC）的长锁后，改用 Saga 编排加逆序补偿，最隐蔽的缺陷藏在「下游 RPC 已在远端落盘」与「编排器本地写前日志（WAL）完成提交」之间的崩溃缝隙。单元测试与压测极难把进程宕机精确注入在这条应答在途的窗口里；把状态机写进 TLA+ 后，TLC 仅生成 22 个状态（19 个唯一状态、深度 7）即确定性打印出 7 步重复扣款最短反例，并在同时开启编排器持久化 WAL 与下游原子幂等键后，穷举全部 181 个生成状态（126 个唯一状态、深度 19）给出零违背证明。

## 核心结论

- **经典 2PC 用协调者单点阻塞换取跨节点原子性，跨微服务边界难以落地**：Gray 与 Lamport 证明，经典 2PC 的决策权系于单协调者，只要协调者在参与者落盘 `PREPARED` 后宕机，参与者只能无限期持锁僵持[[1]](https://arxiv.org/abs/cs/0408036)；PostgreSQL 与 MySQL 手册均警示未决预备事务会长期阻塞回收与连接池[[2]](https://www.postgresql.org/docs/current/sql-prepare-transaction.html)[[3]](https://dev.mysql.com/doc/refman/8.4/en/xa.html)，而外部支付网关无法接入数据库 XA[[4]](https://www.cidrdb.org/cidr2007/papers/cidr07p15.pdf)。
- **无持久日志与幂等键的 Saga，TLC 仅需 7 步即构造出重复扣款反例**：运行 `labs/tla/SagaCompensation.tla` 与 `SagaCompensationBuggy.cfg`（`EnableIdempotentLog = FALSE`、`MaxCrashes = 4`、`MaxOps = 2`），TLC 生成 22 个状态、遍历 19 个唯一状态即在深度 7 捕获 `ConsistentOutcome` 违背（退出码 12）；支付服务扣款（`chargeCount = 1`）并发出 `ChargeAck` 后编排器崩溃，重启盲目重发 `SendCharge` 瞬间把 `chargeCount` 推至 2。
- **单靠编排器 WAL 或单靠下游幂等表，各自都无法闭合状态空间**：在 `ExecCharge` 落盘后、`AckCharge` 写 WAL 前的缝隙里，编排器 WAL 依然为空，缺乏下游同事务 `idemStore` 仍会双扣[[5]](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-apis/)[[6]](https://stripe.com/blog/idempotency)；反之仅有下游幂等表而无编排器 `durableLog`，进入 `Compensating` 阶段后崩溃重启会丢失 `ReserveFailed` 方向锚点，可能倒流正向流程酿成退款后发货的失衡。
- **双守卫闭合后，TLC 在最多 4 次任意时点崩溃下穷举 126 个唯一状态零违背**：开启 `EnableIdempotentLog = TRUE`（`SagaCompensationFixed.cfg`），编排器按 `RefundLogged > ReserveFailed > ReserveLogged > ChargeLogged > Init` 优先级重放 WAL，下游以同事务唯一键去重，TLC 穷举全部 181 个生成状态、126 个唯一状态（深度 19），`TypeOK` 与 `ConsistentOutcome` 全程 0 违背（退出码 0）。
- **持久化工作流引擎只提供 `durableLog`，`idemStore` 必须由业务下游自行落盘**：无论是 Temporal[[7]](https://docs.temporal.io/workflows)[[8]](https://docs.temporal.io/workflow-execution/event)、AWS Step Functions[[9]](https://docs.aws.amazon.com/step-functions/latest/dg/concepts-error-handling.html) 还是 Restate[[10]](https://docs.restate.dev/foundations/services)，跨网络调用外部 Activity 永远是至少一次语义；生产落地还须封堵并发双活重入、缺乏隔离性脏读、非确定性重放漂移与幂等表 TTL 清理四道边界。

### 本章验证档案卡

| 维度 | 本章实跑证据与工程口径 |
|---|---|
| 验证方法 | 显式状态模型检验（TLA+ / TLC 广度优先全状态空间搜索）[[11]](https://lamport.azurewebsites.net/tla/book.html)[[12]](https://lamport.azurewebsites.net/tla/tools.html) |
| 可执行规约与配置 | `labs/tla/SagaCompensation.tla`、`labs/tla/SagaCompensationBuggy.cfg`、`labs/tla/SagaCompensationFixed.cfg` |
| 复现命令（Buggy） | `python3 labs/tla/run_tlc.py --spec SagaCompensation.tla --config SagaCompensationBuggy.cfg` |
| 复现命令（Fixed） | `python3 labs/tla/run_tlc.py --spec SagaCompensation.tla --config SagaCompensationFixed.cfg` |
| Buggy 实跑结果 | 违背 `ConsistentOutcome`（`returncode=12`）；`states_generated=22`，`distinct_states=19`，`depth=7`，最短反例 7 步 |
| Fixed 实跑结果 | 全部通过 PASS（`returncode=0`）；`states_generated=181`，`distinct_states=126`，`depth=19`，0 违背 |
| 核心安全不变量 | `TypeOK` 与 `ConsistentOutcome`（$`\text{chargeCount} \le 1 \land \text{refundCount} \le \text{chargeCount} \land \text{invReserved} \le 1`$ 及终态守恒） |
| 适用工程边界 | 适用于跨服务支付/库存/履约编排与持久化工作流；单库多表用本地 ACID，不可逆黑盒步骤须置于 Pivot 事务并辅以对账[[13]](https://microservices.io/patterns/data/saga.html) |

---

## 第 1 章 · 问题背景与传统测试的盲区

在单体数据库时代，「扣减余额并锁定库存」只需把两条 `UPDATE` 包进同一个本地 ACID 事务，由存储引擎的预写日志（WAL）与行锁联合守住原子性与隔离性，底层落盘约定参见 [DATA-01｜B+Tree 与 LSM-Tree 物理解剖：页分裂、WAL/fsync 持久性约定与写放大](https://zyaochen.github.io/sre-data/01-btree-lsm-wal/)。进程即便在两条 SQL 之间断电，重启回放 WAL 也会彻底回滚未提交修改。但微服务按领域边界拆分出独立的支付库、库存库与外部渠道 API 后，原子性需求跨越多个独立故障域，系统无法在异步网络与节点崩溃并存的前提下免费同时获得跨服务强原子性、无锁高吞吐与无阻塞高可用。

### 1.1 经典 2PC 与 XA 的结构性阻塞窗：协调者宕机如何锁死参与者

跨库原子提交的经典解法是 1978 年定型的两阶段提交（2PC）及 X/Open XA 标准：事务协调者（TM）在第一阶段向全部资源管理器（RM）发送 `PREPARE`，参与者加行锁、将 undo/redo 与 `PREPARED` 标记刷盘后回复 `YES`；协调者收齐全部 `YES` 后持久化 `COMMITTED` 决议并在第二阶段广播 `COMMIT`，任意参与者回复 `NO` 或超时则广播 `ABORT`。Leslie Lamport 在官方示例 `TwoPhase.tla` 中用不到百行规约便形式化验证了无阻塞时的提交一致性[[14]](https://github.com/tlaplus/Examples/blob/master/specifications/transaction_commit/TwoPhase.tla)。

一旦引入协调者崩溃，2PC 的不确定阻塞窗便暴露无遗。参与者投出 `YES` 进入 `PREPARED` 状态后，既不能单方面中止（其他参与者可能已收到 `COMMIT`），也不能单方面提交（另一参与者可能早已否决），只能无限期僵持等待协调者复活。Gray 与 Lamport 在《Consensus on Transaction Commit》中指出，单协调者架构决定了经典 2PC 必然阻塞[[1]](https://arxiv.org/abs/cs/0408036)。PostgreSQL 官方文档在 `PREPARE TRANSACTION` 中明确警告：未决预备事务持续持有行锁与表锁，更会钉死全局 MVCC 快照水位使 `VACUUM` 停摆、诱发全库表膨胀[[2]](https://www.postgresql.org/docs/current/sql-prepare-transaction.html)；MySQL 8.4 的 XA 手册同样提示，外部协调者崩溃后遗留的 `XA PREPARED` 事务在连接断开后仍会悬挂行锁，必须人工 `XA RECOVER` 介入[[3]](https://dev.mysql.com/doc/refman/8.4/en/xa.html)。协议演进与 3PC 的网络分区困境可对照 [DIST-12｜原子提交的宿命：2PC、3PC 与协调者阻塞问题](https://zyaochen.github.io/distributed-algorithms/12-2pc-3pc-xa/)。

分布式数据库内核可以通过把协调者托管在多副本共识组来消除单点阻塞——正如 Paxos Commit 的理论构想[[1]](https://arxiv.org/abs/cs/0408036)与 Google Spanner 在多副本 Paxos 之上运行 2PC 的工程实践[[15]](https://static.googleusercontent.com/media/research.google.com/en//archive/spanner-osdi2012.pdf)。但 Pat Helland 在 CIDR 2007 的名篇中指出，内核级 2PC 止步于单一数据库边界之内；跨越独立微服务或外部银行网关时，第三方接口不可能暴露 XA 锁协议[[4]](https://www.cidrdb.org/cidr2007/papers/cidr07p15.pdf)。

### 1.2 从 2PC 退到 Saga：为什么放弃隔离性之后，崩溃重入变成头号陷阱

为了甩掉跨服务长锁，工业界采用 Garcia-Molina 与 Salem 于 1987 年提出、Chris Richardson 在微服务架构中系统化的 Saga 模式[[13]](https://microservices.io/patterns/data/saga.html)：将长活事务拆成 $`n`$ 个本地短事务 $`T_1, \dots, T_n`$，每步完成后立即提交释放锁；若第 $`k`$ 步业务失败，则沿严格逆序执行语义补偿链 $`C_{k-1} \to \dots \to C_1`$ 抵消净效应[[16]](https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/saga-orchestration.html)。Richardson 将子事务划为三类[[13]](https://microservices.io/patterns/data/saga.html)：

- **可补偿事务（Compensatable）**：位于成败分水岭之前，具备业务逆操作（如扣款对应原路退款）。
- **枢轴事务（Pivot Transaction）**：整条 Saga 的成败判据点；在此之前失败则逆序补偿，一旦落盘则承诺推进到底（本文模型中的库存预占 `ReserveInventory` 即枢轴步骤）。
- **可重试事务（Retriable）**：位于枢轴之后，语义上不允许失败，遇故障须持续重试直至成功。

若只需「写本地库 + 发异步事件」单跳原子性，通常采用 Transactional Outbox 模式，在同一本地事务内同写业务表与发件箱表，再由 Debezium 等 CDC 工具从事务日志投递[[17]](https://microservices.io/patterns/data/transactional-outbox.html)[[18]](https://debezium.io/documentation/reference/stable/transformations/outbox-event-router.html)。一旦涉及多步条件分支与逆序补偿，则须引入显式编排器或持久化工作流引擎。

![从 2PC 阻塞提交到持久化工作流：跨服务一致性的三代演进与代价](assets/05-2pc-saga-idempotent-workflow/fig-01.svg)

轻量 Saga 消除了 2PC 阻塞窗，却把系统推入编排器崩溃重入陷阱。一次看似原子的跨进程 RPC（如 `ChargePayment`）在物理上由三个不可合并的离散阶段构成：编排器发出请求（Send）、下游落盘执行并发回应答（Execute）、编排器收到应答并持久化进度（Ack & Persist）。只要编排器进程在「下游已落盘」与「编排器持久化进度」之间的毫秒级缝隙遭遇 OOM、节点驱逐或滚动强杀，重启后的编排器在本地找不到完成记录，而下游数据库却已实打实扣掉了用户资金。

### 1.3 为什么「只加本地 WAL」或「只写重试单元测试」挡不住双扣与失衡

直觉往往把团队带向两种半成品修法与盲目的测试绿灯：

- **只靠编排器 WAL 消不掉远端落盘后的盲区**：即便编排器每一步都对本地 WAL 做 `fsync`，在 `ExecCharge` 已提交而 `ChargeAck` 仍在网络飞行时宕机，编排器 WAL 里依然为空。重启重放后必然发出第二次扣款 RPC；若支付服务未在本地事务中校验幂等键，重复扣款 100% 发生[[5]](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-apis/)[[6]](https://stripe.com/blog/idempotency)。
- **只靠下游幂等表挡不住补偿方向倒流**：若编排器不持久化 `ReserveFailed` / `Compensating` 阶段，在逆序退款完成后崩溃重启退回 `Init`，第 1 步扣款因命中旧幂等键直接返回「曾经成功」，第 2 步锁库若恰逢其他订单取消补足库存居然成功，最终编排器宣告提交——用户净付为 0 却发走实物。
- **传统测试的采样盲区**：单元测试只 Mock 单步成败，常规压测几乎无法在「下游提交完成后的微秒级窗口」精准注入 `SIGKILL` 并叠加多次连续崩溃。正如 AWS 总结其 TLA+ 实践时指出的，这类多步崩溃交错靠黑盒测试极难触发，而模型检验器可在秒级确定性定位[[19]](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)。

---

## 第 2 章 · 数学建模与形式化规约

要把模糊的编排流程图变成机器可穷举的数学证明，规约必须精确保留「编排器易失内存 vs 持久 WAL」与「下游副作用执行 vs 应答在途」这两条物理断层，同时剥离序列化与网络协议栈等无关细节。本章逐段解剖本书可执行规约 `labs/tla/SagaCompensation.tla`（274 行）及其双配置 `SagaCompensationBuggy.cfg`、`SagaCompensationFixed.cfg`。

### 2.1 模型常量、四个有限值域与 9 个状态变量

`labs/tla/SagaCompensation.tla` 的声明区（L16–L56）定义了 3 个常量、4 个有限值域集合与 9 个状态变量：

```tla
CONSTANTS
    MaxCrashes,          \* Maximum orchestrator crash/restart cycles modeled
    MaxOps,              \* Bound on side-effect counters for finite state space
    EnableIdempotentLog  \* Guard: durable WAL + idempotency keys on retries

OrchStates == {
    "Init", "ChargeSent", "ChargeDone",
    "ReserveSent", "ReserveDone", "CompSent", "CompDone",
    "Crashed", "Finished"
}
PendingAcks == {"none", "ChargeAck", "ReserveAck", "ReserveFailAck", "RefundAck"}
LogEntries  == {"ChargeLogged", "ReserveLogged", "ReserveFailed", "RefundLogged"}
IdemTokens  == {"charge_key", "reserve_key", "refund_key"}

VARIABLES
    sagaStatus, orchStep, pendingAck, durableLog, idemStore,
    chargeCount, refundCount, invReserved, crashes
```

这 9 个变量共同构成五个物理域在任意离散时刻的全局快照：

| 状态变量 | 所属物理域 | 类型域（`TypeOK`） | 初始值（`Init`） | 工程语义映射 |
|---|---|---|---|---|
| `sagaStatus` | 编排器语义状态 | `{"Running","Compensating","Committed","Aborted"}` | `"Running"` | Saga 全局阶段：正向执行、逆序补偿、提交或中止 |
| `orchStep` | 编排器易失内存 | `OrchStates`（9 态） | `"Init"` | 当前执行栈位置；进程崩溃时丢失并跳至 `"Crashed"` |
| `pendingAck` | 网络应答通道 | `PendingAcks`（5 态） | `"none"` | 下游已落盘、在途飞回编排器但尚未记入 WAL 的应答 |
| `durableLog` | 编排器持久 WAL | `SUBSET LogEntries` | `{}` | 编排器持久化追加的事件日志（受 `EnableIdempotentLog` 控） |
| `idemStore` | 下游幂等表 | `SUBSET IdemTokens` | `{}` | 下游与业务写同事务提交的幂等键集合（受同一开关控） |
| `chargeCount` | 支付服务账务 | $`0..\text{MaxOps}`$ | 0 | 支付服务实际执行扣款的累计次数 |
| `refundCount` | 支付服务账务 | $`0..\text{MaxOps}`$ | 0 | 支付服务实际执行原路退款的累计次数 |
| `invReserved` | 库存服务仓库 | $`0..\text{MaxOps}`$ | 0 | 库存服务实际锁定商品件数的累计次数 |
| `crashes` | 故障注入计数 | $`0..\text{MaxCrashes}`$ | 0 | 编排器已经历的崩溃重启轮数 |

整份规约最核心的建模决策，是把每一次跨服务 RPC 显式拆成 `Send*`、`Exec*`、`Ack*` 三个原子步并用 `pendingAck` 承接中间在途应答。如果把「发请求 + 下游执行 + 写 WAL」揉成一步，就等于在模型里悄悄假设了跨机器原子性，从而抹平真实生产中最致命的崩溃缝隙；唯有拆成三步，TLC 才能在 `Exec*` 刚产生副作用、应答仍在 `pendingAck` 中时插入 `OrchestratorCrash`。

### 2.2 15 个原子动作拆解：正向三段、逆序补偿与任意时点崩溃恢复

规约的 `Next`（L247–L262）由 15 个原子动作析取组成，覆盖扣款、锁库（含缺货分支）、逆序退款、终态收口与崩溃恢复。

#### 第一组：扣款三步（`SendCharge` / `ExecCharge` / `AckCharge`，L70–L101）

```tla
ExecCharge ==
    /\ orchStep = "ChargeSent"
    /\ pendingAck = "none"
    /\ chargeCount < MaxOps
    /\ IF EnableIdempotentLog /\ "charge_key" \in idemStore
       THEN UNCHANGED <<chargeCount, idemStore>>
       ELSE /\ chargeCount' = chargeCount + 1
            /\ idemStore' = IF EnableIdempotentLog
                            THEN idemStore \cup {"charge_key"}
                            ELSE idemStore
    /\ pendingAck' = "ChargeAck"
    /\ UNCHANGED <<sagaStatus, orchStep, durableLog, refundCount, invReserved, crashes>>

AckCharge ==
    /\ orchStep = "ChargeSent"
    /\ pendingAck = "ChargeAck"
    /\ pendingAck' = "none"
    /\ orchStep' = "ChargeDone"
    /\ durableLog' = IF EnableIdempotentLog
                     THEN durableLog \cup {"ChargeLogged"}
                     ELSE durableLog
    /\ UNCHANGED <<sagaStatus, idemStore, chargeCount, refundCount, invReserved, crashes>>
```

`SendCharge` 将 `orchStep` 从 `"Init"` 推进至 `"ChargeSent"`。紧接着在 `ExecCharge` 中，当 `EnableIdempotentLog = TRUE` 且 `"charge_key"` 首次到达时，`chargeCount' = chargeCount + 1` 与 `idemStore' = idemStore \cup {"charge_key"}` 在同一个 TLA+ 原子步里同时提交，严格对应支付库内业务扣款与幂等键写入共用同一本地 ACID 事务[[6]](https://stripe.com/blog/idempotency)；重入请求命中 `"charge_key" \in idemStore` 时则保持 `chargeCount` 不变并重新发回 `ChargeAck`。随后的 `AckCharge` 清空 `pendingAck`、推进 `orchStep' = "ChargeDone"`，并在开启守卫时把 `"ChargeLogged"` 写入 `durableLog`。

#### 第二组：库存预占与枢轴分叉（L104–L157）

进入 `ChargeDone` 后，`SendReserve` 推进至 `ReserveSent`，库存服务在成功与缺货失败间非确定性分叉：

```tla
ExecReserveSuccess ==
    /\ orchStep = "ReserveSent"
    /\ pendingAck = "none"
    /\ invReserved < MaxOps
    /\ IF EnableIdempotentLog /\ "reserve_key" \in idemStore
       THEN UNCHANGED <<invReserved, idemStore>>
       ELSE /\ invReserved' = invReserved + 1
            /\ idemStore' = IF EnableIdempotentLog
                            THEN idemStore \cup {"reserve_key"}
                            ELSE idemStore
    /\ pendingAck' = "ReserveAck"
    /\ UNCHANGED <<sagaStatus, orchStep, durableLog, chargeCount, refundCount, crashes>>

ExecReserveFail ==
    /\ orchStep = "ReserveSent"
    /\ pendingAck = "none"
    /\ "reserve_key" \notin idemStore
    /\ invReserved = 0
    /\ pendingAck' = "ReserveFailAck"
    /\ UNCHANGED <<sagaStatus, orchStep, durableLog, idemStore,
                   chargeCount, refundCount, invReserved, crashes>>
```

`ExecReserveFail` 中的 `"reserve_key" \notin idemStore /\ invReserved = 0` 守住了关键语义：若先前调用已成功锁库（只是 `ReserveAck` 丢失触发重试），具备幂等性的库存服务必须返回既有成功应答，不得把已锁库订单误判为缺货而诱发编排器退款。真正缺货时，`AckReserveFail`（L148–L157）将 `sagaStatus'` 转为 `"Compensating"`、`orchStep'` 拨回 `"ChargeDone"`，并在开启守卫时写入 `"ReserveFailed"` 至 `durableLog`；成功路径则由 `AckReserveSuccess`（L137–L145）推进至 `ReserveDone` 并记录 `"ReserveLogged"`。

#### 第三组：逆序补偿与终态收口（L160–L211）

处于 `Compensating / ChargeDone` 时，编排器按同样的三步执行逆序退款：`SendCompensate`（`CompSent`）→ `ExecCompensate`（以 `"refund_key"` 防止 `refundCount` 重复累加，发 `RefundAck`）→ `AckCompensate`（`CompDone`，写入 `"RefundLogged"`）。两条终态动作分别闭合两个终点：`FinishCommit`（L194–L201）要求 `Running / ReserveDone / pendingAck="none"`，置 `Committed / Finished`；`FinishAbort`（L204–L211）要求 `Compensating / CompDone / pendingAck="none"`，置 `Aborted / Finished`。

#### 第四组：任意时点崩溃与优先级重放恢复（L214–L245）

```tla
OrchestratorCrash ==
    /\ crashes < MaxCrashes
    /\ sagaStatus \in {"Running", "Compensating"}
    /\ orchStep \notin {"Init", "Crashed", "Finished"}
    /\ crashes' = crashes + 1
    /\ orchStep' = "Crashed"
    /\ pendingAck' = "none"
    /\ UNCHANGED <<sagaStatus, durableLog, idemStore,
                   chargeCount, refundCount, invReserved>>

OrchestratorRecover ==
    /\ orchStep = "Crashed"
    /\ IF ~EnableIdempotentLog
       THEN /\ orchStep' = "Init"
            /\ sagaStatus' = "Running"
       ELSE IF "RefundLogged" \in durableLog
            THEN /\ orchStep' = "CompDone"     /\ sagaStatus' = "Compensating"
            ELSE IF "ReserveFailed" \in durableLog
                 THEN /\ orchStep' = "ChargeDone" /\ sagaStatus' = "Compensating"
                 ELSE IF "ReserveLogged" \in durableLog
                      THEN /\ orchStep' = "ReserveDone" /\ sagaStatus' = "Running"
                      ELSE IF "ChargeLogged" \in durableLog
                           THEN /\ orchStep' = "ChargeDone" /\ sagaStatus' = "Running"
                           ELSE /\ orchStep' = "Init" /\ sagaStatus' = "Running"
    /\ UNCHANGED <<pendingAck, durableLog, idemStore,
                   chargeCount, refundCount, invReserved, crashes>>
```

`OrchestratorCrash` 允许在全部 6 个活跃中间态（无论 `pendingAck` 是否在途）随时注入最多 `MaxCrashes = 4` 次崩溃，瞬间清空易失内存 `orchStep` 与在途应答 `pendingAck`，保留磁盘上的 `durableLog`、`idemStore` 与下游真实副作用。`OrchestratorRecover` 在开启守卫时严格按如下偏序优先级重放 WAL：

$$
\text{RefundLogged} \;\succ\; \text{ReserveFailed} \;\succ\; \text{ReserveLogged} \;\succ\; \text{ChargeLogged} \;\succ\; \text{Init}
$$

由于 `durableLog` 是只增不减的事件集合，退款完成时集合中同时存有 `ChargeLogged`、`ReserveFailed` 与 `RefundLogged`。将 `RefundLogged` 与 `ReserveFailed` 严格置于 `ChargeLogged` 之上，才能确保一旦进入补偿轨道，崩溃恢复永不倒流回正向 `Running` 分支。

![SagaCompensation.tla 编排器与下游联合状态机：15 个动作与崩溃重入回路](assets/05-2pc-saga-idempotent-workflow/fig-02.svg)

### 2.3 安全不变量 `ConsistentOutcome` 与双配置受控实验

规约定义 `TypeOK`（L47–L56）保证值域约束，并用五条合取子句定义核心安全不变量 `ConsistentOutcome`（L267–L272）：

```tla
ConsistentOutcome ==
    /\ chargeCount <= 1
    /\ refundCount <= chargeCount
    /\ invReserved <= 1
    /\ (sagaStatus = "Committed" => (chargeCount - refundCount = 1 /\ invReserved = 1))
    /\ (sagaStatus = "Aborted" => (chargeCount - refundCount = 0 /\ invReserved = 0))
```

前三条在任意中间态即刻封杀重复扣款、超额或凭空退款、重复锁库；后两条锁定终态净效应守恒——提交必为「净扣 1 且锁库 1」，中止必为「净扣 0 且锁库 0」。双配置文件 `SagaCompensationBuggy.cfg` 与 `SagaCompensationFixed.cfg` 仅有一行开关差异（`EnableIdempotentLog = FALSE` 对比 `TRUE`），其余常量完全一致：

```cfg
SPECIFICATION Spec
CONSTANTS
    MaxCrashes = 4
    MaxOps = 2
    EnableIdempotentLog = FALSE   \* Fixed.cfg 中改为 TRUE
INVARIANTS
    TypeOK
    ConsistentOutcome
CHECK_DEADLOCK FALSE
```

三处配置细节决定了实验的有效性：第一，`MaxOps = 2` 而非 1，刻意为非法重复执行留出进入状态空间暴露违背的通道，避免界限常量帮缺陷「打掩护」；第二，`MaxCrashes = 4` 足以在完整补偿链的四个关键缝隙里连续叠加崩溃；第三，正常终态 `Committed` / `Aborted` 本就不再有后继动作，因此显式设置 `CHECK_DEADLOCK FALSE` 以免把合法终止误报为死锁。

---

## 第 3 章 · 机器实跑证据：7 步反例 Trace 解剖与双完整链路证明

本节全部量化数据、退出码与 7 步反例 Trace 均由本仓库基于 `tla2tools.jar v1.8.0` 实跑验证，在仓库根目录执行两条命令即可完整复现。

### 3.1 两条可复现命令与真实 TLC 实跑对照

```bash
python3 labs/tla/run_tlc.py --spec SagaCompensation.tla --config SagaCompensationBuggy.cfg
python3 labs/tla/run_tlc.py --spec SagaCompensation.tla --config SagaCompensationFixed.cfg
```

真实终端输出如下：

```text
SagaCompensation.tla + SagaCompensationBuggy.cfg: VIOLATED(ConsistentOutcome, trace=7 states) | generated=22 distinct=19 depth=7 (1.50s)
  trace: Init -> SendCharge -> ExecCharge -> OrchestratorCrash -> OrchestratorRecover -> SendCharge -> ExecCharge

SagaCompensation.tla + SagaCompensationFixed.cfg: PASS | generated=181 distinct=126 depth=19 (0.34s)
```

| 配置名称 | `EnableIdempotentLog` | `MaxCrashes` / `MaxOps` | 检验结论 | TLC 退出码 | 违背不变量 | 生成状态数 | 唯一状态数 | 搜索深度 |
|---|---|---|---|---|---|---|---|---|
| `SagaCompensationBuggy.cfg` | `FALSE` | 4 / 2 | `VIOLATED`（7 步反例） | 12 | `ConsistentOutcome` | 22 | 19 | 7 |
| `SagaCompensationFixed.cfg` | `TRUE` | 4 / 2 | PASS（全图 0 违背） | 0 | 无 | 181 | 126 | 19 |

与 [VER-02](./02-lease-gc-fencing-tokens.md) 相同，Fixed 配置探索出的状态数（181 / 126）与深度（19）反而显著大于 Buggy 配置（22 / 19、深度 7）。这是 TLC 广度优先搜索（BFS）提前终止特性的直接体现[[12]](https://lamport.azurewebsites.net/tla/tools.html)：Buggy 在第 7 层撞见首条违背状态便立刻带着退出码 12 停机；Fixed 因无任何漏洞可截断，必须穷尽包含 4 次任意崩溃叠加在内的全部 126 个可达状态（最深 19 步）才能签发通行证。

### 3.2 7 步最短反例 Trace 逐状态解剖

下表逐状态复原 `SagaCompensationBuggy.cfg` 实跑产出的 7 步最短反例 Trace，完整列出动作名、规约源码行号及 9 个变量的精确取值：

| 状态步 | 触发动作与源码位置 | `sagaStatus` | `orchStep` | `pendingAck` | `durableLog` | `idemStore` | `chargeCount` | `refundCount` | `invReserved` | `crashes` | 关键含义 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| State 1 | `Init` | `"Running"` | `"Init"` | `"none"` | `{}` | `{}` | 0 | 0 | 0 | 0 | 冷启动，副作用全为 0 |
| State 2 | `SendCharge`（L71–L76） | `"Running"` | `"ChargeSent"` | `"none"` | `{}` | `{}` | 0 | 0 | 0 | 0 | 发出第 1 次扣款 RPC |
| State 3 | `ExecCharge`（L80–L90） | `"Running"` | `"ChargeSent"` | `"ChargeAck"` | `{}` | `{}` | 1 | 0 | 0 | 0 | 支付库落盘扣款，应答在途 |
| State 4 | `OrchestratorCrash`（L215–L222） | `"Running"` | `"Crashed"` | `"none"` | `{}` | `{}` | 1 | 0 | 0 | 1 | 编排器在落盘前宕机，应答蒸发 |
| State 5 | `OrchestratorRecover`（L226–L245） | `"Running"` | `"Init"` | `"none"` | `{}` | `{}` | 1 | 0 | 0 | 1 | 无 WAL 盲目重启回 `Init` |
| State 6 | `SendCharge`（L71–L76） | `"Running"` | `"ChargeSent"` | `"none"` | `{}` | `{}` | 1 | 0 | 0 | 1 | 编排器重入，重发扣款 RPC |
| State 7 | `ExecCharge`（L80–L90） | `"Running"` | `"ChargeSent"` | `"ChargeAck"` | `{}` | `{}` | 2 | 0 | 0 | 1 | 无幂等去重再次扣款，击穿 `chargeCount <= 1` |

将这 7 步轨迹投影到编排器、持久 WAL、支付服务与库存服务四条泳道上，即可直观看到崩溃如何撕开应答窗口：

![TLC 实跑 7 步最短反例：崩溃击穿 RPC 与 WAL 缝隙导致重复扣款](assets/05-2pc-saga-idempotent-workflow/fig-03.svg)

这条 7 步反例揭示了三个反直觉的事实：第一，击穿安全不变量只需 1 次崩溃（`crashes = 1`），在生产环境中，一次容器 OOM、节点抢占或 RPC 读超时后自动重试，在语义上完全等价于 State 4 + State 5；第二，库存服务（`invReserved = 0`）甚至还未被调用，资损就已落地，把评审精力只放在补偿链而忽视正向重入属于典型失焦；第三，即便放任流程推进到逆序退款阶段，若在 `ExecCompensate` 后崩溃，盲目重置回 `Running / Init` 同样会引发重复退款或净付归零却成功提交的终态失衡。

### 3.3 拆分双守卫的消融证明：为什么「单 WAL」与「单幂等表」各自都会被击穿

在 `SagaCompensation.tla` 中，`EnableIdempotentLog` 同时开启了编排器 `durableLog` 与下游 `idemStore`。通过消融分析可以严格证明，去掉其中任何一半都会立刻留下可复现的致命漏洞：

- **只开 WAL（`durableLog`）、关闭下游幂等表（`idemStore`）**：在 State 3 `ExecCharge` 落盘后、`AckCharge` 尚未执行的缝隙里，编排器 WAL 依然严格为空集 `{}`。State 4 崩溃重启后，编排器如实重放空 WAL 回到 `Init` 并在 State 6 重发扣款；下游因无幂等键在 State 7 再次累加 `chargeCount = 2`。上面的 7 步最短反例一字不改继续成立——这从数学上证明了任何单边客户端日志都无法消除跨网络调用的未知应答缝隙[[5]](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-apis/)。
- **只开下游幂等表（`idemStore`）、关闭编排器 WAL（`durableLog`）**：此时 State 1–7 确实被 `"charge_key"` 拦截。但在逆序补偿路径中，编排器扣款成功 → 锁库缺货进入 `Compensating` → 完成退款（`refundCount = 1, "refund_key" \in idemStore`）→ 在 `FinishAbort` 前崩溃。重启因无 WAL 退回 `Running / Init`：重发扣款命中 `"charge_key"` 返回成功，重发锁库若恰逢库存被他单释放补足，则锁库成功（`invReserved = 1`）并 `FinishCommit`，最终 `chargeCount - refundCount = 0` 却发走商品，彻底击穿提交守恒条款；即便库存持续缺货，系统也会在每次崩溃后循环空转而丧失单调收敛性。

![同一崩溃缝隙下的纸带对照：盲目重入翻倍扣款 vs WAL 优先级重放与幂等去重](assets/05-2pc-saga-idempotent-workflow/fig-04.svg)

对照上图三条纸带，双守卫分工构成严密的数学闭合：`idemStore` 把 `Exec*` 与 `Ack*` 之间的至少一次重试折算为至多一次副作用，`durableLog` 借助优先级重放把工作流阶段单调钉死在正向或逆序补偿轨道上。为了把有限界证明（`MaxCrashes = 4`）推广到任意崩溃次数 $`\text{MaxCrashes} \in \mathbb{N}`$，可构造强化归纳不变量 $`I_{\text{strong}}`$：

$$
\begin{aligned}
I_{\text{strong}} \;\triangleq\;&
(\text{chargeCount} = 1 \iff \text{"charge\_key"} \in \text{idemStore}) \;\land\; (\text{chargeCount} \in \{0, 1\}) \\
&\land (\text{invReserved} = 1 \iff \text{"reserve\_key"} \in \text{idemStore}) \;\land\; (\text{invReserved} \in \{0, 1\}) \\
&\land (\text{refundCount} = 1 \iff \text{"refund\_key"} \in \text{idemStore}) \;\land\; (\text{refundCount} \in \{0, 1\}) \\
&\land \neg(\text{"ReserveLogged"} \in \text{durableLog} \land \text{"ReserveFailed"} \in \text{durableLog}) \\
&\land (\text{"ReserveFailed"} \in \text{durableLog} \implies \text{invReserved} = 0 \land \text{chargeCount} = 1) \\
&\land (\text{"RefundLogged"} \in \text{durableLog} \implies \text{"ReserveFailed"} \in \text{durableLog} \land \text{refundCount} = 1)
\end{aligned}
$$

归纳证明如下：在 `Init` 下计数器全为 0 且两集合为空，$`I_{\text{strong}}`$ 自动成立（归纳基）。在归纳步中，针对全部 15 个动作逐一验证：当 `EnableIdempotentLog = TRUE` 时，三个 `Exec*` 副作用动作仅在对应键不在 `idemStore` 时将计数从 0 增至 1 并同原子步写入该键，后续重试保持不变，故前三项等价式与 $`\{0, 1\}`$ 界恒成立；`ExecReserveFail` 要求 `invReserved = 0 /\ "reserve_key" \notin idemStore`，且 `AckReserveSuccess` 与 `AckReserveFail` 写入日志后分别进入不再回退 `ReserveSent` 的 `ReserveDone` 与 `Compensating`（由 `OrchestratorRecover` 优先级保证重入不倒流），故 `"ReserveLogged"` 与 `"ReserveFailed"` 严格互斥；`SendCompensate` 仅在 `Compensating` 下使能，其前驱必先经历 `AckCharge`（`chargeCount = 1`），故 `refundCount <= chargeCount` 恒成立；最终 `FinishCommit` 与 `FinishAbort` 分别仅在 `ReserveDone` 与 `CompDone` 使能，代入 $`I_{\text{strong}}`$ 即得终态净效应严格守恒。

---

## 第 4 章 · 模型抽象边界与落到真实生产的保护机制

TLC 返回 PASS 证明的是「在规约刻画的抽象世界里不变量零违背」。模型之外的每一条被简化的物理前提，都是生产事故最喜欢钻入的缝隙。本章拆解 `SagaCompensation.tla` 的五道抽象边界，对照六类主流工业实现，并给出数据库级原子约定与防漂移保护机制。

### 4.1 诚实拆解 `SagaCompensation.tla` 的五道抽象边界

1. **单活跃编排器假设与并发双活重入**：规约仅用单个 `orchStep` 变量建模，隐含旧编排器崩溃即彻底静默。真实集群中常见的是假死（Full GC 停顿或网络分区触发租约超时）：新编排器接管后已收到缺货通知进入退款，旧编排器苏醒却把滞留的 `SendReserve` 发往库存。必须在编排器与下游之间叠加单调 Fencing Token（参见 [VER-02](./02-lease-gc-fencing-tokens.md)）或按订单 Key 串行化（如 Restate Virtual Objects[[10]](https://docs.restate.dev/foundations/services) 或订单行乐观锁版本号），防止正向与补偿并发相撞。
2. **缺失隔离性引发的脏读与丢失更新**：Saga 释放本地短锁意味着放弃 ACID 的 `I`（隔离性）[[13]](https://microservices.io/patterns/data/saga.html)。在 `ChargeDone` 至 `Finished` 之间，外部并发请求可见中间态，易触发余额脏读或丢失更新。工程上常以业务级语义锁修补——扣款第一步先创建 `PENDING_AUTH` 预授权冻结，库存写入 `RESERVED_PENDING` 中间行，枢轴确认后再转 `CONFIRMED`，补偿时仅原子作废本单冻结行而不直接反加总余额。
3. **补偿动作自身失败与不可逆外部副作用**：规约假定 `ExecCompensate` 终能成功，但现实中可能遭遇渠道关闭原路退款或代码缺陷导致永久 `4xx`，而发短信、寄实物等步骤在物理上不可撤销。设计时必须把不可逆操作置于 Pivot Transaction 之后作为可重试步骤或作为 Pivot 本身；补偿接口须保证无业务前置拒绝条件、无限幂等可重试，并配备死信告警与人工核销台[[13]](https://microservices.io/patterns/data/saga.html)[[16]](https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/saga-orchestration.html)。
4. **幂等表 TTL 过期与同键异参漂移**：规约中 `idemStore` 永不清空，而生产库幂等表通常按 24 小时至 7 天滚动清理[[6]](https://stripe.com/blog/idempotency)。若故障任务在死信队列滞留超期后被人工重放，已过期的幂等键会形同虚设。因此下游幂等保留期 $`T_{\text{idem}}`$ 必须严格大于工作流最大重试与延迟重放窗口 $`T_{\text{retry\_max}}`$（$`T_{\text{idem}} > T_{\text{retry\_max}} + \Delta_{\text{ops}}`$），并按 IETF `Idempotency-Key` 规范校验请求体哈希指纹，阻断同键异参复用[[20]](https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/)。
5. **持久化工作流的确定性重放约束**：Temporal 与 Restate 通过重放追加式历史恢复执行栈[[7]](https://docs.temporal.io/workflows)[[8]](https://docs.temporal.io/workflow-execution/event)[[10]](https://docs.restate.dev/foundations/services)，要求工作流编排主干严格确定性——严禁直调系统时钟、随机数、无序 Map 遍历或绕开 Activity 的外部 I/O；代码发布改动步骤顺序时须做显式版本分支以兼容在途历史，详见 [RT-15｜长周期工作流与 Durable Execution 运维](https://zyaochen.github.io/sre-runtime/15-durable-execution-workflows/)。

### 4.2 六类工业系统的真实落地对照：从 XA、Outbox 到持久化工作流

用 `durableLog` 与 `idemStore` 这把统一标尺审视工业界六类主流方案，各自的能力边界清晰可见：

![工业级跨服务事务与持久化工作流实现对照：2PC、Outbox、Temporal、Step Functions 与 Restate](assets/05-2pc-saga-idempotent-workflow/fig-05.svg)

- **PostgreSQL / MySQL XA（经典 2PC）**：原生保证跨库原子性、免写补偿代码，但协调者失联诱发的 `PREPARED` 阻塞窗会迅速拖垮行锁与 MVCC 回收[[2]](https://www.postgresql.org/docs/current/sql-prepare-transaction.html)[[3]](https://dev.mysql.com/doc/refman/8.4/en/xa.html)，仅适用低并发全可控的同机房完整链路库。
- **Google Spanner（2PC over Paxos）**：协调者与参与者均为多副本共识组，彻底消除单协调者阻塞，在单一分布式数据库内核内提供跨分片外部一致性[[15]](https://static.googleusercontent.com/media/research.google.com/en//archive/spanner-osdi2012.pdf)；与 Percolator、Calvin、Saga 的架构分岔详见 [DIST-13｜分布式事务的四条岔路：Percolator、Spanner、Calvin 与 Saga](https://zyaochen.github.io/distributed-algorithms/13-distributed-transactions/)。
- **Transactional Outbox + Debezium CDC**：以本地 ACID 事务同写业务表与发件箱表消除发消息撕裂，由 CDC 按至少一次语义投递[[17]](https://microservices.io/patterns/data/transactional-outbox.html)[[18]](https://debezium.io/documentation/reference/stable/transformations/outbox-event-router.html)，消费端仍需本地去重表，多步补偿需叠加编排状态机，详见 [DATA-09｜跨服务数据一致性：2PC 阻塞窗口、Transactional Outbox、Saga 补偿、幂等键与实时对账](https://zyaochen.github.io/sre-data/09-2pc-saga-outbox/)。
- **Temporal**：服务端持久化不可变 Event History（完美充当 `durableLog`），Worker 崩溃自动重放恢复[[7]](https://docs.temporal.io/workflows)[[8]](https://docs.temporal.io/workflow-execution/event)。切忌把工作流持久化误解为外部调用精确一次——Activity 永远是至少一次投递，调用外部支付或库存必须传入基于 `WorkflowID + ActivityID` 派生的确定性业务幂等键。
- **AWS Step Functions**：通过 ASL 显式声明 `Retry` 与 `Catch` 补偿路径[[9]](https://docs.aws.amazon.com/step-functions/latest/dg/concepts-error-handling.html)。选型须紧盯 `Standard`（历史持久、执行级至多一次启动）与 `Express`（高吞吐、仅至少一次执行）的语义差异，资金写链路绝不可无幂等表直跑 `Express`。
- **Restate**：用持久 Journal 记录每次调用与 `ctx.run` 应答，并靠 Virtual Objects 按 Key 串行化请求，消除单订单并发重入竞争[[10]](https://docs.restate.dev/foundations/services)；但外部副作用落盘后、写回 Journal 前的崩溃窗口仍依赖下游幂等键闭合。

### 4.3 生产级同事务幂等表与 Outbox 落盘约定

把 `SagaCompensation.tla` 中 `ExecCharge` 的原子更新翻译到真实关系型数据库（以 PostgreSQL 为例），参考 Stripe 恢复点模型[[6]](https://stripe.com/blog/idempotency)与 IETF `Idempotency-Key` 规范[[20]](https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/)，下游服务端应建立与业务表同库的幂等表并在单一本地 ACID 事务内完成判定、扣款与响应缓存（若内部需调外部银行，则拆为 `IN_PROGRESS` 占位事务 → 携同键调外部渠道 → `COMPLETED` 落盘事务三段恢复点）：

```sql
CREATE TABLE idempotency_keys (
    idem_key       VARCHAR(128) PRIMARY KEY,
    request_sha256 CHAR(64)     NOT NULL,
    status         VARCHAR(16)  NOT NULL, -- 'IN_PROGRESS' | 'COMPLETED'
    response_code  INT,
    response_body  JSONB,
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    expires_at     TIMESTAMPTZ  NOT NULL
);

BEGIN;
INSERT INTO idempotency_keys (idem_key, request_sha256, status, expires_at)
VALUES (:key, :req_hash, 'IN_PROGRESS', NOW() + INTERVAL '7 days')
ON CONFLICT (idem_key) DO NOTHING;

SELECT request_sha256, status, response_code, response_body
FROM idempotency_keys WHERE idem_key = :key FOR UPDATE;

-- 同一事务连接内分支判定：
-- A) request_sha256 <> :req_hash -> ROLLBACK 并返回 422（同键异参冲突）
-- B) status = 'COMPLETED'        -> 释放锁并原样返回缓存 response_body（命中去重）
-- C) 首次抢占成功（IN_PROGRESS）  -> 执行扣款与留痕并置 COMPLETED：
UPDATE accounts SET balance = balance - :amount
WHERE account_id = :acct_id AND balance >= :amount;

INSERT INTO payment_records (order_id, idem_key, amount, kind)
VALUES (:order_id, :key, :amount, 'CHARGE');

UPDATE idempotency_keys
SET status = 'COMPLETED', response_code = 200, response_body = :ack_json
WHERE idem_key = :key;
COMMIT;
```

这段 SQL 与 `ExecCharge` 形成严格同构：`PRIMARY KEY + FOR UPDATE` 串行化同键并发冲击，防止双编排器同毫秒双扣；业务扣款与幂等状态共用同一 `COMMIT`，确保任一环节异常时双双回滚；一旦在 `COMMIT` 后应答丢失（即 TLC 反例的 State 3 → State 4），重入请求走分支 B 零副作用补回 `:ack_json`，推动编排器安全写入 `durableLog`。将全章方案选型收敛为如下决策树，异步任务与幂等工程实践可延伸参阅 [RT-14｜异步任务队列、分布式定时与幂等工程](https://zyaochen.github.io/sre-runtime/14-job-queues-cron-idempotency/)：

![跨服务一致性与持久化工作流选型决策树：从 2PC 到 Saga 与幂等保护机制](assets/05-2pc-saga-idempotent-workflow/fig-06.svg)

### 4.4 防止「规约已证明、代码却漂移」的四条生产保护机制

- **禁止用非事务内存缓存充当资金级幂等存储**：严禁以纯 Redis `SETNX` 作为支付或库存写接口的唯一幂等裁决。主从异步切换丢键、内存淘汰误删，或 `SETNX` 成功但后续写库回滚，都会打破 `ExecCharge` 中副作用与 `idemStore` 的原子同事务约定，等价退回 `EnableIdempotentLog = FALSE`[[6]](https://stripe.com/blog/idempotency)。
- **协议约定与网关层强制校验幂等键与重试白名单**：所有非天然幂等写端点在 OpenAPI / Protobuf 中将 `Idempotency-Key` 设为必填，网关拒绝缺失键的写请求并仅对显式声明幂等的端点开放超时自动重试；服务端对同键异参返回 422、在途冲突返回 409[[20]](https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/)。
- **把 7 步反例与补偿期崩溃固化为 CI 故障注入回归用例**：在集成测试代理中精准丢弃支付服务返回 `200 OK` 后的响应报文并重启编排器，断言重启后 `chargeCount == 1`、`invReserved == 1` 且终态为 `Committed`；再丢弃退款 `RefundAck` 并强杀编排器，断言重启后净扣归零且终态为 `Aborted`。把 TLA+ 反例沉淀为确定性仿真与 CI 缺陷排查校验机制的系统方法将在 [VER-16](./16-from-spec-to-dst-ci.md) 展开。
- **保留独立旁路实时对账作为终极备用保护**：形式化证明挡不住人工直改数据库或第三方渠道乱码，核心交易链路须部署独立于编排器的准实时旁路对账，持续巡检 `ConsistentOutcome` 在真实库表上的投影并对超期滞留的 `Running` / `Compensating` 订单告警。架构评审时可用「下游落盘后 1 毫秒编排器 OOM 重启如何保证不双扣不漏退」作必答题，配合 [DRILL-03｜数据库高可用、在线迁移与冷备 RTO 五题推演](https://zyaochen.github.io/sre-review-drills/03-database-ha-online-migration/) 锤炼直觉；下一篇 [VER-06](./06-config-rollout-poison-pill.md) 将把形式化状态机转向全局配置秒级推送，用 TLC 证明版本单调性与金丝雀回滚如何阻断异常配置引发的全网瘫痪。

---

## 参考文献

[1] Jim Gray & Leslie Lamport (2004 / ACM TODS 2006), Consensus on Transaction Commit [https://arxiv.org/abs/cs/0408036](https://arxiv.org/abs/cs/0408036)

[2] PostgreSQL Documentation, PREPARE TRANSACTION [https://www.postgresql.org/docs/current/sql-prepare-transaction.html](https://www.postgresql.org/docs/current/sql-prepare-transaction.html)

[3] MySQL 8.4 Reference Manual, XA Transactions [https://dev.mysql.com/doc/refman/8.4/en/xa.html](https://dev.mysql.com/doc/refman/8.4/en/xa.html)

[4] Pat Helland (CIDR 2007), Life beyond Distributed Transactions: an Apostate's Opinion [https://www.cidrdb.org/cidr2007/papers/cidr07p15.pdf](https://www.cidrdb.org/cidr2007/papers/cidr07p15.pdf)

[5] Malcolm Featonby (AWS Builders' Library), Making retries safe with idempotent APIs [https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-apis/](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-apis/)

[6] Brandur Leach (Stripe Engineering), Designing robust and predictable APIs with idempotency [https://stripe.com/blog/idempotency](https://stripe.com/blog/idempotency)

[7] Temporal Documentation, Workflows and Deterministic Replay [https://docs.temporal.io/workflows](https://docs.temporal.io/workflows)

[8] Temporal Documentation, Workflow Execution Event History [https://docs.temporal.io/workflow-execution/event](https://docs.temporal.io/workflow-execution/event)

[9] AWS Step Functions Documentation, Error Handling in Step Functions [https://docs.aws.amazon.com/step-functions/latest/dg/concepts-error-handling.html](https://docs.aws.amazon.com/step-functions/latest/dg/concepts-error-handling.html)

[10] Restate Documentation, Durable Execution Services [https://docs.restate.dev/foundations/services](https://docs.restate.dev/foundations/services)

[11] Leslie Lamport (2002), Specifying Systems: The TLA+ Language and Tools for Hardware and Software Engineers [https://lamport.azurewebsites.net/tla/book.html](https://lamport.azurewebsites.net/tla/book.html)

[12] Leslie Lamport & Yuan Yu, TLA+ Tools (The TLC Model Checker) [https://lamport.azurewebsites.net/tla/tools.html](https://lamport.azurewebsites.net/tla/tools.html)

[13] Chris Richardson (microservices.io), Pattern: Saga [https://microservices.io/patterns/data/saga.html](https://microservices.io/patterns/data/saga.html)

[14] Leslie Lamport (TLA+ Examples), TwoPhase.tla Formal Specification [https://github.com/tlaplus/Examples/blob/master/specifications/transaction_commit/TwoPhase.tla](https://github.com/tlaplus/Examples/blob/master/specifications/transaction_commit/TwoPhase.tla)

[15] James C. Corbett et al. (OSDI 2012), Spanner: Google's Globally-Distributed Database [https://static.googleusercontent.com/media/research.google.com/en//archive/spanner-osdi2012.pdf](https://static.googleusercontent.com/media/research.google.com/en//archive/spanner-osdi2012.pdf)

[16] AWS Prescriptive Guidance, Saga Orchestration Pattern [https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/saga-orchestration.html](https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/saga-orchestration.html)

[17] Chris Richardson (microservices.io), Pattern: Transactional Outbox [https://microservices.io/patterns/data/transactional-outbox.html](https://microservices.io/patterns/data/transactional-outbox.html)

[18] Debezium Documentation, Outbox Event Router [https://debezium.io/documentation/reference/stable/transformations/outbox-event-router.html](https://debezium.io/documentation/reference/stable/transformations/outbox-event-router.html)

[19] Chris Newcombe, Tim Rath, Fan Zhang, Bogdan Munteanu, Marc Brooker & Michael Deardeuff (CACM 2015), How Amazon Web Services Uses Formal Methods [https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)

[20] IETF HTTPAPI Working Group, The Idempotency-Key HTTP Request Header Field [https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/](https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/)

---

上一篇：[VER-04](./04-dual-write-online-migration.md) · [目录](./README.md) · 下一篇：[VER-06](./06-config-rollout-poison-pill.md)
