# VER-17｜索引｜10 套 TLA+ 验证清单、11 个 DES 相变阈值速查与方法选型树

> 架构评审会里最昂贵的幻觉，是把「白板上看起来没问题」当成「并发交错与过载相变下真的不会坏」。全书十七篇正文（`VER-01`–`VER-16` 与 `VER-18`）把分布式的安全证明与排队动力学拆进两条零商业依赖的机器验证轴：10 套双配置 TLA+ 状态机（20 个 `.cfg`）用广度优先搜索在 5–9 步内把脑裂、僵尸写、异常配置扩散、证书自锁、热修旁路与拜占庭多 Agent 多数票误杀抓出确定性反例，再以 26,529 个生成状态的穷举证明修复边界；11 个纯 Python 标准库离散事件仿真器（`tools/sim.py`）用确定性优先队列与 MT19937 伪随机数复现重尾排空、重试滞回锁死、连接池僵尸、缓存惊群、HPA 锯齿振荡、洗牌分片爆炸半径、万卡训推抢占以及多 Agent 防欺骗仲裁的精确相变拐点。本总索引将全部实跑数据、判据公式、四层验证方法选型决策树，以及编外体系与十二卷 SRE 正传的全景互链压缩为一份可随时反查的工程总手册。

## 核心结论

