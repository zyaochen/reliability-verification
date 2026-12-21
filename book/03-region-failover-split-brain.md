# VER-03｜形式化状态机｜跨区域自动切主、分区隔离与仲裁任期防双主脑裂

> 在跨区域主备容灾架构里，一次持续数十秒的跨区域光链路闪断，在备区心跳探测器眼中与「主区机房彻底断电」呈现出完全相同的静默信号；仅凭备区本地超时就地升主，看似压缩了 RTO，实则在网络恢复前将系统撕裂成两个彼此不知情、同时接写并持续分叉的双主脑裂现场。通过把双区域链路分区、第三站点独立 Witness 仲裁站、旧主自隔离与单调任期交接抽象为可执行的 TLA+ 状态机，TLC 模型检验器无需等待真实骨干网故障，仅生成 59 个状态便在深度 5 确定性打印出双主脑裂最短反例，并在开启仲裁任期守卫后穷举 4,509 个生成状态（968 个唯一状态，深度 23）给出零脑裂的机器证明。

## 核心结论

- **双区域直连架构在物理上无解于分区对称性**：由 FLP 不可能定理与 CAP 形式化证明可知，异步广域网中「对端崩溃」与「跨区链路中断」在局部视角下完全不可区分[[1]](https://users.ece.cmu.edu/~adrian/731-sp04/readings/GL-cap.pdf)[[2]](https://groups.csail.mit.edu/tds/papers/Lynch/jacm85.pdf)。仅靠双区互探心跳执行自动切主，必然在跨区断链瞬间击穿单主互斥不变量。
- **绕过 Witness 仲裁时，TLC 仅需 5 步即确定性构造出双主脑裂反例**：运行 `labs/tla/RegionFailover.tla` 与 `RegionFailoverBuggy.cfg`（`UseWitnessQuorum = FALSE`，`MaxEpoch = 2`），TLC 仅生成 59 个状态、遍历 26 个唯一状态即在深度 5 捕获 `SingleActiveRegion`（$`|\{r \in \text{Regions} : \text{regState}[r] = \text{"Active"}\}| \le 1`$）违背（退出码 12）；更反直觉的是，整条 5 步反例中双区到 Witness 的链路全程保持畅通（`witReach` 全 `TRUE`），旧主 `us_east` 从未失活，仅因跨区专线 `regLinkUp` 断开便触发 `us_west` 盲目升主。
- **开启第三方仲裁、自隔离与单调任期守卫后，全状态空间实现零脑裂**：将配置切换为 `UseWitnessQuorum = TRUE`（`RegionFailoverFixed.cfg`），强制旧主失联 Witness 时先执行 `SelfFence`、Witness 吊销旧租约后签发递增 `witnessEpoch`、备区校验三元守卫后再晋升，TLC 穷举全部 4,509 个生成状态、968 个唯一状态（深度 23），`TypeOK` 与 `SingleActiveRegion` 全程 0 违背（退出码 0）。
- **防脑裂的三段式铁律缺一不可，且须闭合控制面与数据面**：独立第三方 Witness 打破偶数票僵局，旧主硬隔离（`SelfFence` / Watchdog / STONITH）确保旧任期物理停写，单调递增 `witnessEpoch` 与存储端水位栅栏拦截在途僵尸请求；缺任意一环都会重新撕开脑裂缺口[[3]](https://aws.amazon.com/builders-library/leader-election-in-distributed-systems/)[[4]](https://clusterlabs.org/pacemaker/doc/2.1/Pacemaker_Explained/html/fencing.html)。
- **缺少独立第三故障域时，退守「自动告警 + 人工核验切换」优于无仲裁自动切主**：在仅有两个区域或无法证明旧主能在租期满前完成硬停写的系统中，强行上线全自动切主会把短时骨干网抖动放大成数十小时的数据手工调和灾难[[5]](https://github.blog/news-insights/company-news/oct21-post-incident-analysis/)[[6]](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-global-database-disaster-recovery.html)。

### 本章验证档案卡

| 维度 | 本章实跑证据与工程口径 |
|---|---|
| 验证方法 | 显式状态模型检验（TLA+ / TLC 广度优先全状态空间搜索）[[7]](https://lamport.azurewebsites.net/tla/book.html)[[8]](https://lamport.azurewebsites.net/tla/tools.html) |
| 可执行规约与配置 | `labs/tla/RegionFailover.tla`、`labs/tla/RegionFailoverBuggy.cfg`、`labs/tla/RegionFailoverFixed.cfg` |
| 复现命令（Buggy） | `python3 labs/tla/run_tlc.py --spec RegionFailover.tla --config RegionFailoverBuggy.cfg` |
| 复现命令（Fixed） | `python3 labs/tla/run_tlc.py --spec RegionFailover.tla --config RegionFailoverFixed.cfg` |
| Buggy 实跑结果 | 违背 `SingleActiveRegion`（TLC `returncode=12`）；`states_generated=59`，`distinct_states=26`，`depth=5`，最短反例 5 步 |
| Fixed 实跑结果 | 全部通过 PASS（TLC `returncode=0`）；`states_generated=4509`，`distinct_states=968`，`depth=23`，0 违背 |
| 核心安全不变量 | `TypeOK`（9 个变量值域约束）与 `SingleActiveRegion`（$`|\{r \in \text{Regions} : \text{regState}[r] = \text{"Active"}\}| \le 1`$） |
| 适用工程边界 | 适用于跨区域主备核心数据库、全局控制面与路由调度主控；若无物理与网络均解耦的第三站点 Witness，或旧主缺乏硬隔离能力，严禁开启全自动切主 |

---

## 第 1 章 · 问题背景与传统测试的盲区

在上一篇 [VER-02](./02-lease-gc-fencing-tokens.md) 中，我们证明了单集群内的两个进程如何因 GC 停顿与网络排队，在 9 步之内击穿基于物理时钟的分布式租约。当容灾半径从同机房放大到相隔数千公里的跨区域（Multi-Region）主备机房——例如美东（`us_east`）作主写区、美西（`us_west`）作热备区——脑裂的破坏力会跃升数个量级。单机僵尸写顶多污染少量记录；跨区域双主脑裂（Split-Brain）会让两个相隔数千公里的数据中心同时承接数百万笔互不兼容的写入，留下无法自动合并的分叉历史。

为了满足主区故障时 30–60 秒内完成接管的 RTO 目标（容灾分级与成本算术见 [SRE-11｜容灾的目标：RTO/RPO、容灾等级与成本](https://zyaochen.github.io/sre-runbook/11-dr-objectives/)），常见设计是在备区部署自动化切换控制器：沿跨区专线每隔 1 秒向主区发心跳，连续 10 次超时便自动解除备库只读锁将其升主，并改写全局流量权重。在「手动关停主区进程」的常规演练中，这套脚本总能漂亮通过；但面对广域网最常见的骨干光缆闪断与网络分区，它却会瞬间变成制造双主脑裂的灾难放大器。

### 1.1 双区域直连心跳的对称性死结：崩溃与分区的不可区分性

站到备区 `us_west` 探测器的局部视角看，当跨区心跳连续 10 秒无回应时，真实物理世界里至少存在三种截然不同的情形：其一是主区 `us_east` 彻底断电或全部崩溃；其二是跨区骨干专线被挖断或 BGP 路由错误，而 `us_east` 机房与公网入口运转如常、仍在全速接收用户写流量；其三是单向链路出现高丢包拥塞或灰故障，仅心跳探针超时而业务平面正常[[9]](https://aws.amazon.com/builders-library/implementing-health-checks/)。

Fischer、Lynch 与 Paterson 在 1985 年的 FLP 不可能定理中证明：在存在任意消息延迟的异步系统里，任何确定性算法都无法仅凭有限时间内的静默，区分「远端节点已经崩溃」与「远端节点存活但链路挂起」[[2]](https://groups.csail.mit.edu/tds/papers/Lynch/jacm85.pdf)。Gilbert 与 Lynch 在 2002 年进一步将 CAP 定理形式化：当跨区域分区把全局切割为互不连通的 $`G_1 = \{\text{us\_east}\}`$ 与 $`G_2 = \{\text{us\_west}\}`$ 时，若 $`G_1`$ 继续接受写入 $`W_1`$ 且 $`G_2`$ 自动升主接受写入 $`W_2`$，两条隔离演化的写历史立刻打破全局线性一致性[[1]](https://users.ece.cmu.edu/~adrian/731-sp04/readings/GL-cap.pdf)，完整理论推导参见 [DIST-03｜不可能三角与现实边界：FLP、CAP、PACELC 与故障模型](https://zyaochen.github.io/distributed-algorithms/03-flp-cap-pacelc/)。

对于仅有两座机房的双区域拓扑，总票数 $`N = 2`$，多数派法定人数门槛为：

$$
Q = \left\lfloor \frac{N}{2} \right\rfloor + 1 = \left\lfloor \frac{2}{2} \right\rfloor + 1 = 2
$$

在 $`N = 2`$ 下，任何维持一致性的多数派决策都必须拿到双方确认。一旦跨区链路断开，任一单边仅握有 $`1 < 2`$ 票：要么拒绝切主（容错数 $`f = 0`$，彻底丧失跨区自动容灾能力），要么允许单边凭 $`1`$ 票擅自升主（破坏法定集合交集，必然引入脑裂）。调长超时或增加探测端口，都无法解开 $`1 + 1 = 2`$ 的对称性死结。

### 1.2 从 GitHub 2018 43 秒闪断看盲目自动切主的真实代价

2018 年 10 月 21 日，GitHub 美国东海岸网络枢纽与美东主数据中心之间的光链路发生了一次仅持续 43 秒的中断[[5]](https://github.blog/news-insights/company-news/oct21-post-incident-analysis/)。若系统按兵不动，用户最多承受不到一分钟的抖动；但彼时运行的自动化 MySQL 高可用组件（Orchestrator）在东西海岸跨区心跳中断后迅速将美西备库集群提升为新主。几乎同一时刻，美东原主数据中心并未宕机，残留写入仍在落盘，短短数十秒内东西海岸两侧数据库产生了彼此冲突的已提交写入。

43 秒后跨区网络恢复，SRE 团队面对的不再是一次短时闪断，而是长达 24 小时 11 分钟的全站降级与手工数据修复——被迫锁死写入、停用自动恢复，逐库从备份与二进制日志比对并重建拓扑，完整复盘见 [PM-11｜GitHub 2018 43 秒闪断：美东光链路中断如何演变为 24 小时 MySQL 脑裂](https://zyaochen.github.io/outage-anatomy/11-github-2018-split-brain/)。这起事故清晰划出一条工程底线：在不满足多数派仲裁与旧主硬隔离的前提下，把自动切主做得越快，越容易在骨干网抖动时将分钟级故障放大上千倍。

### 1.3 引入第三站点 Witness：用不对称仲裁打破偶数票僵局

要打破 $`N = 2`$ 的零容错死结，必须将独立投票故障域扩至 $`N = 3`$，使多数派门槛保持 $`Q = \lfloor 3/2 \rfloor + 1 = 2`$，从而在容忍任意单区故障的同时确保任意两个合法法定集合必有非空交集：

$$
\forall Q_1, Q_2 \subseteq \{\text{us\_east}, \text{us\_west}, \text{Witness}\}, \quad |Q_1| \ge 2 \land |Q_2| \ge 2 \implies Q_1 \cap Q_2 \neq \emptyset
$$

Leslie Lamport 在 Paxos 中阐明了单调递增提案号与多数派交集如何共同保证互斥选主[[10]](https://lamport.azurewebsites.net/pubs/paxos-simple.pdf)；Heidi Howard 等人在 Flexible Paxos 中进一步证明，选主任期变更法定集与业务数据复制法定集无需对称同构，只要跨任期法定集合相交即可维护安全[[11]](https://arxiv.org/abs/1608.06696)。工业界由此确立了高性价比标准架构——两数据区加第三独立站点轻量 Witness（仲裁站）[[12]](https://cloud.google.com/spanner/docs/replication)。Witness 不存业务数据，也不接业务流量，仅在电力、光缆与 BGP 均独立于双业务区的第三站点维护主区归属与单调递增任期号。

![双区直连心跳 vs 三站点不对称仲裁：为什么 2 节点永远解不开分区对称性](assets/03-region-failover-split-brain/fig-01.svg)

如上图所示，引入第三站点 Witness 后，两类物理故障得到清晰区分：
- **仅跨区专线 `regLinkUp` 断开、双区连 Witness 均正常**：`us_east` 握有法定集合 $`Q_1 = \{\text{us\_east}, \text{Witness}\}`$，继续平稳服务；`us_west` 因跨区心跳超时向 Witness 申请切主时遭到拒绝，脑裂被彻底拦截。
- **`us_east` 整区故障或孤立失去 Witness 连通**：`us_east` 仅剩孤票，必须在租期满前强制执行自隔离（Self-Fencing）停写；Witness 在确认旧主自隔离并吊销租约后，将递增任期号排他地授予仍连通自身的 `us_west`，构成新法定集合 $`Q_2 = \{\text{us\_west}, \text{Witness}\}`$。因 $`Q_1 \cap Q_2 = \{\text{Witness}\}`$，双主互斥在数学上闭合。

### 1.4 为什么演练脚本与常规测试测不出真实脑裂交错

许多部署了三地架构的团队仍在线上遭遇脑裂，根源在于传统演练存在四重盲区：第一，容灾演练往往直接关停主区进程或整区断网（干净停机），即便切换脚本漏掉了 Witness 守卫也会绿灯通过；第二，跨区专线闪断、单区 Witness 链路抖动、旧切主请求滞留与原主恢复回流之间存在近千种并发交错，手工用例远不足以覆盖；第三，局部健康检查在低延迟测试网几乎不触发灰故障与非对称丢包[[9]](https://aws.amazon.com/builders-library/implementing-health-checks/)；第四，纯专线分区引发双主时两侧监控均报告本地写入 100% 成功，无 5xx 告警，直到链路愈合复制冲突才暴露。因此，必须把跨区切换协议翻译为形式化状态机，交给 TLC 穷举全部可达状态[[13]](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)。

---

## 第 2 章 · 数学建模与形式化规约

本书配套的可执行规约 `labs/tla/RegionFailover.tla`（共 178 行）完整刻画了 `us_east`、`us_west` 与第三站点 `Witness` 的跨区切换状态机，并借助单一布尔开关 `UseWitnessQuorum` 构成严格受控的双配置对照实验。

### 2.1 模型常量、双区域集合与 9 个状态变量的物理映射

规约引入 `Naturals` 与 `FiniteSets`（用于以 `Cardinality` 统计当前 `Active` 区域数），声明 2 个配置常量、固定集合 `Regions == {"us_east", "us_west"}` 与 9 个状态变量：

```tla
EXTENDS Naturals, FiniteSets

CONSTANTS
    MaxEpoch,           \* Maximum Witness epoch modeled
    UseWitnessQuorum    \* Guard: require Witness quorum epoch and self-fencing

Regions == {"us_east", "us_west"}

VARIABLES
    regState,           \* [Regions -> {"Active", "Standby", "Fenced"}]
    regEpoch,           \* [Regions -> 1..MaxEpoch]
    regLinkUp,          \* BOOLEAN (inter-region replication & heartbeat link)
    witReach,           \* [Regions -> BOOLEAN] (region can reach Witness)
    peerLost,           \* [Regions -> BOOLEAN] (region suspects peer down)
    failoverReq,        \* [Regions -> BOOLEAN] (standby initiated failover)
    witnessEpoch,       \* 1..MaxEpoch (monotonic epoch held by Witness)
    witnessOwner,       \* Regions \cup {"none"}
    leaseExpired        \* BOOLEAN (old owner lease expired after fencing)
```

9 个状态变量的类型域、初始值与生产工程映射如下：

| 状态变量 | 所属角色 | 类型域（`TypeOK`） | 初始值（`Init`） | 工程语义映射 |
|---|---|---|---|---|
| `regState` | 双业务区 | `[Regions -> {"Active", "Standby", "Fenced"}]` | `us_east -> "Active"`, `us_west -> "Standby"` | 数据面角色：`Active` 接写、`Standby` 同步待命、`Fenced` 自隔离停写 |
| `regEpoch` | 双业务区 | `[Regions -> 1..MaxEpoch]` | 双区均为 1 | 各区本地持有并对外宣称的任期号（对应 Ballot / Term / Timeline） |
| `regLinkUp` | 跨区专线 | `BOOLEAN` | `TRUE` | `us_east` 与 `us_west` 间的复制与直连心跳链路连通性 |
| `witReach` | 仲裁外联 | `[Regions -> BOOLEAN]` | 双区均为 `TRUE` | 各区独立通往第三站点 Witness 的网络可达性 |
| `peerLost` | 备区探测 | `[Regions -> BOOLEAN]` | 双区均为 `FALSE` | 备区本地探测器是否因跨区心跳超时怀疑对端失联 |
| `failoverReq` | 切换编排 | `[Regions -> BOOLEAN]` | 双区均为 `FALSE` | 备区是否已进入自动切主申请工作流 |
| `witnessEpoch` | Witness | `1..MaxEpoch` | 1 | 第三站点持久维护的全局单调递增任期号 |
| `witnessOwner` | Witness | `Regions \cup {"none"}` | `"us_east"` | Witness 当前正式授权的唯一主区；`"none"` 表示租约已吊销 |
| `leaseExpired` | Witness 租约 | `BOOLEAN` | `FALSE` | 旧主自隔离后原有租约是否已进入可吊销失效状态 |

规约刻意把 `regLinkUp`、`witReach["us_east"]` 与 `witReach["us_west"]` 拆成三个彼此独立的布尔维度，使状态机自然覆盖全部 $`2^3 = 8`$ 种广域网对称与非对称分区拓扑，而不是简化的「全通/全断」模型。

### 2.2 11 个原子动作：网络扰动、备区检测与 Witness 任期交接

`RegionFailover.tla` 的下一步关系 `Next`（L158–L170）由 11 个原子动作析取构成，分为三层：

1. **网络环境扰动动作（4 个，L60–L86）**：`PartitionRegions` 将 `regLinkUp` 置为 `FALSE`；`HealRegions` 恢复 `regLinkUp' = TRUE` 并清零 `peerLost`，但刻意将 `failoverReq` 留在 `UNCHANGED` 中，以刻画真实系统里「跨区专线已恢复但此前排队的切主任务仍在异步滞留」的危险竞态；`CutWitnessLink(r)` 与 `HealWitnessLink(r)` 独立翻转单个区域到 Witness 的可达性 `witReach[r]`。
2. **备区检测与切主申请动作（2 个，L89–L104）**：`DetectPeerLoss(r)` 在 `~regLinkUp /\ regState[r] = "Standby"` 下置 `peerLost'[r] = TRUE`；`RequestFailover(r)` 在 `peerLost[r] /\ regState[r] = "Standby"` 下置 `failoverReq'[r] = TRUE`。两者完全基于备区局部观测，对主区是否存活一无所知。
3. **自隔离、Witness 任期仲裁与回流动作（5 个，L107–L156）**：这 5 个动作构成协议核心，源码如下：

```tla
\* 主区失去 Witness 连通时强制自隔离停写，并标记旧租约失效
SelfFence(r) ==
    /\ regState[r] = "Active"
    /\ ~witReach[r]
    /\ regState' = [regState EXCEPT ![r] = "Fenced"]
    /\ leaseExpired' = IF witnessOwner = r THEN TRUE ELSE leaseExpired
    /\ UNCHANGED <<regEpoch, regLinkUp, witReach, peerLost, failoverReq,
                   witnessEpoch, witnessOwner>>

\* 旧主已离场且租约失效后，Witness 吊销旧主归属权
WitnessRevoke ==
    /\ leaseExpired
    /\ witnessOwner \in Regions
    /\ regState[witnessOwner] # "Active"
    /\ witnessOwner' = "none"
    /\ UNCHANGED <<regState, regEpoch, regLinkUp, witReach, peerLost,
                   failoverReq, witnessEpoch, leaseExpired>>

\* Witness 向可达的候选备区颁布严格递增的新任期租约
WitnessGrant(r) ==
    /\ failoverReq[r]
    /\ witReach[r]
    /\ witnessOwner = "none"
    /\ witnessEpoch < MaxEpoch
    /\ witnessEpoch' = witnessEpoch + 1
    /\ witnessOwner' = r
    /\ leaseExpired' = FALSE
    /\ regEpoch' = [regEpoch EXCEPT ![r] = witnessEpoch + 1]
    /\ UNCHANGED <<regState, regLinkUp, witReach, peerLost, failoverReq>>

\* 备区晋升为主区：UseWitnessQuorum 控制是否启用三元仲裁守卫
PromoteRegion(r) ==
    /\ failoverReq[r]
    /\ regState[r] = "Standby"
    /\ (UseWitnessQuorum =>
            /\ witnessOwner = r
            /\ ~leaseExpired
            /\ regEpoch[r] = witnessEpoch)
    /\ regState' = [regState EXCEPT ![r] = "Active"]
    /\ failoverReq' = [failoverReq EXCEPT ![r] = FALSE]
    /\ UNCHANGED <<regEpoch, regLinkUp, witReach, peerLost,
                   witnessEpoch, witnessOwner, leaseExpired>>

\* 自隔离区域恢复 Witness 连通后，只能降级以 Standby 身份重新入群
RejoinAsStandby(r) ==
    /\ regState[r] = "Fenced"
    /\ witReach[r]
    /\ regState' = [regState EXCEPT ![r] = "Standby"]
    /\ UNCHANGED <<regEpoch, regLinkUp, witReach, peerLost, failoverReq,
                   witnessEpoch, witnessOwner, leaseExpired>>
```

这 5 个动作联手建立了一条不可逆的任期接力链：原主只要丢掉 Witness 连通就必须经 `SelfFence` 主动停写；Witness 仅在确认原主已非 `"Active"` 后执行 `WitnessRevoke` 回收权杖；`WitnessGrant` 以类似 Paxos 提案号[[10]](https://lamport.azurewebsites.net/pubs/paxos-simple.pdf) 与 Raft Term[[14]](https://raft.github.io/raft.pdf) 的方式严格递增 `witnessEpoch` 并排他授租；被隔离的旧主即便网络痊愈，也只能经 `RejoinAsStandby` 降级为备区追赶日志，彻底封死旧主复辟之路。

### 2.3 `PromoteRegion` 的三元守卫、安全不变量与双配置对照

`PromoteRegion(r)` 中的蕴含条件 `UseWitnessQuorum => (witnessOwner = r /\ ~leaseExpired /\ regEpoch[r] = witnessEpoch)` 是全篇防脑裂的分水岭：
- 当 `UseWitnessQuorum = FALSE` 时，该蕴含式恒为 `TRUE`，备区只需本地满足 `failoverReq[r]` 与 `regState[r] = "Standby"` 即可绕过 Witness 直接升主。
- 当 `UseWitnessQuorum = TRUE` 时，候选区必须同时证明自己是 Witness 当前认可的唯一属主（`witnessOwner = r`）、租约未过期（`~leaseExpired`）且本地任期与全局最新任期一致（`regEpoch[r] = witnessEpoch`），三条合取守卫缺一不可。

![RegionFailover.tla 的跨区切换状态机：11 个动作与 UseWitnessQuorum 安全闸](assets/03-region-failover-split-brain/fig-02.svg)

如上图所示，关闭守卫时存在一条从 `FailoverReq` 直插 `Active` 的红色旁路；开启守卫后该旁路被彻底焊死，任何晋升都必须严格走完 `SelfFence -> WitnessRevoke -> WitnessGrant -> PromoteRegion` 完整链路。

规约用以下两条不变量约束全部可达状态，其中 `SingleActiveRegion` 直接以集合基数封堵双主脑裂：

```tla
\* Safety invariant: at most one region is Active at any time.
SingleActiveRegion ==
    Cardinality({r \in Regions : regState[r] = "Active"}) <= 1
```

两份对照配置完全共享同一份规约，仅切换 `UseWitnessQuorum` 的取值：

```cfg
\* RegionFailoverBuggy.cfg（将 UseWitnessQuorum 改为 TRUE 即为 RegionFailoverFixed.cfg）
SPECIFICATION Spec

CONSTANTS
    MaxEpoch = 2
    UseWitnessQuorum = FALSE

INVARIANTS
    TypeOK
    SingleActiveRegion

CHECK_DEADLOCK FALSE
```

### 2.4 有界参数 `MaxEpoch = 2` 与关闭 `CHECK_DEADLOCK` 的取舍

将 `MaxEpoch` 设为 2 已足以完整覆盖「初始 `Epoch 1` 归属 `us_east` → 完整跨区切换至 `Epoch 2` 归属 `us_west` → 原主降级回流及后续二次网络震荡」的全部异构交错（共 968 个唯一状态）；继续调大 `MaxEpoch` 只会对称重复多轮互切，第 3.3 节将用数学归纳法推广至无界任期。显式设置 `CHECK_DEADLOCK FALSE`，是因为 `WitnessGrant` 中人为引入了有界截断守卫 `witnessEpoch < MaxEpoch`，避免因任期封顶被误报为协议死锁，使 TLC 聚焦于安全性证明。

---

## 第 3 章 · 机器实跑证据：5 步反例 Trace 解剖与全状态空间证明

把 `RegionFailover.tla` 与双配置交给仓库封装的 TLC 驱动器 `labs/tla/run_tlc.py`（底层调用官方 `tla2tools.jar v1.8.0`），全部状态数、深度与反例步骤均可一键复现[[8]](https://lamport.azurewebsites.net/tla/tools.html)。

### 3.1 两条可复现命令与真实 TLC 实跑输出

在仓库根目录执行：

```bash
python3 labs/tla/run_tlc.py --spec RegionFailover.tla --config RegionFailoverBuggy.cfg
python3 labs/tla/run_tlc.py --spec RegionFailover.tla --config RegionFailoverFixed.cfg
```

以下是 `python3 labs/tla/run_tlc.py --verify` 的真实运行结果：

```text
RegionFailover.tla + RegionFailoverBuggy.cfg: VIOLATED(SingleActiveRegion, trace=5 states) | generated=59 distinct=26 depth=5 (0.36s)
  trace: Init -> PartitionRegions -> DetectPeerLoss("us_west") -> RequestFailover("us_west") -> PromoteRegion("us_west")

RegionFailover.tla + RegionFailoverFixed.cfg: PASS | generated=4509 distinct=968 depth=23 (0.31s)
```

双配置核心指标对照如下：

| 配置名称 | `UseWitnessQuorum` | `MaxEpoch` | 检验结论 | TLC 退出码（`returncode`） | 违背不变量 | 生成状态数（`states_generated`） | 唯一状态数（`distinct_states`） | 搜索深度（`depth`） |
|---|---|---|---|---|---|---|---|---|
| `RegionFailoverBuggy.cfg` | `FALSE` | 2 | `VIOLATED`（5 步反例） | 12 | `SingleActiveRegion` | 59 | 26 | 5 |
| `RegionFailoverFixed.cfg` | `TRUE` | 2 | PASS（全图 0 违背） | 0 | 无 | 4509 | 968 | 23 |

`RegionFailoverBuggy.cfg` 仅生成 59 个状态、去重 26 个唯一状态便在深度 5 击穿防线；而 `RegionFailoverFixed.cfg` 把可达状态图彻底穷举到深度 23，检查 4,509 个生成状态与 968 个唯一状态（生成状态数为前者的 76.4 倍）后仍保持 0 违背。

### 3.2 5 步最短反例 Trace 逐状态解剖

下表逐状态还原 `RegionFailoverBuggy.cfg` 的 5 步最短反例 Trace（表内以 `E`/`W` 简记 `us_east`/`us_west`，以 `T`/`F` 简记 `TRUE`/`FALSE`，所有取值与源码行号取自 TLC 实跑反例）：

| 状态步 | 触发动作与规约位置 | `regState` (`E`,`W`) | `regEpoch` (`E`,`W`) | `regLinkUp` | `witReach` (`E`,`W`) | `peerLost` (`E`,`W`) | `failoverReq` (`E`,`W`) | `witnessEpoch` | `witnessOwner` | `leaseExpired` |
|---|---|---|---|---|---|---|---|---|---|---|
| State 1 | `Init`（L48–L57） | `("Active","Standby")` | `(1,1)` | `T` | `(T,T)` | `(F,F)` | `(F,F)` | 1 | `"us_east"` | `F` |
| State 2 | `PartitionRegions`（L61–L64） | `("Active","Standby")` | `(1,1)` | `F` | `(T,T)` | `(F,F)` | `(F,F)` | 1 | `"us_east"` | `F` |
| State 3 | `DetectPeerLoss("us_west")`（L90–L95） | `("Active","Standby")` | `(1,1)` | `F` | `(T,T)` | `(F,T)` | `(F,F)` | 1 | `"us_east"` | `F` |
| State 4 | `RequestFailover("us_west")`（L99–L104） | `("Active","Standby")` | `(1,1)` | `F` | `(T,T)` | `(F,T)` | `(F,T)` | 1 | `"us_east"` | `F` |
| State 5 | `PromoteRegion("us_west")`（L139–L148） | `("Active","Active")` | `(1,1)` | `F` | `(T,T)` | `(F,T)` | `(F,F)` | 1 | `"us_east"` | `F` |

把这 5 个状态投影到 `us_east`、`Witness` 与 `us_west` 三条泳道，即可一眼看清脑裂是如何仅凭 4 次状态跃迁就突然爆发的：

![TLC 实跑 5 步最短反例：UseWitnessQuorum = FALSE 下双区连通 Witness 却仍爆发脑裂](assets/03-region-failover-split-brain/fig-03.svg)

这条 5 步反例给出了三项极具穿透力的机器发现：
1. **全程双区与 Witness 保持完全连通**：从 State 1 到 State 5，`witReach` 始终为 `(TRUE, TRUE)`，`CutWitnessLink` 从未发生。Witness 全程在线，清楚记录着 `witnessOwner = "us_east"`、`witnessEpoch = 1` 且 `leaseExpired = FALSE`。
2. **原主 `us_east` 毫无故障却被对端撕裂成双主**：仅因为跨区专线 `regLinkUp` 变为 `FALSE`，备区 `us_west` 便在 3 步之内走完 `DetectPeerLoss -> RequestFailover -> PromoteRegion`，使 `regState` 落入 `("Active", "Active")` 且双方同持旧任期 `regEpoch = (1, 1)`，下游数据面连区分新旧主区的代际依据都没有。
3. **揭示「装了 Witness 却留降级后门」的致命等价性**：许多工程团队虽部署了第三地仲裁服务，却担心 Witness 抖动拖慢切换，在脚本里留了「直连心跳超时可绕过 Witness 本地强切」的开关。TLC 的 5 步反例表明，只要存在绕过守卫的晋升路径，架构安全性立即退化回 `UseWitnessQuorum = FALSE`。

### 3.3 `UseWitnessQuorum = TRUE` 的合法交接链与数学归纳证明

在 `RegionFailoverFixed.cfg`（`UseWitnessQuorum = TRUE`）下，两类典型故障呈现出截然不同的收敛轨迹：

- **纯跨区专线断开（与反例相同的前 4 步）**：走到 State 4 时 `failoverReq["us_west"] = TRUE`，但因 `witnessOwner = "us_east"` 且 `witReach["us_east"] = TRUE`，`PromoteRegion("us_west")` 的三元守卫不成立、`SelfFence("us_east")` 与 `WitnessRevoke` 均不可触发。备区误切被精准拦下，系统稳守 `us_east` 单主直至 `HealRegions` 恢复专线。
- **主区真故障或孤立失联 Witness**：一旦 `CutWitnessLink("us_east")` 切断原主区对 Witness 的连通，状态机严格沿五阶段完成移交：（1）`SelfFence("us_east")` 将 `us_east` 置为 `"Fenced"` 并设 `leaseExpired = TRUE`；（2）`WitnessRevoke` 在确认原主非 `"Active"` 后将 `witnessOwner` 置为 `"none"`；（3）`WitnessGrant("us_west")` 将 `witnessEpoch` 递增至 2、授予 `witnessOwner = "us_west"`、复位 `leaseExpired = FALSE` 并同步 `regEpoch["us_west"] = 2`；（4）`PromoteRegion("us_west")` 通过三元守卫校验正式升主；（5）未来原主恢复连通后经 `RejoinAsStandby("us_east")` 安全降级为 `"Standby"`。

![安全切主与盲目切主的状态纸带对照：SelfFence、WitnessRevoke 与任期递增如何闭合交错](assets/03-region-failover-split-brain/fig-04.svg)

为将 `MaxEpoch = 2` 的有界机器验证推广到任意自然数 $`\text{MaxEpoch} \in \mathbb{N}^+`$，我们引入更强的归纳不变量：

$$
I_{\text{strong}} \triangleq \forall r \in \text{Regions} : \left(\text{regState}[r] = \text{"Active"} \implies \text{witnessOwner} = r \land \neg \text{leaseExpired}\right)
$$

显然 $`I_{\text{strong}} \implies \text{SingleActiveRegion}`$：若存在 $`r_1 \neq r_2`$ 同时为 `"Active"`，则必有 $`\text{witnessOwner} = r_1 = r_2`$，矛盾。下面对全部 11 个动作做结构归纳：
- **归纳基**：`Init` 中仅 `us_east` 为 `"Active"`，且 `witnessOwner = "us_east"`、`leaseExpired = FALSE`，故 $`I_{\text{strong}}`$ 成立。
- **归纳步**：假设当前状态满足 $`I_{\text{strong}}`$，验证各动作的次态：
  1. `PartitionRegions`、`HealRegions`、`CutWitnessLink`、`HealWitnessLink`、`DetectPeerLoss`、`RequestFailover` 六个动作均保持 `regState`、`witnessOwner` 与 `leaseExpired` 不变，`RejoinAsStandby` 仅将 `"Fenced"` 改为 `"Standby"`，故 $`I_{\text{strong}}`$ 自动保持。
  2. `SelfFence(r)` 将 `regState[r]` 从 `"Active"` 置为 `"Fenced"`。由归纳假设，原状态下只有 `r` 可能是 `"Active"`，故次态中不再存在任何 `"Active"` 区域，即便 `leaseExpired'` 变为 `TRUE`，$`I_{\text{strong}}`$ 仍真空成立。
  3. `WitnessRevoke` 前置条件要求 `regState[witnessOwner] # "Active"`，`WitnessGrant(r)` 前置条件要求 `witnessOwner = "none"`。结合归纳假设，两动作触发瞬间全网均不存在 `"Active"` 区域且二者不修改 `regState`，次态依然满足 $`I_{\text{strong}}`$。
  4. `PromoteRegion(r)` 在 `UseWitnessQuorum = TRUE` 下由前置条件保证 `witnessOwner = r /\ ~leaseExpired`。原状态中任何 $`q \neq r`$ 必非 `"Active"`，次态中仅 `r` 成为 `"Active"` 且恰满足后件，$`I_{\text{strong}}`$ 严格保持。

### 3.4 从 59 到 4,509 个状态（深度 23）：并发复杂性与安全/活性张力

固定 `MaxEpoch = 2` 时，`RegionFailoverFixed.cfg` 依然演化出 968 个唯一状态与长达 23 步的最长无环路径——三条独立链路随时断开与恢复，与滞留的 `failoverReq`、自隔离和回流自由交错，靠人类白板推演根本无法穷举，而 TLC 在 0.31 秒内全部检毕。同时，这 968 个状态也如实呈现出 CAP 下 CP 系统的活性代价：当双区同时失去 Witness 连通（`witReach = (FALSE, FALSE)`）时，`us_east` 自隔离进入 `Fenced` 且 `us_west` 无法获颁新任期，全网进入 `Active` 数为 0 的暂停写入态。这是用短时不可写换取零脑裂的理性取舍，任意一区恢复 Witness 连通后即可重新选主。

---

## 第 4 章 · 模型抽象边界与落到真实生产的保护机制

TLC 返回 PASS 证明的是「在模型刻画的抽象前提下零脑裂」；模型省略的物理时钟、硬件故障域与复制延迟，必须在生产落地时用对应工程保护机制逐一封堵。

### 4.1 诚实拆解 `RegionFailover.tla` 的五道抽象边界

1. **`SelfFence` 原子性与真实停写窗口缝隙**：规约中 `WitnessRevoke` 直接读取跨节点状态 `regState[witnessOwner] # "Active"`，而真实广域网中 Witness 只能靠租约超时 $`T_{\text{wit\_lease}}`$ 推断旧主已停写[[3]](https://aws.amazon.com/builders-library/leader-election-in-distributed-systems/)。若旧主遭遇内核阻塞、Full GC 或 NTP 时钟跳变导致停写耗时 $`\Delta_{\text{fence}} > T_{\text{wit\_lease}}`$，在 $`[T_{\text{wit\_lease}}, \Delta_{\text{fence}}]`$ 窗口内仍会发生双主重叠。生产必须双保险闭合：旧主侧配置硬倒计时看门狗（如 Linux `softdog` 或硬件 IPMI Watchdog）满足 $`T_{\text{watchdog}} + \epsilon_{\text{clock}} < T_{\text{wit\_lease}}`$；数据面侧把 `witnessEpoch` 作为单调 Fencing Token 压入存储条件写，拦截一切迟到写报文，详见 [VER-02](./02-lease-gc-fencing-tokens.md)。
2. **Witness 自身的单点与隐蔽故障域共因**：规约假定 Witness 永不宕机且双区外联彼此独立。真实生产中 Witness 必须部署为跨多可用区的奇数节点 Raft/Paxos 共识集群（3 或 5 节点）[[14]](https://raft.github.io/raft.pdf)[[15]](https://sre.google/sre-book/managing-critical-state/)，且其电力、骨干光缆出口、BGP ASN、云账户控制面与权威 DNS 必须与双业务区彻底解耦；跨地域物理网络与静态稳定性边界参见 [NET-12｜多活与跨地域网络：光速时延下限、同城双活、异地单元化与流量逃逸](https://zyaochen.github.io/sre-network/12-multi-dc-ha/) 与 AWS 静态稳定性指南[[16]](https://aws.amazon.com/builders-library/static-stability-using-availability-zones/)。
3. **跨区域复制延迟与 RPO 权衡**：规约仅验证控制面单主互斥，未建模异步数据复制丢数。跨大陆 30–150 ms 的光速 RTT 迫使架构师在两条路径中做显式选择：采用跨区同步多数派提交（如跨区 Raft/Paxos）可实现 $`\text{RPO} = 0`$ 且新主必含全部已提交日志（参见 [DIST-06｜Raft 的可理解性革命：任期、日志匹配与教科书里的四个暗礁](https://zyaochen.github.io/distributed-algorithms/06-raft-design/)），代价是每笔写入承受跨区 RTT；采用异步复制（如 MySQL 半同步退化或 Aurora Global DB）虽换取本地低写延迟，但非计划切换存在 $`\text{RPO} > 0`$，旧主降级回流时必须截断或旁路归档未同步日志，详见 [DATA-10｜主从复制与高可用切换](https://zyaochen.github.io/sre-data/10-mysql-pg-replication-ha/)。
4. **入口流量收敛滞后（DNS TTL 与长连接残留）**：即便数据库控制面已严格单主，下游运营商递归 DNS 缓存与既有 HTTP/2、gRPC 长连接仍会在降级后持续数分钟向旧主区灌流。旧主数据面接入层必须直接订阅 `Fenced` 状态并主动断开连接拒写，全局切流动力学与迟滞控制参见 [CTL-20｜全局切流作为控制器：切流速率、缓存冷启动、惊群与切回的迟滞](https://zyaochen.github.io/sre-control/20-global-traffic-shift-control/)。
5. **向多活单元化演进时的分片级约束**：超大规模业务往往按租户拆分为多个单元（Cell），实现「全局多活、单分片单主」，每个分片单元内部的跨区切主依然服从本章的 Witness 任期与自隔离定理，相关验证与双向对账可延伸至 [VER-14](./14-cell-failover-shuffle-sharding.md) 与 [DATA-13｜异地多活数据面：单元化分片路由、CRDT/LWW 双向同步冲突、CDC 延迟保护机制与跨地域对账](https://zyaochen.github.io/sre-data/13-multi-region-data-reconcile/)。

### 4.2 主流工业系统对照：仲裁、自隔离与单调任期如何落地

以 `RegionFailover.tla` 的三段式保护机制——独立 Witness、旧主 `SelfFence` 与单调 `witnessEpoch`——为标尺，对照当今六类代表性跨区域容灾方案，其安全边界一目了然：

![主流云与数据库跨区域容灾系统的仲裁、自隔离与防脑裂机制对照矩阵](assets/03-region-failover-split-brain/fig-05.svg)

五类成熟工业体系的关键设计取舍如下：

- **Google Cloud Spanner（多区域 Witness 副本标杆）**：官方原生提供只投票不存完整数据的 Witness 副本（如两读写区各 2 副本加第三独立区 1 Witness 构成 5 节点 Paxos 组）[[12]](https://cloud.google.com/spanner/docs/replication)。单数据区整区失联时剩余 3 节点仍满足多数派、自动选主且保持 $`\text{RPO} = 0`$；旧 Leader 借 TrueTime 硬件有界误差保证租约物理过期停写，算法演进参见 [DIST-08｜松弛法定人数与存算分离：Flexible Paxos、Shared Log 与云原生共识](https://zyaochen.github.io/distributed-algorithms/08-flexible-quorum-shared-log/)。
- **Amazon Route 53 ARC（独立五集群路由控制面）**：为避免切流控制面与故障业务区同归于尽，Route 53 ARC 用 5 个地理隔离集群运行分布式 Raft 控制面管理各区路由开关，并通过内置 Safety Rule 断言禁止误关最后一个活跃区或破坏排他约束[[17]](https://docs.aws.amazon.com/r53recovery/latest/dg/what-is-route53-recovery.html)。须注意 ARC 仅治理入口路由，底层存储仍需独立任期栅栏。
- **Amazon Aurora Global Database（克制的半自动边界）**：Aurora 在主辅区之间行异步存储复制，官方刻意不提供无人工确认的非计划全自动切主[[6]](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-global-database-disaster-recovery.html)。计划内演练走 Managed Planned Failover（先停写追平日志确保 $`\text{RPO} = 0`$ 再翻转）；意外灾难走显式触发的 Unplanned Failover。若强行在外围挂载无仲裁自动切主脚本，立刻退化为 `RegionFailoverBuggy.cfg`。
- **Patroni + 跨三站点 DCS（PostgreSQL 自动防脑裂范式）**：Patroni 依托跨三故障域部署的 etcd / Consul / ZooKeeper 维护带 TTL 的 Leader Key 与单调递增的 PostgreSQL Timeline[[18]](https://patroni.readthedocs.io/en/latest/ha_multi_dc.html)。主库失联 DCS 时先尝试降级只读，若因操作系统卡死未按时喂狗，Linux 内核 Watchdog 会在 DCS 租约过期前硬重启机器落实 `SelfFence`。生产事故几乎全部源于把 DCS 全部署在主区或禁用了 Watchdog。
- **Pacemaker + Corosync QDevice + STONITH（带外硬隔离范式）**：Pacemaker 将 STONITH 设为硬红线——仲裁层若未从带外管理网（IPMI / Redfish / 智能 PDU / 光纤交换机端口屏蔽）收到旧主已物理隔离的回执，宁可停服也绝不放行备节点接管[[4]](https://clusterlabs.org/pacemaker/doc/2.1/Pacemaker_Explained/html/fencing.html)，双机拓扑则借第三站点 QDevice 打破偶票僵局。

### 4.3 跨区域自动切主架构选型决策树与四类工程模式

结合故障域数量、硬隔离能力与 RTO 预算，架构选型可沿以下决策树收敛到四类明确模式：

![跨区域自动切主架构选型决策树：何时启用全自动 Witness 切换，何时退守人工确认](assets/03-region-failover-split-brain/fig-06.svg)

1. **全自动 Witness 任期切主（对应 `RegionFailoverFixed.cfg`）**：适用于核心账务、身份与全局元数据控制面，必须同时满足三条件——完全解耦的第三站点高可用 Witness、经实测验证满足 $`T_{\text{fence\_max}} + \epsilon_{\text{clock}} < T_{\text{wit\_lease}}`$ 的旧主硬隔离，以及单调 `witnessEpoch` 透传至提交点。
2. **数据面栅栏 + 半自动切换**：当托管存储无法接入 Watchdog 或带外断电时，把隔离点下沉至唯一写入网关或支持条件写的共享数据面，由 Witness 新任期第一时间抬高数据面 `maxEpoch`，从外部封堵僵尸主区写入。
3. **人工多源核验后单向切换**：仅有两座机房且无独立第三站点 Witness 时，受制于 $`N = 2`$ 多数派死结，关闭全自动切主是唯一安全选择。自动化负责多维拨测告警、预热备区与汇聚公网拨测/骨干 BGP/云商面板/带外心跳四路证据，由值班指挥官双签确认后再单向执行切换，用几分钟人工研判换取彻底杜绝 24 小时脑裂修复[[5]](https://github.blog/news-insights/company-news/oct21-post-incident-analysis/)。
4. **反模式：双区无仲裁盲目自动切主（对应 `RegionFailoverBuggy.cfg`）**：无论是否挂了名义上的 Witness，凡存在直连心跳超时即可绕过仲裁本地升主的路径，均应在架构评审阶段直接否决。

### 4.4 防止「规约证明单主、线上照样脑裂」的四条生产保护机制

- **把三元守卫与超时不等式写进启动期强校验**：切换控制器启动时强制校验 Witness 多数派配置、禁止任何 `allow_failover_without_witness` 降级开关，并自动核验 $`T_{\text{fence\_max}} + \epsilon_{\text{clock\_skew}} < T_{\text{witness\_ttl}}`$，参数不合规直接拒绝启动。
- **在季度混沌演练中必测「纯专线分区（双区连 Witness 均通）」反例**：把第 3.2 节的 5 步反例固化为负面验收用例——通过防火墙仅阻断 `us_east` 与 `us_west` 间的跨区专线、保持两区到 Witness 及公网入口畅通并持续超 3 倍心跳超时。验收红线是备区 100% 维持 `Standby` 不乱切、原主区写入 100% 成功。
- **单独实测 `SelfFence` 停写耗时与网络恢复降级回流完整链路**：切断主区到 Witness 出口同时持续压测旧主，精确度量旧主最后一笔写入被拒时刻是否严格早于新主拿到 `Epoch 2` 开放写入的时刻，再恢复旧主网络确认其自动以 `Standby` 回流而非复辟；把此类 TLC 反例固化为持续集成确定性仿真回归的方法将在 [VER-16](./16-from-spec-to-dst-ci.md) 中系统展开。
- **定期审计 Witness 隐蔽共因并在架构评审中前置白板拷问**：按季度核查 Witness 的物理光缆、BGP ASN、DNS 与云控制面是否穿过双业务区故障域；多区域容灾架构评审中的 60 分钟交互式推演可配合演练 [DRILL-01｜多活切流、单元化路由与灰故障五题推演](https://zyaochen.github.io/sre-review-drills/01-multi-region-cell-failover/)。下一篇 [VER-04](./04-dual-write-online-migration.md) 将把形式化状态机转向数据面变更的另一大高危战场——在线双写迁移与历史回填，解剖 TLC 如何在 5 步内捕获静默历史数据覆盖漏洞。

---

## 参考文献

[1] Seth Gilbert & Nancy Lynch (SIGACT News 2002), Brewer's Conjecture and the Feasibility of Consistent, Available, Partition-Tolerant Web Services [https://users.ece.cmu.edu/~adrian/731-sp04/readings/GL-cap.pdf](https://users.ece.cmu.edu/~adrian/731-sp04/readings/GL-cap.pdf)

[2] Michael J. Fischer, Nancy A. Lynch & Michael S. Paterson (JACM 1985), Impossibility of Distributed Consensus with One Faulty Process [https://groups.csail.mit.edu/tds/papers/Lynch/jacm85.pdf](https://groups.csail.mit.edu/tds/papers/Lynch/jacm85.pdf)

[3] Marc Brooker (AWS Builders' Library), Leader election in distributed systems [https://aws.amazon.com/builders-library/leader-election-in-distributed-systems/](https://aws.amazon.com/builders-library/leader-election-in-distributed-systems/)

[4] ClusterLabs Pacemaker 2.1 Documentation, Fencing (STONITH) [https://clusterlabs.org/pacemaker/doc/2.1/Pacemaker_Explained/html/fencing.html](https://clusterlabs.org/pacemaker/doc/2.1/Pacemaker_Explained/html/fencing.html)

[5] GitHub Engineering (2018), October 21 post-incident analysis [https://github.blog/news-insights/company-news/oct21-post-incident-analysis/](https://github.blog/news-insights/company-news/oct21-post-incident-analysis/)

[6] Amazon Web Services Documentation, Disaster recovery with Amazon Aurora Global Databases [https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-global-database-disaster-recovery.html](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-global-database-disaster-recovery.html)

[7] Leslie Lamport (2002), Specifying Systems: The TLA+ Language and Tools for Hardware and Software Engineers [https://lamport.azurewebsites.net/tla/book.html](https://lamport.azurewebsites.net/tla/book.html)

[8] Leslie Lamport & Yuan Yu, TLA+ Tools (The TLC Model Checker) [https://lamport.azurewebsites.net/tla/tools.html](https://lamport.azurewebsites.net/tla/tools.html)

[9] David Yanacek (AWS Builders' Library), Implementing health checks [https://aws.amazon.com/builders-library/implementing-health-checks/](https://aws.amazon.com/builders-library/implementing-health-checks/)

[10] Leslie Lamport (2001), Paxos Made Simple [https://lamport.azurewebsites.net/pubs/paxos-simple.pdf](https://lamport.azurewebsites.net/pubs/paxos-simple.pdf)

[11] Heidi Howard, Dahlia Malkhi & Alexander Spiegelman (OPODIS 2016), Flexible Paxos: Quorum Intersection Revisited [https://arxiv.org/abs/1608.06696](https://arxiv.org/abs/1608.06696)

[12] Google Cloud Documentation, Spanner Replication and Witness Replicas [https://cloud.google.com/spanner/docs/replication](https://cloud.google.com/spanner/docs/replication)

[13] Chris Newcombe, Tim Rath, Fan Zhang, Bogdan Munteanu, Marc Brooker & Michael Deardeuff (CACM 2015), How Amazon Web Services Uses Formal Methods [https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)

[14] Diego Ongaro & John Ousterhout (USENIX ATC 2014), In Search of an Understandable Consensus Algorithm [https://raft.github.io/raft.pdf](https://raft.github.io/raft.pdf)

[15] Google SRE Book, Managing Critical State: Distributed Consensus for Reliability [https://sre.google/sre-book/managing-critical-state/](https://sre.google/sre-book/managing-critical-state/)

[16] Becky Weiss & Mike Furr (AWS Builders' Library), Static stability using Availability Zones [https://aws.amazon.com/builders-library/static-stability-using-availability-zones/](https://aws.amazon.com/builders-library/static-stability-using-availability-zones/)

[17] Amazon Web Services Documentation, What is Amazon Route 53 Application Recovery Controller (ARC)? [https://docs.aws.amazon.com/r53recovery/latest/dg/what-is-route53-recovery.html](https://docs.aws.amazon.com/r53recovery/latest/dg/what-is-route53-recovery.html)

[18] Patroni Documentation, Multi-DC High Availability and DCS Watchdog Fencing [https://patroni.readthedocs.io/en/latest/ha_multi_dc.html](https://patroni.readthedocs.io/en/latest/ha_multi_dc.html)

---

上一篇：[VER-02](./02-lease-gc-fencing-tokens.md) · [目录](./README.md) · 下一篇：[VER-04](./04-dual-write-online-migration.md)
