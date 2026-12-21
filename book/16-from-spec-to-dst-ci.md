# VER-16｜跨层验证落地｜从 TLA+ 规约到实现：属性测试、确定性故障仿真与 CI 缺陷排查

> 写出一份通过 TLC 零违背证明的 TLA+ 规约，离生产系统真正可靠之间仍横亘着一道名为「规约漂移（Spec-to-Code Drift）」的深渊：编码阶段的序列化笔误、线程调度竞态，以及事故夜里绕过评审校验机制合入的一行紧急热修，都能瞬间让抽屉里的数学证明沦为废纸。只有把设计期的形式化状态机检验、实现层的属性测试（PBT）与确定性故障仿真（DST）、以及交付期的三锁 CI 必检机制串成一条机器可执行流水线——用 `labs/tla/CIWorkflow.tla` 穷举发布校验在 5 步内被热修旁路击穿的路径并用 779 个生成状态证明三锁完整链路，再用 `tools/sim.py mini_chaos_dst` 在 200 个确定性种子上扫出 135 例僵尸写反例（首例 `seed=42` 重放哈希 `30f258769bc08de4` 100% 字节级一致）并验证 Fencing Token 200/200 零违背——可靠性验证才从一次性架构评审进化为伴随每一次提交持续运行的工程防线。

## 核心结论