- **全书以 10 套 TLA+ 规约（20 个配置）与 11 个纯标准库 DES 仿真完成双轴机器实证**：十七篇正文合计约 55.4 万字符、102 张手绘矢量图与 311 条次权威文献引用；加上本索引卷（6 张全景图与 19 条核心文献），全书 18 篇共计 108 张原生 SVG，所有 TLA+ 反例、穷举状态数、DES 相变指标与 SVG 均可通过仓库内置 CLI 在本机一键复现。
- **状态机缺陷在广度优先 5–9 步内即暴露，修复后全部在数秒内完成全空间证明**：运行 `python3 labs/tla/run_tlc.py --verify`（基于 `tla2tools.jar v1.8.0`[[1]](https://lamport.azurewebsites.net/tla/book.html)[[2]](https://lamport.azurewebsites.net/tla/tools.html)），10 套 Buggy 配置合计仅生成 1,065 个状态（唯一状态 595 个）即 100% 违背各自安全不变量（退出码 12），最短反例长度全部落在 5 步至 9 步之间；开启对应架构防线后，10 套 Fixed 配置合计穷举 26,529 个生成状态（唯一状态 5,979 个，最大深度 25），全程零违背通过（退出码 0）。
- **纯标准库 DES 仿真把「直觉定性争论」转化为 11 组可断言的相变阈值**：运行 `python3 tools/sim.py --verify-all`（默认 `--seed 42`），11 个仿真器 11/11 断言全绿，量化揭露了无界重试令恢复后 Goodput 跌至 0.0%、无 Deadline 传播令僵尸请求占比高达 100.0%、同步 TTL 惊群将 DB 推至 81 req/s（`P999 = 844.92 ms`）、激进 HPA 在 75 秒总滞后下折返 4 次产生 123 pods 变更、固定分片令异常配置邻租户 `P99` 飙至 6950.58 ms、PD 共置令长 Prompt 突发期 `TPOT P99` 劣化至 508.38 ms/token，以及高共模（$`\beta = 0.35`$）下同质 3-Agent 多数投票误杀率飙升至 57.4% 等真实动力学悬崖。
- **单测、TLA+、DES 与确定性故障仿真（DST）各守不可替代的抽象层，工具错配是最大的成本黑洞**：单测与属性测试（PBT）[[3]](https://www.cs.tufts.edu/~nr/cs257/archive/john-hughes/quick.pdf)[[4]](https://joss.theoj.org/papers/10.21105/joss.01891)负责单机确定性逻辑与编解码边界；TLA+ 用 1–3 天百行规约斩断并发协议的安全硬伤[[5]](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)[[6]](https://pron.github.io/posts/tlaplus_part1)；纯 stdlib DES 用 1–2 天锁定排队拥塞与反馈控制的相变参数；只有高频迭代的核心存储、共识或调度基础设施才值得投入数周构建 FoundationDB / TigerBeetle 风格的单进程 DST[[7]](https://www.foundationdb.org/files/fdb-paper.pdf)[[8]](https://docs.tigerbeetle.com/concepts/safety/)，并配合 Trace 校验[[9]](https://www.vldb.org/pvldb/vol13/p1346-davis.pdf)与三锁 CI 校验堵死规约漂移。
- **本卷为四卷 SRE 编外体系的收官卷，与十二卷 SRE 正传构成 16 卷立体互链完整链路**：遇到协议起源查《分布式算法演进录》，遇到真实跨层雪崩查《世界级生产事故解剖录》，准备架构评审与白板定量推演查《SRE 架构评审与故障推演》，需要机器级反例证明与相变仿真用本卷，最终回到十二卷 SRE 正传落地告警、参数与值班 Runbook。

### 全书验证资产统计总览卡

| 资产维度 | 实测规模与精确口径 | 一键验证与复现命令 |
|---|---|---|
| 篇目结构 | 总览 `VER-00` + 三阶段正文 17 篇（`VER-01`–`VER-16`、`VER-18`）+ 总索引 `VER-17` | `python3 tools/check_book.py --all` |
| 正文体量（17 篇正文） | 17 篇正文合计约 55.4 万字符，篇均约 3.26 万字符 | 校验机制阈值 `[20,000, 44,000]` 字符 |
| TLA+ 形式化状态机 | 10 份 `.tla` 规约（合计 1,682 行）× 20 份 `.cfg`（10 Buggy + 10 Fixed） | `python3 labs/tla/run_tlc.py --verify` |
| TLC 状态空间实跑汇总 | Buggy 合计 1,065 生成 / 595 唯一（5–9 步全违背）；Fixed 合计 26,529 生成 / 5,979 唯一（0 违背） | 基于 `tla2tools.jar v1.8.0`（SHA-256 校验） |
| 离散事件仿真内核与子命令 | `tools/sim.py`（纯 Python 3 标准库），注册 11 个仿真器 | `python3 tools/sim.py --verify-all` |
| 确定性手绘矢量配图 | 全书 18 篇 × 6 张 = 108 张纯标准库 Excalidraw 风格原生 SVG | `python3 tools/sketch_svg.py --check` |
| 权威文献引用 | 正文 17 篇合计 311 条次引用 + 本索引 19 条核心文献（共 330 条次），全部 1:1 严格对账 | `check_book.py` 自动核验 `[[n]](url)` |
| 跨书立体互链 | 覆盖 12 本正传与编外姊妹书的精确回链 | `check_book.py` 自动校验 `VER` 跨书链接 |

![全书双轴三阶段全景：9 套 TLA+ 规约与 10 个 DES 仿真如何拼成机器验证完整链路](assets/17-verification-atlas-index/fig-01.svg)

---

## 第 1 章 · 10 套 TLA+ 双配置（20 个 `.cfg`）机器实跑验证清单

形式化方法在工程团队中落地失败的首要原因，是把 TLA+ 写成「只给数学家看、只有理想通过路径」的静态论文附录。全书从 [VER-01](./01-why-formal-and-tlc-workflow.md) 确立了一套贯穿全部 10 套规约的工程纪律——双配置对照检验（Dual-Config Checking）：同一份 `.tla` 状态机通过一个显式布尔常量开关（例如 `UseQuorumEpoch`、`EnableFencing`、`EnableCanaryGate`、`UseSignedProbeGate`）派生出两份模型配置文件：

- **Buggy 配置（开关置 `FALSE`）**：必须被 TLC 广度优先搜索（BFS）稳定击穿，返回退出码 12，并打印出确定性的最短违背路径（Counterexample Trace）。如果一份 Buggy 配置竟然跑出 PASS，说明规约本身建模过松、故障动作未被启用，或者不变量写得太弱以至于沦为同义反复（Vacuous Truth）。
- **Fixed 配置（开关置 `TRUE`）**：在完全相同的状态空间边界（如 `MaxEpoch`、`MaxToken`、`MaxVer`、`MaxCrashes`、`MaxByzantine`）下，TLC 必须穷举遍历每一条可达路径并返回退出码 0，以机器证明开启防线后目标安全不变量（Safety Invariant）与类型不变量（`TypeOK`）全程零违背。

### 1.1 10 套 TLA+ 双配置机器实跑全景总表

下表全部数据严格采自本仓 `labs/tla/run_tlc.py --verify` 调用官方 `tla2tools.jar v1.8.0` 的实跑输出，未做任何人工估算或四舍五入：

| 篇号 | 规约文件（行数） | 防线开关与模型界 | 核心安全不变量 | Buggy 生成 / 唯一 / 深度（最短步） | Fixed 生成 / 唯一 / 深度 | 阻断的生产故障类型 |
|---|---|---|---|---|---|---|
| [VER-01](./01-why-formal-and-tlc-workflow.md) | `SimpleFailover.tla`（151 行） | `UseQuorumEpoch` (`MaxEpoch = 2`) | `SingleLeaderSafety` | 39 / 20 / 5（5 步） | 1,435 / 404 / 16 | 心跳假超时触发的双主脑裂 |
| [VER-02](./02-lease-gc-fencing-tokens.md) | `LeaseFencing.tla`（127 行） | `EnableFencing` (`MaxToken = 3`) | `NoStaleWrite` | 218 / 167 / 9（9 步） | 803 / 421 / 13 | GC 停顿越过租约后的旧主僵尸写 |
| [VER-03](./03-region-failover-split-brain.md) | `RegionFailover.tla`（178 行） | `UseWitnessQuorum` (`MaxEpoch = 2`) | `SingleActiveRegion` | 59 / 26 / 5（5 步） | 4,509 / 968 / 23 | 跨区光缆闪断下的双区各自升主 |
| [VER-04](./04-dual-write-online-migration.md) | `DualWriteMigration.tla`（109 行） | `EnableVersionCAS` (`MaxVer = 3`) | `NoDataRegression` | 71 / 47 / 5（5 步） | 2,350 / 650 / 13 | 历史回填旧快照覆写在线新双写 |
| [VER-05](./05-2pc-saga-idempotent-workflow.md) | `SagaCompensation.tla`（274 行） | `EnableIdempotentLog` (`MaxCrashes = 4, MaxOps = 2`) | `ConsistentOutcome` | 22 / 19 / 7（7 步） | 181 / 126 / 19 | 编排器崩溃重入引发的重复扣款与漏补偿 |
| [VER-06](./06-config-rollout-poison-pill.md) | `ConfigRollout.tla`（149 行） | `EnableCanaryGate` (`MaxVer = 4`) | `NoGlobalOutage` | 28 / 22 / 5（5 步） | 162 / 127 / 25 | 异常配置绕过金丝雀直推全网单元 |
| [VER-07](./07-cert-rotation-webhook-lockout.md) | `CertRotationLock.tla`（174 行） | `EnableDualRootEscape` (`MaxCA = 3`) | `NoClusterLockout` | 6 / 5 / 5（5 步） | 479 / 146 / 24 | 单步替换 CA 根证书与 Webhook 环路自锁 |
| [VER-14](./14-cell-failover-shuffle-sharding.md) | `CellRouting.tla`（134 行） | `EnableEpochDrain` (`MaxEpoch = 3`) | `ExclusiveTenantRouting` | 71 / 36 / 5（5 步） | 661 / 201 / 11 | 路由异步收敛窗内的跨 Cell 同租户双写 |
| [VER-16](./16-from-spec-to-dst-ci.md) | `CIWorkflow.tla`（139 行） | `EnforceSpecAndDSTGate` (`MaxVer = 4`) | `NoUnverifiedRelease` | 54 / 41 / 5（5 步） | 779 / 316 / 23 | 紧急热修旁路绕过规约、TLC 与 DST 上线 |
| [VER-18](./18-byzantine-agent-arbitration-tla.md) | `AgentArbiter.tla`（247 行） | `UseSignedProbeGate` (`MaxEpoch = 2, MaxByzantine = 1`) | `NoUnsafeDestructiveAction` | 497 / 212 / 5（5 步） | 15,170 / 2,620 / 12 | 拜占庭注入与噪声节点凑齐 2/3 多数票误执行高危操作 |
| 合计（10 套 / 20 配置） | 10 份 `.tla`（1,682 行） | 10 个防线布尔开关 | 10 条核心 Safety 不变量 | 1,065 / 595 / 深度 5–9 | 26,529 / 5,979 / 深度 11–25 | 全套 20 配置机器断言 100% 匹配预期 |

![9 套 TLA+ 双配置（18 .cfg）机器实跑总表：Buggy 反例深度 vs Fixed 穷举规模](assets/17-verification-atlas-index/fig-02.svg)

观察上表可见一条共同规律：全部 10 套 Buggy 配置均表现出「极浅即崩」——8 套在第 5 步（4 次状态转移）即击穿安全不变量，`SagaCompensation.tla` 在第 7 步击穿，`LeaseFencing.tla` 在第 9 步击穿。只要把真实故障动作如实写进状态机，并发灾难并不需要小概率巧合，它在协议拓扑上往往距离初始态只有 4 到 8 步之遥。

![9 套 TLA+ 规约状态空间规模全景：Buggy 反例拦截 vs Fixed 穷举生成状态数](assets/17-verification-atlas-index/fig-03.svg)

### 1.2 10 套规约最短反例动作链与不变量精确定义速查

为了方便读者在架构评审或事故复盘时直接比对自己的系统状态机，下表逐一列出每套规约的安全不变量数学表达式、Buggy 最短反例动作序列以及 Fixed 闭合防线的核心机制：

| 规约 | 核心安全不变量表达式 | Buggy 最短反例动作序列（TLC 实跑 Trace） | Fixed 闭合机制与工程映射 |
|---|---|---|---|
| `SimpleFailover` | $`\text{Cardinality}(\{n \in \text{Nodes} : \text{serving}[n]\}) \le 1`$ | `Init` → `HeartbeatStall` → `DetectTimeout("n2")` → `StartFailover("n2")` → `PromoteLeader("n2")` | 升主前必须经协调者推进单调 `coordEpoch` 并先撤销旧主租约，旧主租约过期即刻降级停写 |
| `LeaseFencing` | $`\text{storageVal} \ge \text{maxToken}`$ | `Init` → `AcquireLease("c1")` → `PrepareWrite("c1")` → `GCPauseExceedsLease("c1")` → `GCResume("c1")` → `AcquireLease("c2")` → `PrepareWrite("c2")` → `StorageProcessWrite("c2")` → `StorageProcessWrite("c1")` | 锁服务签发单调递增 Fencing Token，存储层落盘前原子校验来包令牌不小于 `maxToken`[[10]](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html) |
| `RegionFailover` | $`\text{Cardinality}(\{r \in \text{Regions} : \text{regState}[r] = \text{"Active"}\}) \le 1`$ | `Init` → `PartitionRegions` → `DetectPeerLoss("us_west")` → `RequestFailover("us_west")` → `PromoteRegion("us_west")` | 引入独立第三故障域 Witness 仲裁任期，失联侧必须主动 Self-Fence 放弃写入权 |
| `DualWriteMigration` | $`\forall k \in \text{Keys} : \text{newVer}[k] \ge \text{maxNewVer}[k]`$ | `Init` → `BackfillRead("k1")` → `LiveWriteOld("k1")` → `LiveDualWriteNew("k1")` → `BackfillWriteNew("k1")` | 新库对所有回填与双写施加单调版本条件更新（Version CAS），拒绝低于当前版本的旧快照写入 |
| `SagaCompensation` | `chargeCount <= 1` 且 `refundCount <= chargeCount` 且终态结果一致（详见规约） | `Init` → `SendCharge` → `ExecCharge` → `OrchestratorCrash` → `OrchestratorRecover` → `SendCharge` → `ExecCharge` | 编排器发请求前先写持久化意图 WAL，下游按幂等键去重，崩溃恢复后按状态机顺序反向补偿 |
| `ConfigRollout` | $`\text{Cardinality}(\text{HealthyCells}) \ge 3`$ | `Init` → `PublishConfig("Poison")` → `StartRollout` → `PushCanary` → `PushFleetCell("cell_a")` | 强制金丝雀健康度探针通过方解锁全网波次推送，检出异常配置立刻锁定 `Halted` 并自动回退至 `lastGoodVer` |
| `CertRotationLock` | $`\text{ClientsCanAuth} \land \text{CanSelfHeal}`$ | `Init` → `StartRotation` → `GenerateNewCA` → `StageTrustBundle` → `ActivateTrustBundle` | 轮换全程保持新旧双根证书并存信任窗，且对 `cert_mgr` 与关键系统命名空间保留带外免检逃生门 |
| `CellRouting` | $`\forall t \in \text{Tenants} : \text{Cardinality}(\{c \in \text{Cells} : \text{activeWrite}[c][t]\}) \le 1`$ | `Init` → `StartMigration("t1","cell2")` → `SyncRouter("r1","t1")` → `BeginWrite("r1","t1")` → `BeginWrite("r2","t1")` | 迁移引入 `Fencing → Draining → Steady` 三阶段与路由 `Epoch` 校验，旧 Cell 排空在途写后新 Cell 才解冻写权限 |
| `CIWorkflow` | $`\text{prodVer} \in \text{verifiedReleases}`$ | `Init` → `EditProtocolCode` → `ApprovePR` → `HotfixBypassMerge` → `DeployToProd` | 禁用无校验机制热修旁路，强制同时满足 `codeAligned`、`tlcPassedVer = specVer` 与 `dstPassedVer = codeVer` 方可合入部署 |
| `AgentArbiter` | `(actionClass = "DESTRUCTIVE_REMEDY") => (remedyTarget = "H_real")` | `Init` → `CompromiseAgent("a1")` → `ByzantineSubmit("a1","H_fake")` → `HonestNoisySubmit("a2")` → `ExecuteDestructive("H_fake")` | 强制 2/3 多数票叠加独立签名只读探针、当前 `epoch` 防重放与洁净室核验；分歧或超时回退 `SAFE_CONTAINMENT` |

其中 `LeaseFencing.tla`（9 步）与 `CertRotationLock.tla`（5 步）最具对照意义：前者需 `c1` 持租准备写、遭遇超长 GC 冻结、`c2` 抢租落盘、随后 `c1` 苏醒覆写，手工单测几乎无法拼全，TLC 在 1.03 秒内搜索 218 个状态即精确打印；后者关闭双根逃生开关后仅生成 6 个状态（唯一状态 5 个）就在第 5 步陷入全集群鉴权失明与自愈锁死，直观揭示了单步覆盖信任根加控制面自依赖毫无缓冲余地。

### 1.3 一键 CI 复现与单规约调试命令

仓库内置的 `labs/tla/run_tlc.py` 仅使用 Python 3 标准库，会自动定位本机 OpenJDK、按 SHA-256 校验并缓存 `tla2tools-v1.8.0.jar`，并在独立临时 `metadir` 中确定性调用 TLC，避免残留状态目录污染工作区：

```bash
# 1. 一键回归校验全部 10 套 TLA+ 规约（20 个 .cfg，支持 CI 直接作门禁）
python3 labs/tla/run_tlc.py --verify

# 2. 输出结构化 JSON 报告（含全部生成状态数、唯一状态数、深度与反例步骤）
python3 labs/tla/run_tlc.py --verify --json

# 3. 单独运行任意一套规约的 Buggy 反例或 Fixed 穷举验证
python3 labs/tla/run_tlc.py --spec LeaseFencing.tla --config LeaseFencingBuggy.cfg
python3 labs/tla/run_tlc.py --spec LeaseFencing.tla --config LeaseFencingFixed.cfg
```

在接入团队真实项目的 CI 流水线时，应将 Fixed 规约的模型约束上界控制在单次执行不超过 30 秒（例如生成状态数 $`10^3\text{–}10^5`$ 量级）作为 PR 阻断校验机制，而将更大并发度或更多节点规模的深度状态空间搜索放到夜间定时任务中执行，既守住合并前零回归底线，又不拖慢日常研发节奏。

---

## 第 2 章 · 11 个纯标准库 DES 仿真相变阈值速查总表

TLA+ 能给出斩钉截铁的布尔安全证明，但它刻意抽离了物理时间分布、排队队列长度、CPU 利用率曲线与反馈控制环路中的纯时延。然而在生产事故中，大量系统在协议逻辑上完全没有脑裂，也没有丢失任何一条持久化记录，却在一次 20 秒的微突发、缓存集中过期或下游慢查询抖动后，被重试放大、队列积压与自动扩缩振荡永久锁死在瘫痪态——这正是 Nathan Bronson 等人在 HotOS 2021 提出的亚稳态故障（Metastable Failure）[[11]](https://www.sigops.org/s/conferences/hotos/2021/papers/hotos21-s11-bronson.pdf)。

全书从 [VER-08](./08-des-engine-tail-latency.md) 起引入零第三方依赖的离散事件仿真引擎 `DESEngine`（封装在 `tools/sim.py` 中，纯 Python 3 标准库实现），以 `heapq` 最小堆推进虚拟时钟，用独立实例化且跨 Python 版本一致的 MT19937 伪随机数生成器确保相同 `--seed` 下比特级确定性复现。

### 2.1 11 个 DES 仿真器实跑指标与相变拐点全景速查表

下表全部指标与断言严格采自 `python3 tools/sim.py --verify-all --seed 42` 的机器实跑结果（11/11 断言全部通过）：

| 篇号 | 子命令 | 核心场景与关键输入参数 | Buggy / 基线退化实测（`seed = 42`） | Fixed / 治理收敛实测（`seed = 42`） | 决定生死的相变阈值与核心公式 |
|---|---|---|---|---|---|
| [VER-08](./08-des-engine-tail-latency.md) | `des_queue` | 8 核均值 20 ms（容量 400 rps），基线 320 rps（$`\rho = 0.80`$），突发 480 rps（$`1.5\times`$） | 重尾双峰基线 P99 = 225.13 ms；突发峰值 P99 = 2078.34 ms，最大队列 780，超 200 ms 排空 28.0 s | M/M/8 指数服务基线 P99 = 95.72 ms；峰值 P99 = 1674.66 ms，最大队列 636，排空 9.0 s | Kingman 近似 $`W_q \propto \frac{C_a^2 + C_s^2}{2}\frac{\rho}{1-\rho}`$；重尾高 $`C_s^2`$ 在同均值下令基线 P99 翻倍以上、排空拉长 3 倍 |
| [VER-09](./09-metastable-retry-storm.md) | `retry_storm` | 故障窗 t = 10..30 s，超时 120 ms，稳态到达 500 rps | 无界 3 次重试在故障消失后锁死在 P99 = 495.0 ms，Goodput = 0.0%，总重试 104,507 次（恢复后 45,004 次） | Full Jitter 退避 + 10% 重试预算自愈至 P99 = 55.9 ms，Goodput = 100.0%，总重试 1,069 次（恢复后仅 1 次） | 有效到达率 $`\lambda_{\text{eff}} = \lambda(1 + r) > \mu`$ 跨过相变悬崖后进入不可逆滞回环；唯有硬顶重试预算能切断正反馈[[12]](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/) |
| [VER-10](./10-connection-pool-hol-blocking.md) | `conn_pool` | 3 跳调用链，连接池 20，到达 200 rps，客户端 Deadline 200 ms | 无 Deadline 传播在故障窗内 Goodput 跌至 0.0 req/s，僵尸请求占比 100.0%（全周期僵尸 4,160 次） | LIFO + 全链路 4 闸门 Deadline 传播保住 Goodput 121.83 req/s，僵尸占比压至 23.0%（快速弃载 849 次） | 剩余预算 $`T_{\text{rem}} = D_{\text{client}} - \sum T_{\text{elapsed}} \le 0`$ 时必须在入口、入池、出池与下游处理前立即拦截[[13]](https://sre.google/sre-book/handling-overload/) |
| [VER-11](./11-cache-stampede-coalescing.md) | `cache_stampede` | 热 Key 800 QPS，TTL 5.0 s，后端 DB 容量 83 rps（6 轮过期） | 同步 TTL 峰值回源 81 req/s，总回源 446 次，P99 = 388.55 ms，P999 = 844.92 ms | Singleflight 峰值 1 req/s、总回源 6 次（P99 42.77 ms）；XFetch 总回源 8 次且 P99 = 1.0 ms、P999 = 1.0 ms | XFetch 概率早刷新条件 $`t_{\text{now}} - \delta \cdot \beta \cdot \ln(U) \ge t_{\text{expiry}}`$（$`U \sim \text{Uniform}(0,1)`$），将过期回源均摊到失效前窗口[[14]](https://vldb.org/pvldb/vol8/p886-vattani.pdf) |
| [VER-12](./12-hpa-delay-oscillation.md) | `hpa_oscillation` | 采集滞后 30 s + 冷启动 45 s，理想高峰稳态 12 pods | 激进 HPA 峰值冲高至 30 pods，总副本变更 123 pods，折返 4 次，累计过载 255 s | 历元对齐 + 在途计数 + 死区与稳定窗 HPA 峰值 12 pods，变更仅 14 pods，仅折返 1 次，过载降至 105 s | 控制环纯滞后 $`\tau_{\text{loop}} = \tau_{\text{lag}} + \tau_{\text{cold}} = 75\text{ s}`$；若缩容稳定窗短于多倍纯滞后，高增益比例控制必然发生相位反转锯齿振荡 |
| [VER-13](./13-circuit-breaker-adaptive-limit.md) | `adaptive_limit` | 到达 320 rps，健康容量 500 rps，降级窗腰斩至 250 rps | 固定高并发 + 半开熔断降级期 Goodput 跌至 48.7 req/s，P99 飙升至 420.96 ms | Vegas/AIMD 自适应并发限制稳住 240.81 req/s（贴近 250 rps 物理上限），P99 = 82.22 ms（精准弃载 2,807 次） | 由 Little 定律估算排队深度 $`Q = L \cdot (1 - \text{RTT}_{\min}/\text{RTT})`$，平滑调节并发上限消除半开探针惊群[[15]](https://sre.google/sre-book/addressing-cascading-failures/) |
| [VER-14](./14-cell-failover-shuffle-sharding.md) | `cell_failover` | 16 Cell × 64 租户，单一大租户突发异常配置流量 | 固定 4 分片邻租户峰值 P99 飙至 6950.58 ms，波及 15 个邻租户（爆炸半径 23.81%） | Shuffle Sharding $`C(16, 2) = 120`$ 组合将邻租户峰值 P99 压至 61.29 ms，受影响租户 0（爆炸半径 0.0%） | 两租户完全共享所有 Cell 的概率为 $`1 / \binom{N}{k}`$；当 $`N = 16, k = 2`$ 时仅 0.83%，局部过载被单跳备选 Cell 彻底吸收[[16]](https://aws.amazon.com/builders-library/workload-isolation-using-shuffle-sharding/) |
| [VER-15](./15-ai-cluster-ettr-inference-des.md) | `ai_training_ettr` | 10,000 GPU，集群 `MTBF = 4.0 h`，连续运行 720 h（30 天） | 同步 Checkpoint + 冷备最优 ETTR 仅 70.85%（$`\tau = 45\text{ m}`$），过密 10 m 跌至 54.53%，过疏 240 m 跌至 48.35% | 异步 Checkpoint + 2% 热备池最优 ETTR 跃升至 89.22%（$`\tau = 20\text{ m}`$），净增 +18.37 pp | Young/Daly 最优检查点周期近似 $`\tau^* \approx \sqrt{2 \cdot \delta \cdot M}`$；异步持久化压缩有效落盘开销 $`\delta`$ 并左移最优点 |
| [VER-15](./15-ai-cluster-ettr-inference-des.md) | `ai_inference_pd` | 8 GPU，到达 12.0 rps，长 Prompt 占比突增至 45% | 8 卡 PD 共置时 Decode TPOT P99 飙至 508.38 ms/token（P50 39.2 ms，TTFT P95 482.99 ms） | PD 分离部署将 Decode TPOT P99 稳定在 25.21 ms/token（远低于 50 ms SLO），TTFT P95 同步降至 424.36 ms | 长 Prefill 算力密集型块会抢占共享 GPU 阻塞内存带宽受限的 Decode 步进；分离部署解除跨阶段队头干扰[[17]](https://www.usenix.org/conference/osdi24/presentation/zhong-yinmin) |
| [VER-16](./16-from-spec-to-dst-ci.md) | `mini_chaos_dst` | 200 确定性种子（`seeds = 42..241`），虚拟时钟注入 GC 停顿与乱序延迟 | Buggy 无栅栏存储捕获 135/200 违背种子（命中率 67.5%），首例 `seed = 42` 在 t = 3.38 s 覆写且哈希 `30f258769bc08de4` 完全复现 | Fixed 单调 Fencing Token 存储 200/200 零违背（0 违背种子），单种子重放字节级 100% 一致 | 给定单种子检出率 $`p`$，探索 $`N`$ 个独立种子至少捕获 1 例缺陷的概率为 $`1 - (1 - p)^N`$，所需 99% 置信预算 $`N_{99} = \lceil \ln 0.01 / \ln(1 - p) \rceil`$ |
| [VER-18](./18-byzantine-agent-arbitration-tla.md) | `agent_arbiter` | 3-Agent 仲裁，$`q \in [0\%, 40\%]`$ × $`\beta \in \{0.05, 0.35\}`$，每档 500 起（6.0 s 硬超时） | 同质多数投票在高共模 $`\beta = 0.35`$ 下误杀率由 27.8% 飙升至 57.4%（$`\beta = 0.05`$ 由 6.0% 升至 45.6%），P99 达 8.99 s | 签名判别探针 + Simplex 安全遏制全程 0.0% 误杀，拦截 5,411 次无签名伪造，P99 决策延迟封顶 6.50 s | 共模混合误杀概率 $`P_{\text{unsafe}} = (1-\beta)(3r_0^2 - 2r_0^3) + \beta(3r_{\text{cm}}^2 - 2r_{\text{cm}}^3)`$；签名探针 + 6.0 s 超时回退封死误杀与尾延迟 |

![10 个纯标准库 DES 仿真相变阈值与治理收益速查总表（seed=42）](assets/17-verification-atlas-index/fig-04.svg)

### 2.2 一键验证、JSON 采集与绘图数据导出命令

`tools/sim.py` 的全部 11 个子命令共享同一套 CLI 协议，支持直接跑单场景、输出机器可读 JSON、一键跑完 11 组断言以及导出与 `tools/sketch_svg.py` 兼容的 `series_plot` 曲线 spec：

```bash
# 1. 一键运行全部 11 个 DES 仿真并校验全部内置相变断言（退出码 0 代表 11/11 PASS）
python3 tools/sim.py --verify-all

# 2. 以机器可读 JSON 导出 11 个仿真的完整实跑指标（可换 --seed 验证跨种子稳健性）
python3 tools/sim.py --verify-all --seed 42 --json

# 3. 单独运行某一动力学场景（以重试亚稳态与确定性故障仿真为例）
python3 tools/sim.py retry_storm --json
python3 tools/sim.py mini_chaos_dst --json

# 4. 将任意仿真器的真实采样曲线导出为 sketch_svg.py 可直接渲染的 series_plot JSON
python3 tools/sim.py retry_storm --export-plot figures/09-metastable-retry-storm/03.json
```

### 2.3 从 10 组相变仿真提炼的四条跨层动力学铁律

把十个看似分散的仿真结果放在同一张桌面上对比，可以看到四条反复出现的系统动力学底层规律：

1. **均值遮蔽重尾，稳态遮蔽排空**：在 `des_queue` 中，M/M/8 与双峰 M/G/8 拥有完全相同的 20 ms 均值服务时间与 80% 稳态利用率，但仅 5% 的慢请求就把基线 P99 从 95.72 ms 拉爆到 225.13 ms，突发结束后的恢复排空时长从 9.0 s 拖长到 28.0 s。凡是只用均值容量公式估算突发安全余量的架构，几乎必然在尾延迟与恢复时间上低估三倍以上。
2. **无界正反馈会制造不可逆的滞回悬崖**：无论在 `retry_storm` 还是 `conn_pool` 中，真正造成持久瘫痪的根源在于短暂抖动结束后系统仍然无法自行退出的维持效应（Sustaining Effect）[[11]](https://www.sigops.org/s/conferences/hotos/2021/papers/hotos21-s11-bronson.pdf)。一旦重试放大或僵尸队列把有效负载推过服务容量线，哪怕物理故障在 t = 30 s 彻底消失，Goodput 仍会锁死在 0.0%，只能靠硬顶重试预算、全链路 Deadline 传播或主动弃载（Load Shedding）强行破环。
3. **滞后控制环的敌人是过度敏捷**：在 `hpa_oscillation` 与 `adaptive_limit` 中，面对 75 秒纯时延（30 s 指标滞后 + 45 s 冷启动）的弹性扩容或容量腰斩的下游服务，朴素的高增益阈值反应只会制造相位反转的锯齿振荡（峰值 30 pods、折返 4 次）与半开探针惊群（Goodput 48.7 rps）。引入在途容量计数、稳定窗与基于 RTT 排队深度的平滑 Vegas/AIMD 调节后，控制抖动与吞吐损失同时收口。
4. **组合隔离与物理池分离胜过全局硬抗**：`cell_failover` 用 $`\binom{16}{2} = 120`$ 的洗牌分片组合把单租户异常流量的爆炸半径从 23.81% 压缩到 0.0%；`ai_inference_pd` 把算力受限的 Prefill 与显存带宽受限的 Decode 拆进独立 GPU 池，将长 Prompt 突增下的 TPOT P99 从 508.38 ms/token 压到 25.21 ms/token；`ai_training_ettr` 用异步持久化叠加 2% 热备池把万卡训练有效产出率净拉升 +18.37 pp。面对异构负载或异常配置突发，先做隔离域切分，永远比指望单一共享池无限调优更划算。

---

## 第 3 章 · 可靠性验证方法选型决策树与工程投入边界

掌握了 TLA+ 与 DES 之后，工程师最容易掉进另一个极端——拿着锤子看什么都像钉子。用 TLA+ 去验一个单机 JSON 解析器是杀鸡用牛刀，用手工单元测试去挡跨区脑裂是缘木求鱼，而在系统架构尚未抽象 I/O 边界时盲目照搬 FoundationDB 的全量确定性故障仿真（DST）则会拖垮团队两个季度的交付节奏。本节给出一套面向一线架构师的选型决策树、投入产出比对照矩阵，以及规约漂移防线落地清单。

![可靠性验证方法选型决策树：单测、TLA+、纯 stdlib DES 与 DST 的投入边界](assets/17-verification-atlas-index/fig-05.svg)

### 3.1 四层可靠性验证方法能力边界与工程投入对照表

下表横向对比工程团队常用的六种验证手段，标明各自最擅长的缺陷类型、典型投入周期、发现缺陷的时机，以及不可跨越的失效盲区：

| 验证方法 | 典型代表工具 | 最擅长的缺陷类别 | 典型工程投入 | 运行耗时与复现性 | 不可替代的盲区（千万别指望它抓什么） |
|---|---|---|---|---|---|
| 单元测试 + 集成测试 | pytest / go test / JUnit | 单机业务逻辑、回归缺陷、API 约定与确定性边界条件 | 小时级（随代码编写） | 毫秒至秒级；本地 100% 复现 | 覆盖范围受限于作者想象力；漏掉并发交错与非线性排队相变 |
| 属性测试（PBT） | QuickCheck[[3]](https://www.cs.tufts.edu/~nr/cs257/archive/john-hughes/quick.pdf) / Hypothesis[[4]](https://joss.theoj.org/papers/10.21105/joss.01891) / proptest | 编解码往返一致、单机状态机序列、复杂数据结构不变量与最小反例收缩 | 0.5–2 天/核心模块 | 秒级；凭种子自动收缩复现 | 无法掌控真实 OS 线程调度、物理时钟漂移与跨节点网络分区 |
| 显式状态模型检验 | TLA+ / TLC[[1]](https://lamport.azurewebsites.net/tla/book.html)[[2]](https://lamport.azurewebsites.net/tla/tools.html)（本卷 `labs/tla/`） | 选主脑裂、租约僵尸写、双写回填竞态、Saga 崩溃重入、推送自锁与校验机制旁路 | 1–3 天/套百行规约 | 秒至分钟级；确定性最短反例 | 存在规约与代码漂移（Spec-to-Code Drift）[[5]](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)；不刻画排队延迟与连续控制律 |
| 纯标准库 DES 仿真 | `DESEngine`（本卷 `tools/sim.py`） | 重尾排空、重试亚稳态、连接池僵尸、缓存惊群、HPA 振荡、洗牌分片与 AI 训推抢占 | 1–2 天/套动力学模型 | 毫秒至秒级；单种子比特级复现 | 模型抽象高度依赖到达/服务分布假设；不直接执行生产业务二进制代码 |
| 确定性故障仿真（DST） | FoundationDB[[7]](https://www.foundationdb.org/files/fdb-paper.pdf) / TigerBeetle VOPR[[8]](https://docs.tigerbeetle.com/concepts/safety/) / `mini_chaos_dst` | 真实生产代码中的并发竞态、序列化笔误、崩溃恢复与多故障复合交错 | 数周至数月（需抽离时钟与 I/O） | 秒级跑数百种子；单种子字节级重放 | 若未对关键续期/心跳环路注入解耦故障会制造 0% 检出盲区；不覆盖内核协议栈与硬件真实缺陷 |
| 黑盒混沌与线性一致审计 | Jepsen[[18]](https://jepsen.io/consistency)[[19]](https://jepsen.io/analyses) / Game Day 生产演练 | 真实内核、文件系统 `fsync` 语义、硬件掉盘、配置漂移与值班协同自锁 | 1–2 周建环境 + 持续演练 | 分钟至小时级；真实非确定性 | 捕获偶发竞态后极难一键单步重放；不适合作为高频 PR 拦截校验机制 |

### 3.2 四条精准选型判定准则

在实际项目评审中，只需依次回答四个是非题即可锁定投入性价比最高的验证组合：

- **准则 1（看是否存在「多个独立实体共享可变状态 + 局部故障」）**：只要设计涉及租约、选主、跨区切换、双写迁移、分布式事务补偿、全局配置下发、证书轮换或租户迁流，在写第一行代码前必须投入 1–3 天写一份百行双配置 TLA+ 规约。正如 AWS 在 S3、DynamoDB 与 EBS 上验证的经验所示，形式化规约的最大红利在于用极小的建模成本在设计期消灭需要数月才能在生产偶发暴露的深度并发缺陷[[5]](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)。
- **准则 2（看是否存在「反馈回路 + 时延 + 容量硬上限」）**：只要系统带有重试、连接池、缓存 TTL、自动扩缩（HPA/VPA）、熔断器、限流器、多租户共享池或 AI 训推调度，任何纯静态公式（例如「平均利用率 70% 就安全」）都不足以背书上线。必须用 1–2 天写一个纯标准库 DES 脚本，专门注入 1.5 倍突发、下游慢响应或长尾请求比例跃升，绘制出滞回恢复曲线与相变拐点后再定超参。
- **准则 3（看代码是否属于「高频演进的基础设施核心组件」）**：如果是中低频变更的业务编排或内部控制面，做到「设计期 TLA+ 双配置 + 参数期 DES 仿真 + 变更期 CI 回归 + 季度 Game Day 演练」即可达到极高可靠性；但如果是自研分布式数据库、共识引擎、对象存储元数据服务或大规模任务调度器，必须在项目立项初期就强制要求所有时钟读取、随机数生成、网络收发与磁盘持久化经由可替换的确定性接口注入，为 DST 扫多核种子扫描留好地基[[7]](https://www.foundationdb.org/files/fdb-paper.pdf)[[8]](https://docs.tigerbeetle.com/concepts/safety/)。
- **准则 4（看故障模型是否覆盖关键解耦环路）**：[VER-16](./16-from-spec-to-dst-ci.md) 的敏感度实验给出了一条刺耳的教训——当租约续期循环未被冻结时，即使把写报文网络延迟放大到 2.0 秒，200 个 DST 种子的检出率依然是 0/200（0.0%）；而只要以 3.5% 概率注入越过租约长度的 GC 停顿，单种子命中率立刻跃升至 67.5%，仅需 5 个种子即可达到 99% 置信检出。所有仿真器与混沌实验在投入使用前，都必须先用刻意植入的已知 Bug（Buggy 变体或突变测试）反证其检出率显著大于零，绝不信任「从未抓出过红灯」的绿灯测试。

### 3.3 堵死规约漂移的四道 CI 防线落地路线

即使前期投入了 TLA+ 与 DES，只要上线后的迭代链路允许绕过验证，六个月内规约必然与代码脱节。结合 `labs/tla/CIWorkflow.tla` 的形式化证明与 MongoDB eXtreme Modelling 的工程教训（MBTC 在大型服务端抽象对齐成本过高，而模型驱动测试生成 MBTCG 更易在实现层持续运转）[[9]](https://www.vldb.org/pvldb/vol13/p1346-davis.pdf)，推荐按四步渐进搭建防漂移流水线：

1. **第一周（双配置入库与 PR 校验）**：把核心协议的 `.tla` 与 Buggy/Fixed 双 `.cfg` 直接提交进同一个代码仓库，而非散落在文档系统里；在 CI 中接入 `run_tlc.py --verify` 与 `sim.py --verify-all`，确保任何触及状态机或流控参数目录的 PR 都自动执行秒级回归。
2. **第一月（模型驱动测试生成与边界轨迹校验）**：依据 Davis 等人的实践经验[[9]](https://www.vldb.org/pvldb/vol13/p1346-davis.pdf)，优先从 TLA+ 状态机导出高危操作序列驱动核心模块的集成测试（MBTCG），并在粒度清晰的状态转移点（如租约获取、令牌递增、路由 Epoch 切换、回填 CAS 判定）辅以结构化事件校验，把隐式的 `codeAligned` 变成机器可判定的客观信号。
3. **第一季度（分层种子预算与回归种子库）**：在 PR 阶段跑轻量高烈度 Buggify 种子集（例如 10–30 个种子，30 秒内完成），在每晚空闲算力跑千种子低频故障扫参；一旦任一种子抓出新反例，立刻将该 64 位种子号连同复现断言固化进永久回归列表，防止旧虫复发。
4. **长期治理（堵死热修旁路与保留安全回滚）**：分支保护规则禁止任何无校验直推主干的 `HotfixBypassMerge` 路径；真正需要秒级止损时，只允许通过 `RollbackProd(v)` 回退到已登记在 `verifiedReleases` 集合内的历史已验证版本（或经由独立带外逃生通道执行静态切换），把「紧急止损」与「引入未验证新逻辑」在状态机层面彻底解耦。

---

## 第 4 章 · 四卷 SRE 编外体系 × 十二卷 SRE 正传全景互链地图

本卷不是一座孤立的形式化方法孤岛。在整套 16 卷 SRE 工程电子书架构中，十二卷 SRE 正传按基础设施技术层纵向沉淀底层原理、配置参数、监控算术与值班 Runbook，而四卷编外体系则从四个横向切面与之咬合：理论演进、真实事故、评审推演、机器验证。本卷作为四卷编外体系的收官卷，把前三卷提出的关键协议命题、事故放大器与白板假说全部推进到可一键运行的机器证明与定量仿真。

![四卷 SRE 编外体系协同 × 十二卷 SRE 正传全景互链拓扑](assets/17-verification-atlas-index/fig-06.svg)

### 4.1 四卷 SRE 编外体系分工与精确互链总表

| 编外专著（在线入口） | 核心使命与体裁 | 在 `VER-01`–`VER-16` 回链密度 | 代表性精确互链章节（与本卷可执行载体的对应关系） |
|---|---|---|---|
| [《分布式算法演进录》](https://zyaochen.github.io/distributed-algorithms/)（24 篇） | 1978–2026 共识、时钟、事务与亚稳态的协议起源与工业源码分叉 | 覆盖 11 个唯一章节 | [DIST-06｜Raft 设计](https://zyaochen.github.io/distributed-algorithms/06-raft-design/) ↔ `SimpleFailover.tla`；[DIST-14｜锁与租约](https://zyaochen.github.io/distributed-algorithms/14-locks-leases-fencing/) ↔ `LeaseFencing.tla`；[DIST-18｜TLA+ 与 DST](https://zyaochen.github.io/distributed-algorithms/18-verification-testing/) ↔ `CIWorkflow.tla` + `mini_chaos_dst`；[DIST-23｜亚稳态控制](https://zyaochen.github.io/distributed-algorithms/23-metastable-overload-control/) ↔ `retry_storm` |
| [《世界级生产事故解剖录》](https://zyaochen.github.io/outage-anatomy/)（23 篇） | 2012–2025 共 22 起公开生产事故的逐分钟全栈时间线与跨层级联解剖 | 覆盖 13 个唯一章节 | [PM-11｜GitHub 脑裂](https://zyaochen.github.io/outage-anatomy/11-github-2018-split-brain/) ↔ `RegionFailover.tla`；[PM-09｜AWS DNS 竞态](https://zyaochen.github.io/outage-anatomy/09-aws-useast1-2025-dynamodb-dns/) ↔ `LeaseFencing.tla`；[PM-05｜特征翻倍](https://zyaochen.github.io/outage-anatomy/05-cloudflare-2025-bot-feature/) ↔ `ConfigRollout.tla`；[PM-13｜Slack 亚稳态](https://zyaochen.github.io/outage-anatomy/13-slack-2021-tgw-metastable/) ↔ `retry_storm`；[PM-18｜CrowdStrike](https://zyaochen.github.io/outage-anatomy/18-crowdstrike-2024-kernel-bsod/) ↔ `CIWorkflow.tla` |
| [《SRE 架构评审与故障推演》](https://zyaochen.github.io/sre-review-drills/)（11 篇 50 题） | 覆盖 12 层基础设施的开放评审推演、快速量级估算与三档考官标尺 | 覆盖 7 个唯一章节 | [DRILL-01｜多活单元化](https://zyaochen.github.io/sre-review-drills/01-multi-region-cell-failover/) ↔ `cell_failover`；[DRILL-03｜在线迁移](https://zyaochen.github.io/sre-review-drills/03-database-ha-online-migration/) ↔ `DualWriteMigration.tla`；[DRILL-05｜控制回路](https://zyaochen.github.io/sre-review-drills/05-metastable-control-loops/) ↔ `retry_storm` + `hpa_oscillation`；[DRILL-08｜证书自锁](https://zyaochen.github.io/sre-review-drills/08-security-lockout-obs-blind/) ↔ `CertRotationLock.tla`；[DRILL-10｜万卡 AI](https://zyaochen.github.io/sre-review-drills/10-ai-training-inference-agents/) ↔ `ai_training_ettr` |
| 《可靠性形式化验证与故障仿真》（本卷，18 篇） | 10 套双配置 TLA+ 状态机 + 11 个纯标准库 DES 仿真，把可靠性推进到机器可证明 | 编外收官卷（向下覆盖 12 正传与多 Agent 仲裁） | 承接前三卷协议不变量、真实事故与评审假说，产出可一键复现的反例与相变阈值，回填正传工程落点 |

### 4.2 十二卷 SRE 正传 × 本卷验证载体精确反查总表

当你阅读十二卷 SRE 正传并希望亲手运行对应故障的机器证明或相变仿真，或者在本卷跑完反例后需要查阅生产级参数配置与值班 Runbook，请按本表双向跳转（全部链接均与 12 本正传真实目录逐一核对）：

| SRE 正传卷名 | 已覆唯一章 | 对应本卷篇目与可执行载体 | 精确回链的核心工程落地章节 |
|---|---:|---|---|
| [SRE-Control](https://zyaochen.github.io/sre-control/) | 15 章 | `VER-06` (`ConfigRollout.tla`)、`VER-08`–`VER-15` (8 DES) | [CTL-03｜亚稳态故障](https://zyaochen.github.io/sre-control/03-metastable-failures/)、[CTL-05｜自适应并发](https://zyaochen.github.io/sre-control/05-adaptive-concurrency/)、[CTL-09｜自动扩缩环](https://zyaochen.github.io/sre-control/09-autoscaling-loops/) |
| [SRE-Data](https://zyaochen.github.io/sre-data/) | 11 章 | `VER-01`–`VER-05` (5 TLA+)、`VER-10`/11/14/16 | [DATA-07｜租约防脑裂](https://zyaochen.github.io/sre-data/07-clock-lease-fencing/)、[DATA-09｜2PC 与 Saga](https://zyaochen.github.io/sre-data/09-2pc-saga-outbox/)、[DATA-11｜在线双写](https://zyaochen.github.io/sre-data/11-sharding-online-ddl/) |
| [SRE-Runtime](https://zyaochen.github.io/sre-runtime/) | 9 章 | `VER-02`/04–06、`VER-08`–10、`VER-12` | [RT-01｜JVM 与 GC 停顿](https://zyaochen.github.io/sre-runtime/01-jvm-memory-gc-sre/)、[RT-09｜客户端连接池](https://zyaochen.github.io/sre-runtime/09-http-grpc-client-pooling/)、[RT-15｜持久化工作流](https://zyaochen.github.io/sre-runtime/15-durable-execution-workflows/) |
| [SRE-RunBook](https://zyaochen.github.io/sre-runbook/) | 8 章 | `VER-01`/03/06、`VER-08`–11/13/14/16 | [SRE-10｜容量与排队](https://zyaochen.github.io/sre-runbook/10-capacity-overload/)、[SRE-12｜多活单元化](https://zyaochen.github.io/sre-runbook/12-multi-active-cells/)、[SRE-15｜依赖治理](https://zyaochen.github.io/sre-runbook/15-dependency-governance/) |
| [SRE-Platform](https://zyaochen.github.io/sre-platform/) | 7 章 | `VER-01`/04/06/07/14/16 | [PLT-05｜CI/CD 自依赖](https://zyaochen.github.io/sre-platform/05-cicd-pipeline-resilience/)、[PLT-08｜Break-Glass](https://zyaochen.github.io/sre-platform/08-break-glass-emergency-delivery/)、[PLT-09｜多集群 Cell](https://zyaochen.github.io/sre-platform/09-multi-cluster-fleet-architecture/) |
| [SRE-AI Infra](https://zyaochen.github.io/sre-ai-infra/) | 7 章 | `VER-08`、`VER-12`、`VER-15` (`ai_training_ettr` + `ai_inference_pd`) | [AI-07｜Checkpoint 与 ETTR](https://zyaochen.github.io/sre-ai-infra/07-checkpoint-orchestration-ettr/)、[AI-10｜PD 分离部署](https://zyaochen.github.io/sre-ai-infra/10-prefill-decode-disaggregation/) |
| [SRE-Security](https://zyaochen.github.io/sre-security/) | 4 章 | `VER-07` (`CertRotationLock.tla`) | [SEC-04｜全自动证书轮换](https://zyaochen.github.io/sre-security/04-cert-rotation-outages/)、[SEC-15｜准入 Webhook 防死锁](https://zyaochen.github.io/sre-security/15-admission-webhook-resilience/) |
| [SRE-Network](https://zyaochen.github.io/sre-network/) | 2 章 | `VER-03` (`RegionFailover.tla`)、`VER-15` | [NET-12｜多活与跨地域网络](https://zyaochen.github.io/sre-network/12-multi-dc-ha/)、[NET-20｜万卡集群织网](https://zyaochen.github.io/sre-network/20-gpu-fabric-sre/) |
| [SRE-Edge](https://zyaochen.github.io/sre-edge/) | 2 章 | `VER-11` (`cache_stampede`) | [EDGE-05｜多层缓存护源](https://zyaochen.github.io/sre-edge/05-multi-tier-cache-origin-shield/)、[EDGE-07｜请求合并防惊群](https://zyaochen.github.io/sre-edge/07-request-coalescing-thundering-herd/) |
| [SRE-Facility](https://zyaochen.github.io/sre-facility/) | 1 章 | `VER-15` (`ai_training_ettr`) | [FAC-18｜GPU 机群硬件故障统计](https://zyaochen.github.io/sre-facility/18-gpu-fleet-hardware-failures/)（锚定万卡 MTBF 参数） |
| [SRE-System](https://zyaochen.github.io/sre-system/) | 1 章 | `VER-15` (`ai_training_ettr`) | [SYS-19｜AI 存储与 Checkpoint 工程](https://zyaochen.github.io/sre-system/19-ai-storage-checkpoint/)（锚定百 GB 异步落盘内核路径） |
| [SRE-Observability](https://zyaochen.github.io/sre-observability/) | 1 章 | `VER-08` (`des_queue`) | [OBS-01｜遥测数学基础设施与直方图分位数](https://zyaochen.github.io/sre-observability/01-telemetry-math-histograms/)（揭示均值如何掩盖重尾毛刺） |

### 4.3 按一线实战症状反向查表（30 秒定位命令与篇目）

在架构评审或线上定界现场，按症状直接查下表即可在 30 秒内定位到应立刻运行的验证命令、本卷深度解析篇目以及正传/编外对照锚点：

| 评审或现场遇到的典型症状 | 第一时间运行的机器验证命令 | 本卷篇目 | 同步对照锚点 |
|---|---|---|---|
| 心跳假超时或跨区光缆闪断疑似切出双主脑裂 | `run_tlc.py --spec SimpleFailover.tla --config SimpleFailoverBuggy.cfg`（或 `RegionFailover`） | [VER-01](./01-why-formal-and-tlc-workflow.md) / [VER-03](./03-region-failover-split-brain.md) | `PM-11` · `DATA-10` |
| 分布式锁已设租约 TTL，仍担心 GC 停顿引发旧主僵尸写 | `run_tlc.py --spec LeaseFencing.tla --config LeaseFencingBuggy.cfg` | [VER-02](./02-lease-gc-fencing-tokens.md) / [VER-16](./16-from-spec-to-dst-ci.md) | `DIST-14` · `DATA-07` |
| 在线双写切库同时跑历史回填，担心旧快照覆写新写入 | `run_tlc.py --spec DualWriteMigration.tla --config DualWriteMigrationBuggy.cfg` | [VER-04](./04-dual-write-online-migration.md) | `DRILL-03` · `DATA-11` |
| 分布式编排器崩溃重启后偶发重复扣款或漏执行补偿 | `run_tlc.py --spec SagaCompensation.tla --config SagaCompensationBuggy.cfg` | [VER-05](./05-2pc-saga-idempotent-workflow.md) | `DIST-13` · `DATA-09` |
| 全局配置秒级推送担心异常配置压垮全网，或证书轮换触发自锁 | `run_tlc.py --spec ConfigRollout.tla` / `CertRotationLock.tla`（Buggy 对照） | [VER-06](./06-config-rollout-poison-pill.md) / [VER-07](./07-cert-rotation-webhook-lockout.md) | `PM-05` · `CTL-13` · `SEC-04` |
| 故障早已恢复但下游仍被重试压死、僵尸请求塞满连接池 | `python3 tools/sim.py retry_storm --json` 与 `python3 tools/sim.py conn_pool --json` | [VER-09](./09-metastable-retry-storm.md) / [VER-10](./10-connection-pool-hol-blocking.md) | `PM-13` · `CTL-03` · `DATA-04` |
| 热点 Key 过期瞬间打爆 DB，纠结 Singleflight 还是 XFetch | `python3 tools/sim.py cache_stampede --json` | [VER-11](./11-cache-stampede-coalescing.md) | `DRILL-04` · `EDGE-07` |
| HPA 扩容反复过冲与缩容锯齿振荡，或熔断器半开期越探越崩 | `python3 tools/sim.py hpa_oscillation --json` 与 `python3 tools/sim.py adaptive_limit --json` | [VER-12](./12-hpa-delay-oscillation.md) / [VER-13](./13-circuit-breaker-adaptive-limit.md) | `CTL-05` · `CTL-09` |
| 多租户单元化既要防跨区切流双写又要量化洗牌分片爆炸半径 | `run_tlc.py --spec CellRouting.tla` + `python3 tools/sim.py cell_failover --json` | [VER-14](./14-cell-failover-shuffle-sharding.md) | `DRILL-01` · `SRE-12` |
| 万卡训练评估异步 Checkpoint 收益，或大模型推理评估 PD 分离 | `python3 tools/sim.py ai_training_ettr --json` 与 `python3 tools/sim.py ai_inference_pd --json` | [VER-15](./15-ai-cluster-ettr-inference-des.md) | `AI-07` · `AI-10` · `FAC-18` |
| 担心形式化规约上线后漂移失效，需落地 DST 缺陷排查与三锁 CI | `run_tlc.py --spec CIWorkflow.tla` + `python3 tools/sim.py mini_chaos_dst --json` | [VER-16](./16-from-spec-to-dst-ci.md) | `DIST-18` · `PLT-05` |
| 多 Agent 自动值班仲裁面临间接提示注入、共模幻觉与无签名探针误杀 | `run_tlc.py --spec AgentArbiter.tla` + `python3 tools/sim.py agent_arbiter --json` | [VER-18](./18-byzantine-agent-arbitration-tla.md) | `SRE-RunBook` · `SRE-Security` · `SRE-Control` |

---

## 参考文献

[1] Leslie Lamport, *Specifying Systems: The TLA+ Language and Tools for Hardware and Software Engineers*, Addison-Wesley, 2002. [https://lamport.azurewebsites.net/tla/book.html](https://lamport.azurewebsites.net/tla/book.html)

[2] Leslie Lamport, *The TLA+ Tools (TLC Model Checker and Toolbox)*, Microsoft Research. [https://lamport.azurewebsites.net/tla/tools.html](https://lamport.azurewebsites.net/tla/tools.html)

[3] Koen Claessen, John Hughes, *QuickCheck: A Lightweight Tool for Random Testing of Haskell Programs*, ICFP 2000. [https://www.cs.tufts.edu/~nr/cs257/archive/john-hughes/quick.pdf](https://www.cs.tufts.edu/~nr/cs257/archive/john-hughes/quick.pdf)

[4] David R. MacIver, Zac Hatfield-Dodds, and Many Other Contributors, *Hypothesis: A new approach to property-based testing*, Journal of Open Source Software, 2019. [https://joss.theoj.org/papers/10.21105/joss.01891](https://joss.theoj.org/papers/10.21105/joss.01891)

[5] Chris Newcombe, Tim Rath, Fan Zhang, Bogdan Munteanu, Marc Brooker, Michael Deardeuff, *How Amazon Web Services Uses Formal Methods*, Communications of the ACM, Vol. 58, No. 4, 2015. [https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)

[6] Ron Pressler, *A Practical Introduction to TLA+ (Part 1)*, 2018. [https://pron.github.io/posts/tlaplus_part1](https://pron.github.io/posts/tlaplus_part1)

[7] Jingyu Zhou et al., *FoundationDB: A Distributed Unbundled Transactional Key Value Store*, Proceedings of ACM SIGMOD 2021. [https://www.foundationdb.org/files/fdb-paper.pdf](https://www.foundationdb.org/files/fdb-paper.pdf)

[8] TigerBeetle Documentation, *Safety and Deterministic Simulation Testing (VOPR)*. [https://docs.tigerbeetle.com/concepts/safety/](https://docs.tigerbeetle.com/concepts/safety/)

[9] A. Jesse Jiryu Davis, Max Hirschhorn, Judah Schvimer, *eXtreme Modelling in Practice*, Proceedings of the VLDB Endowment, Vol. 13, No. 9, 2020. [https://www.vldb.org/pvldb/vol13/p1346-davis.pdf](https://www.vldb.org/pvldb/vol13/p1346-davis.pdf)

[10] Martin Kleppmann, *How to do distributed locking*, 2016. [https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)

[11] Nathan Bronson, Abutalib Aghayev, Aleksey Charapko, Timothy Zhu, *Metastable Failures in Distributed Systems*, Proceedings of the Workshop on Hot Topics in Operating Systems (HotOS 2021). [https://www.sigops.org/s/conferences/hotos/2021/papers/hotos21-s11-bronson.pdf](https://www.sigops.org/s/conferences/hotos/2021/papers/hotos21-s11-bronson.pdf)

[12] Marc Brooker, *Timeouts, retries, and backoff with jitter*, Amazon Builders' Library. [https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/)

[13] Alejandro Forero Cuervo, *Handling Overload*, in *Site Reliability Engineering: How Google Runs Production Systems*, O'Reilly Media, 2016. [https://sre.google/sre-book/handling-overload/](https://sre.google/sre-book/handling-overload/)

[14] Andrea Vattani, Flavio Chierichetti, Keegan Lowenstein, *Optimal Probabilistic Cache Stampede Prevention*, Proceedings of the VLDB Endowment, Vol. 8, No. 8, 2015. [https://vldb.org/pvldb/vol8/p886-vattani.pdf](https://vldb.org/pvldb/vol8/p886-vattani.pdf)

[15] Mike Ulrich, *Addressing Cascading Failures*, in *Site Reliability Engineering: How Google Runs Production Systems*, O'Reilly Media, 2016. [https://sre.google/sre-book/addressing-cascading-failures/](https://sre.google/sre-book/addressing-cascading-failures/)

[16] Colm MacCárthaigh, *Workload isolation using shuffle-sharding*, Amazon Builders' Library. [https://aws.amazon.com/builders-library/workload-isolation-using-shuffle-sharding/](https://aws.amazon.com/builders-library/workload-isolation-using-shuffle-sharding/)

[17] Yinmin Zhong, Shengyu Liu, Junda Chen, Jianbo Hu, Yibo Zhu, Xuanzhe Liu, Xin Jin, Hao Zhang, *DistServe: Disaggregating Prefill and Decoding for Goodput-optimized Large Language Model Serving*, OSDI 2024. [https://www.usenix.org/conference/osdi24/presentation/zhong-yinmin](https://www.usenix.org/conference/osdi24/presentation/zhong-yinmin)

[18] Kyle Kingsbury, *Strong Consistency Models*, Jepsen. [https://jepsen.io/consistency](https://jepsen.io/consistency)

[19] Kyle Kingsbury, *Jepsen Distributed Systems Safety Analyses*, Jepsen. [https://jepsen.io/analyses](https://jepsen.io/analyses)

---

上一篇：[VER-18](./18-byzantine-agent-arbitration-tla.md) · [目录](./README.md)
