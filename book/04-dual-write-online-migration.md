# VER-04｜形式化状态机｜在线双写迁移、历史回填与切读窗口零丢数不变量

> 在不停服的在线数据库迁移里，先开启线上双写、再启动后台历史回填、待全量扫表完成后切读新库，看似条理清晰且无懈可击；然而只要回填线程读到一条旧快照后稍作延迟，线上实时双写就可能率先把同一主键推进到更高版本，随后迟到的回填写入便会静默覆盖新库，让数据在双端全部返回成功的前提下发生时光倒流。通过将旧库、新库、实时双写通道、历史回填缓存与切读校验机制抽象为可执行的 TLA+ 状态机，TLC 模型检验器无需依赖压测运气，仅生成 71 个状态便能确定性打印出 5 步最短反例 Trace，并在开启存储端单调版本 CAS 守卫后穷举 2350 个生成状态（650 个唯一状态）给出零回退的机器证明。

## 核心结论

- **「先开双写、再跑回填」无法消除双通道并发乱序**：只要应用层线上双写与后台历史回填共享同一个目标新库且缺乏统一的提交全序，这两条异步路径就会在任意热键上形成经典的读写—写竞争；即便每条语句单独看都合法且不抛异常，无条件的 `UPSERT` 或 `REPLACE INTO` 依然会把陈旧快照覆盖到已生效的新版本之上[[1]](https://stripe.com/blog/online-migrations)[[2]](https://www.confluent.io/blog/using-logs-to-build-a-solid-data-infrastructure-or-why-dual-writes-are-a-bad-idea/)。
- **关闭版本 CAS 时，TLC 仅需 5 步即构造出数据静默回退反例**：运行 `labs/tla/DualWriteMigration.tla` 与 `DualWriteMigrationBuggy.cfg`（`EnableVersionCAS = FALSE`，`MaxVer = 3`），TLC 仅生成 71 个状态、遍历 47 个唯一状态即在深度 5 捕获 `NoDataRegression`（$`\forall k \in \text{Keys} : \text{newVer}[k] \ge \text{maxNewVer}[k]`$）违背（退出码 12）；最短反例甚至只涉及单个键 `"k1"`，且全程零节点崩溃、零网络丢包、零超时重试。
- **单调版本 CAS 必须同时覆盖历史回填与实时双写两条落盘路径**：开启 `EnableVersionCAS = TRUE`（`DualWriteMigrationFixed.cfg`），使 `NewDB` 在落盘时原子执行 `Max(newVer[k], v)`（工程上对应 `WHERE version < incoming_version` 条件更新）后，TLC 穷举全部 2350 个生成状态、650 个唯一状态（深度 13），`TypeOK` 与 `NoDataRegression` 全程 0 违背（退出码 0）。
- **切读窗口的零丢数依赖「单调版本保护机制」与「全键排空齐平校验机制」双重闭合**：单纯靠版本条件写只能保证新库永不向过去倒退，还不足以直接切读；切读动作 `CutoverRead` 必须以所有键满足在途双写归零、回填缓存归零且新旧版本齐平为硬前置条件，生产中须借由影子读比对与持续行级校验逼近这一条件[[3]](https://github.com/github/scientist)[[4]](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Validating.html)。
- **跨出有限状态模型后，删除墓碑、部分提交与日志定序构成真正分水岭**：基础模型省略了物理删除（硬删会导致回填复活已删行）、应用层写旧库成功而写新库前进程宕机（局部失败丢数）以及用物理时钟代替单调版本号引发的时钟偏斜；能拿到有序 Binlog / WAL 的场景应优先用 CDC 单一日志流加水位线回填替代应用层裸双写[[5]](https://debezium.io/blog/2021/10/07/incremental-snapshots/)[[6]](https://vitess.io/docs/21.0/reference/vreplication/movetables/)。

### 本章验证档案卡

| 维度 | 本章实跑证据与工程口径 |
|---|---|
| 验证方法 | 显式状态模型检验（TLA+ / TLC 广度优先全状态空间搜索）[[7]](https://lamport.azurewebsites.net/tla/book.html)[[8]](https://lamport.azurewebsites.net/tla/tools.html) |
| 可执行规约与配置 | `labs/tla/DualWriteMigration.tla`、`DualWriteMigrationBuggy.cfg`、`DualWriteMigrationFixed.cfg` |
| 复现命令（Buggy） | `python3 labs/tla/run_tlc.py --spec DualWriteMigration.tla --config DualWriteMigrationBuggy.cfg` |
| 复现命令（Fixed） | `python3 labs/tla/run_tlc.py --spec DualWriteMigration.tla --config DualWriteMigrationFixed.cfg` |
| Buggy 实跑结果 | 违背 `NoDataRegression`（`returncode=12`）；`states_generated=71`，`distinct_states=47`，`depth=5`，最短反例 5 步 |
| Fixed 实跑结果 | 全部通过 PASS（`returncode=0`）；`states_generated=2350`，`distinct_states=650`，`depth=13`，0 违背 |
| 核心安全不变量 | `TypeOK`（6 变量值域约束）与 `NoDataRegression`（$`\forall k \in \text{Keys} : \text{newVer}[k] \ge \text{maxNewVer}[k]`$） |
| 适用工程边界 | 适用于分库分表重分片、异构数据库升级（如 MySQL 迁 TiDB / PostgreSQL / DynamoDB）及在线表重构；若存在高频物理 `DELETE`、跨行强事务或无法改造表结构增加单调版本列，须改走 CDC 单一日志流（Debezium / Vitess）或分片级短促停写割接 |

---

## 第 1 章 · 问题背景与传统测试的盲区

在库容量停留在几十 GB 的年代，数据库迁移只需在凌晨停服、导出旧库、导入新库并核对校验和。这种「全量停写 + 离线拷贝」之所以天然安全，是因为它在物理时间轴上把历史拷贝与增量写入彻底切分成互不重叠的两个阶段，从源头消灭了并发竞态。

随着核心交易、订单与账务系统的库容量迈过数十 TB，停机割接撞上了不可逾越的物理墙。即便按 500 MB/s 的理想顺序导入速率估算，搬运 20 TB 数据叠加索引重建与预热也需停服超 11 小时；而 99.99% 可用性全年的错误预算仅有 52.6 分钟。因此，以 Stripe 在线迁移四步法[[1]](https://stripe.com/blog/online-migrations)以及 Martin Fowler 总结的 Parallel Change[[9]](https://martinfowler.com/bliki/ParallelChange.html)与 Strangler Fig 模式[[10]](https://martinfowler.com/bliki/StranglerFigApplication.html)为代表的零停机迁移范式，成为了大型分布式系统演进的标准动作。

### 1.1 在线迁移「四步法」与两股写流的天然对抗

标准零停机双写迁移通常拆解为四个阶段：

1. **开启双写（Dual-Write）**：应用保持读旧库 `OldDB`，线上写请求在更新 `OldDB` 后同步或异步双写至新库 `NewDB`。
2. **历史回填（Historical Backfill）**：后台工作线程按主键区间分批扫描 `OldDB` 存量记录并批量写入 `NewDB`。
3. **影子校验与切读（Shadow Diff & Cutover Read）**：回填结束后先开启双读比对（主读 `OldDB`、旁路异步读 `NewDB` 校验差异），差异率归零后逐步切读 `NewDB`。
4. **停写旧库与退服（Contract & Decommission）**：将写主库切向 `NewDB`，停写旧库并在回滚观察期后下线。

这套四步法画在白板上显得逻辑自洽：双写覆盖新变更、回填覆盖老数据，二者取并集似乎就等于完整新库。然而两股写流在时间轴上属于不可交换的覆写操作，无法直接按集合并集叠加。Martin Kleppmann 批判应用层裸双写时指出，当两个独立写入方分别向两套存储并发施加修改且缺乏全局提交全序时，不同路径观察到的事件次序必然交叉，进而造成永久不一致[[2]](https://www.confluent.io/blog/using-logs-to-build-a-solid-data-infrastructure-or-why-dual-writes-are-a-bad-idea/)。在双写叠加回填的场景下，单单一个线上请求线程与一个后台回填线程，就足以在同一个主键 $`k`$ 上演化出错乱的落盘顺序。

### 1.2 为什么「先开双写、再跑回填」依然拦不住数据时光倒流

许多团队常以为「先全量发布开启双写，确认所有节点生效后再启动历史回填」就能避免丢数。这个顺序确实挡住了「回填刚扫过主键 $`k`$、业务随后修改 $`k`$ 却因双写未开而漏写」的空洞，但它反而构造了一个持续数天的高危重叠窗口：

假设 10:00:00.000，回填线程执行 `SELECT * FROM orders WHERE id BETWEEN 10000 AND 11000` 从 `OldDB`（或其从库）拉取了 1000 行快照，其中订单 `k1` 为版本 `v1`（`status = 'PENDING'`），在内存完成格式转换并等待限速放行耗时 200 毫秒。就在 10:00:00.050，用户完成支付，线上业务把 `OldDB` 中 `k1` 推进到 `v2`（`status = 'PAID'`）并立刻双写落盘 `NewDB`。紧接着在 10:00:00.200，回填线程限速放行，执行不带版本校验的 `UPSERT` 或 `REPLACE INTO`，把 200 毫秒前的旧快照 `v1` 直接覆写进 `NewDB`。

![在线数据库迁移三代防线演进：从停机割接到版本条件写与日志水位线](assets/04-dual-write-online-migration/fig-01.svg)

三代防线的演化轨迹清晰揭示了信任边界的下移：第一代靠停服消灭并发；第二代裸双写加无条件回填换来零停机，却把正确性押注在「回填碰巧没撞上正在修改的行」；直到第三代，系统才把防线压进数据面——要么在目标库提交点强制执行带单调版本号的条件写（Versioned Value / CAS）[[11]](https://martinfowler.com/articles/patterns-of-distributed-systems/versioned-value.html)，要么放弃应用双写，改由源库事务日志（Binlog / WAL）的单一有序流配合水位线窗口合并存量快照与实时增量[[5]](https://debezium.io/blog/2021/10/07/incremental-snapshots/)。

面对上述反例，常见的直觉补丁是把回填语句改成 `INSERT IGNORE`（仅当 `NewDB` 无该主键时才插入）。这一补丁能挡住「新库为空、双写先插 `v2`、回填后写 `v1`」的单次碰撞，却在两类常态路径上失效：一是迁移横跨数天需要二次重扫补刷，或双写通道自身因消息队列重放/重试导致旧版本 `v2` 晚于新版本 `v3` 到达——主键早已存在，`INSERT IGNORE` 无法处理合法更新；二是删改交错与部分列回填场景下，仅靠「行是否存在」的 1 比特信息无法区分因果先后，必须引入显式单调版本号。

### 1.3 传统迁移演练、抽样校验与单元测试为何漏检这 5 步竞态

这项缺陷之所以屡屡穿过单测与预发演练，根源在于四重观测盲区。第一，双写代码与回填脚本常分属不同仓库与团队，单元测试只验证各自单步正确性，不会编排跨进程的并发交错。第二，预发与生产的冲突概率呈数量级失真：设表行数 $`N = 10^8`$、单批回填在途滞留窗为 $`\Delta t`$、从库复制延迟引入的快照老化为 $`\Delta t_{\text{lag}}`$、线上写速率为 $`\lambda`$，单遍全量扫描期间的期望覆写碰撞次数近似为：

$$
E[\text{collisions}] \approx \lambda \cdot (\Delta t + \Delta t_{\text{lag}})
$$

预发环境流量稀疏且无延迟（$`\lambda = 5\ \text{QPS}`$、$`\Delta t_{\text{eff}} = 0.01\ \text{s}`$），碰撞期望仅 $`0.05`$ 次，演练十次有九次全绿；而生产主库（$`\lambda = 10{,}000\ \text{QPS}`$、从库延迟叠加缓冲 $`\Delta t_{\text{eff}} = 3.2\ \text{s}`$）单遍扫描即可制造约 $`32{,}000`$ 次潜在覆写。第三，覆写瞬间双方均收到 `OK (1 row affected)`，零 5xx、零异常堆栈、监控全绿。第四，切读前的 `COUNT(*)` 核对与万分之一抽样极难命中 0.03% 的静默腐败行。AWS 在总结其存储系统 TLA+ 实践时指出，此类多步跨组件交错且运行时零报错的协议缺陷，靠黑盒测试极难稳定复现，唯有在动工前交给模型检验器穷举搜索，才能在数秒内确定性暴露[[12]](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)。

---

## 第 2 章 · 数学建模与形式化规约

要把「在线双写 + 历史回填 + 切读切换」的架构方案从口头争辩推进到机器证明，我们需要剥离 SQL 方言、连接池参数与分批大小等实现细节，把真正决定数据生死的并发骨架抽炼为一份可执行的 TLA+ 规约[[7]](https://lamport.azurewebsites.net/tla/book.html)。在 TLA+ 中，整个迁移系统被定义为一组有限状态变量的初始谓词 `Init`、一组以析取（`\/`）形式组合的原子状态转移 `Next`，以及要求在全状态空间内任意可达状态都必须恒为真的安全不变量 `Invariant`。

本节逐行拆解本书仓库中已通过 CI 实跑验证的可执行规约 `labs/tla/DualWriteMigration.tla`（完整代码共 109 行），以及它对应的两份对照配置文件 `DualWriteMigrationBuggy.cfg` 与 `DualWriteMigrationFixed.cfg`。整份规约仅使用 6 个状态变量、5 个原子动作与 1 个布尔防御开关 `EnableVersionCAS`，便完整复现了在线双写迁移中最核心的并发回退缺陷及其修复证明。

### 2.1 常量、键集合与 6 个状态变量

打开 `labs/tla/DualWriteMigration.tla` 的头部与初始化段（L12–L47），可以看到模型声明了两个外部常量、一个包含两个主键的有限集合 `Keys`，以及 6 个描述全局快照的状态变量：

```tla
EXTENDS Naturals

CONSTANTS
    MaxVer,             \* Maximum logical row version modeled
    EnableVersionCAS    \* Guard: require incoming version > current NewDB version

Keys == {"k1", "k2"}

VARIABLES
    oldVer,             \* [Keys -> 1..MaxVer] (authoritative version in OldDB)
    newVer,             \* [Keys -> 0..MaxVer] (current version in NewDB; 0 = absent)
    maxNewVer,          \* [Keys -> 0..MaxVer] (highest version ever written to NewDB)
    pendingDual,        \* [Keys -> 0..MaxVer] (in-flight live dual-write version)
    backfillBuf,        \* [Keys -> 0..MaxVer] (snapshot read by backfill worker)
    readTarget          \* {"OldDB", "NewDB"} (where application reads are routed)

vars == <<oldVer, newVer, maxNewVer, pendingDual, backfillBuf, readTarget>>

Max(a, b) == IF a >= b THEN a ELSE b

TypeOK ==
    /\ oldVer \in [Keys -> 1..MaxVer]
    /\ newVer \in [Keys -> 0..MaxVer]
    /\ maxNewVer \in [Keys -> 0..MaxVer]
    /\ pendingDual \in [Keys -> 0..MaxVer]
    /\ backfillBuf \in [Keys -> 0..MaxVer]
    /\ readTarget \in {"OldDB", "NewDB"}

Init ==
    /\ oldVer = [k \in Keys |-> 1]
    /\ newVer = [k \in Keys |-> 0]
    /\ maxNewVer = [k \in Keys |-> 0]
    /\ pendingDual = [k \in Keys |-> 0]
    /\ backfillBuf = [k \in Keys |-> 0]
    /\ readTarget = "OldDB"
```

这 6 个状态变量把线上迁移过程中横跨旧库、应用双写通道、后台回填工作线程、新库与读路由网关五个角色的物理状态浓缩成了精确的数学函数映射：

| 状态变量 | 所属角色 | 类型域（`TypeOK`） | 初始值（`Init`） | 工程语义映射 |
|---|---|---|---|---|
| `oldVer` | 旧库 `OldDB` | `[Keys -> 1..MaxVer]` | 全 1 | 旧库中每个主键当前保存的权威逻辑版本；初始为 1 代表迁移开始前已存在的历史存量数据 |
| `newVer` | 新库 `NewDB` | `[Keys -> 0..MaxVer]` | 全 0 | 新库中每个主键当前实际落盘的版本号；0 表示该主键尚未写入新库（行缺失） |
| `maxNewVer` | 历史辅助变量（Ghost） | `[Keys -> 0..MaxVer]` | 全 0 | 新库自迁移启动以来曾成功落盘过的最高版本号水位；用于在不变量里直接检测版本是否发生时光倒流 |
| `pendingDual` | 线上双写通道 | `[Keys -> 0..MaxVer]` | 全 0 | 业务修改旧库后发往新库、但尚未在 `NewDB` 完成落盘的在途双写版本号；0 表示无在途双写 |
| `backfillBuf` | 历史回填线程 | `[Keys -> 0..MaxVer]` | 全 0 | 后台回填 Worker 已从 `OldDB` 读出、缓存在内存或批处理队列里准备写入 `NewDB` 的历史快照版本；0 表示空闲 |
| `readTarget` | 读流量路由开关 | `{"OldDB", "NewDB"}` | `"OldDB"` | 应用读请求当前指向的数据源；初始读旧库，满足严苛追平条件后才允许切向新库 |

这一模型设计中有三处精妙的抽象手法值得体会：

1. **用逻辑整数版本代表行演化**：模型无需记录具体业务字段，只要给旧库每次修改赋予严格递增的逻辑版本 $`1 \to 2 \to 3`$，任何版本变小（如 `newVer[k]` 从 2 退回 1）即等价于业务数据静默回退，与 Versioned Value 模式同构[[11]](https://martinfowler.com/articles/patterns-of-distributed-systems/versioned-value.html)。
2. **引入历史幽灵变量 `maxNewVer` 记录高水位**：`maxNewVer` 作为只增不减的辅助观察变量记录 `NewDB` 到达过的峰值，不参与任何前置条件分叉，却能将「新库永不回退」简洁写成 `newVer[k] >= maxNewVer[k]`。
3. **以 `Keys == {"k1", "k2"}` 兼顾单键竞争与多键切读校验机制**：单键 `"k1"` 已足以构造 5 步回退反例，引入双键则迫使 `CutoverRead` 接受多键协同追平考验，防止 `k1` 刚追平而 `k2` 尚有在途写就草率切读。

### 2.2 5 个原子动作与双通道并发语义

接下来我们逐个审视 `labs/tla/DualWriteMigration.tla` 中定义的 5 个原子动作（L48–L101）。在 TLA+ 语义下，只要多个动作的前置条件同时成立，TLC 就会穷举所有可能的执行排列，从而把真实世界里任意的线程抢占、批处理限速停顿、从库读取延迟以及网络包乱序送达全部覆盖在内。

```tla
\* 动作 1：后台回填 Worker 从 OldDB 读取键 k 的历史快照，暂存至 backfillBuf[k]
BackfillRead(k) ==
    /\ readTarget = "OldDB"
    /\ backfillBuf[k] = 0
    /\ backfillBuf' = [backfillBuf EXCEPT ![k] = oldVer[k]]
    /\ UNCHANGED <<oldVer, newVer, maxNewVer, pendingDual, readTarget>>

\* 动作 2：线上业务写入 OldDB（权威版本 +1），并把同版本写请求挂入双写在途通道
LiveWriteOld(k) ==
    /\ oldVer[k] < MaxVer
    /\ pendingDual[k] = 0
    /\ LET nextV == oldVer[k] + 1
       IN  /\ oldVer' = [oldVer EXCEPT ![k] = nextV]
           /\ pendingDual' = [pendingDual EXCEPT ![k] = nextV]
    /\ UNCHANGED <<newVer, maxNewVer, backfillBuf, readTarget>>

\* 动作 3：线上在途双写抵达 NewDB 并落盘
LiveDualWriteNew(k) ==
    /\ pendingDual[k] > 0
    /\ LET v == pendingDual[k]
           applied == IF EnableVersionCAS THEN Max(newVer[k], v) ELSE v
       IN  /\ newVer' = [newVer EXCEPT ![k] = applied]
           /\ maxNewVer' = [maxNewVer EXCEPT ![k] = Max(maxNewVer[k], applied)]
           /\ pendingDual' = [pendingDual EXCEPT ![k] = 0]
    /\ UNCHANGED <<oldVer, backfillBuf, readTarget>>

\* 动作 4：回填 Worker 把缓存在 backfillBuf[k] 中的历史快照冲刷到 NewDB
BackfillWriteNew(k) ==
    /\ backfillBuf[k] > 0
    /\ LET v == backfillBuf[k]
           applied == IF EnableVersionCAS THEN Max(newVer[k], v) ELSE v
       IN  /\ newVer' = [newVer EXCEPT ![k] = applied]
           /\ maxNewVer' = [maxNewVer EXCEPT ![k] = Max(maxNewVer[k], applied)]
           /\ backfillBuf' = [backfillBuf EXCEPT ![k] = 0]
    /\ UNCHANGED <<oldVer, pendingDual, readTarget>>

\* 动作 5：当所有键的回填与双写均已排空且新旧版本严格齐平时，将读流量切至 NewDB
CutoverRead ==
    /\ readTarget = "OldDB"
    /\ \A k \in Keys :
        /\ backfillBuf[k] = 0
        /\ pendingDual[k] = 0
        /\ newVer[k] = oldVer[k]
    /\ readTarget' = "NewDB"
    /\ UNCHANGED <<oldVer, newVer, maxNewVer, pendingDual, backfillBuf>>
```

逐条解剖这 5 个动作，可以看到三个决定系统安全性的结构要点：

第一，规约把回填拆为 `BackfillRead(k)` 与 `BackfillWriteNew(k)` 两步，并把双写拆为 `LiveWriteOld(k)` 与 `LiveDualWriteNew(k)` 两步。因为真实架构中「读旧库」与「写新库」跨越独立物理机与网络边界，拆成两步才能忠实刻画异步缓冲窗，让 TLC 穷举中间插入任意实时修改的交错。

第二，核心开关 `EnableVersionCAS` 同时作用于 `LiveDualWriteNew(k)` 与 `BackfillWriteNew(k)` 两条落盘路径：

```tla
applied == IF EnableVersionCAS THEN Max(newVer[k], v) ELSE v
```

`FALSE` 时 `NewDB` 盲目覆写 `newVer'[k] = v`（等价于无条件 `UPSERT` / `REPLACE INTO`）；`TRUE` 时在原子提交点取 `Max(newVer[k], v)`，仅当传入版本严格更高才推进状态（等价于 `WHERE version < incoming_version`）。

第三，`CutoverRead` 以全称量词 `\A k \in Keys` 要求所有键同时满足回填缓存归零、在途双写排空且新旧版本齐平；同时 `BackfillRead(k)` 受 `readTarget = "OldDB"` 约束，确保切读后不会再发起新的历史回填。

![DualWriteMigration.tla 双通道联合状态机：5 个原子动作与单调版本闸门](assets/04-dual-write-online-migration/fig-02.svg)

该状态机与 [VER-02](./02-lease-gc-fencing-tokens.md) 的租约 Fencing 状态机共享同一深层同构性：前者的两条竞争流是「新主」与「GC 僵尸旧主」，后者是「线上双写」与「后台回填」。只要上游存在多条异步写路径，靠客户端顺序碰运气必然失效，唯一完整链路解法都是把单调版本号的原子比较闸门下沉到目标存储提交点。

### 2.3 安全不变量 `NoDataRegression` 与双配置对照设计

`labs/tla/DualWriteMigration.tla` 定义了两条全状态空间安全不变量：确保变量类型不越界的 `TypeOK`，以及刻画零静默回退的核心业务安全不变量 `NoDataRegression`（L106–L107）：

```tla
\* Safety invariant: NewDB never silently regresses to a version older than its peak.
NoDataRegression ==
    \A k \in Keys : newVer[k] >= maxNewVer[k]
```

这条不变量的物理含义十分直白：对集合 `Keys` 中的每一个主键 $`k`$，新库当前保存的版本号 `newVer[k]` 必须始终大于等于新库历史上曾落盘过的最高版本号 `maxNewVer[k]`。由于每次 `NewDB` 落盘都会将 `maxNewVer'[k]` 更新为 `Max(maxNewVer[k], applied)`，所以 `maxNewVer[k]` 是严格单调不减的；只要发生过哪怕一次旧快照把 `NewDB` 里的某条记录覆写成更早版本，`newVer[k]` 就会跌破 `maxNewVer[k]`，使得 `NoDataRegression` 瞬间求值为 `FALSE`。

仓库同样配备了两份严格受控的 `.cfg` 配置文件，二者唯一的不同就是布尔开关 `EnableVersionCAS` 的取值：

```cfg
\* labs/tla/DualWriteMigrationBuggy.cfg
SPECIFICATION Spec

CONSTANTS
    MaxVer = 3
    EnableVersionCAS = FALSE

INVARIANTS
    TypeOK
    NoDataRegression

CHECK_DEADLOCK FALSE
```

```cfg
\* labs/tla/DualWriteMigrationFixed.cfg
SPECIFICATION Spec

CONSTANTS
    MaxVer = 3
    EnableVersionCAS = TRUE

INVARIANTS
    TypeOK
    NoDataRegression

CHECK_DEADLOCK FALSE
```

关于这两份模型配置，有两个工程建模细节需要交代清楚：

- **为何取 `MaxVer = 3` 而非 `MaxVer = 2`**：正如第 3 章实跑将展示的，只要某个键从初始版本 1 更新一次到 2，就足以在 `EnableVersionCAS = FALSE` 下触发 5 步覆写反例。但把上限设到 `MaxVer = 3`，可以让 Fixed 配置检验覆盖多轮连续写入（`1 -> 2 -> 3`）、双键交错推进、回填跨越多代版本滞后（如拿着 `v1` 快照撞上已经推进到 `v3` 的新库）以及在完成一次切读 `CutoverRead` 之后线上继续写入到 `v3` 等更丰富的边界路径，同时全状态空间仅有 650 个唯一状态，在普通开发机或 CI Runner 上不到 5 秒就能完成穷举。
- **为何声明 `CHECK_DEADLOCK FALSE`**：为了防止状态空间随着版本号无限递增而发散，我们在 `LiveWriteOld(k)` 中引入了有界截断守卫 `oldVer[k] < MaxVer`。当 `k1` 与 `k2` 均已推进到版本 3、所有在途双写与回填缓存清空且已完成 `CutoverRead`（`readTarget = "NewDB"`）时，模型已到达迁移彻底结束的理想终态，此时自然没有任何后继动作可触发。显式关闭死锁检查，就是告诉 TLC 不要把「有界迁移顺利完工」误报为协议死锁，而是专心把全部算力投入到检验安全不变量 `TypeOK` 与 `NoDataRegression` 上。

---

## 第 3 章 · 机器实跑证据：5 步反例 Trace 解剖与全状态空间证明

把 `DualWriteMigration.tla` 交给 TLC 模型检验器执行，是把设计评审中的主观争论替换为可复现机器证据的分水岭。本书仓库内置的 `labs/tla/run_tlc.py` 会自动校验并调用 `tla2tools.jar v1.8.0`，在独立临时目录中以确定性参数运行广度优先搜索（BFS），并将状态计数与最短反例轨迹完整解析输出。

### 3.1 两条可复现命令与真实 TLC 实跑输出

在仓库根目录下直接运行以下两条命令，分别对 `DualWriteMigrationBuggy.cfg` 与 `DualWriteMigrationFixed.cfg` 执行模型检验：

```bash
python3 labs/tla/run_tlc.py --spec DualWriteMigration.tla --config DualWriteMigrationBuggy.cfg
python3 labs/tla/run_tlc.py --spec DualWriteMigration.tla --config DualWriteMigrationFixed.cfg
```

以下是 `tla2tools.jar v1.8.0` 实跑得到的真实终端摘要（由 `python3 labs/tla/run_tlc.py --verify` 实跑验证）：

```text
DualWriteMigration.tla + DualWriteMigrationBuggy.cfg: VIOLATED(NoDataRegression, trace=5 states) | generated=71 distinct=47 depth=5 (1.42s)
  trace: Init -> BackfillRead("k1") -> LiveWriteOld("k1") -> LiveDualWriteNew("k1") -> BackfillWriteNew("k1")

DualWriteMigration.tla + DualWriteMigrationFixed.cfg: PASS | generated=2350 distinct=650 depth=13 (4.58s)
```

将两次实跑的量化结果并排制成对照表，可以直观看到开关 `EnableVersionCAS` 一行之差所带来的状态空间截然不同的命运：

| 配置名称 | `EnableVersionCAS` | `MaxVer` | 检验结论 | TLC 退出码（`returncode`） | 违背不变量 | 生成状态数（`states_generated`） | 唯一状态数（`distinct_states`） | 搜索深度（`depth`） |
|---|---|---|---|---|---|---|---|---|
| `DualWriteMigrationBuggy.cfg` | `FALSE` | 3 | `VIOLATED`（5 步反例） | 12 | `NoDataRegression` | 71 | 47 | 5 |
| `DualWriteMigrationFixed.cfg` | `TRUE` | 3 | PASS（全图 0 违背） | 0 | 无 | 2350 | 650 | 13 |

对照这组数据，有两个值得深究的模型检验现象：

第一，为什么关闭版本守卫的 Buggy 配置只探索了 71 个生成状态（47 个唯一状态）就在深度 5 戛然而止，而修复后的 Fixed 配置却足足探索了 2350 个生成状态（650 个唯一状态，深度 13）？原因在于 TLC 默认的广度优先搜索机制[[8]](https://lamport.azurewebsites.net/tla/tools.html)：面对有缺陷的协议，TLC 从第 1 层 `Init` 按层展开，只要在最浅的第 5 层捕获到第一条击穿 `NoDataRegression` 的违背状态，就会立刻停止探索更深的状态图，带着 TLC 退出码 12 吐出这条全局最短反例；而面对修复后的协议，由于全图不存在任何违背节点，TLC 必须穷尽所有可能的并发组合——直到两把主键全部演进至版本 3、回填与双写经历全部交错并抵达深度 13 的最后一个终态——才能给出 PASS（退出码 0）的完备证明。

第二，请注意 `2350 / 650 ≈ 3.62` 这个生成状态与唯一状态的比值。它说明在线迁移状态图里存在大量合流路径（Confluent Paths）——不同动作交错次序最终会汇聚到完全相同的全局状态，而 TLC 通过指纹哈希去重高效折叠等价状态，使全量穷举耗时压在数秒量级，适合作为每次架构改动前的 CI 必跑校验机制。

### 3.2 5 步最短反例 Trace 逐状态解剖

下面逐状态拆解 TLC 在 `DualWriteMigrationBuggy.cfg` 中捕获的 5 步最短反例轨迹。下表完整还原了从 State 1 到 State 5 每一步的触发动作名、规约源码行号区间以及全部 6 个状态变量的精确取值（其中括号内依次对应键 `"k1"` 与 `"k2"`）：

| 状态步 | 触发动作与规约源码位置 | `oldVer` (`k1`,`k2`) | `newVer` (`k1`,`k2`) | `maxNewVer` (`k1`,`k2`) | `pendingDual` (`k1`,`k2`) | `backfillBuf` (`k1`,`k2`) | `readTarget` | 关键状态演化含义 |
|---|---|---|---|---|---|---|---|---|
| State 1 | `Init`（L40–L46） | `(1, 1)` | `(0, 0)` | `(0, 0)` | `(0, 0)` | `(0, 0)` | `"OldDB"` | 迁移冷启动：旧库含历史数据 `v1`，新库为空，读流量指向旧库 |
| State 2 | `BackfillRead("k1")`（L50–L53） | `(1, 1)` | `(0, 0)` | `(0, 0)` | `(0, 0)` | `(1, 0)` | `"OldDB"` | 回填 Worker 扫描旧库，把 `k1` 的历史快照 `v1` 读入本地缓冲 |
| State 3 | `LiveWriteOld("k1")`（L57–L62） | `(2, 1)` | `(0, 0)` | `(0, 0)` | `(2, 0)` | `(1, 0)` | `"OldDB"` | 线上业务更新 `k1` 至 `v2` 并入队双写通道，此时缓冲中仍握着 `v1` |
| State 4 | `LiveDualWriteNew("k1")`（L66–L72） | `(2, 1)` | `(2, 0)` | `(2, 0)` | `(0, 0)` | `(1, 0)` | `"OldDB"` | 线上双写抢先落盘新库，`k1` 到达高水位 `new=2, max=2` |
| State 5 | `BackfillWriteNew("k1")`（L77–L83） | `(2, 1)` | `(1, 0)` | `(2, 0)` | `(0, 0)` | `(0, 0)` | `"OldDB"` | 无 CAS 拦截，回填盲目写入 `v1`，`newVer["k1"]=1 < maxNewVer["k1"]=2` 违背 |

把这 5 个离散状态投影到 `OldDB`、`BackfillWorker`、`LiveApp` 与 `NewDB` 四条物理泳道上，就得到了如下完整的反例时序图：

![TLC 实跑 5 步最短反例：EnableVersionCAS = FALSE 下回填覆盖双写击穿 NoDataRegression](assets/04-dual-write-online-migration/fig-03.svg)

这条仅仅 5 步的极简反例，比几十页抽象架构文档更有穿透力，它直接打碎了在线迁移工程里最常见的三条侥幸假设：

1. **击穿数据一致性不需要任何故障注入**：请注意 State 1 到 State 5 的全过程——没有一台机器宕机，没有一次网络分区，没有一条 RPC 超时重传，甚至没有第二个并发业务请求来捣乱。仅仅是一个完全健康的回填线程与一个完全健康的线上写请求在正常吞吐下错开了几毫秒的执行节奏，就已经确定性制造出不可逆的脏覆写。这也是为什么很多团队反复强调「我们的网络很稳、回填队列从来不丢包」，却依然在生产迁移里遭遇丢数事故的根本原因。
2. **「先开双写、再跑回填」的启动顺序丝毫没有帮上忙**：在 State 1 初始时刻，双写机制已经完全就绪；State 3 的业务修改也百分之百忠实地把 `v2` 放进了 `pendingDual["k1"]` 并在 State 4 成功落盘 `NewDB`。问题出在「读旧库」与「写新库」之间的异步时间差——回填线程在 State 2 拍摄的那张快照，在 State 3 的瞬间就已经过期，却在 State 5 依然以「合法写入者」的身份被 `NewDB` 照单全收。
3. **切读校验机制与版本覆写之间的微妙联锁**：仔细观察 State 5 结束后的全局状态：`oldVer["k1"] = 2`，`newVer["k1"] = 1`，`backfillBuf["k1"] = 0`，`pendingDual["k1"] = 0`。在这个理想化的模型里，因为 `CutoverRead` 掌握上帝视角、能够瞬间逐键校验 `newVer[k] = oldVer[k]`，所以 `1 /= 2` 会拦住切读。但放到真实生产环境里，如果团队只检查「回填任务进度 100%（`backfillBuf = 0`）且双写异步队列积压为 0（`pendingDual = 0`）」就直接切换读流量，而不做逐行版本校验，线上读流量就会在切读瞬间直接把 `k1` 的历史倒退版本 `v1` 暴露给终端用户。更糟的是，如果在 State 5 之后又来了一条只修改某几个局部字段的新请求把 `k1` 推进到 `v3`，连表面版本号都会重新追平 `oldVer`，而 `v2` 当时写入的其他字段变更则已经悄无声息地人间蒸发。

### 3.3 `EnableVersionCAS = TRUE` 的状态纸带分叉与归纳法推广

现在把完全相同的 5 步动作交错喂给开启了单调版本 CAS 守卫的 `DualWriteMigrationFixed.cfg`（`EnableVersionCAS = TRUE`）。从 State 1 到 State 4，系统状态演化与 Buggy 配置分毫不差：在 State 4 结束时，`NewDB` 中 `k1` 已经落盘版本 2，状态为 `newVer["k1"] = 2`、`maxNewVer["k1"] = 2`，而回填线程缓存里仍滞留着陈旧快照 `backfillBuf["k1"] = 1`。

命运的分叉就在 State 5 发生。当回填线程触发 `BackfillWriteNew("k1")` 时，局部绑定 `v == backfillBuf["k1"] == 1`，因为 `EnableVersionCAS` 为 `TRUE`，状态机计算：

$$
\text{applied} = \text{Max}(\text{newVer}[\text{"k1"}],\ v) = \text{Max}(2,\ 1) = 2
$$

于是落盘结果变为 `newVer'["k1"] = 2`、`maxNewVer'["k1"] = Max(2, 2) = 2`，同时清零 `backfillBuf'["k1"] = 0`（表示回填线程完成了该键的处理，旧快照被存储层原子丢弃或无副作用忽略）。此时检验不变量 `NoDataRegression`：键 `"k1"` 满足 $`2 \ge 2`$，键 `"k2"` 满足 $`0 \ge 0`$，系统毫发无伤地跨过了最凶险的并发覆盖点。

![同一 5 步交错序列在 NewDB 落盘端的状态纸带对照：盲目覆盖与单调 CAS 拦截](assets/04-dual-write-online-migration/fig-04.svg)

观察上下两条纸带的分叉点可以发现，单调版本 CAS 并没有尝试去「消灭延迟」或给回填和线上写加全局分布式锁，而是走了一条无锁数学路径：它允许两条写流以任意顺序抵达 `NewDB`，让目标存储端凭持久化版本号 `newVer[k]` 构成一个满足交换律、结合律与幂等律的半格（Join-Semilattice），合并算子正是取大值 $`\max(a, b)`$。只要写入语义构成半格，乱序到达、重复重放与陈旧回填都不会破坏最终收敛到的最高版本。

接下来将 TLC 在 $`|\text{Keys}| = 2`$、$`\text{MaxVer} = 3`$ 下的 650 个唯一状态穷举，用数学归纳法推广到任意生产键空间 $`|\text{Keys}| \ge 1`$ 与无界版本 $`\text{MaxVer} \in \mathbb{N}`$。

定理 1（任意键空间无界版本下的零回退安全性）：在 `EnableVersionCAS = TRUE` 时，对于任意键集合 `Keys` 与任意版本上限 `MaxVer`，强化不变量

$$
I_{\text{mono}} \triangleq \forall k \in \text{Keys} : \text{newVer}[k] = \text{maxNewVer}[k]
$$

在 `Spec` 的每个可达状态上恒成立，进而直接推出 `NoDataRegression`（$`\forall k \in \text{Keys} : \text{newVer}[k] \ge \text{maxNewVer}[k]`$）恒成立。

- **归纳基（Base Case）**：`Init` 下对任意 $`k \in \text{Keys}`$ 有 $`\text{newVer}[k] = 0 = \text{maxNewVer}[k]`$，$`I_{\text{mono}}`$ 成立。
- **归纳步（Inductive Step）**：假设当前可达状态满足 $`I_{\text{mono}}`$。检验 `Next` 的 5 个动作：
  1. `BackfillRead(k)`、`LiveWriteOld(k)` 与 `CutoverRead` 均声明 `UNCHANGED <<..., newVer, maxNewVer, ...>>`，次态直接保持 $`\text{newVer}'[j] = \text{maxNewVer}'[j]`$。
  2. `LiveDualWriteNew(k)` 与 `BackfillWriteNew(k)` 仅更新键 $`k`$；记传入版本为 $`v`$，在 `EnableVersionCAS = TRUE` 下有 $`\text{applied} = \max(\text{newVer}[k], v)`$，且结合归纳假设得 $`\text{maxNewVer}'[k] = \max(\text{newVer}[k], \max(\text{newVer}[k], v)) = \max(\text{newVer}[k], v) = \text{applied} = \text{newVer}'[k]`$，次态严格保持 $`I_{\text{mono}}`$。证毕。

定理 2（切读窗口一致性与双写路径对称加闸的必要性）：结合定理 1 与 `CutoverRead` 校验机制，在切读瞬间任意主键均满足 $`\text{newVer}[k] = \text{oldVer}[k] = \text{maxNewVer}[k]`$ 且在途队列与回填缓存全部归零；切读后 `BackfillRead(k)` 被 `readTarget = "OldDB"` 永久禁用，后续更新在 `EnableVersionCAS = TRUE` 保护下单调前进。

这里必须点破一个常见的「半吊子修复」：既然 5 步反例是 `BackfillWriteNew("k1")` 覆写了 `LiveDualWriteNew("k1")`，能否只给后台回填 SQL 加 `WHERE version < :v`，而线上双写保持无条件覆写？答案是否定的。模型里 `LiveWriteOld(k)` 为控制状态空间施加了单在途约束 `pendingDual[k] = 0`，但真实高并发下同一热键在 1 毫秒内可能产生 $`v_2`$、$`v_3`$ 两笔修改并经不同容器或消息队列消费者乱序到达 `NewDB`。一旦 `v3` 先落盘、`v2` 后到达，无 CAS 保护的线上双写自己就会把最新数据覆盖倒退。正因如此，规约让 `LiveDualWriteNew(k)` 与 `BackfillWriteNew(k)` 对称执行 `Max(newVer[k], v)`——生产中只要通往 `NewDB` 的写入口超过一条或存在异步并发，所有写入口都必须无一例外受单调版本 CAS 约束。

---

## 第 4 章 · 模型抽象边界与落到真实生产的保护机制

TLC 在 `DualWriteMigrationFixed.cfg` 上跑出的 2350 个生成状态、0 违背证明，给出了清晰而坚固的数学保证；但形式化方法老手都明白一条铁律：模型检验只对模型之内声明的世界负责，任何落在模型抽象边界之外的物理机制，都可能在生产环境中撕开新的数据一致性缺口。本章把 `DualWriteMigration.tla` 省略的六道真实工程边界逐一摊开，对照主流关系型数据库、NoSQL 与 CDC 迁移引擎的落地原语，给出防规约漂移的实战保护机制。

### 4.1 诚实拆解 `DualWriteMigration.tla` 的六道抽象边界

1. **物理删除（`DELETE`）与「幽灵数据复活」边界**：模型只包含版本递增，未建模行删除。若业务允许物理 `DELETE`，即便开启版本 CAS 也会遭遇「复活」（Resurrection）竞态：回填在 $`t_1`$ 读到 `k1 (v1)` → 业务在 $`t_2`$ 物理删除双库中的 `k1`（版本号随之抹除）→ 回填在 $`t_3`$ 执行 `INSERT ... ON CONFLICT DO UPDATE` 时因行已不存在而直接把已删记录重新插活。唯一严密的解法是在迁移与回填全周期禁止物理硬删，全部改写为带递增版本号的逻辑删除墓碑（`is_deleted = true, version = old_version + 1`），待切读退服后再异步回收墓碑。
2. **应用层双写的局部失败（Partial Failure）与崩溃丢数边界**：`LiveWriteOld(k)` 原子更新 `oldVer` 与 `pendingDual`，隐含旧库提交成功后双写任务绝不丢失。但真实应用若写成「先提交 `OldDB`，再同步 RPC 或发消息写 `NewDB`」，进程一旦在中间遭遇 OOM Kill 或断电，就会造成 `OldDB` 推进而 `NewDB` 永久漏写——这正是 Kleppmann 批判裸双写的第二重原罪[[2]](https://www.confluent.io/blog/using-logs-to-build-a-solid-data-infrastructure-or-why-dual-writes-are-a-bad-idea/)。落地必须采用 Transactional Outbox（同本地事务写发件箱表并由中继投递）[[13]](https://microservices.io/patterns/data/transactional-outbox.html)或底层日志 CDC，详见 [DATA-09｜跨服务数据一致性](https://zyaochen.github.io/sre-data/09-2pc-saga-outbox/)。
3. **物理墙钟 `updated_at` 冒充逻辑版本号的时钟漂移边界**：模型版本号由 `OldDB` 严格单调递增生成；若生产图省事直接拿多台应用服务器的本地 `updated_at` 毫秒时间戳做 CAS 比较，几十毫秒 NTP 偏斜、闰秒回拨或同毫秒两次并发写都会导致新写被误杀或互相覆盖。物理时钟误差与混合逻辑时钟边界详见 [DATA-07｜物理时钟、租约与脑裂防护](https://zyaochen.github.io/sre-data/07-clock-lease-fencing/) 与 [DIST-02｜物理时钟的逆袭：NTP、TrueTime 与混合逻辑时钟](https://zyaochen.github.io/distributed-algorithms/02-physical-clocks-hlc/)；版本列必须在 `OldDB` 行级原子自增（`SET version = version + 1`）。
4. **跨行事务、外键与唯一二级索引冲突边界**：规约将状态拆为独立单键，未建模跨行 ACID 事务。一笔转账同时扣减账户 A 并增加账户 B 时，逐行回填与异步双写可能在切读窗口暴露「A 已扣款、B 未增加余额」的撕裂读；存在唯一二级索引（如 `UNIQUE(email)`）时，改绑与重用唯一值在乱序到达下也会触发冲突报错卡死回填。跨行强一致场景应优先采用保序传递事务边界的 CDC 管道。
5. **切读后的「切写交错」与僵尸老版本客户端边界**：模型只验证了 `CutoverRead`（写主库仍在 `OldDB`），但第四步还需把写主库切向 `NewDB`。灰度期间若部分老容器或定时脚本仍在写 `OldDB` 而新容器已切写 `NewDB`，将直接分裂为双主，详见 [PLT-23｜计划内大规模迁移与退服工程](https://zyaochen.github.io/sre-platform/23-large-scale-migration-decommissioning/) 与 [RT-16｜滚动发布期的协议与 Schema 演进](https://zyaochen.github.io/sre-runtime/16-schema-api-version-compatibility/)。工程上须在切写瞬间对 `OldDB` 施加只读锁（如 `super_read_only = ON`）或路由层排空拒写旧版本。
6. **切主后的可逆回滚对称性边界**：若切到 `NewDB` 后因查询计划退化必须紧急切回 `OldDB`，反向同步本身即是一次对称的反向迁移，`OldDB` 同样必须挂载单调版本 CAS 守卫且新主初始版本基线须严格高于旧库峰值。

### 4.2 主流数据库与在线迁移引擎的工程落地对照

理解了 `DualWriteMigrationFixed.cfg` 背后的单调半格约定，再来看工业界主流数据库与开源在线迁移工具，就能一眼识别它们究竟是把栅栏落在了哪一层，以及各自藏着哪些最容易写错的语法暗礁。

![主流数据库与在线迁移引擎的防数据回退机制对照矩阵](assets/04-dual-write-online-migration/fig-05.svg)

下面按「应用层版本 CAS 落地」与「CDC 单一日志流替代」两大技术路线，拆解五类生产中最常使用的具体实现约定。

**路线一：应用层双写 + 回填 + 目标库单调版本 CAS**

当源库与目标库异构（例如从老旧单体关系表重构为新业务模型，或跨不同厂商云数据库且缺乏可用的底层日志订阅权限）时，应用层双写加版本 CAS 是最直接可控的落地路径。此时必须在 `OldDB` 的每次业务写入事务中同步原子递增 64 位整型列 `row_ver`（初始为 1），并在 `NewDB` 落盘端严格落实条件更新：

1. **PostgreSQL 原子条件 Upsert**[[14]](https://www.postgresql.org/docs/current/sql-insert.html)：PostgreSQL 的 `INSERT ... ON CONFLICT DO UPDATE` 原生支持在 `DO UPDATE` 子句尾部追加 `WHERE` 过滤谓词，与 `DualWriteMigrationFixed.cfg` 里的 `Max(newVer[k], v)` 一一对应：

```sql
INSERT INTO new_orders (id, status, amount, is_deleted, row_ver)
VALUES (:id, :status, :amount, :is_deleted, :incoming_ver)
ON CONFLICT (id) DO UPDATE
SET status     = EXCLUDED.status,
    amount     = EXCLUDED.amount,
    is_deleted = EXCLUDED.is_deleted,
    row_ver    = EXCLUDED.row_ver
WHERE new_orders.row_ver < EXCLUDED.row_ver;
```

这条语句在单条行锁内部原子完成「存在性检查 → 版本比较 → 条件更新」：若行不存在则插入；若行已存在且已有 `row_ver >= :incoming_ver`（陈旧回填或乱序旧双写），`WHERE` 条件为假，数据库静默跳过更新、保持高版本数据纹丝不动，并返回 `0 rows affected`。调用方切记不能把 `0 rows affected` 当作失败去触发无限重试，而应将其计入监控指标 `migration_stale_write_skipped_total`——该指标出现非零计数恰恰证明版本栅栏在真实线上成功拦截了一次数据回退。

2. **MySQL 8 条件 Upsert 的列求值顺序大坑**[[15]](https://dev.mysql.com/doc/refman/8.4/en/insert-on-duplicate.html)：MySQL 的 `INSERT ... ON DUPLICATE KEY UPDATE` 语法并不支持独立的 `WHERE` 子句，许多工程师会在赋值列表里手写 `IF()` 表达式。这里藏着一个极其隐蔽的语法陷阱：MySQL 明确规定 `ON DUPLICATE KEY UPDATE` 的赋值表达式是从左到右依次求值并立刻影响当前行引用的。如果有人把 `row_ver = GREATEST(row_ver, new_row.row_ver)` 写在了第一列，而把业务字段 `status = IF(row_ver < new_row.row_ver, ...)` 写在了后面，那么求值到 `status` 时 `row_ver` 已经被提前改成了新值，`row_ver < new_row.row_ver` 将永远求值为假，导致新库出现「版本号升级了、业务字段却没更新」的半行撕裂腐败。正确写法必须把 `row_ver` 严格放在赋值列表的最末位（MySQL 8.0.20+ 推荐使用行别名 `AS new_row` 替代已弃用的 `VALUES()` 函数）：

```sql
INSERT INTO new_orders (id, status, amount, is_deleted, row_ver)
VALUES (:id, :status, :amount, :is_deleted, :incoming_ver) AS new_row
ON DUPLICATE KEY UPDATE
    status     = IF(new_orders.row_ver < new_row.row_ver, new_row.status,     new_orders.status),
    amount     = IF(new_orders.row_ver < new_row.row_ver, new_row.amount,     new_orders.amount),
    is_deleted = IF(new_orders.row_ver < new_row.row_ver, new_row.is_deleted, new_orders.is_deleted),
    row_ver    = IF(new_orders.row_ver < new_row.row_ver, new_row.row_ver,    new_orders.row_ver);
```

如果业务表列数多达数十列，手工维护这种顺序敏感的 `IF()` 链条极易在后续加字段时写错顺序，更稳妥的做法是拆成「先执行 `INSERT IGNORE` 覆盖冷行，再执行带 `WHERE id = :id AND row_ver < :incoming_ver` 的标准条件 `UPDATE`」，以多一次轻量索引探测换取绝对清晰的逻辑可读性。

3. **Amazon DynamoDB 条件写原语**[[16]](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/WorkingWithItems.html)：在键值或文档存储（如 DynamoDB）中，直接通过 `PutItem` 携带 `ConditionExpression` 完成原子版本闸门：

```text
ConditionExpression: "attribute_not_exists(pk) OR row_ver < :incoming_ver"
```

当陈旧回填撞上已存在的高版本记录时，DynamoDB 原子拒写并抛出 `ConditionalCheckFailedException`；迁移 SDK 捕获该特定异常后即可确认该键已有更新版本占位，安全推进批处理游标，同时把其他网络超时或限流异常交由退避重试处理。

**路线二：基于 CDC 单一有序日志流与水位线窗口的架构根治**

如果源库本身具备稳定、强有序的底层事务日志（如 MySQL ROW 格式 Binlog、PostgreSQL 逻辑解码 WAL），那么最彻底的治本之策甚至不需要在应用代码里写任何一行双写逻辑，而是把整个迁移收敛为「单一有序变更流 + 一致性快照合并」，详见 [DATA-11｜水平分片与无锁变更](https://zyaochen.github.io/sre-data/11-sharding-online-ddl/) 与 [DATA-13｜异地多活数据面](https://zyaochen.github.io/sre-data/13-multi-region-data-reconcile/)：

4. **Debezium 增量快照（Incremental Snapshots）的水位线算法**[[5]](https://debezium.io/blog/2021/10/07/incremental-snapshots/)[[17]](https://debezium.io/documentation/reference/stable/architecture.html)：传统全量快照需要给源表加长时间全局读锁或持有超长 MVCC 事务（极易把 InnoDB Undo Log 或 PostgreSQL 膨胀到爆盘）。Debezium 借鉴 Netflix DBLog 论文思想实现了无锁增量快照：每当要扫描一个主键分片（Chunk）时，迁移协调器先向源库一张轻量级信号表（Signal Table）写入一条「开窗低水位线（Open Window）」事件，随后以无锁 `SELECT` 读取该分片的历史行存入内存窗口缓冲，读完后再向信号表写入一条「关窗高水位线（Close Window）」事件。与此同时，CDC 消费者持续按严格 LSN/Binlog 位点消费实时变更流——凡是在开窗与关窗两条水位线之间从日志流里经过的同主键事件，一律优先覆盖（或剔除）内存缓冲里的同名历史行；关窗时刻一到，再把窗口内剩余未被实时事件覆盖的纯净历史行安全发射给下游。通过这种精巧的水位线夹逼算法，历史回填与实时变更被无缝编织进同一条单调递增的日志全序里，不仅天然消除 5 步回填覆写竞态，而且完整保序重放物理 `DELETE` 与事务边界。

5. **Vitess `MoveTables` / `VReplication` 与 GitHub `gh-ost`**[[18]](https://github.com/github/gh-ost)[[6]](https://vitess.io/docs/21.0/reference/vreplication/movetables/)：在 MySQL 生态中，Vitess 的 `MoveTables` 在同一套托管工作流里打通了 GTID 一致性分片拷贝、VStream 实时增量追赶、`VDiff` 全量流式校验以及 `SwitchTraffic` 切读切写；而针对同库表结构变更的 `gh-ost` 则完全摒弃了易发死锁的数据库触发器，改用单协程串行化事件循环统一驱动「节流区间拷贝（使用 `INSERT IGNORE`）」与「Binlog 实时事件应用（重放 `INSERT`/`UPDATE`/`DELETE`）」，在单一应用器内部把并发竞争彻底降维为确定性顺序执行。

**切读前的最后一道防线：影子读比对与持续数据验证**

无论走版本 CAS 路线还是 CDC 路线，在把真实生产读流量切向 `NewDB` 之前，都绝不能跳过类似 `CutoverRead` 的全局齐平验证。工程界最成熟的双重验证手段包括：

- **在线热流量影子读比对（Dark Read / Shadow Diff）**：借助类似 GitHub Scientist 的实验比对框架[[3]](https://github.com/github/scientist)，在应用仍以 `OldDB` 响应为权威返回值的阶段，按可调采样比例（从 1% 逐步放到 100%）异步并发查询 `NewDB`，将两份读取结果去除无关字段后做精确比对并上报差异率（注意由于双写或 CDC 存在毫秒级异步传播延迟，比对逻辑需区分「瞬态复制滞后差异」与「隔数秒复查依然存在的永久差异」——前者反映追赶延迟，后者则是真正确凿的数据腐败信号）。
- **离线全量流式校验（Continuous Data Validation）**：如 AWS DMS Data Validation[[4]](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Validating.html) 或 Vitess `VDiff`，按主键分区对新旧库持续计算行级哈希摘要，并针对检出的差异主键自动二次回查以排除飞行中的实时修改，直至连续多个周期确认零永久差异，才签发切读放行单。

### 4.3 在线迁移选型决策与防「规约—代码漂移」的四条生产保护机制

面对千差万别的存量数据库与业务耦合现状，团队往往在「自己写双写代码」还是「上 CDC 管道」之间反复摇摆。把前文的形式化证明与工程约束压缩为下面这张架构决策树，可以在项目立项的第一个小时就锁定安全底线：

![在线数据迁移防丢数与防回退架构决策树：何时用版本 CAS、何时改走 CDC](assets/04-dual-write-online-migration/fig-06.svg)

沿着决策树选定路线并把规约在 TLC 上跑绿之后，真正决定线上迁移能否平安着陆的，是防止「设计文档里写着版本 CAS，上线代码里却悄悄退化成裸双写」的规约—代码漂移（Spec-to-Code Drift）。结合大量核心库迁移的复盘教训，建议在研发与变更流水线中固化四条机械可检查的硬保护机制：

- **保护机制一：用数据库约定封死「无版本旁路」**：不要指望全组研发都记得在每条 SQL 里手写 `WHERE row_ver < :v`。在目标新库核心表上通过 `BEFORE UPDATE` 触发器（或统一数据访问层中间件）强断言 `NEW.row_ver >= OLD.row_ver`，一旦有绕开框架的脚本或旧版本服务试图逆向覆写，存储引擎直接拒写告警，把 `NoDataRegression` 编译成数据面活体保护机制。
- **保护机制二：将 5 步 TLC 反例固化为确定性 CI 集成测试**：按第 3.2 节 5 步 Trace 编写零随机性集成测试——用同步屏障把回填暂停在 `BackfillRead("k1")` 之后，放行线上线程完成 `LiveWriteOld("k1")` 与 `LiveDualWriteNew("k1")` 推进到 `v2`，再放行 `BackfillWriteNew("k1")` 并断言 `NewDB` 字段与版本保持 `v2`（同时追加逻辑删除墓碑测试防复活）。将 TLA+ 反例沉淀为确定性仿真与 CI 缺陷排查防线的完整流水线见 [VER-16](./16-from-spec-to-dst-ci.md)。
- **保护机制三：切读与切写执行四段式自动化校验机制**：在迁移编排器里物化 `CutoverRead` 前置检查，缺一不可：① 回填任务全部终止且无残留重试（`backfillBuf = 0`）；② 双写队列或 CDC 延迟连续归零且无死信（`pendingDual = 0`）；③ 全量流式校验与 100% 影子读比对永久差异为 0（`newVer = oldVer`）；④ `migration_stale_write_skipped_total` 埋点健康，证明版本守卫生效而非误关。
- **保护机制四：在架构评审中直击「回填滞后 + 硬删 + 局部失败」三连问**：评审迁移方案时必问：① 回填读到 5 秒前慢从库快照后写入新库，目标库哪条原子语句拦住覆写？② 记录被回填扫出后立刻遭遇业务 `DELETE`，如何防复活？③ 应用写完旧库瞬间 OOM 崩溃，新库漏写靠什么补齐？数据库高可用与迁移的 60 分钟白板推演可练习 [DRILL-03｜数据库高可用、在线迁移与冷备 RTO 五题推演](https://zyaochen.github.io/sre-review-drills/03-database-ha-online-migration/)；下一篇 [VER-05](./05-2pc-saga-idempotent-workflow.md) 将视角推进到跨服务分布式事务与持久化工作流，用 TLC 揭示缺乏持久日志与幂等存储的 Saga 编排器如何在崩溃恢复后制造重复扣款与错序补偿。

---

## 参考文献

[1] Stripe Engineering (2017), Online migrations at scale [https://stripe.com/blog/online-migrations](https://stripe.com/blog/online-migrations)

[2] Martin Kleppmann (Confluent, 2015), Using logs to build a solid data infrastructure (or: why dual writes are a bad idea) [https://www.confluent.io/blog/using-logs-to-build-a-solid-data-infrastructure-or-why-dual-writes-are-a-bad-idea/](https://www.confluent.io/blog/using-logs-to-build-a-solid-data-infrastructure-or-why-dual-writes-are-a-bad-idea/)

[3] GitHub, Scientist [https://github.com/github/scientist](https://github.com/github/scientist)

[4] Amazon Web Services Documentation, AWS DMS Data Validation [https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Validating.html](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Validating.html)

[5] Debezium Blog (2021), Incremental Snapshots [https://debezium.io/blog/2021/10/07/incremental-snapshots/](https://debezium.io/blog/2021/10/07/incremental-snapshots/)

[6] Vitess Documentation (v21.0), MoveTables & VReplication [https://vitess.io/docs/21.0/reference/vreplication/movetables/](https://vitess.io/docs/21.0/reference/vreplication/movetables/)

[7] Leslie Lamport (2002), Specifying Systems: The TLA+ Language and Tools for Hardware and Software Engineers [https://lamport.azurewebsites.net/tla/book.html](https://lamport.azurewebsites.net/tla/book.html)

[8] Leslie Lamport & Yuan Yu, TLA+ Tools (The TLC Model Checker) [https://lamport.azurewebsites.net/tla/tools.html](https://lamport.azurewebsites.net/tla/tools.html)

[9] Danilo Sato / Martin Fowler (2014), Parallel Change [https://martinfowler.com/bliki/ParallelChange.html](https://martinfowler.com/bliki/ParallelChange.html)

[10] Martin Fowler, Strangler Fig Application [https://martinfowler.com/bliki/StranglerFigApplication.html](https://martinfowler.com/bliki/StranglerFigApplication.html)

[11] Unmesh Joshi / Martin Fowler, Patterns of Distributed Systems: Versioned Value [https://martinfowler.com/articles/patterns-of-distributed-systems/versioned-value.html](https://martinfowler.com/articles/patterns-of-distributed-systems/versioned-value.html)

[12] Chris Newcombe, Tim Rath, Fan Zhang, Bogdan Munteanu, Marc Brooker & Michael Deardeuff (CACM 2015), How Amazon Web Services Uses Formal Methods [https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)

[13] Chris Richardson, Pattern: Transactional Outbox [https://microservices.io/patterns/data/transactional-outbox.html](https://microservices.io/patterns/data/transactional-outbox.html)

[14] PostgreSQL Documentation, SQL INSERT — ON CONFLICT DO UPDATE WHERE [https://www.postgresql.org/docs/current/sql-insert.html](https://www.postgresql.org/docs/current/sql-insert.html)

[15] MySQL 8.4 Reference Manual, INSERT ... ON DUPLICATE KEY UPDATE [https://dev.mysql.com/doc/refman/8.4/en/insert-on-duplicate.html](https://dev.mysql.com/doc/refman/8.4/en/insert-on-duplicate.html)

[16] Amazon Web Services Documentation, Amazon DynamoDB Working with Items [https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/WorkingWithItems.html](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/WorkingWithItems.html)

[17] Debezium Documentation, Architecture [https://debezium.io/documentation/reference/stable/architecture.html](https://debezium.io/documentation/reference/stable/architecture.html)

[18] GitHub, gh-ost: GitHub's Online Schema Migration for MySQL [https://github.com/github/gh-ost](https://github.com/github/gh-ost)

---

上一篇：[VER-03](./03-region-failover-split-brain.md) · [目录](./README.md) · 下一篇：[VER-05](./05-2pc-saga-idempotent-workflow.md)