- **形式化规约与生产实现之间存在结构性断层，单一验证手段无法独立完整链路**：TLA+ / TLC 擅长在设计期用秒级开销穷举协议级并发交错，但看不到真实代码里的锁粒度、序列化边界与运行时异常[[1]](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)[[2]](https://pron.github.io/posts/tlaplus_part1)；属性测试（QuickCheck / Hypothesis）擅长对单机状态机做随机探索与自动反例收缩，但管不住跨节点时钟、网络重排与进程冻结[[3]](https://www.cs.tufts.edu/~nr/cs257/archive/john-hughes/quick.pdf)[[4]](https://joss.theoj.org/papers/10.21105/joss.01891)；唯有串联 TLA+ 规约、PBT、确定性故障仿真（DST）与执行 Trace 校验，才能把设计正确性与实现正确性钉在同一条因果链上。
- **发布流水线若保留紧急热修绕过校验的旁路，TLC 仅需 5 步即构造出确定性违背反例**：运行 `labs/tla/CIWorkflow.tla` 与 `CIWorkflowBuggy.cfg`（`MaxVer = 4`，`EnforceSpecAndDSTGate = FALSE`），TLC 仅生成 54 个状态、遍历 41 个唯一状态即在深度 5 捕获 `NoUnverifiedRelease`（$`\text{prodVer} \in \text{verifiedReleases}`$）违背（退出码 12）。协议代码升级至 `codeVer = 2` 后，即便人工评审点击 `ApprovePR`，只要 `HotfixBypassMerge` 绕过规约对齐、TLC 与 DST 三重校验，未验证版本 `v2` 就会在第 5 步落盘生产。
- **开启 `EnforceSpecAndDSTGate = TRUE` 将三锁合入与安全回滚闭合为机器证明**：运行 `CIWorkflowFixed.cfg` 彻底禁用 `HotfixBypassMerge`，强制任何合入主干的协议变更同时满足 `codeAligned`、`tlcPassedVer = specVer` 与 `dstPassedVer = codeVer`；TLC 穷举全部 779 个生成状态、316 个唯一状态（深度 23），覆盖多轮版本迭代与任意回滚 `RollbackProd(v)`，`TypeOK` 与 `NoUnverifiedRelease` 全程 0 违背（退出码 0）。
- **确定性故障仿真（DST）把偶发线上竞态转化为百倍速、单种子 100% 字节级可重放的缺陷排查引擎**：运行 `tools/sim.py mini_chaos_dst`（扫描 `seeds = 42..241` 共 200 个种子，在虚拟时钟下确定性注入 3.5% 概率的 1.15–1.85 s GC 停顿与 20–120 ms 网络延迟），Buggy 无栅栏存储被捕获 135/200 个违背种子（单种子命中率 67.5%），首例 `seed = 42` 在虚拟时间 t = 3.38 s 精准抓出 `Node-B` 持旧令牌 1 覆写新令牌 2 的僵尸写，独立重放 SHA-256 截断轨迹哈希均为 `30f258769bc08de4`（`repro_exact_match = true`）；Fixed 单调 Fencing Token 存储实现 200/200 零违背。
- **DST 的捕虫效率由种子预算与故障注入模型共同决定，错误的故障模型会制造 0% 检出假绿**：在 `seeds = 42..1041` 共 1,000 个种子的敏感度扫参中，`gc_prob` 从 3.5% 降至 1.5%、0.5% 与 0.2% 时，单种子命中率相应从 68.0% 跌至 36.5%、13.6% 与 5.6%，达到 99% 置信检出所需的最小 CI 种子预算 $`N_{99}`$ 从 5 飙升至 11、32 与 80；更致命的是，若只对写报文注入高达 2.0 s 的网络延迟却未冻结租约续期循环（`gc_prob = 0`），由于旧主持续续约不丢租，200 种子检出率骤降为 0/200（0.0%）——仿真器若不注入解耦关键环路的故障，跑再多种子也是自欺欺人。

### 本章验证档案卡（双验证轴合璧）

| 维度 | CI 校验形式化状态机（TLA+ / TLC） | 确定性故障仿真器（DST / DES） |
|---|---|---|
| 核心验证命题 | 存在多轮协议修改、人工审批与应急回滚时，CI 校验能否确保线上永远不运行未经规约对齐、TLC 与 DST 验证的版本 | 在单进程虚拟时钟与可控 PRNG 驱动下，多节点租约 + GC 停顿 + 网络乱序是否会在无 Fencing Token 时被稳定捕获且 100% 复现 |
| 可执行载体 | `labs/tla/CIWorkflow.tla`（`CIWorkflowBuggy.cfg` / `CIWorkflowFixed.cfg`） | `tools/sim.py mini_chaos_dst`（基于 `DESEngine` 确定性优先队列与 MT19937） |
| 复现命令（Buggy / 扫参） | `python3 labs/tla/run_tlc.py --spec CIWorkflow.tla --config CIWorkflowBuggy.cfg` | `python3 tools/sim.py mini_chaos_dst --json`（扫描 `seeds = 42..241`） |
| 复现命令（Fixed / 出图） | `python3 labs/tla/run_tlc.py --spec CIWorkflow.tla --config CIWorkflowFixed.cfg` | `python3 tools/sim.py mini_chaos_dst --export-plot figures/16-from-spec-to-dst-ci/04.json` |
| Buggy 实跑证据 | 违背 `NoUnverifiedRelease`（`returncode=12`）；`states_generated=54`，`distinct_states=41`，`depth=5`，最短反例 5 步 | 135/200 种子违背（命中率 67.5%）；首例 `seed=42` 在 t=3.38 s 由 `Node-B`（`tok=1`）覆写 `tok=2`，重放哈希 `30f258769bc08de4` 完全一致 |
| Fixed 实跑证据 | 全部通过 PASS（`returncode=0`）；`states_generated=779`，`distinct_states=316`，`depth=23`，0 违背 | 单调 Fencing Token 存储 0/200 违背（扩展至 1,000 种子仍 0/1000）；`seed=42` 准确拒收 t=3.380 s 与 t=11.382 s 两笔陈旧写 |
| 稳健性 / 扫参复核 | 覆盖 `MaxVer = 4` 下 PR 修改、Spec 更新、TLC/DST 异步乱序完成、合入部署与历史版本回滚的全交错 | 1,000 种子扫参量化 `gc_prob` 与 $`N_{99}`$ 预算拐点（`5/11/32/80`），并揭露纯网络延迟注入的 0.0% 故障模型盲区 |
| 关键工程边界 | 模型假设 `codeAligned` 与校验机制信号本身可信；生产落地须辅以自动化 Trace 校验、不可绕过分支保护与防自依赖逃生校验机制 | 单进程仿真要求抽离时钟、PRNG、网络与磁盘 I/O；不覆盖真实内核协议栈、文件系统 fsync 缺陷与物理硬件异常，须叠加黑盒混沌与 Jepsen |

---

## 第 1 章 · 问题背景与传统测试的盲区

翻开本书前十五章，我们已经分别在两条验证轴上拿到了硬核证据：从 [VER-01](./01-why-formal-and-tlc-workflow.md) 到 [VER-07](./07-cert-rotation-webhook-lockout.md) 以及 [VER-14](./14-cell-failover-shuffle-sharding.md)，8 套 TLA+ 双配置规约逐一击穿了选主脑裂、租约僵尸写、跨区切换、在线双写、Saga 崩溃重入、异常配置推送、证书自锁与跨 Cell 双写；从 [VER-08](./08-des-engine-tail-latency.md) 到 [VER-15](./15-ai-cluster-ettr-inference-des.md)，9 个纯标准库离散事件仿真器量化了重尾排空、重试亚稳态、连接池僵尸请求、缓存惊群、HPA 锯齿振荡、熔断器半开惊群、Shuffle Sharding 爆炸半径以及万卡训练 ETTR 与推理 PD 分离抢占。

然而，每一个把形式化方法引入真实研发团队的架构师，在蜜月期结束后的第六个月都会遭遇同一场冰冷的拷问：设计期那份通过 TLC 零违背证明的 `.tla` 文件，究竟和今天正在生产机房里跑着的那份十万行 Go、Rust 或 C++ 代码，还有多大关系？

### 1.1 规约漂移（Spec-to-Code Drift）：为什么设计证明拦不住实现缺陷

Chris Newcombe 等人在 2015 年 CACM 论文中总结 AWS 自 2011 年起运用 TLA+ 验证 S3、DynamoDB 与 EBS 核心协议的工程实践时，点出了形式化方法的头号局限：TLA+ 验证的是「设计（Design）」，而非「实现（Implementation）」[[1]](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)。从数学规约到生产二进制之间存在三道典型断层：

1. **首版翻译失真**：规约里 `StorageProcessWrite(c)` 是一步原子动作，而真实代码往往跨越本地存储读、锁外反序列化与带超时网络写。漏写一个 `IF token >= max_token` 判断或把 64 位无符号整数写成 32 位有符号溢出，代码在上线首日便与规约分叉。
2. **迭代期静默漂移**：系统上线数月后，值班工程师在应急止损压力下加了一条缓存短路分支，评审人在催促下点击 `Approve`，代码跳过未更新的 `.tla` 规约直接发布。在《世界级生产事故解剖录》的 [PM-19｜Knight Capital 2012 45 分钟崩盘](https://zyaochen.github.io/outage-anatomy/19-knight-capital-2012-deploy/) 与 [PM-18｜CrowdStrike 2024 全球蓝屏](https://zyaochen.github.io/outage-anatomy/18-crowdstrike-2024-kernel-bsod/) 中，引爆灾难的均是绕过同等验证链路的增量变更或通道配置下发。
3. **环境假设泄漏**：规约常把底层运行时抽象为理想信道，而真实生产中的 `ENOMEM`、撕裂写（Torn Write）、非阻塞 `EAGAIN` 与哈希表随机盐遍历，都会暴露规约之外的非法中间态。

### 1.2 传统集成测试与概率混沌的三大死穴

单靠传统测试填补上述断层同样面临三道物理天花板：

- **示例测试的想象力边界**：手工单测只能复述作者想到的路径，若编码时未预见「过检发写 → 超长 GC 停顿 → 竞争者抢租落盘 → 旧包覆写」的交错，单测同样不会覆盖。
- **真实物理时钟的龟速与不可复现**：真实集群等一次 10 秒租约超时要耗尽真实墙钟，跑 200 轮故障需数小时；且真实 OS 调度、网卡中断与 GC 均非确定性，夜间压测跑 14 小时偶发抓到的脑裂，次日本地连跑 50 次全绿，最终沦为「无法复现」的潜伏定时炸弹[[5]](https://www.youtube.com/watch?v=4fFDFbi3toc)。
- **黑盒混沌的归因成本**：Jepsen 在真实集群切断网络、拨动时钟并校验操作历史线性一致[[6]](https://jepsen.io/consistency)[[7]](https://jepsen.io/analyses)，是极佳的发版终态审计器，但单次耗时数十分钟至数小时，且捕获缺陷后难以一键单步重放精确报文交错。

### 1.3 四层跨层验证金字塔：把数学、代码与交付拧成一根绳

要彻底解决「设计没错、代码写错、测试抓不到、抓到复现不了、热修绕过校验」五连环痛点，业界在过去十余年里走出了一条清晰的分层收敛路线——将形式化规约、属性测试、确定性故障仿真与 CI 必检机制按成本与抽象层级逐级咬合，形成四层跨层验证体系（在《分布式算法演进录》[DIST-18｜分布式算法的验钞机：TLA+、确定性仿真与 Jepsen](https://zyaochen.github.io/distributed-algorithms/18-verification-testing/) 中我们也从算法检验视角讨论过前三层的思想脉络，而本章聚焦 SRE 工程交付与 CI 防漂移校验）：

![跨越规约与代码鸿沟：从 TLA+ 到属性测试、DST 与 CI 校验的四层演进](assets/16-from-spec-to-dst-ci/fig-01.svg)

这四层防线各有不可替代的分工：

1. **第 1 层（设计态 · TLA+ / TLC）**：在写第一行生产代码之前，用几十到百余行数学规约锁死协议级安全不变量，用 TLC 广度优先搜索在秒级斩断双主脑裂、僵尸写与活锁等架构硬伤[[8]](https://lamport.azurewebsites.net/tla/book.html)[[9]](https://lamport.azurewebsites.net/tla/tools.html)。
2. **第 2 层（模块态 · 属性测试 PBT）**：在单机代码模块与状态机实现层，用 QuickCheck / Hypothesis 替代手工示例测试，由生成器自动构造千奇百怪的输入与操作序列，验证编码实现与精简参考模型的一致性，并在撞出失败时自动收缩（Shrink）到最小复现序列[[3]](https://www.cs.tufts.edu/~nr/cs257/archive/john-hughes/quick.pdf)[[4]](https://joss.theoj.org/papers/10.21105/joss.01891)。
3. **第 3 层（系统仿真态 · 确定性故障仿真 DST）**：将真实分布式核心代码接入单进程虚拟时钟、可控 PRNG 与虚拟网络/磁盘，在几秒钟内以百倍虚拟速度扫描数百个随机种子，主动注入 GC 停顿、分区、丢包、乱序与节点崩溃；一旦任一种子触发安全不变量违背，仅凭一个 64 位整数种子即可在任何开发机上 100% 字节级复现并单步调试[[10]](https://www.foundationdb.org/files/fdb-paper.pdf)[[11]](https://docs.tigerbeetle.com/concepts/safety/)。
4. **第 4 层（交付验证态 · 模型驱动测试生成与 CI 三项必检）**：借助模型驱动测试生成（如 MongoDB 在 Realm Sync 上落地的 eXtreme Modelling / MBTCG[[12]](https://www.vldb.org/pvldb/vol13/p1346-davis.pdf)）或结构化执行轨迹校验（Trace Validation）缩小规约与实现的偏差，同时在 CI/CD 流水线上用机器不可绕过的三项必检（规约对齐 + TLC 全绿 + DST 种子库全绿）彻底堵死热修旁路，确保线上运行的每一个版本都在这条证据链之内。

---

## 第 2 章 · 数学建模与双层可执行架构

本章把上述四层体系落进两套可直接运行、零第三方重依赖的仓库载体：其一是 `labs/tla/CIWorkflow.tla`，用形式化状态机直接证明「允许热修绕过校验的交付流程必然把未验证版本推上生产」，并验证三项必检机制如何闭合全部发布与回滚路径；其二是属性测试原理与 `tools/sim.py mini_chaos_dst`，解剖如何用不足 100 行纯标准库 Python 构建出具备 FoundationDB / TigerBeetle 核心基因的单进程确定性故障仿真器。

### 2.1 防规约漂移的 CI 校验状态机：`labs/tla/CIWorkflow.tla`

很多人以为 TLA+ 只能拿来写 Raft、Paxos 或分布式锁协议，其实交付流水线本身就是一个典型的并发异步状态机：研发提交代码、同步或异步更新规约、TLC 流水线跑完、DST 种子库跑完、评审人点击批准、发布系统合入部署、值班人员在异常时触发回滚——这些事件彼此并不按理想顺序发生。打开 `labs/tla/CIWorkflow.tla`（全文共 139 行），可以看到它用 2 个配置常量和 8 个状态变量精确刻画了这条发布状态机：

```tla
EXTENDS Naturals

CONSTANTS
    MaxVer,                 \* Maximum protocol/code revision modeled
    EnforceSpecAndDSTGate   \* Guard: block merge/deploy unless spec+TLC+DST green

VARIABLES
    specVer,                \* 1..MaxVer (TLA+ spec revision on branch)
    codeVer,                \* 1..MaxVer (implementation revision on branch)
    codeAligned,            \* BOOLEAN (codeVer matches specVer contract)
    tlcPassedVer,           \* 0..MaxVer (latest specVer verified by TLC)
    dstPassedVer,           \* 0..MaxVer (latest codeVer verified by DST seeds)
    prStatus,               \* {"Clean", "Open", "Approved", "Merged"}
    prodVer,                \* 1..MaxVer (revision currently serving production)
    verifiedReleases        \* SUBSET (1..MaxVer) (revisions verified end-to-end)
```

这 8 个状态变量把「防规约漂移」从口号翻译成了严格的数据不变量，每个变量的取值域（`TypeOK`）与初始基线（`Init`）对应真实 Git 仓库与 CI 平台的物理状态：

| 状态变量 | 值域（`TypeOK`） | 初始值（`Init`） | 工程语义映射 |
|---|---|---|---|
| `specVer` | $`1..\text{MaxVer}`$ | 1 | 分支上当前 TLA+ 规约的版本号（对应 `labs/tla/*.tla` 提交代际） |
| `codeVer` | $`1..\text{MaxVer}`$ | 1 | 分支上协议实现代码的版本号（每次修改核心状态机逻辑递增 1） |
| `codeAligned` | `BOOLEAN` | `TRUE` | 布尔约定标记，标识当前 `codeVer` 是否已与 `specVer` 完成规约对齐（可通过 Trace 校验或模型约定检查判定） |
| `tlcPassedVer` | $`0..\text{MaxVer}`$ | 1 | CI 中 TLC 模型检验最近一次全绿通过的规约版本号 |
| `dstPassedVer` | $`0..\text{MaxVer}`$ | 1 | CI 中确定性故障仿真（DST）种子库最近一次零违背通过的代码版本号 |
| `prStatus` | `{"Clean", "Open", "Approved", "Merged"}` | `"Clean"` | 发布变更请求（PR）的生命周期状态 |
| `prodVer` | $`1..\text{MaxVer}`$ | 1 | 当前正在生产集群承载流量的线上版本号 |
| `verifiedReleases` | `SUBSET (1..MaxVer)` | `{1}` | 已完整通过「规约对齐 + TLC 全绿 + DST 全绿」端到端验证的可信发布版本集合 |

整套规约通过 9 个原子动作构成下一步关系 `Next`，其流转骨架如下：

```tla
\* 动作 1：研发修改协议实现代码，立即打开 PR 并使规约对齐标记失效
EditProtocolCode ==
    /\ prStatus \in {"Clean", "Open"}
    /\ codeVer < MaxVer
    /\ codeVer' = codeVer + 1
    /\ codeAligned' = FALSE
    /\ prStatus' = "Open"
    /\ UNCHANGED <<specVer, tlcPassedVer, dstPassedVer, prodVer, verifiedReleases>>

\* 动作 2：工程师同步更新 TLA+ 规约以追平最新代码版本，恢复对齐标记
UpdateFormalSpec ==
    /\ prStatus \in {"Open", "Approved"}
    /\ specVer < codeVer
    /\ specVer' = codeVer
    /\ codeAligned' = TRUE
    /\ UNCHANGED <<codeVer, tlcPassedVer, dstPassedVer, prStatus, prodVer, verifiedReleases>>

\* 动作 3 & 4：CI 分别异步执行 TLC 门禁（校验 specVer）与 DST 种子门禁（校验 codeVer）
RunTLCGate ==
    /\ prStatus \in {"Open", "Approved"}
    /\ tlcPassedVer < specVer
    /\ tlcPassedVer' = specVer
    /\ UNCHANGED <<specVer, codeVer, codeAligned, dstPassedVer, prStatus, prodVer, verifiedReleases>>

RunDSTGate ==
    /\ prStatus \in {"Open", "Approved"}
    /\ dstPassedVer < codeVer
    /\ dstPassedVer' = codeVer
    /\ UNCHANGED <<specVer, codeVer, codeAligned, tlcPassedVer, prStatus, prodVer, verifiedReleases>>
```

请注意这里对真实研发协作的两处精巧建模：第一，`EditProtocolCode` 允许在 `prStatus = "Open"` 时连续多次修改代码（对应评审期间追加提交），每次修改都会推进 `codeVer` 并立刻把 `codeAligned'` 重置为 `FALSE`，使旧版本上跑绿的 `tlcPassedVer` 与 `dstPassedVer` 自然落伍；第二，`UpdateFormalSpec`、`RunTLCGate`、`RunDSTGate` 与 `ApprovePR` 之间没有强制先后顺序——评审人可以先点 `ApprovePR`，之后再补跑 TLC 或 DST，这完全符合现代代码托管平台的异步检查现实。

真正决定系统生死的，是 `Approved` 迈向 `Merged` 的两条分叉动作 `VerifiedMerge` 与 `HotfixBypassMerge`，以及随后的部署与回滚动作：

```tla
\* 正常三锁合并：必须同时满足对齐 + TLC 追平 specVer + DST 追平 codeVer
VerifiedMerge ==
    /\ prStatus = "Approved"
    /\ codeAligned
    /\ tlcPassedVer = specVer
    /\ dstPassedVer = codeVer
    /\ prStatus' = "Merged"
    /\ verifiedReleases' = verifiedReleases \cup {codeVer}
    /\ UNCHANGED <<specVer, codeVer, codeAligned, tlcPassedVer, dstPassedVer, prodVer>>

\* 紧急热修旁路合并：仅当 EnforceSpecAndDSTGate = FALSE 时可被触发
HotfixBypassMerge ==
    /\ ~EnforceSpecAndDSTGate
    /\ prStatus = "Approved"
    /\ ~(codeAligned /\ tlcPassedVer = specVer /\ dstPassedVer = codeVer)
    /\ prStatus' = "Merged"
    /\ UNCHANGED <<specVer, codeVer, codeAligned, tlcPassedVer, dstPassedVer, prodVer, verifiedReleases>>

\* 发布流水线将主干合并版本部署上生产；运维可随时回滚至任一更早的已验证版本
DeployToProd ==
    /\ prStatus = "Merged"
    /\ prodVer' = codeVer
    /\ prStatus' = "Clean"
    /\ UNCHANGED <<specVer, codeVer, codeAligned, tlcPassedVer, dstPassedVer, verifiedReleases>>

RollbackProd(v) ==
    /\ v \in verifiedReleases
    /\ v < prodVer
    /\ prodVer' = v
    /\ UNCHANGED <<specVer, codeVer, codeAligned, tlcPassedVer, dstPassedVer, prStatus, verifiedReleases>>
```

全规约守护的终极安全不变量只有一行，却直指发布治理的核心底线：

```tla
NoUnverifiedRelease ==
    prodVer \in verifiedReleases
```

![CIWorkflow.tla 双配置校验机制状态机：三锁合并路径 vs Hotfix 旁路漏洞](assets/16-from-spec-to-dst-ci/fig-02.svg)

观察 `VerifiedMerge` 与 `HotfixBypassMerge` 的唯一差别便能看清 `CIWorkflowBuggy.cfg` 与 `CIWorkflowFixed.cfg` 的开关语义：
- 当 `EnforceSpecAndDSTGate = FALSE`（`CIWorkflowBuggy.cfg`）时，团队在仓库分支保护规则里保留了「管理员或应急热修账号可强行跳过失败或未完成的 CI 检查直接合入」的后门。只要 `codeAligned`、`tlcPassedVer = specVer`、`dstPassedVer = codeVer` 三锁之中任意一锁未满足，经过人工 `ApprovePR` 后仍可触发 `HotfixBypassMerge` 进入 `Merged`，此时 `verifiedReleases` 未收录 `codeVer`，随后 `DeployToProd` 将其推上生产即瞬间击穿 `NoUnverifiedRelease`。
- 当 `EnforceSpecAndDSTGate = TRUE`（`CIWorkflowFixed.cfg`）时，`~EnforceSpecAndDSTGate` 恒为假，`HotfixBypassMerge` 在全状态空间中不可激活。唯一通往 `Merged` 的路径是 `VerifiedMerge`，且 `RollbackProd(v)` 也严格限定 `v \in verifiedReleases`，从而在数学上保证任意多轮升级与回滚后线上版本永远保持在已验证集合之中。

### 2.2 属性测试（PBT）：在实现代码与精简模型之间架起第一座桥

在 CI 三项必检机制中，第一把锁验证协议设计（TLC），第三把锁验证分布式并发交错（DST），而夹在两者之间、性价比最高的实现层日常防线，则是属性测试（Property-Based Testing，简称 PBT）。

Koen Claessen 与 John Hughes 在 ICFP 2000 提出 Haskell QuickCheck 时，改写了「测试 = 枚举输入输出样例」的传统范式[[3]](https://www.cs.tufts.edu/~nr/cs257/archive/john-hughes/quick.pdf)。工程师不再手写固定样例，而是声明普适性质（Property）与输入生成器：对任意合法字节流 $`x`$，编解码恒等性 $`\text{decode}(\text{encode}(x)) = x`$ 必须成立；对任意操作序列，底层数据结构状态必须与精简参考模型（Reference Model）同构。

David MacIver 等人开发的 Python Hypothesis 框架进一步补齐了三项工程机制[[4]](https://joss.theoj.org/papers/10.21105/joss.01891)[[13]](https://hypothesis.readthedocs.io/en/latest/)：

1. **有状态属性测试（`RuleBasedStateMachine`）**：对标 TLA+ 的 `Init / Next / Invariant`，将真实 API 封装为带前置条件的 `@rule`，配几十行内存字典参考模型作预言机与每步必检的 `@invariant`。Amazon S3 验证 Rust 存储引擎 ShardStore 时，正是借轻量化参考模型与有状态属性测试在真实异步磁盘代码里捕出大量崩溃恢复与垃圾回收竞态[[14]](https://www.amazon.science/publications/using-lightweight-formal-methods-to-validate-a-key-value-storage-node-in-amazon-s3)。
2. **集成反例收缩（Integrated Shrinking）**：所有高层对象均映射自同一段底层伪随机字节流，一旦触发违背，框架沿字节流二分裁剪，把数百步噪声调用压缩为 4–6 步极简反例，可读性直追 TLC 的最短反例 Trace[[4]](https://joss.theoj.org/papers/10.21105/joss.01891)。
3. **失败样例数据库持久化（Example Database）**：曾打崩过系统的最小反例自动落盘进回归库，后续 PR 优先重放历史反例再展开新探索，杜绝老缺陷回归[[13]](https://hypothesis.readthedocs.io/en/latest/)。

但 PBT 运行在真实线程、物理墙钟与 OS 调度器里，擅长单机状态机与编解码边界，却管不住跨节点网络分区、时钟偏斜与精确到毫秒的 GC 停顿注入。跨过这道边界，便进入确定性故障仿真（DST）的主场。

### 2.3 确定性故障仿真（DST）原理与 `tools/sim.py mini_chaos_dst` 解剖

确定性故障仿真（DST）的工程范式由 FoundationDB 确立[[10]](https://www.foundationdb.org/files/fdb-paper.pdf)[[15]](https://apple.github.io/foundationdb/testing.html)。Will Wilson 在 Strange Loop 2014 演讲中点透其设计核心[[5]](https://www.youtube.com/watch?v=4fFDFbi3toc)：将分布式系统中四个不可控熵源——物理墙钟、真随机数、OS 线程调度与真实网络/磁盘 I/O——全部抽离为可替换接口，在测试态把整个多节点集群塞进「单进程、单事件循环、单种子 PRNG、单虚拟时钟」运行，即可获得三项压倒性收益：

- **虚拟时间百倍压缩**：事件循环直接将 `now` 指针跳至下一事件时刻，无需真实休眠，数秒 CPU 即可走完真实集群数天演化[[15]](https://apple.github.io/foundationdb/testing.html)。
- **单种子 100% 字节级时间旅行**：全部延迟、丢包、GC 停顿与重启均派生自同一整数 `seed`，夜间百万种子农场抓出的稀发故障，在本地凭一颗种子即可 100% 复现并单步调试[[10]](https://www.foundationdb.org/files/fdb-paper.pdf)。
- **主动故障放大与生态演进**：FoundationDB 在关键路径埋设 `BUGGIFY` 宏（见 Will Wilson 2014 年 Strange Loop 演讲与开源实现[[5]](https://www.youtube.com/watch?v=4fFDFbi3toc)[[15]](https://apple.github.io/foundationdb/testing.html)），生产编译期恒为假，仿真期按概率主动注入小缓冲、早淘汰与延迟报文；TigerBeetle VOPR 叠加 Swarm Testing 为不同种子抽取各异故障组合，避免单一高发故障遮蔽深层活性缺陷[[11]](https://docs.tigerbeetle.com/concepts/safety/)[[16]](https://tigerbeetle.com/blog/2023-07-06-simulation-testing-for-liveness)；Tokio Turmoil 为 Rust 异步网络提供单进程确定性拓扑仿真[[17]](https://tokio.rs/blog/2023-01-03-announcing-turmoil)；Antithesis 则将确定性下沉至 Hypervisor 虚拟机层，对未改造多进程容器集群实现零侵入回放[[18]](https://antithesis.com/blog/is_something_bugging_you/)。

本书仓库在 `tools/sim.py`（第 2056–2255 行）实现了纯标准库迷你确定性仿真器 `mini_chaos_dst`，直接以 [VER-02](./02-lease-gc-fencing-tokens.md) 中 Martin Kleppmann 剖析的租约 + GC 停顿 + Fencing Token 协议为靶标[[19]](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)，将 TLA+ 规约证明与 DST 实现层缺陷排查贯通。`_run_dst_single_seed(seed, use_fencing)` 遵循四条确定性铁律：

1. **单线程离散事件内核（`DESEngine`）**：复用 [VER-08](./08-des-engine-tail-latency.md) 的最小堆内核，按 `(t, _seq)` 全序弹出事件，禁用裸线程与 `time.time()`。
2. **跨版本逐比特一致的 PRNG**：仅由 `random.Random(seed).random()`（MT19937）派生所有分布，确保 Python 3.9 与 3.12 产出逐字节一致的事件流。
3. **故障注入与续期环路联动冻结**：`Node-A` 与 `Node-B` 在 `horizon = 15.0 s`、`lease_ttl = 1.0 s` 下竞租写入；每次写入以 `gc_prob = 3.5%` 注入超租期停顿 `gc_pause ~ Uniform(1.15, 1.85) s` 并叠加 `net_delay ~ Uniform(0.02, 0.12) s`。关键在于第 2127–2130 行同步将节点的下一次续约调度推迟 `gc_pause + Uniform(0.25, 0.55) s`，真实还原 STW 停顿同时冻结业务写与续租线程的物理行为。
4. **内嵌安全预言机与 SHA-256 指纹**：Buggy 存储遇 `my_token < storage_last_writer_token` 即记录 `VIOLATION`；Fixed 存储按 `storage_max_token` 拒收陈旧写并记录 `reject`；终态对完整 `trace` 计算 SHA-256 前 16 位作字节级重放指纹。

```python
# tools/sim.py (_run_dst_single_seed 核心片段，第 2088–2126 行)
if eng.now < my_expiry:
    # 3.5% 概率注入超租约 TTL 的确定性 GC 停顿 + 20..120ms 网络延迟
    gc_pause = eng.uniform(1.15, 1.85) if eng.rand() < 0.035 else 0.0
    net_delay = eng.uniform(0.02, 0.12)
    deliver_delay = gc_pause + net_delay

    def deliver_write() -> None:
        nonlocal storage_max_token, storage_last_writer_token
        if use_fencing:
            if my_token < storage_max_token:
                trace.append(f"t={eng.now:.3f}:reject:{node}:tok={my_token}")
                return
            storage_max_token = my_token
            storage_last_writer_token = my_token
            trace.append(f"t={eng.now:.3f}:commit:{node}:tok={my_token}")
        else:
            if my_token < storage_last_writer_token:
                violations.append({
                    "time": _r2(eng.now),
                    "stale_node": node,
                    "stale_token": my_token,
                    "overwrote_token": storage_last_writer_token,
                })
                trace.append(
                    f"t={eng.now:.3f}:VIOLATION:{node}:tok={my_token}<{storage_last_writer_token}"
                )
            else:
                storage_last_writer_token = my_token
                trace.append(f"t={eng.now:.3f}:commit:{node}:tok={my_token}")
```

外层调度器 `sim_mini_chaos_dst(seed=42)` 以单个起始种子批量扫过 `total_seeds = 200` 个连续种子（42..241），同步对比 Buggy 与 Fixed 两个实现，并在抓到首个违背种子后立刻执行二次独立重放，强断言三次检验同时成立：`buggy_caught_counterexamples`、`fixed_zero_violations_200_of_200` 与 `first_counterexample_100pct_reproducible`。

---

## 第 3 章 · 机器实跑证据：CI 校验反例解剖与 DST 200 多核种子扫描

所有方法论若不接受机器实跑的检验，都只是纸上谈兵。本章给出 `CIWorkflow.tla` 与 `mini_chaos_dst` 的可直接复现 CLI 命令与完整实跑数据，逐状态步解剖 5 步校验机制失效反例，逐事件步还原 `seed = 42` 的 100% 确定性僵尸写轨迹，最后通过 1,000 种子敏感度扫参定量揭示 CI 种子预算公式与故障模型盲区。

### 3.1 `CIWorkflow.tla` 双配置 TLC 实跑与 5 步反例 Trace 解剖

在仓库根目录分别执行 Buggy 与 Fixed 两组双配置命令，即可在数秒内复现全套实跑指标：

```bash
# Buggy 配置：EnforceSpecAndDSTGate = FALSE（允许应急热修绕过三锁合入）
python3 labs/tla/run_tlc.py --spec CIWorkflow.tla --config CIWorkflowBuggy.cfg

# Fixed 配置：EnforceSpecAndDSTGate = TRUE（强制规约对齐 + TLC + DST 三锁全绿）
python3 labs/tla/run_tlc.py --spec CIWorkflow.tla --config CIWorkflowFixed.cfg
```

两组配置的真实 TLC（`tla2tools.jar v1.8.0`）实跑统计汇总如下：

| 配置名称 | 开关常量 | 预期与结果 | `returncode` | `states_generated` | `distinct_states` | 搜索深度 `depth` | 违背不变量 / 结论 |
|---|---|---|---|---|---|---|---|
| `CIWorkflowBuggy.cfg` | `MaxVer = 4`, `EnforceSpecAndDSTGate = FALSE` | 捕获反例（`violated=true`） | 12 | 54 | 41 | 5 | 违背 `NoUnverifiedRelease`（最短 5 步反例） |
| `CIWorkflowFixed.cfg` | `MaxVer = 4`, `EnforceSpecAndDSTGate = TRUE` | 全空间证明通过（`passed=true`） | 0 | 779 | 316 | 23 | `TypeOK` 与 `NoUnverifiedRelease` 全程 0 违背 |

在 `CIWorkflowBuggy.cfg` 下，TLC 甚至不需要走到多版本交替或复杂回滚，仅生成 54 个状态、访问 41 个唯一状态，就在广度优先搜索的第 5 层精准打印出了最短违背路径：

| 状态步 | 触发动作 | `specVer` | `codeVer` | `codeAligned` | `tlcPassedVer` | `dstPassedVer` | `prStatus` | `prodVer` | `verifiedReleases` | 状态演进与安全判定 |
|---|---|---|---|---|---|---|---|---|---|---|
| State 1 | `Init` | 1 | 1 | `TRUE` | 1 | 1 | `"Clean"` | 1 | `{1}` | 初始健康基线：`prodVer = 1 ∈ {1}` |
| State 2 | `EditProtocolCode` | 1 | 2 | `FALSE` | 1 | 1 | `"Open"` | 1 | `{1}` | 研发修改协议代码至 `v2`，打开 PR，对齐失效 |
| State 3 | `ApprovePR` | 1 | 2 | `FALSE` | 1 | 1 | `"Approved"` | 1 | `{1}` | 评审人人工点击批准，但三锁全停在 `v1` |
| State 4 | `HotfixBypassMerge` | 1 | 2 | `FALSE` | 1 | 1 | `"Merged"` | 1 | `{1}` | 应急旁路绕过三锁直接合入，`verifiedReleases` 未增 |
| State 5 | `DeployToProd` | 1 | 2 | `FALSE` | 1 | 1 | `"Clean"` | 2 | `{1}` | 违背 `NoUnverifiedRelease`：`2 ∉ {1}` |

![CIWorkflowBuggy.cfg 5 步最短反例：紧急 Hotfix 绕过三锁将未验证 v2 推上生产](assets/16-from-spec-to-dst-ci/fig-03.svg)

这条 5 步反例直接戳破了研发团队最常见的两个幻觉：

第一，「双人 Code Review（`ApprovePR`）不能替代形式化与仿真校验机制」。在 State 3，`prStatus` 已合法进入 `"Approved"`，满足了常见合规审计要求；但人脑无法穷举并发交错，评审人往往在应急压力下放行了 `codeVer = 2`。

第二，「一次临时旁路造成的规约漂移会永久污染后续基线」。State 5 执行 `DeployToProd` 后，`prStatus` 回到 `"Clean"`，表面风平浪静，实则约定已裂开：`specVer`、`tlcPassedVer`、`dstPassedVer` 全停在 1，`codeAligned` 为 `FALSE`，线上跑着的 `prodVer = 2` 从未进入 `verifiedReleases`。此后团队再翻看 `.tla` 规约，读到的只是脱节的历史文档。

切换到 `CIWorkflowFixed.cfg`（`EnforceSpecAndDSTGate = TRUE`）后，`HotfixBypassMerge` 被静态封死。任何把 `codeVer` 推上生产的路径都必须在 `VerifiedMerge` 前走通 `UpdateFormalSpec`、`RunTLCGate` 与 `RunDSTGate`（三者与 `ApprovePR` 可任意异步乱序完成）。TLC 在 `MaxVer = 4` 下穷举全部 779 个生成状态、316 个唯一状态（最大深度 23）——覆盖 PR 内多次追加提交、连续版本发布以及任意时刻 `RollbackProd(v)` 回滚——证明 `prodVer \in verifiedReleases` 全程零违背。

### 3.2 `tools/sim.py mini_chaos_dst` 200 多核种子扫描与 `seed=42` 逐事件复现

验证完 CI 校验状态机，我们直接运行第三把锁的核心引擎——确定性故障仿真器 `mini_chaos_dst`：

```bash
# 运行 200 种子确定性猎雷扫描并输出结构化 JSON 指标
python3 tools/sim.py mini_chaos_dst --json

# 导出手绘相变曲线 JSON 规格
python3 tools/sim.py mini_chaos_dst --export-plot figures/16-from-spec-to-dst-ci/04.json
```

执行 `python3 tools/sim.py mini_chaos_dst --seed 42` 实跑结果如下：在 `seeds = 42..241` 共 200 个独立确定性种子上，无单调 Fencing Token 校验的 Buggy 存储共被捕获 135/200 个违背种子（单种子命中率 67.5%）；开启单调高水位栅栏校验的 Fixed 存储实现 0/200 违背（`fixed_violating_seeds = 0`）。整个 200 种子全量扫描外加二次重放校验，在普通笔记本单核 CPU 上不到半秒钟即全部跑完——折合模拟了 $`200 \times 2 \times 15\text{ s} = 6,000\text{ s}`$（100 分钟）的分布式并发运行时间，加速比超过百倍。

![确定性故障仿真（DST）200 多核种子扫描：Buggy 反例捕获 vs Fixed 零违背](assets/16-from-spec-to-dst-ci/fig-04.svg)

图中的两条累计捕获曲线形成了极鲜明的剪刀差：红色 Buggy 曲线从第 1 个种子（`seed = 42`）便瞬间越过「首个反例捕获线」，随后以近乎恒定的斜率（约 0.675 违背/种子）一路攀升至第 200 个种子的 135；绿色 Fixed 曲线始终紧贴横轴 `y = 0`，在长达 200 个随机种子、数万次租约轮转与上千次超长 GC 停顿冲击下纹丝不动。

更值得细看的是 DST 区别于传统混沌测试的王牌能力——单种子 100% 字节级复现。针对首个违背种子 `seed = 42`，我们把虚拟事件循环弹出的真实轨迹逐行展开，对比 Buggy 与 Fixed 在完全相同的虚拟时间戳与完全相同的随机故障注入下的分叉瞬间：

| 虚拟时间 `t`（s） | 事件与角色 | 持有令牌 `tok` | Buggy 无栅栏存储行为 | Fixed 单调 Fencing Token 行为 |
|---|---|---|---|---|
| 0.110 | `acquire:Node-B` | 1 | `Node-B` 首获租约（到期 1.110 s） | 完全相同 |
| 0.152 → 1.192 | `Node-B` 完成首写与 3 次续约（连续 4 次 `commit`） | 1 | 正常提交，存储水位 1 | 完全相同，高水位 `max=1` |
| 1.576 | `acquire:Node-B`（到期 2.576 s） | 1 | `Node-B` 续约后封装写包，触发 `gc_pause + net_delay = 1.804 s`，进程与续约环路同步冻结 | 完全相同（相同种子注入相同 1.804 s 停顿） |
| 2.601 | `acquire:Node-A` | 2 | `2.601 > 2.576` 租约超时，`Node-A` 合法抢租并获新令牌 2 | 完全相同 |
| 2.631 / 3.206 | `commit:Node-A`（两次） | 2 | `Node-A` 两次落盘，存储最新写者令牌更新为 2 | 完全相同，高水位升至 `max=2` |
| 3.380 | `Node-B` 迟到写包抵达存储 | 1 | `VIOLATION:Node-B:tok=1<2`，旧主覆写新主数据（首例违背时间 3.38 s） | `reject:Node-B:tok=1`，因 `1 < max(2)` 原子拒收，数据完好 |
| 11.382 | `Node-A` 另一轮停顿后迟到写包抵达 | 2 | 再次触发 `VIOLATION:Node-A:tok=2<3`，同一 15 秒视野内两次损坏 | `reject:Node-A:tok=2`，因 `2 < max(3)` 再次拦截，全程 0 违背 |
| 结束 | 全轨迹 SHA-256 截断摘要 | — | `30f258769bc08de4`（独立重放 100% 字节一致） | `e3bc186821594690`（独立重放 100% 字节一致） |

请注意 `seed = 42` 在 Buggy 模式下不仅暴露了 t = 3.380 s 的首例违背（`stale_node = "Node-B"`，`stale_token = 1`，`overwrote_token = 2`），还会在 t = 11.382 s 抓出角色反转后的第二例违背（`Node-A` 持旧令牌 2 覆写新主 `tok = 3`）。而在开启单调 Fencing Token 后，仿真器用同一颗种子 42 重放了完全一致的故障风暴，在 t = 3.380 s 与 t = 11.382 s 两次精准验证了存储栅栏的拦截逻辑。这正是 FoundationDB 团队所称的「修完 Bug 之后，只需用原来的失败种子重跑一次，无需在测试机房苦等三天祈祷它不再出现」[[15]](https://apple.github.io/foundationdb/testing.html)。

### 3.3 五类跨层验证手段的工程能力对照

把 TLA+ / TLC、属性测试 PBT、进程内 DST、全系统确定性仿真与黑盒混沌 / Jepsen 放在同一张工程坐标纸上对照，可以清晰看出为什么任何成熟的高可用团队都不应该在它们之间做「非此即彼」的押注：

![五类跨层验证手段工程对照：从数学抽象到真实集群的成本与捕虫边界](assets/16-from-spec-to-dst-ci/fig-05.svg)

观察五列维度的权衡梯度，一条清晰的成本-覆盖规律浮出水面：

- **向左移动（TLA+ / PBT / 进程内 DST）**，控制力更强、运行更快、确定性复现率达到 100%，但需要付出「抽离抽象边界」的前期建模或接口解耦成本；
- **向右移动（全系统仿真 / 黑盒 Jepsen）**，越来越逼近真实内核、真实文件系统与真实运维脚本，无需改造业务源码即可验证端到端真实性，但单次运行成本从毫秒/秒级跃升至分钟/小时级，且非确定性复现阻力急剧增大[[18]](https://antithesis.com/blog/is_something_bugging_you/)[[7]](https://jepsen.io/analyses)。

因此，高性价比的工程策略永远是把最左三层（TLA+ + PBT + 进程内 DST）做成每次 PR 同步拦截的「高频快筛」，把右侧两层（大规模夜间种子农场 / 全系统仿真 / Jepsen 验收）做成发版前的「深海捕网」。

### 3.4 种子预算与故障注入强度敏感度：为什么错误的故障模型会跑出 0% 假绿

把 DST 真正接进 CI 流水线时，工程团队立刻会面临一个极具现实意义的量化问题：每次 PR 同步校验机制究竟应该跑多少个种子？跑 5 个够不够？跑 200 个会不会拖慢 CI 吞吐？更重要的是，如果故障注入概率设置不当，或者漏注入了某一类故障，200 种子全绿到底意味着多高的置信度？

设某类潜伏并发缺陷在单个独立确定性种子中被触发的真实概率为 $`p`$，则在预算 $`N`$ 个独立种子上「至少捕获 1 例反例」的概率服从几何分布互补公式：

$$
P(\text{至少捕获 1 例}) = 1 - (1 - p)^N
$$

若要求 CI 校验对该类缺陷的检出置信度达到目标水平 $`1 - \alpha`$（例如 $`99\%`$，即 $`\alpha = 0.01`$），所需的最小种子预算 $`N_{1-\alpha}`$ 满足：

$$
N_{1-\alpha} = \left\lceil \frac{\ln \alpha}{\ln(1 - p)} \right\rceil
$$

为了拿到严格实跑的参数曲线而非纸面臆测，我们直接复用 `tools/sim.py` 的 `_run_dst_single_seed` 逻辑，把扫描视野扩展到 `seeds = 42..1041` 共 1,000 个独立种子，分别测定 `gc_prob = 3.5%`、1.5%、0.5%、0.2% 四档故障注入强度下的经验单种子命中率 $`\hat{p}`$，同时构造了一组对照实验：把 `gc_prob` 设为 0%，单独把网络传输延迟上界 `net_hi` 从 0.12 s 一路暴力拉升至 0.50 s、1.00 s、1.15 s、1.30 s、1.60 s 与 2.00 s（超出 1.0 s 租约 TTL 一倍），并在 Fixed 模式下复核全部 1,000 种子零违背。实测数据汇总如下：

| 故障注入场景 | 1,000 种子实测命中率 $`\hat{p}`$ | 200 种子（42..241）命中数 | `N = 5` 检出率 | `N = 20` 检出率 | `N = 50` 检出率 | `N = 100` 检出率 | 达 99% 检出最小预算 $`N_{99}`$ |
|---|---|---|---|---|---|---|---|
| `gc_prob = 3.5%`（默认 Buggify 强度） | 68.00% | `135 / 200`（67.5%） | 99.66% | 100.00% | 100.00% | 100.00% | 5 seeds |
| `gc_prob = 1.5%`（中频注入） | 36.50% | `76 / 200`（38.0%） | 89.68% | 99.99% | 100.00% | 100.00% | 11 seeds |
| `gc_prob = 0.5%`（低频注入） | 13.60% | `33 / 200`（16.5%） | 51.85% | 94.63% | 99.93% | 100.00% | 32 seeds |
| `gc_prob = 0.2%`（稀发长尾故障） | 5.60% | `14 / 200`（7.0%） | 25.03% | 68.42% | 94.39% | 99.69% | 80 seeds |
| `gc_prob = 0%` + `net_hi = 2.00 s`（仅注写延迟） | 0.00% | `0 / 200`（0.0%） | 0.00% | 0.00% | 0.00% | 0.00% | $`\infty`$（完全盲区） |

![DST 种子预算与故障注入强度敏感度：检出概率曲线与盲区警报](assets/16-from-spec-to-dst-ci/fig-06.svg)

这张实跑敏感度图揭示了两条 DST 落地铁律：

- **Buggify 故障放大直接决定 CI 算力的数量级成本**：当注入概率贴近生产稀发频率（`gc_prob = 0.2%`）时，单种子命中率仅 5.60%，需 80 个种子才跨过 99% 检出门槛；按 Buggify 思路将仿真停顿概率放大至 3.5% 后，单种子命中率升至 68.00%，仅 5 个种子即可达到 99.66% 置信度（算力节约 16 倍），200 种子预算足以在单次 PR 中稳定捕获各类稀发交错[[10]](https://www.foundationdb.org/files/fdb-paper.pdf)[[16]](https://tigerbeetle.com/blog/2023-07-06-simulation-testing-for-liveness)。
- **故障模型存在盲区时，跑再多种子也会给出 0% 假绿**：对照实验中哪怕把写报文网络延迟拉大至 2.0 s（两倍于 1.0 s 租约 TTL），200 个种子仍 0/200 漏检。原因在于 `gc_prob = 0` 时，持租节点每 0.25–0.55 s 准时续约，全仿真 15 秒内租约从未易主、`token_seq` 始终停在 1，迟到报文根本遇不到新主写入的 `tok = 2`。唯有注入冻结续约环路的 STW 停顿（或针对锁服务心跳的单向分区），租约才会易主并暴露缺陷——因此必须先借 TLA+ 看清协议失效的前置条件，再设计 DST 故障注入器覆盖面。

---

## 第 4 章 · 抽象边界、防规约漂移机制与生产 CI 保护机制

走到全书正文最后一章，我们必须对本章两套模型与整套跨层验证体系给出最诚实的边界盘点：哪些隐患是它们证明过的，哪些隐患依然潜伏在模型之外，以及如何把这套能力稳稳架进真实研发组织的 CI/CD 基础设施中。

### 4.1 `CIWorkflow.tla` 与 `mini_chaos_dst` 的诚实抽象边界

`labs/tla/CIWorkflow.tla` 用 779 个生成状态证明了禁用旁路时 `prodVer \in verifiedReleases` 恒成立，但依赖四项模型外假设：

1. **`codeAligned` 信号的真实性**：模型将 `UpdateFormalSpec` 视为同步对齐，但真实仓库中仅凭文件修改时间无法防止敷衍改注释，必须以自动化 Trace 校验保证语义一致。
2. **校验机制覆盖界限与流水线自依赖**：TLC 受限于有限模型界，DST 受限于故障模型覆盖度；且若 CI/CD 自身与故障业务共用故障域，事故期无法触发发布或回滚反而会倒逼线下绕过（见 [PLT-05｜CI/CD 流水线可用性与自依赖破局](https://zyaochen.github.io/sre-platform/05-cicd-pipeline-resilience/)）。
3. **滚动灰度期双版本混跑**：模型以单标量 `prodVer` 表示线上版本，未刻画金丝雀阶段 `v1` 与 `v2` 共存互发 RPC 的协议兼容风险（须叠加 [VER-06](./06-config-rollout-poison-pill.md) 的分批灰度校验机制）。
4. **多 PR 并发合入语义冲突**：模型假定单主线顺序合入；千人仓库须配 Merge Queue 将协议变更串行化后再跑最终三锁检查。

同样，将 `tools/sim.py mini_chaos_dst` 推广至生产级 DST 时须正视四类「确定性泄漏」与抽象边界：

1. **隐性非确定性源**：业务代码若悄悄依赖哈希表随机盐（`PYTHONHASHSEED`、Go `map` 遍历）、`CLOCK_REALTIME`、裸线程池或异构 CPU 浮点舍入，同一种子会走出分叉路径。生产须靠静态 lint 禁裸调用，并在 CI 定期跑「同种子双跑哈希比对」自检。
2. **模拟 I/O 与真实内核偏差**：虚拟网络与磁盘不覆盖 Linux `page cache` 在 `fsync` 失败后的脏页丢弃、NVMe 掉电乱序落盘与网卡驱动异常。
3. **闭源与外部托管依赖**：强依赖闭源数据库或云托管队列时，单进程改造代价过高，须改用接口 Mock + Trace 校验，或下沉至 Antithesis 这类 Hypervisor 全系统确定性仿真[[18]](https://antithesis.com/blog/is_something_bugging_you/)。
4. **活性验证需要静默恢复窗**：持续高频注错会令系统忙于反复选主而掩盖真实活锁；TigerBeetle 实践表明，每轮风暴后必须留出无故障静默期（Quiescence Window）检验集群能否在有界虚拟时间内重新收敛[[16]](https://tigerbeetle.com/blog/2023-07-06-simulation-testing-for-liveness)。

### 4.2 缝合规约漂移的四项工业级工程机制

工业界已沉淀出四项防漂移工程机制，将 `codeAligned` 落实为机器可审计信号：

1. **模型驱动测试生成与轨迹校验（借鉴 MongoDB eXtreme Modelling 经验）**：Davis 等人在 PVLDB 2020 论文中如实报告了两种路线的分野——在 MongoDB Server 上直接用抽象 TLA+ 规约对生产日志做模型驱动轨迹校验（MBTC）受限于抽象层与并发日志对齐成本而难以规模化落地，反而是从 TLA+ 模型自动生成操作序列来驱动真实实现测试（MBTCG，用于 Realm Sync）取得了显著成效[[12]](https://www.vldb.org/pvldb/vol13/p1346-davis.pdf)。实践中可优先把 TLA+ 规约用于生成协议级边界测试序列，在状态转移粒度可控的核心模块再辅以轻量结构化 Trace 校验。
2. **Spec-in-Repo 与路径绑定触发**：将 `.tla`、`.cfg`、`run_tlc.py` 与 DST 套件同仓管理；仅当 PR 触碰 `consensus/`、`failover/`、`lease/` 等核心协议路径时拉起三项必检机制，兼顾安全与常规迭代吞吐。
3. **三层分级 CI 自动化回归流水线**：
   - **PR 同步必检机制（< 3 分钟，阻塞合入）**：重放全部历史失败种子回归库、跑核心 TLA+ 双配置 TLC、Hypothesis 有状态 PBT 与 50–200 个高强度 Buggify DST 种子，并在分支保护上关闭绕过必检项权限。
   - **夜间大规模种子回归集群（Nightly，数万至百万种子）**：用 Swarm Testing 批量扫参并抽样执行双跑哈希确定性自检；捕获新反例后自动提单并将种子写回 PR 回归库。
   - **发版前真实集群验收（Pre-Release）**：结合 Jepsen 黑盒分区/时钟测试与受控混沌演练（见 [PLT-17｜混沌工程实验设计与安全保护](https://zyaochen.github.io/sre-platform/17-chaos-engineering-game-days/) 与 [SRE-16｜演练与混沌工程：从 game day 到持续验证](https://zyaochen.github.io/sre-runbook/16-chaos-drills/)），补足真实内核与硬件异常。
4. **应急 Break-Glass 可追溯流程**：把 `RollbackProd(v)` 做成零审批阻塞延迟的一等止损能力，回滚至 `verifiedReleases` 内历史版本秒级生效（契合 [SRE-09｜变更是头号故障源：发布、灰度、回滚与冻结](https://zyaochen.github.io/sre-runbook/09-change-management/)）；若必须前向热修，仅允许通过带强审计工单的临时分支发布，并自动挂载 24 小时内补齐规约与 DST 验证的强制阻塞任务，杜绝无痕漂移。

### 4.3 与 12 本 SRE 正传及编外体系的双向锚点

本章作为《可靠性形式化验证与故障仿真》全书双验证轴的收官正文，将前 15 章的协议模型与仿真实验正式接入了交付流水线与组织工程体系。下表列出本章核心机制与系列其他专著的精确回链，便于在落地时按图索骥：

| 本章验证主题 | 关联专著与章节 | 协同阅读重点 |
|---|---|---|
| TLA+、DST 与 Jepsen 验钞机谱系 | [DIST-18｜分布式算法的验钞机：TLA+、确定性仿真与 Jepsen](https://zyaochen.github.io/distributed-algorithms/18-verification-testing/) | 对照共识算法层的形式化与黑盒线性一致校验历史 |
| 租约、GC 停顿与单调 Fencing Token | [DATA-07｜物理时钟、租约与脑裂防护](https://zyaochen.github.io/sre-data/07-clock-lease-fencing/) 与 [VER-02](./02-lease-gc-fencing-tokens.md) | 把 `mini_chaos_dst` 仿真验证靶标回链至真实数据库与协调服务存储面校验 |
| 发布校验与变更止损回滚 | [SRE-09｜变更是头号故障源：发布、灰度、回滚与冻结](https://zyaochen.github.io/sre-runbook/09-change-management/) | 对照 `CIWorkflow.tla` 中 `RollbackProd(v)` 与灰度发布风险控制 |
| CI/CD 流水线自依赖破局 | [PLT-05｜CI/CD 流水线可用性与自依赖破局](https://zyaochen.github.io/sre-platform/05-cicd-pipeline-resilience/) 与 [DRILL-07｜IaC 爆炸半径、多集群升级与零依赖冷启动五题推演](https://zyaochen.github.io/sre-review-drills/07-platform-iac-cold-start/) | 防止三项必检机制在控制面故障期间演变为自锁瓶颈 |
| 生产混沌实验与持续验证 | [PLT-17｜混沌工程实验设计与安全保护](https://zyaochen.github.io/sre-platform/17-chaos-engineering-game-days/) 与 [SRE-16｜演练与混沌工程：从 game day 到持续验证](https://zyaochen.github.io/sre-runbook/16-chaos-drills/) | 把进程内 DST 与真实集群稳态假说混沌演练拼成全链路防线 |
| 变更绕过校验引发的真实灾难 | [PM-19｜Knight Capital 2012 45 分钟崩盘](https://zyaochen.github.io/outage-anatomy/19-knight-capital-2012-deploy/) 与 [PM-18｜CrowdStrike 2024 全球蓝屏](https://zyaochen.github.io/outage-anatomy/18-crowdstrike-2024-kernel-bsod/) | 历史级反面教材：为何任何跳过验证链路的应急发布或通道下发终将反噬 |

到此为止，我们完成了从设计期数学规约（TLA+）、模块级属性测试（PBT）、系统级确定性故障仿真（DST）到交付期不可绕过 CI 三项必检机制的全链路合龙。下一篇 [VER-17｜索引](./17-verification-atlas-index.md) 将把全书 9 套 TLA+ 双配置实跑验证清单、10 个 DES 仿真相变阈值与跨层验证方法选型决策树浓缩为一张可直接随手翻查的工程图谱。

---

## 参考文献

[1] Chris Newcombe, Tim Rath, Fan Zhang, Bogdan Munteanu, Marc Brooker, Michael Deardeuff. *How Amazon Web Services Uses Formal Methods*. Communications of the ACM, Vol. 58, No. 4, pp. 66–73, April 2015. [https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)

[2] Ron Pressler. *TLA+ in Practice and Theory, Part 1: The Principles of TLA+*. Parallel Universe / Personal Technical Series. [https://pron.github.io/posts/tlaplus_part1](https://pron.github.io/posts/tlaplus_part1)

[3] Koen Claessen, John Hughes. *QuickCheck: A Lightweight Tool for Random Testing of Haskell Programs*. Proceedings of the Fifth ACM SIGPLAN International Conference on Functional Programming (ICFP '00), pp. 268–279, 2000. [https://www.cs.tufts.edu/~nr/cs257/archive/john-hughes/quick.pdf](https://www.cs.tufts.edu/~nr/cs257/archive/john-hughes/quick.pdf)

[4] David R. MacIver, Zac Hatfield-Dodds, and Many Contributors. *Hypothesis: A new approach to property-based testing*. Journal of Open Source Software (JOSS), 4(43), 1891, 2019. [https://joss.theoj.org/papers/10.21105/joss.01891](https://joss.theoj.org/papers/10.21105/joss.01891)

[5] Will Wilson. *Testing Distributed Systems w/ Deterministic Simulation*. Strange Loop Conference, 2014. [https://www.youtube.com/watch?v=4fFDFbi3toc](https://www.youtube.com/watch?v=4fFDFbi3toc)

[6] Kyle Kingsbury. *Strong Consistency Models*. Jepsen.io. [https://jepsen.io/consistency](https://jepsen.io/consistency)

[7] Kyle Kingsbury. *Distributed Systems Safety Research Analyses*. Jepsen.io. [https://jepsen.io/analyses](https://jepsen.io/analyses)

[8] Leslie Lamport. *Specifying Systems: The TLA+ Language and Tools for Hardware and Software Engineers*. Addison-Wesley, 2002. [https://lamport.azurewebsites.net/tla/book.html](https://lamport.azurewebsites.net/tla/book.html)

[9] Leslie Lamport, Yuan Yu. *The TLC Model Checker*. Microsoft Research / TLA+ Official Site. [https://lamport.azurewebsites.net/tla/tools.html](https://lamport.azurewebsites.net/tla/tools.html)

[10] Jingyu Zhou, Meng Xu, Alexander Shraer, et al. *FoundationDB: A Distributed Unbundled Transactional Key Value Store*. Proceedings of the 2021 International Conference on Management of Data (SIGMOD '21), 2021. [https://www.foundationdb.org/files/fdb-paper.pdf](https://www.foundationdb.org/files/fdb-paper.pdf)

[11] TigerBeetle Official Documentation. *VOPR: Deterministic Simulation Testing*. TigerBeetle Project. [https://docs.tigerbeetle.com/concepts/safety/](https://docs.tigerbeetle.com/concepts/safety/)

[12] A. Jesse Jiryu Davis, Max Hirschhorn, Judah Schvimer. *eXtreme Modelling in Practice*. Proceedings of the VLDB Endowment (PVLDB), Vol. 13, No. 9, pp. 1346–1358, 2020. [https://www.vldb.org/pvldb/vol13/p1346-davis.pdf](https://www.vldb.org/pvldb/vol13/p1346-davis.pdf)

[13] Hypothesis Official Documentation. *Hypothesis: Stateful Testing, Shrinking, and Example Database*. HypothesisWorks. [https://hypothesis.readthedocs.io/en/latest/](https://hypothesis.readthedocs.io/en/latest/)

[14] James Bornholt, Rajeev Joshi, Vytautas Astrauskas, et al. *Using Lightweight Formal Methods to Validate a Key-Value Storage Node in Amazon S3*. Proceedings of the ACM SIGOPS 28th Symposium on Operating Systems Principles (SOSP '21), 2021. [https://www.amazon.science/publications/using-lightweight-formal-methods-to-validate-a-key-value-storage-node-in-amazon-s3](https://www.amazon.science/publications/using-lightweight-formal-methods-to-validate-a-key-value-storage-node-in-amazon-s3)

[15] FoundationDB Official Documentation. *Simulation and Testing*. Apple / FoundationDB Project. [https://apple.github.io/foundationdb/testing.html](https://apple.github.io/foundationdb/testing.html)

[16] TigerBeetle Engineering Blog. *Simulation Testing for Liveness*. TigerBeetle, July 2023. [https://tigerbeetle.com/blog/2023-07-06-simulation-testing-for-liveness](https://tigerbeetle.com/blog/2023-07-06-simulation-testing-for-liveness)

[17] Tokio Project. *Announcing Turmoil: Deterministic Simulation Testing for Distributed Systems in Rust*. Tokio Official Blog, January 2023. [https://tokio.rs/blog/2023-01-03-announcing-turmoil](https://tokio.rs/blog/2023-01-03-announcing-turmoil)

[18] Will Wilson. *Is Something Bugging You?* Antithesis Engineering Blog. [https://antithesis.com/blog/is_something_bugging_you/](https://antithesis.com/blog/is_something_bugging_you/)

[19] Martin Kleppmann. *How to do distributed locking*. Martin Kleppmann's Blog, February 2016. [https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)

---

上一篇：[VER-15](./15-ai-cluster-ettr-inference-des.md) · [目录](./README.md) · 下一篇：[VER-18](./18-byzantine-agent-arbitration-tla.md)
