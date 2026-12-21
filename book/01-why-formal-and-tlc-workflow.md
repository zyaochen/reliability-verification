# VER-01｜形式化状态机｜为什么单测拦不住切换缺陷：不变量与 TLC 双配置工作流

> 几乎每一套高可用主备系统在上线前都跑通了上百条单元测试与集成回归，却依然会在一次持续几秒的心跳抖动里演变成双主脑裂：单元测试验证的永远是作者大脑里已经想到的确定性路径，而生产故障躲在多个节点异步交错的缝隙之中。把主备切换协议抽象为可执行的 TLA+ 状态机后，TLC 模型检验器无需依赖真实网络与概率运气，在关闭仲裁守卫的 Buggy 配置下仅生成 39 个状态（20 个唯一状态）便能确定性打印出 5 步最短双主反例，并在开启协调器任期租约的 Fixed 配置下穷举 1435 个生成状态（404 个唯一状态、深度 16）给出零违背的机器证明。

## 核心结论

- **心跳超时只能产出故障怀疑，永远无法在异步网络中证明旧主已死**：Fischer、Lynch 与 Paterson 在 1985 年严格证明了异步网络下无法将慢节点与崩溃节点绝对区分[[1]](https://groups.csail.mit.edu/tds/papers/Lynch/jacm85.pdf)。只要备节点仅凭本地心跳超时就地升主，一次短暂的跨机房抖动、内核调度卡顿或垃圾回收停顿就足以让原主与新主同时对外承接写流量。
- **传统测试属于概率采样，在多步并发交错面前存在结构性盲区**：单元测试只覆盖孤立函数逻辑，压测与随机混沌受限于局域网低延迟与采样稀疏度，极难稳定构造「心跳受阻而旧主仍健康服务 → 备机判定超时 → 备机发起切换 → 绕过租约直接升主」的精确并发序列；AWS 在总结十年形式化工程实践时明确指出，大量隐蔽的高危并发缺陷只有靠模型检验才能在写代码前稳定暴露[[2]](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)。
- **TLA+ 双配置对照把「安全口号」变成可复现的受控实验**：对 `labs/tla/SimpleFailover.tla` 运行 `SimpleFailoverBuggy.cfg`（`UseQuorumEpoch = FALSE`，`MaxEpoch = 2`），TLC 仅生成 39 个状态、遍历 20 个唯一状态即在深度 5 捕获 `SingleLeaderSafety` 违背（TLC 退出码 12），打印出 `Init -> HeartbeatStall -> DetectTimeout("n2") -> StartFailover("n2") -> PromoteLeader("n2")` 的 5 步最短反例。
- **开启协调器单调任期租约后，全状态空间穷举零违背并可由归纳法推广到无界规模**：切换至 `SimpleFailoverFixed.cfg`（`UseQuorumEpoch = TRUE`），强制要求候选节点在旧主租约收回后先向协调器领取最新任期 `coordEpoch` 再升主，TLC 穷举全部 1435 个生成状态、404 个唯一状态（搜索深度 16），`TypeOK` 与 `SingleLeaderSafety` 全程 0 违背（退出码 0），且可通过强化归纳不变量推广到任意节点数与无界任期。
- **模型检验证明的是模型内的安全边界，不是生产零故障免死金牌**：`SimpleFailover.tla` 将「租约到期」与「旧主停服」合并为同一原子动作，刻意留出了「旧主失联但进程未死、苏醒后发出僵尸写」与「跨地域分区失联」两道边界——本书随后在 [VER-02](./02-lease-gc-fencing-tokens.md) 用存储端单调 Fencing Token、在 [VER-03](./03-region-failover-split-brain.md) 用外部仲裁 Witness 逐一闭合这些真实世界的逃逸缝隙。

### 本章验证档案卡

| 维度 | 本章实跑证据与工程口径 |
|---|---|
| 验证方法 | 显式状态模型检验（TLA+ / TLC 广度优先全状态空间搜索）[[3]](https://lamport.azurewebsites.net/tla/book.html)[[4]](https://lamport.azurewebsites.net/tla/tools.html) |
| 可执行规约与配置 | `labs/tla/SimpleFailover.tla`、`labs/tla/SimpleFailoverBuggy.cfg`、`labs/tla/SimpleFailoverFixed.cfg` |
| 复现命令（Buggy） | `python3 labs/tla/run_tlc.py --spec SimpleFailover.tla --config SimpleFailoverBuggy.cfg` |
| 复现命令（Fixed） | `python3 labs/tla/run_tlc.py --spec SimpleFailover.tla --config SimpleFailoverFixed.cfg` |
| Buggy 实跑结果 | 违背 `SingleLeaderSafety`（TLC `returncode=12`）；`states_generated=39`，`distinct_states=20`，`depth=5`，最短反例 5 步 |
| Fixed 实跑结果 | 全部通过 PASS（`returncode=0`）；`states_generated=1435`，`distinct_states=404`，`depth=16`，0 违背 |
| 核心安全不变量 | `TypeOK`（9 个状态变量值域约束）与 `SingleLeaderSafety`（$`|\{n \in \text{Nodes} : \text{serving}[n]\}| \le 1`$） |
| 适用工程边界 | 适用于主备数据库切换、有状态控制器选主、独占任务调度等并发状态机；若故障主因是排队尾延迟与反馈振荡，须转入离散事件仿真（[VER-08](./08-des-engine-tail-latency.md) 至 [VER-13](./13-circuit-breaker-adaptive-limit.md)）；旧主停顿引发的僵尸写需叠加 [VER-02](./02-lease-gc-fencing-tokens.md) 的存储端栅栏 |

---

## 第 1 章 · 问题背景与传统测试的盲区

高可用架构评审会上常见这样一套看似无懈可击的主备方案：一主两备三台节点，每秒一次心跳探活，连续 3 秒失联即自动切主，目标 RTO 压到 10 秒以内。顺着白板上的正常故障路径推演——主节点 `n1` 断电、备节点 `n2` 等待超时后接管写入——代码量不大，单元测试覆盖率轻松超过 90%。

真正上线数月后，事故往往发生在并无硬件损坏的深夜。没有宿主机断电，也没有磁盘报错，只是交换机经历了一次 4 秒的微突发拥塞，或原主进程进入了一次偏长的内存回收停顿。几秒后链路恢复正常，监控面板上却同时出现两个 `role = Leader` 的节点对外提交写入，原本用来压低 RTO 的自动切主反手撕裂了数据一致性。

### 1.1 主备切换的根本悖论：为什么心跳超时永远无法证明旧主已死

通用数据中心里的服务器没有共享内存，也没有全局精确同步的物理时钟。备节点 `n2` 判断主节点 `n1` 是否存活的唯一依据，是等待心跳回包。一旦超过阈值 $`T_{\text{timeout}}`$ 未见心跳，客观物理世界至少存在四种彼此不可区分的状态：

1. **原主真实崩溃或断电**：`n1` 已彻底停止写盘，由 `n2` 接管是恢复服务活性的唯一选择。
2. **心跳通路短暂拥塞或单向丢包**：交换机队列积压或跨区链路抖动挡住了心跳包，但客户端经长连接发往 `n1` 的写请求仍在正常落盘。
3. **原主遭遇运行时或内核停顿**：JVM Stop-the-World 垃圾回收、Linux 内存直接回收（Direct Reclaim）或宿主机 CPU 饥饿冻结了 `n1` 的心跳线程，进程未退出，苏醒后会继续处理排队写请求[[5]](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)。
4. **备节点自身调度抖动**：心跳已抵达 `n2` 网卡缓冲，但 `n2` 的探活协程被阻塞，醒来后本地时钟已越过超时红线。

Fischer、Lynch 与 Paterson 在 1985 年的 FLP 不可能定理中从数学上证明：在完全异步网络下，即便只允许至多一个节点崩溃，也不存在确定性协议能在有限步内同时兼顾永不出错与必然达成一致[[1]](https://groups.csail.mit.edu/tds/papers/Lynch/jacm85.pdf)，完整故障模型边界可参阅 [DIST-03｜不可能三角与现实边界：FLP、CAP、PACELC 与故障模型](https://zyaochen.github.io/distributed-algorithms/03-flp-cap-pacelc/)。

这一理论边界在生产中屡次兑现。2018 年 10 月 21 日，GitHub 美国东海岸网络枢纽与主数据中心之间的光链路仅发生 43 秒的短暂中断，便触发数据库编排系统自动将美西备库升主，而分区中的美东旧主仍持续接收写入，酿成 MySQL 双主数据分叉与长达 24 小时 11 分钟的恢复攻坚[[6]](https://github.blog/news-insights/company-news/oct21-post-incident-analysis/)，逐分钟级联解剖见 [PM-11｜GitHub 2018 43 秒闪断：美东光链路中断如何演变为 24 小时 MySQL 脑裂](https://zyaochen.github.io/outage-anatomy/11-github-2018-split-brain/)。心跳超时给出的永远只是「怀疑」（Suspicion），把怀疑直接当成「旧主已停服」来本地升主，脑裂只是时间问题。

### 1.2 安全性与活性的硬切分：为什么工程师总在「快切」与「防脑裂」间踩空

评审会上业务方常要求把心跳超时压到 3 秒以保 RTO，存储 SRE 则坚持拉长到 60 秒以防误切。双方表面在争参数，实质上混淆了 Lamport 在 1977 年划定的两条并发底线[[7]](https://lamport.azurewebsites.net/pubs/proving.pdf)：

- **安全性（Safety）**：「坏事永远不会发生」——任意离散瞬间，全集群至多只有一个节点对外承接主写流量。安全性存在有限长度反例，一旦某一步同时出现双主，后续补救也无法抹平已发生的并发写撕裂。
- **活性（Liveness）**：「好事最终一定会发生」——当旧主真实崩溃且网络恢复稳定后，集群最终能选出新主恢复写入。

把原本只决定活性快慢的超时阈值当成安全性防线，会立刻撞上大数定律。若单次心跳延迟突破 $`T_{\text{timeout}}`$ 的极小概率为 $`p`$，集群有 $`M`$ 台备机每天执行 $`K`$ 次探活，则在 $`D`$ 天内至少误判一次的概率为：

$$
P_{\text{false-positive}} = 1 - (1 - p)^{M \cdot K \cdot D}
$$

即便 $`p = 10^{-7}`$，在每秒探活一次（$`K = 86400`$）、两台备机（$`M = 2`$）的集群上运行 30 天（$`D = 30`$），累计 $`5.184 \times 10^6`$ 次检测中撞上至少一次误判的概率仍高达 $`40.5\%`$。调大超时只能拖慢事故到来的日期，却换不来零脑裂；真正稳固的架构必须将安全与活性解耦——心跳超时只负责触发切换申请，而唯一主写资格必须由多数派仲裁与单调任期硬性锁死[[8]](https://lamport.azurewebsites.net/pubs/paxos-simple.pdf)[[9]](https://raft.github.io/raft.pdf)[[10]](https://aws.amazon.com/builders-library/leader-election-in-distributed-systems/)，副本与故障域框架可回链 [SRE-14｜数据面高可用：数据库、缓存、KV 的副本、一致性与故障域](https://zyaochen.github.io/sre-runbook/14-data-plane-ha/)。

### 1.3 单元测试、集成压测与随机混沌为什么拦不住 5 步并发交错

从单元测试到随机混沌，传统手段本质上都是「示例采样」，在并发状态空间面前存在三道盲区：

1. **单元测试只检验作者想到的确定路径**：Google SRE 著作指出，单测擅长验证孤立组件在受控输入下的局部约定[[11]](https://sre.google/sre-book/testing-reliability/)。写切主单测时，研发通常会覆盖「心跳正常」与「Mock 旧主宕机后备机升主」两条用例，却下意识把「收不到心跳」和「旧主停服」绑在同一 Mock 里，恰好漏掉「心跳超时但 `serving["n1"]` 仍为 `TRUE`」的致命组合。
2. **预发与压测环境过于干净**：测试集群常跑在同区低负载局域网内，亚毫秒 RTT 与充裕堆内存几乎不会自发制造单向丢包或超长停顿；即便人工 `kill -9` 旧主，测的也是真宕机而非假死抖动。
3. **随机混沌面临组合爆炸与复现难题**：仅 3 台节点各自推进 4 步异步动作，合法交错总数就达到：

$$
N_{\text{interleave}} = \frac{(3k)!}{(k!)^3} = \frac{12!}{(4!)^3} = 34650
$$

加入多轮任期与网络闪断后路径数呈指数膨胀。包括 Jepsen 在内的真实黑盒故障注入[[12]](https://jepsen.io/analyses)必须消耗真实墙钟等待超时，每分钟仅能采样寥寥数条轨迹，即便撞出异常也往往夹杂大量重试噪音，实验假说与效度边界详见 [PLT-17｜混沌工程实验设计与安全保护](https://zyaochen.github.io/sre-platform/17-chaos-engineering-game-days/)。

![从单元测试到 TLA+ 双配置模型检验：高可用切换验证的三代演进](assets/01-why-formal-and-tlc-workflow/fig-01.svg)

Chris Newcombe 等人在 2015 年 CACM 论文中披露，AWS 自 2011 年起在 S3、DynamoDB 与 EBS 等核心系统设计期引入 TLA+，其中针对 DynamoDB 复制协议在 10 台 `cc1.4xlarge` EC2 实例上并行运行 TLC 时，成功抓出了需要 35 个精确并发步骤才会触发的数据丢失 Bug——这类缺陷均已通过资深工程师人工评审，在传统压测与混沌中几乎无法稳定复现[[2]](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)。形式化验证与单元测试、混沌工程各司其职，核心价值在于把高可用验证重心前移：写第一行生产代码之前，先用不到 200 行数学状态机穷举全部并发交错，让机器替人类找出最隐蔽的反例。

---

## 第 2 章 · 数学建模与形式化规约：TLA+ 状态机与双配置工作流

本书采用的 TLA+ 与 TLC 模型检验工作流不同于繁重的手工定理证明：它面向一线工程师与 SRE，把分布式协议写成极简的集合论可执行伪代码，再交给显式状态搜索器穷举全图[[3]](https://lamport.azurewebsites.net/tla/book.html)[[13]](https://lamport.azurewebsites.net/tla/tla.html)。在 TLA+ 视野里，任意系统都被压缩为状态变量集合 `vars`、初始谓词 `Init` 与下一步转移关系 `Next`，其全部合法执行历史写为：

$$
\text{Spec} \triangleq \text{Init} \land \Box[\text{Next}]_{\text{vars}}
$$

其中 $`\Box`$ 表示「总是成立」，$`[\text{Next}]_{\text{vars}}`$ 允许单步转移或保持变量不变（Stuttering Step）。安全不变量验证由此退化为一个纯粹的图搜索问题：从 `Init` 出发沿 `Next` 展开所有可达状态，检查是否存在令安全不变量为 `FALSE` 的节点。

### 2.1 最小忠实模型（Minimal Faithful Model）：砍掉什么，保留什么

写好一份数秒可跑完又能击中架构命门的规约，关键在于坚持「最小忠实模型」原则：果断砍掉 TCP 报文格式、JSON 字段、毫秒级墙钟与业务 SQL 载荷，只保留足以决定单主互斥生死的 9 个离散变量与 2 个外部常量。对照 `labs/tla/SimpleFailover.tla`（全文 151 行）的声明与初始状态（L11–L55）：

```tla
EXTENDS Naturals, FiniteSets

CONSTANTS
    MaxEpoch,           \* Maximum coordinator epoch modeled
    UseQuorumEpoch      \* Guard: require coordinator epoch lease before promotion

Nodes == {"n1", "n2", "n3"}

VARIABLES
    role,               \* [Nodes -> {"Leader", "Standby"}]
    serving,            \* [Nodes -> BOOLEAN] (actively accepting primary writes)
    epoch,              \* [Nodes -> 1..MaxEpoch]
    hbDelayed,          \* BOOLEAN (heartbeat path temporarily stalled)
    suspected,          \* SUBSET Nodes (standbys observing heartbeat timeout)
    candidate,          \* SUBSET Nodes (standbys attempting promotion)
    coordEpoch,         \* 1..MaxEpoch (monotonic epoch issued by coordinator)
    leaseOwner,         \* Nodes \cup {"none"}
    leaseActive         \* BOOLEAN (whether current coordinator lease is live)

Init ==
    /\ role = [n \in Nodes |-> IF n = "n1" THEN "Leader" ELSE "Standby"]
    /\ serving = [n \in Nodes |-> n = "n1"]
    /\ epoch = [n \in Nodes |-> 1]
    /\ hbDelayed = FALSE
    /\ suspected = {}
    /\ candidate = {}
    /\ coordEpoch = 1
    /\ leaseOwner = "n1"
    /\ leaseActive = TRUE
```

9 个状态变量的域约束与工程映射如下：

| 状态变量 | 所属角色 | 类型域（`TypeOK`） | 初始值（`Init`） | 工程语义映射 |
|---|---|---|---|---|
| `role` | 集群节点 | `[Nodes -> {"Leader", "Standby"}]` | `n1` 为 `"Leader"`，余为 `"Standby"` | 节点进程内自认的主备角色标签 |
| `serving` | 集群节点 | `[Nodes -> BOOLEAN]` | 仅 `n1` 为 `TRUE` | 是否打开主写流量开关（脑裂的核心观测面） |
| `epoch` | 集群节点 | `[Nodes -> 1..MaxEpoch]` | 全 1 | 节点本地持有的任期号（如 Raft Term / Leader Epoch） |
| `hbDelayed` | 探活通路 | `BOOLEAN` | `FALSE` | 心跳链路是否处于抖动、丢包或原主停顿延迟态 |
| `suspected` | 备节点集 | `SUBSET Nodes` | `{}` | 观测到心跳超时、怀疑旧主失联的备节点集合 |
| `candidate` | 备节点集 | `SUBSET Nodes` | `{}` | 已正式进入切换候选态、准备升主的备节点集合 |
| `coordEpoch` | 协调器 | `1..MaxEpoch` | 1 | 协调器持久维护的全局单调递增任期号 |
| `leaseOwner` | 协调器 | `Nodes \cup {"none"}` | `"n1"` | 协调器当前承认的唯一租约持有者 |
| `leaseActive` | 协调器 | `BOOLEAN` | `TRUE` | 当前协调器租约是否仍处于激活状态 |

规约刻意把 `serving` 与 `role` 分开，因为线上真正撕裂数据的是多个节点同时对外开放写入；同时用布尔开关 `hbDelayed` 替代连续物理时钟，既避免状态爆炸，又等价覆盖了任意超时抖动的最坏情形。

### 2.2 8 个原子动作与 `UseQuorumEpoch` 守卫分水岭

`SimpleFailover.tla` 通过 8 个原子动作刻画集群完整生命周期。第一组 4 个动作负责心跳抖动与故障怀疑（L58–L85）：

```tla
HeartbeatStall ==
    /\ ~hbDelayed
    /\ \E n \in Nodes : serving[n]
    /\ hbDelayed' = TRUE
    /\ UNCHANGED <<role, serving, epoch, suspected, candidate, coordEpoch, leaseOwner, leaseActive>>

HeartbeatRecover ==
    /\ hbDelayed
    /\ hbDelayed' = FALSE
    /\ suspected' = {}
    /\ UNCHANGED <<role, serving, epoch, candidate, coordEpoch, leaseOwner, leaseActive>>

DetectTimeout(n) ==
    /\ hbDelayed /\ role[n] = "Standby" /\ n \notin suspected
    /\ suspected' = suspected \cup {n}
    /\ UNCHANGED <<role, serving, epoch, hbDelayed, candidate, coordEpoch, leaseOwner, leaseActive>>

StartFailover(n) ==
    /\ n \in suspected /\ role[n] = "Standby" /\ n \notin candidate
    /\ candidate' = candidate \cup {n}
    /\ UNCHANGED <<role, serving, epoch, hbDelayed, suspected, coordEpoch, leaseOwner, leaseActive>>
```

这里有两处精准还原现场的细节：`HeartbeatStall` 保持 `serving` 与租约全部 `UNCHANGED`，刻画了「心跳受阻但原主仍健康服务」；`HeartbeatRecover` 只清空 `suspected` 而不撤回已进入 `candidate` 的节点，对应真实切换协程一旦越过触发点就不会因后续心跳恢复而自动中止的竞态。

第二组 3 个动作刻画协调器租约回收、递增任期颁发与主动退位（L88–L107，L125–L132）：

```tla
LeaseExpire ==
    /\ leaseActive /\ leaseOwner \in Nodes
    /\ leaseActive' = FALSE
    /\ serving' = [serving EXCEPT ![leaseOwner] = FALSE]
    /\ role' = [role EXCEPT ![leaseOwner] = "Standby"]
    /\ leaseOwner' = "none"
    /\ UNCHANGED <<epoch, hbDelayed, suspected, candidate, coordEpoch>>

GrantEpochLease(n) ==
    /\ ~leaseActive /\ leaseOwner = "none" /\ n \in candidate /\ coordEpoch < MaxEpoch
    /\ coordEpoch' = coordEpoch + 1
    /\ leaseOwner' = n
    /\ leaseActive' = TRUE
    /\ epoch' = [epoch EXCEPT ![n] = coordEpoch + 1]
    /\ UNCHANGED <<role, serving, hbDelayed, suspected, candidate>>

VoluntaryStepDown(n) ==
    /\ role[n] = "Leader" /\ serving[n]
    /\ role' = [role EXCEPT ![n] = "Standby"]
    /\ serving' = [serving EXCEPT ![n] = FALSE]
    /\ leaseActive' = IF leaseOwner = n THEN FALSE ELSE leaseActive
    /\ leaseOwner' = IF leaseOwner = n THEN "none" ELSE leaseOwner
    /\ UNCHANGED <<epoch, hbDelayed, suspected, candidate, coordEpoch>>
```

最后是区分 Buggy 与 Fixed 的核心分水岭——第 7 个动作 `PromoteLeader(n)` 与顶层转移关系 `Next`（L111–L145）：

```tla
PromoteLeader(n) ==
    /\ n \in candidate /\ role[n] = "Standby"
    /\ (UseQuorumEpoch =>
            /\ leaseActive
            /\ leaseOwner = n
            /\ epoch[n] = coordEpoch)
    /\ role' = [role EXCEPT ![n] = "Leader"]
    /\ serving' = [serving EXCEPT ![n] = TRUE]
    /\ candidate' = candidate \ {n}
    /\ suspected' = suspected \ {n}
    /\ UNCHANGED <<epoch, hbDelayed, coordEpoch, leaseOwner, leaseActive>>

Next ==
    \/ HeartbeatStall \/ HeartbeatRecover \/ LeaseExpire
    \/ \E n \in Nodes :
        \/ DetectTimeout(n) \/ StartFailover(n)
        \/ GrantEpochLease(n) \/ PromoteLeader(n) \/ VoluntaryStepDown(n)

Spec == Init /\ [][Next]_vars
```

蕴含式 `UseQuorumEpoch => (leaseActive /\ leaseOwner = n /\ epoch[n] = coordEpoch)` 是整份规约的开关：当 `UseQuorumEpoch = FALSE` 时蕴含式恒真，候选节点可直接绕过协调器本地升主（等价于无仲裁 VIP 漂移或单向探活切主脚本）；翻转为 `TRUE` 后，候选节点必须持有协调器在最新 `coordEpoch` 下的有效排他租约才能打开 `serving[n]`。

![SimpleFailover.tla 联合状态机：8 个原子动作与 UseQuorumEpoch 守卫门](assets/01-why-formal-and-tlc-workflow/fig-02.svg)

如上图所示，红色虚线是无校验机制时的非法捷径，允许备机与未退位原主同时踏入 `Leader` 态；绿色实线则强迫切主路径先经 `LeaseFree` 清空旧主，再经 `EpochLease` 递增任期，把新旧主交替严格串行化。

### 2.3 安全不变量 `SingleLeaderSafety` 与双配置对照设计（Buggy vs Fixed）

`SimpleFailover.tla` 定义了 `TypeOK`（校验 9 个变量严格落在表内有限值域）与业务核心不变量 `SingleLeaderSafety`（L148–L149）：

```tla
SingleLeaderSafety ==
    Cardinality({n \in Nodes : serving[n]}) <= 1
```

这里写 `<= 1` 而非 `= 1`，是因为合法切换必然包含旧主停服与新主晋升之间的短暂空窗（基数为 0），体现「宁可短暂不可写、绝不允许双主写」的 CP 底线，与 Raft Election Safety 同源[[9]](https://raft.github.io/raft.pdf)。

在工程实践里，单跑一次 PASS 暗藏三种「假绿」（Vacuous Truth）陷阱：动作前置条件过紧导致死锁在 `Init`、不变量错写成恒真式、或故障动作过温和根本测不到保护机制。为此，全书 9 套 TLA+ 规约统一执行 TLC 双配置对照工作流（Dual-Config Workflow），用两份仅差一个布尔常量的 `.cfg` 构成受控对照实验：

```cfg
\* labs/tla/SimpleFailoverBuggy.cfg（Fixed.cfg 仅将 UseQuorumEpoch 改为 TRUE）
SPECIFICATION Spec

CONSTANTS
    MaxEpoch = 2
    UseQuorumEpoch = FALSE

INVARIANTS
    TypeOK
    SingleLeaderSafety

CHECK_DEADLOCK FALSE
```

- **Buggy 配置作缺陷排查试金石**：关闭守卫后必须红灯违背 `SingleLeaderSafety`（而非 `TypeOK`），且吐出 4–10 步清晰反例，证明故障动作与不变量均真正生效。
- **Fixed 配置作修复证明机**：同一规约与规模下开启守卫，TLC 必须全图 0 违背通过，且唯一状态数明显扩张，证明系统并未被守卫锁死在原点。

参数层面，`MaxEpoch = 2` 已完整覆盖「原主任期 1 → 退位收租 → 新主获任期 2 升主 → 再次抖动或优雅退位」的切主完整链路；`CHECK_DEADLOCK FALSE` 则是因为 `coordEpoch < MaxEpoch` 的有界截断会在任期用尽且主节点退位后产生预期终态，而非真实协议死锁。

---

## 第 3 章 · 机器实跑证据：5 步反例 Trace 解剖与 404 唯一状态穷举证明

把设计争论从白板推进到机器证据的临门一脚，是让 TLC 真正跑起来。本书仓库在 `labs/tla/run_tlc.py` 中提供了一个纯 Python 标准库驱动器，自动发现本机 OpenJDK 并校验缓存官方 `tla2tools.jar v1.8.0`[[14]](https://github.com/tlaplus/tlaplus/releases)，在隔离的临时元数据目录中确定性调用 TLC，并将生成的全量统计与最短反例状态轨迹解析为结构化结果。

### 3.1 两条可复现命令与真实 TLC 实跑输出

在仓库根目录执行以下两条命令，分别检验 `SimpleFailoverBuggy.cfg` 与 `SimpleFailoverFixed.cfg`（若希望一键跑完全书全部 9 套规约的 18 个配置，也可直接运行 `python3 labs/tla/run_tlc.py --verify`）：

```bash
python3 labs/tla/run_tlc.py --spec SimpleFailover.tla --config SimpleFailoverBuggy.cfg
python3 labs/tla/run_tlc.py --spec SimpleFailover.tla --config SimpleFailoverFixed.cfg
```

以下是在本机 `tla2tools.jar v1.8.0` 上实跑得到的真实终端输出（全部状态计数、深度、不变量名与 5 步动作序列可经 `python3 labs/tla/run_tlc.py --verify` 复现；墙钟耗时随 JVM 冷热启动略有浮动，状态数与反例路径完全确定性不变）：

```text
SimpleFailover.tla + SimpleFailoverBuggy.cfg: VIOLATED(SingleLeaderSafety, trace=5 states) | generated=39 distinct=20 depth=5 (2.46s)
  trace: Init -> HeartbeatStall -> DetectTimeout("n2") -> StartFailover("n2") -> PromoteLeader("n2")

SimpleFailover.tla + SimpleFailoverFixed.cfg: PASS | generated=1435 distinct=404 depth=16 (4.53s)
```

将两次实跑的全部量化指标并列对比，双配置工作流的对照效果一目了然：

| 配置名称 | `UseQuorumEpoch` | `MaxEpoch` | 检验结论 | TLC 退出码（`returncode`） | 违背不变量 | 生成状态数（`states_generated`） | 唯一状态数（`distinct_states`） | 搜索深度（`depth`） |
|---|---|---|---|---|---|---|---|---|
| `SimpleFailoverBuggy.cfg` | `FALSE` | 2 | `VIOLATED`（5 步反例） | 12 | `SingleLeaderSafety` | 39 | 20 | 5 |
| `SimpleFailoverFixed.cfg` | `TRUE` | 2 | PASS（全图 0 违背） | 0 | 无 | 1435 | 404 | 16 |

这里有两个极具教学价值的量化细节值得拆解：

第一，注意 `SimpleFailoverBuggy.cfg` 中 TLC 底层返回的退出码为 12（在 TLC 规范里，12 专指「安全不变量违背」，区别于语法错误或死锁；`run_tlc.py` 封装 CLI 则统一在未通过时返回非零退出码 1 以便接入 CI），而且它仅仅生成了 39 个状态、去重得到 20 个唯一状态、走到深度 5 就骤然停机。这是因为 TLC 默认采用广度优先搜索（BFS）逐层探索状态图[[4]](https://lamport.azurewebsites.net/tla/tools.html)：第 1 层是初始状态 `Init`，第 2 层展开所有 1 步可达状态，以此类推，一旦在第 5 层撞见第一个令 `SingleLeaderSafety` 为假的状态，搜索立即终止并回溯父指针吐出全局最短反例路径。

第二，为什么加上了严格校验机制的 `SimpleFailoverFixed.cfg`，其生成状态数（1435）是 Buggy（39）的 36.8 倍，唯一状态数（404）是 Buggy（20）的 20.2 倍，搜索深度也拉长到了 16？这恰恰体现了「证伪只需一例，证真必须穷举」的计算不对称性。在 `UseQuorumEpoch = TRUE` 下，第 5 层没有出现任何违背，TLC 不得不沿着 `HeartbeatStall`、`HeartbeatRecover`、`DetectTimeout`、`StartFailover`、`LeaseExpire`、`VoluntaryStepDown`、`GrantEpochLease`、`PromoteLeader` 八个动作的所有合法组合一路向下深挖，直到把深度 16 内的全部 404 个唯一可达状态及其 1435 条转移边全部检验完毕、待探索队列彻底清空，才签发零违背的 PASS 证明。

### 3.2 5 步最短反例 Trace 逐状态解剖

下面逐行拆解 `SimpleFailoverBuggy.cfg` 吐出的 5 步最短反例 Trace。下表按 TLC 实跑反例记录，完整还原 State 1 至 State 5 每一步的触发动作、规约源码行号区间以及全部 9 个状态变量的实时快照：

| 状态步 | 触发动作与规约源码位置 | `role` (`n1`,`n2`,`n3`) | `serving` (`n1`,`n2`,`n3`) | `epoch` (`n1`,`n2`,`n3`) | `hbDelayed` | `suspected` | `candidate` | `coordEpoch` | `leaseOwner` | `leaseActive` |
|---|---|---|---|---|---|---|---|---|---|---|
| State 1 | `Init`（初始谓词） | `(L, S, S)` | `(T, F, F)` | `(1, 1, 1)` | `FALSE` | `{}` | `{}` | 1 | `"n1"` | `TRUE` |
| State 2 | `HeartbeatStall`（L59–L62） | `(L, S, S)` | `(T, F, F)` | `(1, 1, 1)` | `TRUE` | `{}` | `{}` | 1 | `"n1"` | `TRUE` |
| State 3 | `DetectTimeout("n2")`（L73–L77） | `(L, S, S)` | `(T, F, F)` | `(1, 1, 1)` | `TRUE` | `{"n2"}` | `{}` | 1 | `"n1"` | `TRUE` |
| State 4 | `StartFailover("n2")`（L81–L85） | `(L, S, S)` | `(T, F, F)` | `(1, 1, 1)` | `TRUE` | `{"n2"}` | `{"n2"}` | 1 | `"n1"` | `TRUE` |
| State 5 | `PromoteLeader("n2")`（L112–L122） | `(L, L, S)` | `(T, T, F)` | `(1, 1, 1)` | `TRUE` | `{}` | `{}` | 1 | `"n1"` | `TRUE` |

注：表中 `role` 列用 `L` 简写 `"Leader"`、`S` 简写 `"Standby"`，`serving` 列用 `T` 简写 `TRUE`、`F` 简写 `FALSE`。

把这 5 个离散状态映射到原主 `n1`、协调器 `Coordinator`、备节点 `n2` 与旁观备节点 `n3` 四条泳道上，即可直观看到整场脑裂如何仅用 4 次状态转移便宣告成型：

![TLC 实跑 5 步最短反例：UseQuorumEpoch = FALSE 下心跳抖动触发双主脑裂](assets/01-why-formal-and-tlc-workflow/fig-03.svg)

逐帧放大 State 1 到 State 5 的状态变迁，可以挖出三个在口头评审时极易被忽略的深层结论：

1. **协调器全程纹丝不动，却依然爆发脑裂**：对照表格最右侧三列，从 State 1 到 State 5，`coordEpoch` 始终等于 1，`leaseOwner` 始终等于 `"n1"`，`leaseActive` 始终为 `TRUE`。也就是说，就算你在机房里花重金部署了一套五节点强一致的 etcd 或 ZooKeeper 集群来保存主节点租约，只要备节点的 `PromoteLeader` 代码路径里存在一条绕过协调器校验的本地快速升主分支（例如故障应急脚本、老版本兼容开关，或仅检查本地心跳状态的决策逻辑），强一致协调器就会沦为彻底的摆设。
2. **双主脑裂甚至不需要第二台备机参与竞争**：整个 5 步反例里，`n3` 从头到尾保持 `role["n3"] = "Standby"`、`serving["n3"] = FALSE`，既未观测到超时也未加入候选。脑裂并不是「两台备机同时抢主」才会发生的罕见事故，哪怕只有一台备机 `n2` 触发了单点误判，只要原主 `n1` 尚未退位，集群就已经瞬间进入双主写入的危险区。
3. **心跳立刻恢复也拦不住已经进入 `candidate` 的切换**：在 State 4 之后，即便系统紧接着插入一步 `HeartbeatRecover`（将 `hbDelayed` 重置为 `FALSE` 并清空 `suspected`），因为 `n2` 已经在 State 4 被写入了 `candidate = {"n2"}`，在 `UseQuorumEpoch = FALSE` 下，`PromoteLeader("n2")` 的前置条件 `n \in candidate /\ role[n] = "Standby"` 依然全部满足，State 6 仍会照常完成非法升主。这解释了为什么生产中「网络明明只抖了 2 秒就已经完全恢复，结果第 5 秒数据库照样切成了双主」的经典怪象。

### 3.3 开启 `UseQuorumEpoch = TRUE` 后的状态纸带分叉与归纳证明

现在把完全相同的前 4 步（`Init -> HeartbeatStall -> DetectTimeout("n2") -> StartFailover("n2")`）放到开启了仲裁任期守卫的 `SimpleFailoverFixed.cfg`（`UseQuorumEpoch = TRUE`）中运行，观察 State 4 之后系统行为如何发生决定性分叉。

在 State 4 结束时，`candidate = {"n2"}`，`role["n2"] = "Standby"`，但协调器侧的状态是 `leaseActive = TRUE`、`leaseOwner = "n1"`、`coordEpoch = 1`。此时备节点 `n2` 试图触发 `PromoteLeader("n2")`，守卫条件求值为：

$$
\text{leaseActive} \land (\text{leaseOwner} = \text{"n2"}) \land (\text{epoch}[\text{"n2"}] = \text{coordEpoch}) \iff \text{TRUE} \land (\text{"n1"} = \text{"n2"}) \land (1 = 1) \iff \text{FALSE}
$$

由于第二项 `leaseOwner = "n2"` 为假，`PromoteLeader("n2")` 的使能条件彻底关闭——在 `n1` 交出租约之前，无论心跳通路抖动多久、无论 `n2` 和 `n3` 多急切地想要接管，状态机都绝对禁止它们把 `serving` 翻转为 `TRUE`。

在 `SimpleFailoverFixed.cfg` 的合法可达空间里，`n2` 想要真正晋升为新主，必须严格走完一条三段式安全通道：

1. **旧主退位与租约清空**：触发 `LeaseExpire`（租约超时撤销）或 `VoluntaryStepDown("n1")`（计划内主动退位），将 `serving["n1"]` 置为 `FALSE`、`role["n1"]` 降为 `"Standby"`，并把协调器的 `leaseActive` 置为 `FALSE`、`leaseOwner` 清空为 `"none"`。此时活跃服务集短暂收缩为空集 `{}`。
2. **协调器颁发递增新任期**：触发 `GrantEpochLease("n2")`，前置条件确认 `~leaseActive /\ leaseOwner = "none" /\ "n2" \in candidate /\ coordEpoch < MaxEpoch`，将全局 `coordEpoch` 从 1 推进到 2，锁定 `leaseOwner' = "n2"`、`leaseActive' = TRUE`，并更新 `epoch'["n2"] = 2`。如果 `n3` 此时也在 `candidate` 里并发争抢，由于 `GrantEpochLease` 原子翻新了 `leaseActive' = TRUE`，`n3` 的争抢必然被前置条件 `~leaseActive` 挡在门外。
3. **持新任期合法升主**：此时 `PromoteLeader("n2")` 的三条守卫全部为真，`n2` 正式将 `role["n2"]` 置为 `"Leader"`、`serving["n2"]` 置为 `TRUE`，活跃服务集平稳过渡为 `{"n2"}`。

![同一心跳抖动场景下 Buggy 与 Fixed 的状态纸带对照：本地越权升主与仲裁任期切主](assets/01-why-formal-and-tlc-workflow/fig-04.svg)

对照上下两条状态纸带，可以看到开启守卫的核心代价与收益：在场景 B 中，服务集在 `Exp` 与 `Grant` 两个状态步短暂经历空集 `{}`（即极短的写不可用切换窗），换取了全图任意时刻绝不出现 `{n1, n2}` 的铁律。

此时一个严谨的工程师必然会提出终极追问：TLC 在 `SimpleFailoverFixed.cfg` 里只穷举了 3 台节点（`Nodes = {"n1", "n2", "n3"}`）和 2 个任期（`MaxEpoch = 2`）构成的 404 个唯一状态；如果生产集群扩容到 7 台节点、稳定运行三年跨越 10000 个任期，`SingleLeaderSafety` 还能保证永远成立吗？

这就是「有限界模型检验 + 数学归纳法」结合的威力。借助 TLC 帮我们快速排错并锁死协议骨架之后，我们可以构造一条比目标不变量略强的辅助归纳不变量（Inductive Invariant）$`I_{\text{ind}}`$，把证明一举推广到任意有限节点集合 $`\text{Nodes}`$ 与任意无界自然数 $`\text{MaxEpoch}`$：

$$
I_{\text{ind}} \triangleq \forall n \in \text{Nodes} : \text{serving}[n] \implies \big(\text{leaseActive} \land \text{leaseOwner} = n \land \text{role}[n] = \text{"Leader"}\big)
$$

先验证推论关系 $`I_{\text{ind}} \implies \text{SingleLeaderSafety}`$：在任意满足 $`I_{\text{ind}}`$ 的状态里，若存在节点 $`n_a, n_b \in \text{Nodes}`$ 满足 $`\text{serving}[n_a] = \text{TRUE}`$ 且 $`\text{serving}[n_b] = \text{TRUE}`$，则由 $`I_{\text{ind}}`$ 必有 $`n_a = \text{leaseOwner} = n_b`$。因此集合 $`\{n \in \text{Nodes} : \text{serving}[n]\}`$ 至多包含唯一元素 `leaseOwner`，其基数必然 $`\le 1`$。

下面对 `SimpleFailover.tla` 在 `UseQuorumEpoch = TRUE` 下的 `Init` 与全部 8 个动作逐条验证 $`I_{\text{ind}}`$ 的归纳保持性：

- **归纳基（Base Case — `Init`）**：初始状态下仅 `serving["n1"] = TRUE`，同时 `leaseActive = TRUE`、`leaseOwner = "n1"`、`role["n1"] = "Leader"`，对其余节点 `serving[n] = FALSE` 蕴含式自动为真，故 $`I_{\text{ind}}`$ 成立。
- **归纳步（Inductive Step — 考察 `Next` 全部 8 个动作）**：假设当前状态 $`s`$ 满足 $`I_{\text{ind}}`$，逐一检验后继状态 $`s'`$：
  1. `HeartbeatStall`、`HeartbeatRecover`、`DetectTimeout(n)`、`StartFailover(n)` 四个动作均显式声明 `serving`、`leaseActive`、`leaseOwner` 与 `role` 全为 `UNCHANGED`，故 $`I_{\text{ind}}`$ 在 $`s'`$ 上原样保持。
  2. `LeaseExpire` 将 `leaseOwner` 对应的 `serving'[leaseOwner]` 设为 `FALSE`。由归纳假设，在状态 $`s`$ 中任何不等于 `leaseOwner` 的节点 $`m`$ 都必定满足 `serving[m] = FALSE`；因此在 $`s'`$ 中所有节点的 `serving'[m]` 均为 `FALSE`，蕴含式前件恒假，$`I_{\text{ind}}`$ 自动成立。
  3. `GrantEpochLease(n)` 的前置条件要求 `~leaseActive`。由归纳假设，当 `leaseActive = FALSE` 时，状态 $`s`$ 中没有任何节点满足 `serving[m] = TRUE`；又因为该动作保持 `serving` 不变，故 $`s'`$ 中所有节点的 `serving'[m]` 仍为 `FALSE`，$`I_{\text{ind}}`$ 自动成立。
  4. `PromoteLeader(n)` 在 `UseQuorumEpoch = TRUE` 下要求 `leaseActive /\ leaseOwner = n /\ epoch[n] = coordEpoch`，并将 `serving'[n]` 设为 `TRUE`、`role'[n]` 设为 `"Leader"`，同时保持 `leaseActive` 与 `leaseOwner` 不变。对于 $`m = n`$，后件 `leaseActive' /\ leaseOwner' = n /\ role'[n] = "Leader"` 全部为真；对于任意 $`m \ne n`$，因 `leaseOwner = n \ne m`，由归纳假设必有 `serving[m] = FALSE`，故 `serving'[m] = FALSE`。于是 $`I_{\text{ind}}`$ 对全部节点成立。
  5. `VoluntaryStepDown(n)` 的前置条件包含 `serving[n] = TRUE`。由归纳假设，此时必有 `leaseOwner = n`，且对所有 $`m \ne n`$ 必有 `serving[m] = FALSE`。该动作将 `serving'[n]` 置为 `FALSE`，因此 $`s'`$ 中全部节点的 `serving'` 归零，$`I_{\text{ind}}`$ 自动成立。

至此，我们不仅拥有了 TLC 在 404 个唯一状态上的机器穷举证据，还补齐了对任意集群规模与无界任期的完整链路数学证明。而且这份证明还顺带点破了一个极关键的架构洞察：在 `PromoteLeader(n)` 的三项守卫里，真正支撑单主互斥的决定性条件是 `leaseActive /\ leaseOwner = n` 以及「旧主必须在租约失效瞬间停服」这一原子约定——而一旦把最后这条约定放回充满 GC 停顿与异步网络分区的真实机房，恰恰就是下一章边界拆解和后续章节要攻克的真正硬骨头。

---

## 第 4 章 · 模型抽象边界与落到真实生产的保护机制

形式化验证的最高准则，是对「模型证明了什么」和「模型省略了什么」保持绝对诚实。如果一个团队拿到 TLC 的 PASS 报告就以为线上高可用切换万事大吉，那恰恰违背了形式化方法追求精确边界的初衷。本章先摊开 `SimpleFailover.tla` 的五道抽象边界，再将 TLA+ 双配置放进六类验证工具全景图中校准定位，最后给出把这套工作流接进日常研发与 CI 校验的落地路线。

### 4.1 诚实拆解 `SimpleFailover.tla` 的五道抽象边界

把 `SimpleFailover.tla` 与真实生产中的数据库或控制器切换逐行对照，可以清晰识别出五处被刻意简化的物理假设——每一处简化都对应着生产环境里必须单独补齐的工程保护机制：

1. **「租约过期」与「旧主停止服务」的原子合并假设**：仔细回看 `SimpleFailover.tla` 的 `LeaseExpire` 动作（L88–L95），它在同一原子步里既把协调器的 `leaseActive'` 置为 `FALSE`，又瞬间把远端旧主节点的 `serving'[leaseOwner]` 改成了 `FALSE`。在真实异步网络里，协调器只能宣布租约到期，却无法用意念瞬间冻结远端机器上已经通过本地检查、正在发往磁盘或网络的写请求。如果旧主 `n1` 恰巧卡在长达 20 秒的 Full GC 里，租约过期、新主 `n2` 获任期 2 并写入之后，`n1` 突然苏醒把一条滞后的旧写包砸进存储，数据依然会被静默覆盖[[5]](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)。这正是 `SimpleFailover.tla` 留给下一篇的接力棒：在 [VER-02｜租约、GC 停顿与单调 Fencing Token 防僵尸写证明](./02-lease-gc-fencing-tokens.md) 中，我们把「租约回收」与「旧主在途写入」拆成独立异步动作，用 TLC 证明必须把单调递增的 Fencing Token 校验下沉到存储数据面原子提交点，才能彻底封杀僵尸写。
2. **协调器自身强一致与高可用假设**：规约把协调器抽象成一组原子读写的全局变量 `coordEpoch / leaseOwner / leaseActive`，隐含假设了协调器本身不会发生脑裂、不会重启回卷 `coordEpoch`，且总能被健康节点可达。生产落地时，协调器必须建立在多数派共识状态机之上——例如 Google Chubby（Paxos）[[15]](https://static.googleusercontent.com/media/research.google.com/en//archive/chubby-osdi06.pdf)、etcd（Raft）[[9]](https://raft.github.io/raft.pdf) 或 ZooKeeper（ZAB），且副本跨越独立物理故障域。如果是跨地域双中心部署，连协调器与集群之间的连通性本身都会被跨洋光缆切断，必须引入第三地域独立仲裁 Witness，相关状态机验证将在 [VER-03｜跨区域自动切主、分区隔离与仲裁任期防双主脑裂](./03-region-failover-split-brain.md) 展开；共识多数派算术与 Pre-Vote 细节可参阅 [DATA-06｜多数派共识算术](https://zyaochen.github.io/sre-data/06-raft-paxos-quorum/)。
3. **仅校验安全性、未校验活性与防抖动边界**：`SimpleFailoverFixed.cfg` 关闭了死锁检测，也没有声明时序活性公式（如 `[]<>( \E n \in Nodes : serving[n] )`）。如果生产中把租约 TTL 设得过短、或协调器频繁遭遇磁盘 fsync 毛刺导致 `LeaseExpire` 不断触发，集群虽然严格满足 `SingleLeaderSafety`（服务集始终 $`\le 1`$），却可能反复在「退位 → 重选 → 再退位」之间震荡，对外表现为可用性归零。工程上需要配合退避窗口、合理的心跳与租约比例（通常续约周期不超过租约 TTL 的三分之一），以及主机级硬件看门狗（如 Patroni 集成的 Linux `/dev/watchdog` 硬复位机制，在主库续租失败前主动强制降级或重启宿主机，避免假死持锁[[16]](https://patroni.readthedocs.io/en/latest/)）。
4. **忽略数据复制进度与 RPO 零丢数约束**：`SimpleFailover.tla` 只检验了「同一瞬间至多一个主节点对外写」，并没有对三台节点之间的 WAL / binlog 复制偏移量建模。在真实的 MySQL 或 PostgreSQL 高可用切换中，如果 `n2` 的复制日志落后于 `n1` 几千条事务，就算 `n2` 合法拿到了 `coordEpoch = 2` 的排他租约并成功避开了脑裂，直接升主仍会造成已提交事务丢失（RPO > 0）。生产数据库选主必须叠加复制位点比对（LSN / GTID）与半同步 `AFTER_SYNC` 或 Raft 日志匹配约束，详参 [DATA-10｜主从复制与高可用切换](https://zyaochen.github.io/sre-data/10-mysql-pg-replication-ha/) 与白板演练题 [DRILL-03｜数据库高可用、在线迁移与冷备 RTO 五题推演](https://zyaochen.github.io/sre-review-drills/03-database-ha-online-migration/)。
5. **规约与实现代码之间的漂移风险**：TLC 检查的是 `SimpleFailover.tla`，线上跑的是 Go / Java / Python 代码。即便规约 100% 通过，如果业务代码里某条降级分支忘了校验 `epoch[n] == coordEpoch`，或者配置热更新把协调器超时改坏，真实系统依然会违背不变量。弥合规约到实现的最后一公里，需要把 TLC 反例固化为代码级自动化测试，并在高关键度存储系统中引入确定性故障仿真（DST），这一完整链路将在 [VER-16｜从 TLA+ 规约到实现：属性测试、确定性故障仿真与 CI 缺陷排查](./16-from-spec-to-dst-ci.md) 系统展开。

### 4.2 六类验证手段定位与工业界 TLA+ 实践地图

理解了上述边界之后，就不容易把 TLA+ 神化成「万能验钞机」，也不会把它轻视为「学术玩具」。把当前工业界最常用的六类可靠性验证手段放到同一张对照矩阵里，各自的分工边界立刻清晰可见：

![六类可靠性验证手段能力对照：为什么 TLA+ 双配置与仿真不可互相替代](assets/01-why-formal-and-tlc-workflow/fig-05.svg)

从工业界过去十余年的公开实践看，顶尖基础设施团队恰恰是按这张矩阵做组合拳，而不是孤注一掷押宝单一手段：

- **Amazon Web Services（设计期 TLA+ 缺陷排查）**：在 S3、DynamoDB 与 EBS 的架构迭代中，AWS 团队把复杂的复制、成员变更与容错切换协议写成精炼的 TLA+ 规约交给 TLC 检验，不仅在编码前截获了十余个深层并发缺陷，更重要的是让工程师敢于大胆实施高收益的性能优化——因为每一次协议简化都能在几分钟内通过 TLC 回归确认没有破坏安全不变量[[2]](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)。同时 AWS Builders' Library 也反复强调，选主租约、时钟偏斜与单调代际号是高可用架构评审必须前置验证的核心约定[[10]](https://aws.amazon.com/builders-library/leader-election-in-distributed-systems/)。
- **Microsoft Azure Cosmos DB（公开一致性规约）**：微软直接把 Cosmos DB 的五级一致性模型（从强一致、有界陈旧到会话一致、最终一致）与多区域切换语义写成 TLA+ 规约并开源在 `Azure/azure-cosmos-tla`[[17]](https://github.com/Azure/azure-cosmos-tla)，让架构文档本身成为可被机器检验的精确约定，而非容易产生歧义的自然语言。社区也沉淀了覆盖 Paxos、Raft、两阶段提交与分布式锁的官方范例库 `tlaplus/Examples`[[18]](https://github.com/tlaplus/Examples)，极大降低了编写首个最小忠实模型的起步门槛。
- **Apple / FoundationDB（代码级确定性仿真 DST）**：针对「规约正确但实现存在偏差」的鸿沟，FoundationDB 团队在 SIGMOD 2021 论文中系统总结了确定性仿真架构：所有网络 I/O、磁盘读写、随机数与虚拟时钟全部经由可编程仿真层注入，在单进程内高倍速跑完相当于大量节点长期运行的崩溃与网络分区组合，只要触发断言违背即可凭单个确定性种子在开发机上 100% 重放整场分布式故障[[19]](https://www.foundationdb.org/files/fdb-paper.pdf)。
- **Jepsen 与离散事件仿真（黑盒实证与瞬态动力学）**：对于现成的开源数据库与中间件，Jepsen 长期以真实容器故障注入与线性一致性检验揭露实现层缺陷[[12]](https://jepsen.io/analyses)；而对于协议完全正确、单主安全不变量从未被击穿，却在高负载下因重试放大、队列积压、缓存惊群或自动扩缩相位滞后而雪崩的系统（亚稳态故障），TLA+ 的离散逻辑状态机并不擅长刻画连续排队延迟，必须交由本书下半部（[VER-08](./08-des-engine-tail-latency.md) 至 [VER-15](./15-ai-cluster-ettr-inference-des.md)）的离散事件仿真器（DES）来定量跑出相变拐点。关于 TLA+、DST 与 Jepsen 三条验证路线的完整演进脉络，可延伸阅读 [DIST-18｜分布式算法的验钞机：TLA+、确定性仿真与 Jepsen](https://zyaochen.github.io/distributed-algorithms/18-verification-testing/)。

### 4.3 把 TLC 双配置工作流装进日常研发与 CI 流水线

对一线研发与 SRE 团队而言，把形式化验证用起来的最大障碍很少卡在语法本身（TLA+ 常用核心语法不超过二十个操作符），真正缺少的是一套低摩擦、可嵌入现有研发节奏的工程 SOP。试图给每个无状态 CRUD 接口都写规约会迅速拖垮团队，但将其精准狙击在「一旦出错即脑裂、丢数或全局自锁」的高危状态机上，一两天的建模投入往往就能省下数周的数据修复与深夜救火。

![从架构评审到 CI 校验：何时应当启动 TLA+ 双配置验证工作流](assets/01-why-formal-and-tlc-workflow/fig-06.svg)

对照选型决策树，当架构评审命中「跨节点并发交错 + 独占状态切换 / 租约移交 / 不可逆迁移」时，可按以下五步接入日常研发与 CI：

1. **先写安全不变量，再画状态图**：动笔前先把最不能接受的故障写成清晰谓词（如 `Cardinality({n \in Nodes : serving[n]}) <= 1`）；连「坏事是什么」都写不成数学断言时，说明约定尚模糊，不应匆忙编码。
2. **构建 100–200 行的最小忠实模型与保护开关**：把核心状态压在 5–12 个离散变量内，把心跳抖动、停顿、分区与乱序写成非确定性动作，把拟议保护机制做成布尔常量并第一时间配上 `TypeOK`。
3. **先跑红灯 `Buggy.cfg`，再跑绿灯 `Fixed.cfg`**：关闭保护确认数秒内吐出 4–10 步目标反例；开启保护确认全图 0 违背且唯一状态数显著覆盖正常业务路径。
4. **接入仓库 CI 回归校验机制**：将 `.tla`、双 `.cfg` 与零依赖驱动 `python3 labs/tla/run_tlc.py --verify` 一并入仓。凡修改切主超时、降级分支或续租逻辑的 PR，必须同步更新规约并保持双配置校验机制全绿。
5. **将最短反例固化为代码级确定性测试**：按本章 5 步轨迹构造集成测试脚手架——仅阻断 `n1 -> n2` 心跳而保持 `n1` 持续写入，推进 `n2` 触发切主并硬断言 `n1` 退位前 `n2` 绝不打开读写开关，把设计期反例变成长期看护代码的自动卫士。

掌握双配置实跑范式后，下一篇 [VER-02](./02-lease-gc-fencing-tokens.md) 将直接打破本章 `SimpleFailover.tla` 里最危险的原子假设——把「租约回收」与「旧主写盘」拆成异步并发路径，让 TLC 用 9 步演示 GC 停顿如何击穿租约，并证明存储端单调 Fencing Token 的不可替代性。

---

## 参考文献

[1] Michael J. Fischer, Nancy A. Lynch & Michael S. Paterson (JACM 1985), Impossibility of Distributed Consensus with One Faulty Process [https://groups.csail.mit.edu/tds/papers/Lynch/jacm85.pdf](https://groups.csail.mit.edu/tds/papers/Lynch/jacm85.pdf)

[2] Chris Newcombe, Tim Rath, Fan Zhang, Bogdan Munteanu, Marc Brooker & Michael Deardeuff (CACM 2015), How Amazon Web Services Uses Formal Methods [https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)

[3] Leslie Lamport (2002), Specifying Systems: The TLA+ Language and Tools for Hardware and Software Engineers [https://lamport.azurewebsites.net/tla/book.html](https://lamport.azurewebsites.net/tla/book.html)

[4] Leslie Lamport & Yuan Yu, TLA+ Tools (The TLC Model Checker) [https://lamport.azurewebsites.net/tla/tools.html](https://lamport.azurewebsites.net/tla/tools.html)

[5] Martin Kleppmann (2016), How to do distributed locking [https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)

[6] Jason Warner (GitHub Blog, 2018), October 21 post-incident analysis [https://github.blog/news-insights/company-news/oct21-post-incident-analysis/](https://github.blog/news-insights/company-news/oct21-post-incident-analysis/)

[7] Leslie Lamport (IEEE TSE 1977), Proving the Correctness of Multiprocess Programs [https://lamport.azurewebsites.net/pubs/proving.pdf](https://lamport.azurewebsites.net/pubs/proving.pdf)

[8] Leslie Lamport (2001), Paxos Made Simple [https://lamport.azurewebsites.net/pubs/paxos-simple.pdf](https://lamport.azurewebsites.net/pubs/paxos-simple.pdf)

[9] Diego Ongaro & John Ousterhout (USENIX ATC 2014), In Search of an Understandable Consensus Algorithm (Raft) [https://raft.github.io/raft.pdf](https://raft.github.io/raft.pdf)

[10] Marc Brooker (AWS Builders' Library), Leader election in distributed systems [https://aws.amazon.com/builders-library/leader-election-in-distributed-systems/](https://aws.amazon.com/builders-library/leader-election-in-distributed-systems/)

[11] Google SRE Book, Testing for Reliability [https://sre.google/sre-book/testing-reliability/](https://sre.google/sre-book/testing-reliability/)

[12] Kyle Kingsbury (Jepsen), Jepsen Distributed Systems Safety Analyses [https://jepsen.io/analyses](https://jepsen.io/analyses)

[13] Leslie Lamport, The TLA+ Home Page [https://lamport.azurewebsites.net/tla/tla.html](https://lamport.azurewebsites.net/tla/tla.html)

[14] TLA+ Tools, Official TLA+ Releases [https://github.com/tlaplus/tlaplus/releases](https://github.com/tlaplus/tlaplus/releases)

[15] Mike Burrows (OSDI 2006), The Chubby lock service for loosely-coupled distributed systems [https://static.googleusercontent.com/media/research.google.com/en//archive/chubby-osdi06.pdf](https://static.googleusercontent.com/media/research.google.com/en//archive/chubby-osdi06.pdf)

[16] Patroni Documentation, A Template for PostgreSQL High Availability with etcd, Consul, ZooKeeper, or Kubernetes [https://patroni.readthedocs.io/en/latest/](https://patroni.readthedocs.io/en/latest/)

[17] Microsoft Azure, Azure Cosmos DB TLA+ Specifications [https://github.com/Azure/azure-cosmos-tla](https://github.com/Azure/azure-cosmos-tla)

[18] TLA+ Community, Official TLA+ Examples Repository [https://github.com/tlaplus/Examples](https://github.com/tlaplus/Examples)

[19] Jingyu Zhou et al. (SIGMOD 2021), FoundationDB: A Distributed Unbundled Transactional Key Value Store [https://www.foundationdb.org/files/fdb-paper.pdf](https://www.foundationdb.org/files/fdb-paper.pdf)

---

下一篇：[VER-02](./02-lease-gc-fencing-tokens.md) · [目录](./README.md)
