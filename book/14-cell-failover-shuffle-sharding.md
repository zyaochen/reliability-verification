# VER-14｜跨层验证落地｜跨区切流溢出与 Shuffle Sharding：状态机路由与排队联合验证

> 单元化架构（Cell-Based Architecture）与 Shuffle Sharding 常被视为封锁爆炸半径的终极答案，但真实故障反复证明：单靠数据面分片隔离，挡不住控制面在租户切流窗口里制造跨 Cell 双写脑裂；单靠控制面严密的状态机协议，也挡不住固定粗粒度分片下单个大租户的异常配置流量在数秒内把同分片所有无辜邻居拖入秒级队列深渊。只有把跨层可靠性拆进双验证轴——用 TLA+ / TLC 对 `labs/tla/CellRouting.tla` 穷举异步路由收敛窗并给出 5 步双写反例与 661 状态排空证明，再用确定性离散事件仿真器 `tools/sim.py cell_failover` 在 16 Cell × 64 租户排队模型上跑出固定分片与 $`C(16, 2)`$ 的爆炸半径悬崖——控制面正确性与数据面隔离性才在同一套可复现证据链上完成合龙。

## 核心结论

- **单元化隔离存在「控制面并发交错」与「数据面队列连带受波及」两道正交防线，缺一不可**：前者属于安全性（Safety）命题，核心风险是边缘路由器异步拉取路由表期间的跨 Cell 并发双写；后者属于瞬态排队动力学命题，核心风险是单个大租户突发异常配置请求占满共享 Cell 队列引发邻租户雪崩[[1]](https://aws.amazon.com/builders-library/workload-isolation-using-shuffle-sharding/)[[2]](https://docs.aws.amazon.com/wellarchitected/latest/reducing-scope-of-impact-with-cell-based-architecture/reducing-scope-of-impact-with-cell-based-architecture.html)。单独在其中一层做到极致，另一层依然会以截然不同的机理击穿全局 SLO。
- **控制面无围栏直开目标 Cell 时，TLC 仅需 5 步即构造出确定性双写脑裂反例**：运行 `labs/tla/CellRouting.tla` 与 `CellRoutingBuggy.cfg`（`EnableEpochDrain = FALSE`，`MaxEpoch = 3`），TLC 仅生成 71 个状态、遍历 36 个唯一状态即在深度 5 捕获 `ExclusiveTenantRouting` 违背（退出码 12）。已同步新表的路由器 `r1` 与滞留旧表的路由器 `r2` 分别向 `cell2` 与 `cell1` 写入租户 `t1`，活跃写单元基数达 `2 > 1`。
- **Epoch 围栏 + 在途写排空三段式状态机闭合了全部异步路由交错**：开启 `EnableEpochDrain = TRUE`（`CellRoutingFixed.cfg`），强制切流走完 `Steady → Fencing → Draining → Steady` 完整链路，先关闭旧单元写入口并将旧单元水位升至新 `ctrlEpoch` 拒收陈旧写包，待 `~activeWrite[old][t]` 归零后再开启目标单元；TLC 穷举全部 661 个生成状态、201 个唯一状态（深度 11），`TypeOK` 与 `ExclusiveTenantRouting` 全程 0 违背（退出码 0）。
- **固定粗分片受困于连带受波及广与切细早崩两难，Shuffle Sharding $`C(16, 2)`$ 配合最小负载路由将爆炸半径压至 0.0%**：在 `tools/sim.py cell_failover`（`seed=42`，16 Cell × 4 worker，64 租户，t=10..30s 租户 0 注入 210 req/s、均值 105 ms 异常配置突发）中，固定 4 分片导致 15/63 个无辜邻租户突破 100 ms SLO（爆炸半径 23.81%），突发窗邻租户峰值 P99 达 6950.58 ms（排空尾峰在 t=40s 冲高至 9708.64 ms）；Shuffle Sharding $`C(16, 2) = 120`$ 与最小负载选路将连带受波及压至 0/63（0.0%），突发窗峰值 P99 仅 61.29 ms。在 `seeds=42..61` 共 20 组独立种子上 20/20 稳定复现（固定分片均值 6515.83 ms、恒定 23.81% vs Shuffle Sharding 均值 63.24 ms、恒定 0.00%）。
- **异常配置强度扫参揭示孤岛碎片化悖论，且组合隔离须防范多异常配置并发与静态轮询**：异常配置到达率从 40 扫至 400 req/s 时，更细的固定 8 分片（每片 2 Cell）早在 40 req/s 就击穿 SLO（113.40 ms），400 req/s 飙至 15885.10 ms；固定 4 分片在 120 req/s 越过崩溃悬崖（209.30 ms）；$`C(16, 2)`$ 全程免疫（400 req/s 仍仅 63.60 ms）。但并发异常配置增至 3–4 个或选路退化为盲目轮询时，隔离能力会迅速衰减，生产必须叠加哈希均匀映射、租户级限额与静态稳定（Static Stability）容量预留[[3]](https://aws.amazon.com/builders-library/static-stability-using-availability-zones/)。

### 本章验证档案卡（双验证轴合璧）

| 维度 | 控制面形式化验证（TLA+ / TLC） | 数据面离散事件仿真（DES） |
|---|---|---|
| 核心验证命题 | 异步路由收敛窗口下，跨 Cell 租户切流是否永远满足写互斥 `ExclusiveTenantRouting` | 大租户异常配置突发下，固定分片与 Shuffle Sharding $`C(16, 2)`$ 的爆炸半径与邻租户尾延迟 |
| 可执行载体 | `labs/tla/CellRouting.tla`（`CellRoutingBuggy.cfg` / `CellRoutingFixed.cfg`） | `tools/sim.py cell_failover`（纯标准库 `DESEngine` 确定性优先队列内核） |
| 复现命令（Buggy / 基线） | `python3 labs/tla/run_tlc.py --spec CellRouting.tla --config CellRoutingBuggy.cfg` | `python3 tools/sim.py cell_failover --json`（固定 4 分片，每片 4 Cell × 16 租户） |
| 复现命令（Fixed / 治理） | `python3 labs/tla/run_tlc.py --spec CellRouting.tla --config CellRoutingFixed.cfg` | `python3 tools/sim.py cell_failover --export-plot figures/14-cell-failover-shuffle-sharding/03.json` |
| Buggy 实跑证据 | 违背 `ExclusiveTenantRouting`（`returncode=12`）；`states_generated=71`，`distinct_states=36`，`depth=5`，最短反例 5 步 | `seed=42`：固定 4 分片连带受波及 15/63 无辜租户（23.81%），突发窗峰值 P99 = 6950.58 ms（排空尾峰 9708.64 ms） |
| Fixed 实跑证据 | 全通过 PASS（`returncode=0`）；`states_generated=661`，`distinct_states=201`，`depth=11`，0 违背 | `seed=42`：Shuffle Sharding $`C(16, 2)`$ 连带受波及 0/63（0.0%），突发窗峰值 P99 = 61.29 ms（< 100 ms SLO） |
| 稳健性 / 扫参复核 | 覆盖 `Cells=2, Routers=3, Tenants=1, MaxEpoch=3` 全异步拉取与往返切流 | `seeds=42..61` 20/20 过关；异常配置到达率 40..400 req/s 全程免疫；多异常配置并发 1..4 量化退化拐点 |
| 关键工程边界 | 假设单租户无跨 Cell 事务、排空信号可靠、水位不丢；生产需补水位持久化、超时强杀与位点栅栏 | 假设可逃逸无状态/多活副本地位、负载观测零滞后、无界队列；生产需补哈希均匀映射、有界弃载与租户限流 |

---

## 第 1 章 · 问题背景与传统测试的盲区

在线多租户平台扩张到千万级 QPS 后，单体大集群与传统主备架构迟早会撞上两堵硬墙。第一堵墙是故障爆炸半径随集群规模线性膨胀：无论是一条错误配置、一次大客户突发流量，还是单个可用区的局部灰故障，只要租户共享无边界的计算与存储池，局部拥塞就会沿共享连接池、线程池与队列演化成全站级联雪崩[[4]](https://sre.google/sre-book/addressing-cascading-failures/)。第二堵墙是跨区容灾切流本身的反噬：紧急切流一旦在收敛窗口内让新旧单元同时接纳同一租户的写入，底层状态就会发生难以自动愈合的分叉脑裂；一旦备用单元被冷启动流量或随之迁入的异常配置请求压垮，切流本身就成了把灾难跨区扩散的放大器[[5]](https://aws.amazon.com/builders-library/avoiding-fallback-in-distributed-systems/)。

云原生架构界为此发展出单元化架构（Cell-Based Architecture）与组合分片隔离（Shuffle Sharding）两套互补范式[[2]](https://docs.aws.amazon.com/wellarchitected/latest/reducing-scope-of-impact-with-cell-based-architecture/reducing-scope-of-impact-with-cell-based-architecture.html)[[1]](https://aws.amazon.com/builders-library/workload-isolation-using-shuffle-sharding/)。在《SRE 实战手册》的 [SRE-12｜多活与单元化：从主备到 cell 架构](https://zyaochen.github.io/sre-runbook/12-multi-active-cells/)、[SRE-13｜流量调度与故障切换](https://zyaochen.github.io/sre-runbook/13-traffic-failover/) 与《SRE 平台工程》的 [PLT-09｜多集群舰队架构与规模拐点](https://zyaochen.github.io/sre-platform/09-multi-cluster-fleet-architecture/) 中，我们已系统论述过 Cell 的故障域边界与多集群调度。但真正把单元化与 Shuffle Sharding 搬上生产时，最致命的两类缺陷恰恰隐蔽在传统测试与容量估算的盲区里。

### 1.1 控制面盲区：边缘路由异步收敛窗与跨 Cell 双写

单元化架构的前置入口是一层极薄的无状态单元路由器（Thin Cell Router），根据请求中的 `tenant_id` 查表转发至归属 Cell[[2]](https://docs.aws.amazon.com/wellarchitected/latest/reducing-scope-of-impact-with-cell-based-architecture/reducing-scope-of-impact-with-cell-based-architecture.html)[[6]](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/load_balancing/subsets)。为了守住静态稳定性——确保控制面彻底故障时数据面仍能靠本地路由缓存正常转发——边缘路由器绝不能在请求热路径同步查询控制面，而必须异步拉取（Polling）或订阅推送（xDS / Watch）更新本地路由表[[3]](https://aws.amazon.com/builders-library/static-stability-using-availability-zones/)。

异步缓存在稳态下兼顾了性能与解耦，却在租户热迁移或单 Cell 故障切流时撕开了一道极危险的并发窗口。出于缩短停写时间（RTO）的直觉，许多切流编排脚本会采用「先开新单元、再改路由表、最后关旧单元」的捷径：先开放 `cell2` 接写，再把权威路由表指向 `cell2`，观察旧单元 `cell1` 流量掉底后再关闭 `cell1`。

在单测与预发环境里，这种捷径几乎 100% 绿灯：测试环境往往只有一两台网关实例，路由同步耗时仅数十毫秒，测试用例按串行顺序发请求，且压测脚本只校验 HTTP 返回码——在跨 Cell 双写发生的瞬间，新旧两个单元对各自收到的写请求返回的恰恰都是 `200 OK`。到了生产环境，数百台边缘路由器受 GC 停顿、网络抖动或配置分批推流影响，必然存在非零收敛差：已同步新表的 `r1` 向 `cell2` 写入，滞留旧缓存的 `r2` 仍向尚未关闭的 `cell1` 写入；即便尝试「同时关旧开新」，旧单元里一笔在切换前一刻入队的慢写事务仍可能在 `cell2` 放行新写之后落盘。只要出现百毫秒级并发双写，订单状态、库存或顺序元数据就会发生永久分叉。2025 年某云厂商核心区 DNS 规划器竞态事故正是此类控制面异步交错的极端样本（详见 [PM-09｜AWS us-east-1 2025 DNS 竞态](https://zyaochen.github.io/outage-anatomy/09-aws-useast1-2025-dynamodb-dns/)）。

### 1.2 数据面盲区：固定分片的「两难陷阱」与异常配置连带受波及

即便团队借助形式化方法把切流控制面打磨到零双写，数据面排队拥塞仍会从另一条路径击穿可用性[[7]](https://aws.amazon.com/builders-library/fairness-in-multi-tenant-systems/)。考虑一个 16 个独立 Cell、每 Cell 配置 4 个工作槽（全集群 64 槽）、承载 64 个租户的共享服务池。稳态下每租户到达率 8 req/s、服务均值 12 ms，全集群到达率 512 req/s 仅占总健康容量 5333.3 req/s 的 9.6%。按均值容量表评估，集群余量高达 10 倍。

然而，只要租户 0 突发一次「异常配置流量」（如缺少索引的慢查询、正则回溯或客户端重试风暴），到达率跃升至 210 req/s、单次服务均值恶化至 105 ms，单个租户瞬间制造出的等效工作槽需求就达到 $`210 \times 0.105 = 22.05`$ 个 worker。此时传统固定分片立刻陷入两难：

- **粗粒度固定分片（4 分片，每片 4 Cell × 16 租户）**：单分片仅 16 个工作槽，纯异常配置上限约 152.4 req/s，根本接不住 22.05 worker 的单租户冲击；队列线性暴涨，把同分片里其余 15 个完全无辜的租户（23.81% 爆炸半径）一并拖进数秒延迟深渊。
- **细粒度固定分片（8 分片，每片 2 Cell × 8 租户）**：表面上最大连带受波及人数腰斩，但单分片工作槽同步缩水至 8 个（纯异常配置上限仅 76.2 req/s），连一次 40–80 req/s 的温和慢查询都能把整片压垮。分片切得越碎，抗突发弹性越薄，这就是固定分片的孤岛碎片化悖论。

AWS 在 Route 53 等核心系统中推广的 Shuffle Sharding 用组合数学打破了这组死结[[1]](https://aws.amazon.com/builders-library/workload-isolation-using-shuffle-sharding/)[[8]](https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/route-53-concepts.html)：不增购任何一台机器，仍用 16 个 Cell，但为每个租户挑选一组大小为 $`k = 2`$ 的专属虚拟子集。组合总数达到：

$$C(16, 2) = \binom{16}{2} = \frac{16 \times 15}{2} = 120$$

因为 `64 < 120`，每个租户都能分到互不相同的二元组。再配合 Michael Mitzenmacher 提出的 Power-of-Two-Choices 最小负载选路[[9]](https://www.eecs.harvard.edu/~michaelm/postscripts/tpds2001.pdf)，即便租户 0 把专属的 `(Cell 0, Cell 1)` 彻底打爆，没有任何无辜租户与之完全重合，仅共享其中 1 个 Cell 的半重叠邻居也会瞬间逃逸到各自另一枚健康 Cell，从而以零硬件成本把爆炸半径压缩至接近于零。

### 1.3 为什么必须「TLA+ + DES」双轴联合验证

白板推演（参见《SRE 架构评审与故障推演》[DRILL-01｜多活切流、单元化路由与灰故障五题推演](https://zyaochen.github.io/sre-review-drills/01-multi-region-cell-failover/)）能帮团队建立直觉，却替代不了上线前的定量验证。两类缺陷天生需要两种互补的机器证明工具：
- **控制面路由切流属于离散并发交错问题**：靠随机测试极难凑出多台网关版本撕裂叠加在途慢写的最坏序列，必须交给 TLA+ / TLC 做全状态空间穷举，拿到最短反例与零违背证明[[10]](https://lamport.azurewebsites.net/tla/book.html)[[11]](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)。
- **数据面异常配置连带受波及属于带状态反馈的排队动力学问题**：排队积压、尾延迟爬坡与故障后的排空滞后无法塞进有限状态机，必须交给确定性离散事件仿真器跑出秒级相变曲线与多参数敏感度悬崖。

---

## 第 2 章 · 双层数学建模：控制面形式化规约与数据面离散事件模型

本章逐行拆解仓库中的两套可执行载体——`labs/tla/CellRouting.tla` 与 `tools/sim.py cell_failover`。两者共同遵循最小忠实抽象原则：剥离报文编解码与业务载荷，只把决定安全不变量和排队相变的核心状态与转移放进机器可执行代码。

### 2.1 控制面形式化规约：`labs/tla/CellRouting.tla` 逐段拆解

`labs/tla/CellRouting.tla`（共 134 行）刻画了中央控制面、3 台独立边缘路由器（`r1, r2, r3`）与 2 个数据 Cell（`cell1, cell2`）之间的租户迁移与写准入协议。其常量与 8 个状态变量如下：

```tla
EXTENDS Naturals, FiniteSets

CONSTANTS
    MaxEpoch,           \* Maximum routing epoch modeled
    EnableEpochDrain    \* Guard: fence old cell + drain in-flight writes first

Cells == {"cell1", "cell2"}
Routers == {"r1", "r2", "r3"}
Tenants == {"t1"}

VARIABLES
    ctrlCell,           \* [Tenants -> Cells] (authoritative target cell)
    ctrlEpoch,          \* [Tenants -> 1..MaxEpoch]
    migPhase,           \* [Tenants -> {"Steady", "Fencing", "Draining"}]
    routerCell,         \* [Routers -> [Tenants -> Cells]]
    routerEpoch,        \* [Routers -> [Tenants -> 1..MaxEpoch]]
    cellAccepting,      \* [Cells -> [Tenants -> BOOLEAN]]
    cellEpoch,          \* [Cells -> [Tenants -> 1..MaxEpoch]]
    activeWrite         \* [Cells -> [Tenants -> BOOLEAN]]
```

8 个变量把跨层切流的异步边界清晰映射到三个独立平面：

| 状态变量 | 所属平面 | 值域（`TypeOK`） | 初始态（`Init`） | 工程语义 |
|---|---|---|---|---|
| `ctrlCell` / `ctrlEpoch` | 控制面 | `Cells` / `1..MaxEpoch` | `cell1` / 1 | 权威路由注册表与每次切流单调递增的路由代际号 |
| `migPhase` | 控制面 | `{"Steady","Fencing","Draining"}` | `"Steady"` | 迁移编排器的三段状态机阶段 |
| `routerCell` / `routerEpoch` | 边缘路由层 | `[Routers -> [Tenants -> ...]]` | 全指 `(cell1, 1)` | 各边缘网关本地异步缓存的映射表及版本号（随写请求透传） |
| `cellAccepting` | 数据面 Cell | `[Cells -> [Tenants -> BOOLEAN]]` | `cell1=T, cell2=F` | Cell 本地针对该租户的写准入开关 |
| `cellEpoch` | 数据面 Cell | `[Cells -> [Tenants -> 1..MaxEpoch]]` | 全为 1 | Cell 本地持久化的该租户最高路由代际水位（数据面栅栏） |
| `activeWrite` | 数据面 Cell | `[Cells -> [Tenants -> BOOLEAN]]` | 全为 `FALSE` | 该 Cell 当前是否存在租户 `t` 的在途写事务 |

选择 3 台路由器与 `MaxEpoch = 3` 是刻意为之的最小完备界：3 台路由器可完整覆盖「新同步、旧滞留、途中追赶」三方交错，而 `MaxEpoch = 3` 允许模型跑完 `cell1 → cell2 → cell1` 的完整往返切流，专门考验历史滞留路由包在切回旧单元时是否会借尸还魂。

再看 `EnableEpochDrain` 开关切分出的核心状态转移与数据面校验动作：

```tla
StartMigration(t, dst) ==
    /\ migPhase[t] = "Steady"
    /\ dst # ctrlCell[t]
    /\ ctrlEpoch[t] < MaxEpoch
    /\ LET nextE == ctrlEpoch[t] + 1
       IN  /\ ctrlCell' = [ctrlCell EXCEPT ![t] = dst]
           /\ ctrlEpoch' = [ctrlEpoch EXCEPT ![t] = nextE]
           /\ IF EnableEpochDrain
              THEN /\ migPhase' = [migPhase EXCEPT ![t] = "Fencing"]
                   /\ UNCHANGED <<cellAccepting, cellEpoch>>
              ELSE \* Buggy 捷径：未围栏、未排空，直接打开目标单元写准入
                   /\ migPhase' = [migPhase EXCEPT ![t] = "Steady"]
                   /\ cellAccepting' = [cellAccepting EXCEPT ![dst][t] = TRUE]
                   /\ cellEpoch' = [cellEpoch EXCEPT ![dst][t] = nextE]
    /\ UNCHANGED <<routerCell, routerEpoch, activeWrite>>

FenceOldCell(t) ==
    /\ EnableEpochDrain
    /\ migPhase[t] = "Fencing"
    /\ LET old == CHOOSE c \in Cells : c # ctrlCell[t]
       IN  /\ cellAccepting' = [cellAccepting EXCEPT ![old][t] = FALSE]
           /\ cellEpoch' = [cellEpoch EXCEPT ![old][t] = ctrlEpoch[t]]
           /\ migPhase' = [migPhase EXCEPT ![t] = "Draining"]
    /\ UNCHANGED <<ctrlCell, ctrlEpoch, routerCell, routerEpoch, activeWrite>>

CompleteDrainAndOpen(t) ==
    /\ EnableEpochDrain
    /\ migPhase[t] = "Draining"
    /\ LET old == CHOOSE c \in Cells : c # ctrlCell[t]
           dst == ctrlCell[t]
       IN  /\ ~activeWrite[old][t]
           /\ cellAccepting' = [cellAccepting EXCEPT ![dst][t] = TRUE]
           /\ cellEpoch' = [cellEpoch EXCEPT ![dst][t] = ctrlEpoch[t]]
           /\ migPhase' = [migPhase EXCEPT ![t] = "Steady"]
    /\ UNCHANGED <<ctrlCell, ctrlEpoch, routerCell, routerEpoch, activeWrite>>

SyncRouter(r, t) ==
    /\ routerEpoch[r][t] < ctrlEpoch[t]
    /\ routerCell' = [routerCell EXCEPT ![r][t] = ctrlCell[t]]
    /\ routerEpoch' = [routerEpoch EXCEPT ![r][t] = ctrlEpoch[t]]
    /\ UNCHANGED <<ctrlCell, ctrlEpoch, migPhase, cellAccepting, cellEpoch, activeWrite>>

BeginWrite(r, t) ==
    /\ LET c == routerCell[r][t]
           e == routerEpoch[r][t]
       IN  /\ ~activeWrite[c][t]
           /\ cellAccepting[c][t]
           /\ (EnableEpochDrain => e >= cellEpoch[c][t])
           /\ activeWrite' = [activeWrite EXCEPT ![c][t] = TRUE]
    /\ UNCHANGED <<ctrlCell, ctrlEpoch, migPhase, routerCell, routerEpoch, cellAccepting, cellEpoch>>
```

规约要守住的核心安全不变量定义为任意时刻同一租户在所有 Cell 中至多只有一个单元处于活跃写入态：

```tla
ExclusiveTenantRouting ==
    \A t \in Tenants :
        Cardinality({c \in Cells : activeWrite[c][t]}) <= 1
```

![单元化租户切流状态机：Epoch 围栏排空完整链路 vs Buggy 捷径直开](assets/14-cell-failover-shuffle-sharding/fig-01.svg)

图 1 完整呈现了这条三段式状态机完整链路。其中最容易被工程实现遗漏的一行是 `FenceOldCell` 中将 `cellEpoch[old][t]` 抬升至 `ctrlEpoch[t]`，并与 `BeginWrite` 的 `e >= cellEpoch[c][t]` 联用。在单次切流（`cell1 → cell2`）里，仅靠 `cellAccepting[old][t] = FALSE` 似乎已经关停了旧单元；但一旦发生往返切流（`epoch=1` 在 `cell1` → `epoch=2` 切 `cell2` → `epoch=3` 切回 `cell1`），`cell1` 重新打开写准入后，某台仍滞留在 `epoch=1` 的僵尸路由器可能把陈旧写包打回 `cell1`。数据面单调 epoch 水位栅栏（与 VER-02 中存储端 Fencing Token 一脉相承[[12]](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)）会在落盘前直接拒收 `e < cellEpoch`，彻底堵死跨代穿越写。

### 2.2 数据面离散事件建模：`tools/sim.py cell_failover` 拓扑与排队内核

数据面仿真器位于 `tools/sim.py` 的 `_run_cell_variant` 与 `sim_cell_failover`，运行在纯 Python 标准库优先队列内核 `DESEngine` 上，所有指数与均匀分布均由 53 位 `random.Random(seed).random()` 派生，保证跨版本比特级一致。其关键参数如下：

- **基础设施**：`n_cells = 16` 个独立 Cell，每 Cell 配 `workers_per_cell = 4` 个工作槽与独立 FIFO 队列 `cell_q[cid]`，总计 64 槽。
- **稳态负载**：`n_tenants = 64`（编号 0..63）。63 个无辜租户以总到达率 504.0 req/s（每租户均值 8.0 req/s）泊松到达，服务时间服从均值 12 ms 的指数分布 $`\text{Exp}(1/0.012)`$；单 Cell 健康吞吐达 $`4 / 0.012 \approx 333.3\text{ req/s}`$。
- **异常配置突发窗**：总时长 `horizon = 42.0 s`。租户 0 在 t = 10.0..30.0 s 内到达率飙升至 210.0 req/s，服务时间恶化为均值 105 ms 的指数分布 $`\text{Exp}(1/0.105)`$；其余时段恢复为 8.0 req/s、均值 12 ms。

突发期间，租户 0 独占的工作槽需求高达：

$$\rho_{\text{poison, workers}} = \lambda_{\text{poison}} \cdot E[S_{\text{poison}}] = 210 \times 0.105 = 22.05\text{ workers}$$

它既是单 Cell 4 槽的 5.51 倍、也是固定 4 分片 16 槽的 1.38 倍，却仅占全集群 64 槽的 34.5%。全集群仍有超过六成富余算力，邻租户能否保住 100 ms SLO 红线完全取决于拓扑映射与选路策略。看 `tools/sim.py` 的核心分派实现：

```python
    tenant_cells: list[tuple[int, ...]] = []
    if not shuffle:
        # 固定 4 分片：每 4 个 Cell 绑定 16 个租户
        for t_id in range(n_tenants):
            shard = t_id % 4
            tenant_cells.append(tuple(range(shard * 4, shard * 4 + 4)))
    else:
        # Shuffle Sharding C(16, 2) = 120 种不重复二元组；为 64 租户各配唯一组合
        all_pairs = [(i, j) for i in range(n_cells) for j in range(i + 1, n_cells)]
        for t_id in range(n_tenants):
            tenant_cells.append(all_pairs[t_id])

    def dispatch(tenant_id: int, is_poison: bool) -> None:
        candidates = tenant_cells[tenant_id]
        # Power-of-Two-Choices 最小负载选路（忙碌槽位 + 等待队列长度）
        cid = min(candidates, key=lambda c: cell_busy[c] + len(cell_q[c]))
        svc_s = eng.exp(1.0 / 0.105) if is_poison else eng.exp(1.0 / 0.012)
        if cell_busy[cid] < workers_per_cell:
            start_on_cell(cid, eng.now, is_poison, svc_s, tenant_id)
        else:
            cell_q[cid].append((eng.now, is_poison, svc_s, tenant_id))
```

这两段逻辑共同构成 Shuffle Sharding 生效的双引擎：组合数映射确保租户 0 只占据 `(Cell 0, Cell 1)` 且没有任何无辜租户与之完全重合；而 `min(candidates, key=lambda c: cell_busy[c] + len(cell_q[c]))` 的最短队列优先选路[[9]](https://www.eecs.harvard.edu/~michaelm/postscripts/tpds2001.pdf)，让所有恰好共享 1 枚 Cell 的 28 个半重叠邻居在异常配置队列露头瞬间自动逃逸至各自的另一枚健康 Cell。

### 2.3 组合隔离重叠概率的解析边界

对一般化集群规模 $`N`$ 与每租户虚拟分片宽度 $`k`$（$`1 \le k \ll N`$），若每个租户独立均匀随机抽取 $`k`$ 个互不相同的 Cell，则在单个异常配置租户打满其所属 $`k`$ 个 Cell 时，任意无辜租户完全重合（全部 $`k`$ 个 Cell 沦陷、彻底丧失逃逸能力）的概率为：

$$P_{\text{full}}(N, k) = \frac{1}{\binom{N}{k}}$$

至少共享 1 个 Cell（需要依赖负载感知选路逃逸）的概率为：

$$P_{\text{overlap} \ge 1}(N, k) = 1 - \frac{\binom{N - k}{k}}{\binom{N}{k}}$$

代入 $`N = 16, k = 2`$，随机分配的完全重合率为 $`1/120 \approx 0.833\%`$（无碰撞分配下 `64 < 120` 严格为 0%），半重叠逃逸率为 $`29/120 \approx 24.17\%`$。而在 Amazon Route 53 的 2048 虚拟节点取 $`k = 4`$ 规模下[[8]](https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/route-53-concepts.html)，组合空间超过 $`7.3 \times 10^{11}`$，单异常配置完全重合概率低至百亿分之一量级。

进一步推广：若有 $`m`$ 个异常配置租户并发攻击并累计污染了 $`D`$ 个不同 Cell（$`k \le D \le \min(N, mk)`$），无辜租户完全沦陷的概率服从超几何分布尾概率：

$$P_{\text{full}}(N, k, D) = \frac{\binom{D}{k}}{\binom{N}{k}}$$

当 $`N = 16, k = 2`$ 且受污染 Cell 数 $`D`$ 从 2 增至 6、再增至 8 时，完全沦陷概率按二次幂律从 0.83% 跃升至 12.5% 乃至 23.3%。这提前预示了 Shuffle Sharding 的数学边界：它对单异常配置与少量并发异常配置具备压倒性隔离力，但当共因故障或大规模并发攻击污染集群近半 Cell 时，隔离护城河仍会被填平。

---

## 第 3 章 · 机器实跑证据：5 步脑裂反例与 Shuffle Sharding 相变曲线

本章全部实跑数据直接来自仓库可执行脚本，不经手工平滑或改写。我们先展示 TLA+ 控制面状态机的双配置反例与穷举证明，再展开 DES 数据面时间序列与双维度扫参悬崖。

### 3.1 TLA+ / TLC 实跑：解剖 `CellRoutingBuggy.cfg` 的 5 步双写反例

在仓库根目录执行以下命令即可秒级复现控制面双配置模型检验：

```bash
# Buggy：EnableEpochDrain = FALSE（直开目标 Cell，无围栏排空）
python3 labs/tla/run_tlc.py --spec CellRouting.tla --config CellRoutingBuggy.cfg

# Fixed：EnableEpochDrain = TRUE（三段式围栏排空 + 数据面 epoch 栅栏）
python3 labs/tla/run_tlc.py --spec CellRouting.tla --config CellRoutingFixed.cfg
```

TLC 实跑统计对照如下：

| 配置名称 | `EnableEpochDrain` | `MaxEpoch` | 返回码 | 生成状态 (`states_generated`) | 唯一状态 (`distinct_states`) | 深度 (`depth`) | 耗时 (`elapsed_s`) | 检验结论 |
|---|---|---|---|---|---|---|---|---|
| `CellRoutingBuggy.cfg` | `FALSE` | 3 | 12 | 71 | 36 | 5 | 0.365 s | 违背 `ExclusiveTenantRouting`（5 步最短反例） |
| `CellRoutingFixed.cfg` | `TRUE` | 3 | 0 | 661 | 201 | 11 | 0.391 s | 全状态空间穷举通过，0 违背 |

在 `CellRoutingBuggy.cfg` 下，TLC 仅遍历 36 个唯一状态就借广度优先搜索（BFS）打印出 5 步最短反例 Trace[[13]](https://lamport.azurewebsites.net/tla/tools.html)：

| 状态步 | 动作与规约行号 | `ctrlCell` / `ctrlEpoch` | `routerCell` / `routerEpoch` | `cellAccepting` (`c1`, `c2`) | `activeWrite` (`c1`, `c2`) | 关键变化 |
|---|---|---|---|---|---|---|
| State 1 | `Init` | `cell1` / 1 | `r1,r2,r3` 全为 `(cell1, 1)` | `(TRUE, FALSE)` | `(FALSE, FALSE)` | 初始健康稳态，租户 `t1` 独占 `cell1` |
| State 2 | `StartMigration("t1","cell2")`（L61–74） | `cell2` / 2 | `r1,r2,r3` 仍为 `(cell1, 1)` | `(TRUE, TRUE)` | `(FALSE, FALSE)` | Buggy 捷径直接开写 `cell2`（`epoch=2`），未关 `cell1` |
| State 3 | `SyncRouter("r1","t1")`（L100–103） | `cell2` / 2 | `r1=(cell2,2)`；`r2,r3=(cell1,1)` | `(TRUE, TRUE)` | `(FALSE, FALSE)` | `r1` 率先同步新表，`r2` 与 `r3` 仍滞留旧缓存 |
| State 4 | `BeginWrite("r1","t1")`（L107–113） | `cell2` / 2 | 同上 | `(TRUE, TRUE)` | `(FALSE, TRUE)` | `r1` 向新单元 `cell2` 发起在途写 |
| State 5 | `BeginWrite("r2","t1")`（L107–113） | `cell2` / 2 | 同上 | `(TRUE, TRUE)` | `(TRUE, TRUE)` | 滞后路由器 `r2` 携旧 `epoch=1` 写入 `cell1`，两单元并发活跃写基数 `= 2 > 1`，击穿不变量 |

![CellRoutingBuggy.cfg 5 步最短反例：异步路由收敛窗如何制造跨 Cell 双写](assets/14-cell-failover-shuffle-sharding/fig-02.svg)

图 2 的时序还原了两条直击工程盲区的教训：第一，整条 5 步双写链完全不需要任何节点宕机、网络分区或时钟跳变，仅仅源于「边缘路由器异步刷新缓存」与「先开新后关旧」这两个日常设计叠加；第二，哪怕把 Buggy 捷径改成「在同一原子步内同时关旧开新」，只要跳过 `~activeWrite[old][t]` 排空校验机制，TLC 依然会立刻给出另一条同等短的反例——`r2` 在切流前 1 毫秒刚开启一笔慢写让 `activeWrite["cell1"]["t1"] = TRUE`，切流瞬间直接打开 `cell2`，随后 `r1` 向 `cell2` 发起新写，双写重叠照样发生。

开启 `EnableEpochDrain = TRUE` 后，三道校验机制（`Fencing` 暂不开目标单元、`FenceOldCell` 关旧写并抬高 `cellEpoch` 水位、`CompleteDrainAndOpen` 严格等待 `~activeWrite[old][t]` 归零）把全部危险交错彻底切断。TLC 耗时 0.391 s 穷举 661 个生成状态与 201 个唯一状态（深度 11），证明往返切流全路径均满足 `ExclusiveTenantRouting`。

### 3.2 DES 实跑：固定 4 分片连带受波及 vs Shuffle Sharding $`C(16, 2)`$ 时间序列

控制面证明完毕后，运行数据面离散事件仿真器并导出实跑曲线规格：

```bash
python3 tools/sim.py cell_failover --json
python3 tools/sim.py cell_failover --export-plot figures/14-cell-failover-shuffle-sharding/03.json
```

`seed=42` 下的完整实跑指标对照如下：

| 观测指标（`seed=42`） | 固定 4 分片（4 Cell × 16 租户） | Shuffle Sharding $`C(16, 2)`$（每租户 2 Cell） | 对比变化 |
|---|---|---|---|
| 物理资源总量 | 16 Cell × 4 worker（64 槽） | 16 Cell × 4 worker（64 槽） | 零额外硬件投入 |
| 虚拟分片组合空间 | 4 个硬分片 | 120 种组合（$`C(16, 2)`$） | 扩大 30x |
| 突发窗 (t=10..30s) 邻租户峰值 P99 | 6950.58 ms | 61.29 ms | 降低 113.4x |
| 排空尾峰 (t=40s) 邻租户 P99 | 9708.64 ms | 56.14 ms（全周期最高 64.60 ms） | 降低 172.9x（相对全周期最高 150.3x） |
| 突破 100 ms SLO 的无辜邻租户数 | `15 / 63` | `0 / 63` | 减少 15 个受影响租户 |
| 无辜邻租户爆炸半径 (`blast_radius_pct`) | 23.81% | 0.0% | 压降至零连带受波及 |

![大租户异常配置突发：固定分片连带受波及 vs Shuffle Sharding C(16, 2) 隔离](assets/14-cell-failover-shuffle-sharding/fig-03.svg)

图 3 这张由 `tools/sim.py cell_failover --export-plot` 直接生成的实跑曲线呈现了三段关键动力学特征：

1. **稳态期完全重合（t = 1..10 s）**：异常配置未出现前，两种方案的邻租户秒级 P99 均紧贴 51.40–62.40 ms（与均值 12 ms 指数分布的理论 99 分位 $`12 \ln 100 \approx 55.3\text{ ms}`$ 吻合），解释了为什么常规低负载压测根本看不出固定分片的隐患。
2. **突发期线性爬坡（t = 10..30 s）**：t = 10 s 租户 0 突发后仅 1 秒（t = 11 s），固定 4 分片邻租户 P99 就冲破 100 ms 达 203.58 ms；因 Shard 0 四个 Cell 的供给（16 槽）落后于总需求（22.05 异常配置 + 1.44 无辜邻居 = 23.49 槽），积压队列线性拉长，P99 在 t = 20 s 达 3535.05 ms，t = 30 s 达突发窗峰值 6950.58 ms。同期 Shuffle Sharding $`C(16, 2)`$ 全程稳在 44.84–61.29 ms。
3. **突发结束后的排空尾峰反转（t = 31..42 s）**：t = 30 s 异常配置流量彻底停止后，固定 4 分片的邻租户 P99 并未立即回落，反而继续爬升并在 t = 40 s 冲上全场最高峰 9708.64 ms，直到 t = 41 s（6854.74 ms）与 t = 42 s（64.60 ms）才骤然坠回正常。根因是 FIFO 队列的队头阻塞记忆：突发尾声入队的无辜请求排在上千条积压异常配置之后，整整多耗费 10 秒才熬到出队完成。

在 `seeds = 42..61` 共 20 组独立随机种子上的稳定性复核显示 `20 / 20` 全部通过断言：固定 4 分片突发窗峰值 P99 落在 5758.32–7182.44 ms（均值 6515.83 ms），爆炸半径恒定为 23.81%（15/63）；Shuffle Sharding $`C(16, 2)`$ 峰值 P99 落在 58.08–73.74 ms（均值 63.24 ms），爆炸半径恒定为 0.00%（0/63）。

### 3.3 拓扑解剖：为什么 28 个半重叠邻居也能零连带受波及？

按照 `all_pairs` 的映射，租户 0 占满了 `Cell 0` 和 `Cell 1`，而集群里恰好有 28 个无辜租户与租户 0 共享了其中 1 枚 Cell（14 个共享 `Cell 0`，14 个共享 `Cell 1`）。为什么这 28 个半重叠邻居连 100 ms SLO 都没碰一下？

![固定 4 分片全组连带受波及 vs Shuffle Sharding C(16, 2) 最小负载逃逸拓扑](assets/14-cell-failover-shuffle-sharding/fig-04.svg)

图 4 拆解了拓扑圈选与动态逃逸的耦合机制：
- **毫秒级队列感知触发单边逃逸**：t = 10 s 异常配置刚进入 `(Cell 0, Cell 1)` 后不到 0.2 秒，这两枚 Cell 的 `busy + len(q)` 便越过 4 并迅速攀升至数十乃至上百，而其余 14 枚健康 Cell 的活跃队列几乎常年为 0。最小负载路由器瞬间把 28 个半重叠邻居的后续请求几乎全部导向它们各自的第二枚健康 Cell。
- **逃逸流量被均摊至 14 个健康 Cell，增量微乎其微**：28 个邻居分散在 `Cell 2..15` 共 14 个单元上，每枚健康 Cell 仅多承接约 2 个邻居的单边逃逸流量（净增约 8 req/s），相对单 Cell 333.3 req/s 的健康吞吐仅抬升 2.4% 利用率，根本不足以制造排队。
- **反证——缺少负载感知路由的灾难**：如果只做 Shuffle Sharding 组合映射，却把负载均衡策略留在无状态 Round-Robin 或随机轮询，这 28 个半重叠邻居（占全部无辜租户的 44.4%）就会有一半请求盲目撞进异常配置队列，邻租户 P99 飙升至数秒，爆炸半径反超固定 4 分片。因此，Shuffle Sharding 必须与负载感知路由（Least-Request / Power-of-Two-Choices）或快速异常摘除绑定部署[[1]](https://aws.amazon.com/builders-library/workload-isolation-using-shuffle-sharding/)[[14]](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/load_balancing/zone_aware)。

### 3.4 敏感度扫参：异常配置强度相变悬崖与多异常配置并发退化边界

沿用完全相同的 `DESEngine` 内核（`seed=42`，16 Cell × 4 worker，64 租户），我们进一步展开两组关键敏感度扫参，摸清不同拓扑的相变悬崖与失效上限。

#### 实验一：异常配置到达率扫参（40..400 req/s）与孤岛碎片化悖论

横向对比固定 8 分片（每片 2 Cell × 8 租户）、固定 4 分片（每片 4 Cell × 16 租户）、Shuffle Sharding $`C(16, 2)`$ 与 $`C(16, 3)`$，实跑数据如下：

| 租户 0 异常配置到达率 (`req/s`) | 固定 8 分片峰值 P99 / 连带受波及数 (`%`) | 固定 4 分片峰值 P99 / 连带受波及数 (`%`) | Shuffle $`C(16, 2)`$ 峰值 P99 / 连带受波及数 (`%`) | Shuffle $`C(16, 3)`$ 峰值 P99 / 连带受波及数 (`%`) |
|---|---|---|---|---|
| 40 | 113.40 ms / 5 (7.94%) | 64.11 ms / 0 (0.0%) | 64.11 ms / 0 (0.0%) | 64.11 ms / 0 (0.0%) |
| 80 | 2774.46 ms / 7 (11.11%) | 64.81 ms / 0 (0.0%) | 59.72 ms / 0 (0.0%) | 59.72 ms / 0 (0.0%) |
| 120 | 7870.36 ms / 7 (11.11%) | 209.30 ms / 15 (23.81%) | 63.84 ms / 0 (0.0%) | 63.84 ms / 0 (0.0%) |
| 160 | 10585.36 ms / 7 (11.11%) | 2151.59 ms / 15 (23.81%) | 64.37 ms / 0 (0.0%) | 64.37 ms / 0 (0.0%) |
| 210 | 13076.73 ms / 7 (11.11%) | 6950.58 ms / 15 (23.81%) | 61.29 ms / 0 (0.0%) | 61.29 ms / 0 (0.0%) |
| 260 | 13927.68 ms / 7 (11.11%) | 9059.66 ms / 15 (23.81%) | 59.89 ms / 0 (0.0%) | 59.89 ms / 0 (0.0%) |
| 320 | 14862.96 ms / 7 (11.11%) | 10974.47 ms / 15 (23.81%) | 67.32 ms / 0 (0.0%) | 67.32 ms / 0 (0.0%) |
| 400 | 15885.10 ms / 7 (11.11%) | 12594.23 ms / 15 (23.81%) | 63.60 ms / 0 (0.0%) | 63.60 ms / 0 (0.0%) |

![异常配置强度扫参：固定分片早崩 vs Shuffle Sharding C(16, 2) 免疫](assets/14-cell-failover-shuffle-sharding/fig-05.svg)

图 5 精准标出了两条悬崖线：固定 8 分片虽然把连带受波及人数上限压到 7 人，却因单分片容量缩水至 8 槽（异常配置上限 76.2 req/s），早在 40 req/s 就被队列抖动击穿 100 ms SLO（113.40 ms），400 req/s 更是飙上 15885.10 ms；固定 4 分片凭更大统计复用扛住了 40–80 req/s，但在 120 req/s 骤然跨过相变悬崖（总利用率达 87.8%），瞬间连带受波及全部 15 个邻居（209.30 ms → 2151.59 ms → 12594.23 ms）；唯独 Shuffle Sharding $`C(16, 2)`$ 从 40 到 400 req/s 全程贴地运行在 59.72–67.32 ms，把任意强度的单异常配置彻底锁死在其专属 2 枚 Cell 之内。

#### 实验二：多异常配置租户并发攻击扫参（`n_poison = 1..4`，每异常配置 210 req/s）

将并发异常配置租户数从 1 增至 4（按 `tools/sim.py` 字典序分配），观测爆炸半径如何随并发攻击规模退化：

| 并发异常配置数 (`n_poison`) | 固定 4 分片峰值 P99 / 连带受波及无辜租户 (`%`) | Shuffle $`C(16, 2)`$ 峰值 P99 / 连带受波及无辜租户 (`%`) | Shuffle $`C(16, 3)`$ 峰值 P99 / 连带受波及无辜租户 (`%`) |
|---|---|---|---|
| 1 | 6950.58 ms / `15 / 63` (23.81%) | 61.29 ms / `0 / 63` (0.0%) | 61.29 ms / `0 / 63` (0.0%) |
| 2 | 6421.58 ms / `30 / 62` (48.39%) | 79.60 ms / `1 / 62` (1.61%) | 2413.10 ms / `1 / 62` (1.61%) |
| 3 | 6849.38 ms / `45 / 61` (73.77%) | 14677.86 ms / `3 / 61` (4.92%) | 12928.29 ms / `3 / 61` (4.92%) |
| 4 | 6925.22 ms / `60 / 60` (100.0%) | 15142.84 ms / `6 / 60` (10.0%) | 14033.05 ms / `6 / 60` (10.0%) |

实跑结果揭示了两条宝贵的工程规律：其一，当 4 个异常配置并发落在 4 个固定分片时，固定 4 分片 100.0% 全员瘫痪，而 Shuffle Sharding $`C(16, 2)`$ 仍保住了 90.0% 的无辜租户不受波及；其二，`n_poison = 2` 时 $`C(16, 3)`$ 全局峰值反而飙升至 2413.10 ms（高于 $`C(16, 2)`$ 的 79.60 ms），说明在有限总 Cell 数下，盲目增大 $`k`$ 会放大每个异常配置租户的污染半径。此外，`tools/sim.py` 中用于演示的字典序分配使前几个租户集中在低编号 Cell 0..4，4 个异常配置并发时立刻合围了 `(1,2)..(3,4)` 共 6 个邻居——这再次印证生产环境绝不能采用顺序前缀映射，必须使用基于租户 ID 加密哈希的均匀随机 Shuffle Sharding[[15]](https://grafana.com/docs/mimir/latest/configure/configure-shuffle-sharding/)。

---

## 第 4 章 · 模型抽象边界与落到真实生产的保护机制

任何形式化证明与离散仿真的可信度都严格止步于它的假设边界。把 `CellRoutingFixed.cfg` 的 `0 违背` 或 `cell_failover` 的 0.0% 爆炸半径直接翻译进生产系统时，必须逐一封堵模型刻意省略的物理复杂性。

### 4.1 控制面 TLA+ 模型省略了什么，生产须补齐四道保护机制

审视 `labs/tla/CellRouting.tla`，规约为换取 0.4 秒穷举速度省略了四类真实工程难题：

1. **未建模永不排空的僵尸长事务**：规约假设 `FinishWrite` 总能在有限步内发生，但生产数据库里一条锁死 10 分钟的慢事务或彻底失联的灰故障 Cell 会让 `Draining` 无限挂起。生产上必须在 `FenceOldCell` 后为在途写设置硬排空超时（如 5–15 s），超时由旧单元主动中断残留事务；若旧单元网络分区失联，则须依托跨区仲裁租约（VER-03）或存储端单调 Fencing Token（VER-02）确保其事后苏醒也无法落盘[[12]](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)。
2. **假设 `cellEpoch` 持久不回退**：若路由水位仅存于应用进程内存，旧 Cell 围栏后一旦发生 OOM 重启就会水位归零、重新放行旧 `epoch=1` 写包。生产必须把 `routing_epoch` 持久化至 Cell 内部强一致存储或元数据表，并在数据面写路径通过原子条件写 `WHERE routing_epoch <= :req_epoch` 拦截过期请求[[10]](https://lamport.azurewebsites.net/tla/book.html)。
3. **未建模异步复制追平与跨单元数据同步**：对于有状态多活数据库，旧单元排空停写后，还必须把最后一条 WAL / Binlog 完整同步并回放到目标单元，才能避免目标单元基于旧快照覆写最新提交（参阅《SRE 数据工程》[DATA-13｜异地多活数据面：单元化分片路由与跨地域对账](https://zyaochen.github.io/sre-data/13-multi-region-data-reconcile/)）。工程上应在 `Draining` 与 `CompleteDrainAndOpen` 之间插入显式的 GTID / LSN 复制位点栅栏。
4. **假设控制面自身恒常可用**：若路由下发控制面与业务 Cell 共享故障域或依赖被切流的故障区，紧急逃逸时控制面会同步失灵。生产必须贯彻静态稳定性与恒定工作量原则[[3]](https://aws.amazon.com/builders-library/static-stability-using-availability-zones/)[[16]](https://aws.amazon.com/builders-library/reliability-and-constant-work/)：薄路由层纯内存本地查表，控制面部署于独立故障域并以恒定包大小周期刷新路由快照，绝不在故障峰值按租户数动态拼装大报文。

### 4.2 数据面 DES 模型省略了什么，如何封堵切流溢出与异常配置穿透

对照 `tools/sim.py cell_failover`，数据面落地还须封住四处模型边界：

1. **有状态租户不可直接跨 $`k=2`$ 单元自由写逃逸**：本仿真适用于无状态计算、只读检索或共享多活复制基础设施的接入层（如 Route 53、Grafana Mimir 的 Ingester/Querier 环[[15]](https://grafana.com/docs/mimir/latest/configure/configure-shuffle-sharding/) 与 API 网关）。对强一致单主有状态租户，须分层解耦：无状态接入与计算层用 Shuffle Sharding $`C(N, k)`$ + 最小负载路由挡异常配置，有状态存储层用物理隔离 Cell + TLA+ Epoch 排空状态机保互斥。
2. **真实负载观测存在采集滞后与多网关视角分裂**：仿真中的 `cell_busy[c] + len(cell_q[c])` 是零延迟全局真值，而真实多台边缘代理各自维护局部计数，容易因观测滞后同步切向同一枚空闲 Cell 引发共振。生产应结合 Envoy 本地活跃请求数（Active Requests Least-Request LB）、服务端 ORCA 响应头回传实时队列水位以及短周期异常摘除（Outlier Detection）[[14]](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/load_balancing/zone_aware)[[17]](https://aws.amazon.com/builders-library/implementing-health-checks/)，并在候选 Cell 内加入微小随机扰动打散同步切流。
3. **仿真队列无界且未叠加缓存冷启动与重试放大**：真实跨区切流溢出时，接管区域常同时承受原始流量翻倍、本地缓存全冷回源与客户端盲目重试三重夹击（参见《SRE 控制工程》[CTL-20｜全局切流作为控制器：切流速率、缓存冷启动与切回迟滞](https://zyaochen.github.io/sre-control/20-global-traffic-shift-control/)）。生产必须按静态稳定原则预留 $`N/(N-1)`$ 冗余容量（如 3 可用区平时单区峰值严控在 60%–65% 以下），并在每个 Cell 入口部署有界队列、租户级并发限额与入口弃载[[7]](https://aws.amazon.com/builders-library/fairness-in-multi-tenant-systems/)[[18]](https://aws.amazon.com/builders-library/avoiding-overload-in-distributed-systems-by-putting-the-smaller-service-in-control/)，既防止单个异常配置把自身 2 个 Cell 塞到 OOM，也杜绝切流触发亚稳态重试风暴。
4. **生产映射须采用跨故障域的哈希均匀 Shuffle Sharding**：参照《分布式算法演进录》[DIST-09｜分片与路由的演化](https://zyaochen.github.io/distributed-algorithms/09-consistent-hashing-sharding/) 与 Grafana Mimir 实践[[15]](https://grafana.com/docs/mimir/latest/configure/configure-shuffle-sharding/)，以加密哈希在一致性环上按可用区约束无放回抽取 $`k`$ 枚 Cell（Zone-Aware Shuffle Sharding），让同一租户的候选单元强制跨越不同物理可用区，同时免疫单租户异常流量与单可用区整区断电。

### 4.3 跨层联合验证与生产防线对照

把控制面 TLA+ 与数据面 DES 的实跑证据合在一张对照矩阵里，四套架构组合的真实水位一目了然：

![跨层联合验证与架构治理对照：控制面状态机与数据面排队防线缺一不可](assets/14-cell-failover-shuffle-sharding/fig-06.svg)

图 6 清楚表明：方案 A（直开切流 + 固定 4 分片）双轴皆红；方案 B（仅修 Epoch 排空状态机）挡住了双写脑裂，却在日常大租户突发下照样连带受波及 23.81% 无辜客户；方案 C（仅上 Shuffle Sharding $`C(16, 2)`$）压住了异常配置尾延迟，却在租户热迁移或故障重配 Cell 对的瞬间发生跨 Cell 并发双写；唯有方案 D 将 Epoch 围栏排空、哈希均匀 Shuffle Sharding、负载感知选路与静态稳定容量预留四者耦合，才能同时守住「控制面零脑裂」与「数据面零连带受波及」。

### 4.4 防规约漂移：将双验证轴固化进发布校验

系统上线半年后，一次为缩短切流耗时的「小优化」或排查代理问题时顺手改掉的负载均衡参数，都可能让原本通过证明的架构静默退化。防止规约漂移的根本做法，是把两套可执行验证直接接入持续集成与周期演练（VER-16 将展开完整 CI 缺陷排查架构）：

- **控制面协议变更必跑双配置 TLC 回归**：每次修改租户迁移编排器、路由下发状态机或 Cell 端 `routing_epoch` 校验逻辑，CI 强制同时运行 `CellRoutingBuggy.cfg`（确保不变量没有被写弱、仍稳定抓出 5 步反例）与 `CellRoutingFixed.cfg`（断言 0 违背），并在集成测试中冻结某台边缘网关缓存，验证陈旧 epoch 写包明确返回 `409 Conflict / StaleEpoch`。
- **数据面拓扑与路由策略变更必跑多随机种子 DES 与金丝雀异常配置演练**：每当调整 Cell 总数 $`N`$、虚拟分片宽度 $`k`$、负载均衡算法或租户配额阈值，先在 `tools/sim.py cell_failover` 上执行至少 20 组独立种子与多倍异常配置扫参校验，再在受控演练窗口对染色金丝雀租户注入慢查询流量，实测半重叠邻租户 P99 确未越过 SLO 红线。

只有当控制面的每次状态跳转都有全状态空间穷举背书、数据面的每次异常配置突发与切流溢出都有确定性排队曲线给出精确悬崖，单元化架构与 Shuffle Sharding 才真正从架构图纸蜕变为经得起真实故障检验的可靠性护城河。

---

## 参考文献

[1] Colm MacCárthaigh, AWS Builders' Library. *Workload isolation using shuffle sharding* [https://aws.amazon.com/builders-library/workload-isolation-using-shuffle-sharding/](https://aws.amazon.com/builders-library/workload-isolation-using-shuffle-sharding/)

[2] AWS Well-Architected Guidance. *Reducing Scope of Impact with Cell-Based Architecture* [https://docs.aws.amazon.com/wellarchitected/latest/reducing-scope-of-impact-with-cell-based-architecture/reducing-scope-of-impact-with-cell-based-architecture.html](https://docs.aws.amazon.com/wellarchitected/latest/reducing-scope-of-impact-with-cell-based-architecture/reducing-scope-of-impact-with-cell-based-architecture.html)

[3] Becky Weiss, Mike Furr, AWS Builders' Library. *Static stability using Availability Zones* [https://aws.amazon.com/builders-library/static-stability-using-availability-zones/](https://aws.amazon.com/builders-library/static-stability-using-availability-zones/)

[4] Betsy Beyer et al., Google SRE Book Ch.22. *Addressing Cascading Failures* [https://sre.google/sre-book/addressing-cascading-failures/](https://sre.google/sre-book/addressing-cascading-failures/)

[5] Jacob Gabrielson, AWS Builders' Library. *Avoiding fallback in distributed systems* [https://aws.amazon.com/builders-library/avoiding-fallback-in-distributed-systems/](https://aws.amazon.com/builders-library/avoiding-fallback-in-distributed-systems/)

[6] Envoy Proxy Documentation. *Load Balancing Subsets* [https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/load_balancing/subsets](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/load_balancing/subsets)

[7] David Yanacek, AWS Builders' Library. *Fairness in multi-tenant systems* [https://aws.amazon.com/builders-library/fairness-in-multi-tenant-systems/](https://aws.amazon.com/builders-library/fairness-in-multi-tenant-systems/)

[8] Amazon Web Services Documentation. *Amazon Route 53 Concepts* [https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/route-53-concepts.html](https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/route-53-concepts.html)

[9] Michael Mitzenmacher, IEEE TPDS (2001). *The Power of Two Choices in Randomized Load Balancing* [https://www.eecs.harvard.edu/~michaelm/postscripts/tpds2001.pdf](https://www.eecs.harvard.edu/~michaelm/postscripts/tpds2001.pdf)

[10] Leslie Lamport (2002). *Specifying Systems: The TLA+ Language and Tools for Hardware and Software Engineers* [https://lamport.azurewebsites.net/tla/book.html](https://lamport.azurewebsites.net/tla/book.html)

[11] Chris Newcombe et al., Communications of the ACM (2015). *How Amazon Web Services Uses Formal Methods* [https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)

[12] Martin Kleppmann (2016). *How to do distributed locking* [https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)

[13] Leslie Lamport, Yuan Yu. *The TLC Model Checker* [https://lamport.azurewebsites.net/tla/tools.html](https://lamport.azurewebsites.net/tla/tools.html)

[14] Envoy Proxy Documentation. *Zone aware routing* [https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/load_balancing/zone_aware](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/load_balancing/zone_aware)

[15] Grafana Labs Documentation. *Grafana Mimir: Configure shuffle sharding* [https://grafana.com/docs/mimir/latest/configure/configure-shuffle-sharding/](https://grafana.com/docs/mimir/latest/configure/configure-shuffle-sharding/)

[16] Colm MacCárthaigh, AWS Builders' Library. *Reliability, constant work, and a good cup of coffee* [https://aws.amazon.com/builders-library/reliability-and-constant-work/](https://aws.amazon.com/builders-library/reliability-and-constant-work/)

[17] David Yanacek, AWS Builders' Library. *Implementing health checks* [https://aws.amazon.com/builders-library/implementing-health-checks/](https://aws.amazon.com/builders-library/implementing-health-checks/)

[18] David Yanacek, AWS Builders' Library. *Avoiding overload in distributed systems by putting the smaller service in control* [https://aws.amazon.com/builders-library/avoiding-overload-in-distributed-systems-by-putting-the-smaller-service-in-control/](https://aws.amazon.com/builders-library/avoiding-overload-in-distributed-systems-by-putting-the-smaller-service-in-control/)

---

上一篇：[VER-13](./13-circuit-breaker-adaptive-limit.md) · [目录](./README.md) · 下一篇：[VER-15](./15-ai-cluster-ettr-inference-des.md)
