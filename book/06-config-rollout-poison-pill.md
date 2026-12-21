# VER-06｜形式化状态机｜全局配置推送版本单调性、金丝雀与回滚状态机防异常配置扩散

> 在全球化部署的云服务与边缘网络中，一条语法完全合法、顺利通过全部静态校验与单元测试的路由规则、WAF 正则、策略空字段或内核通道文件，只需几秒钟便能借由集中式配置总线同步摧毁全球绝大多数生产单元。传统静态检查挡不住合法语义触发的运行时异常配置，而「先推金丝雀、再靠监控异步告警止损」的软灰度设计，会在并行分发与告警收敛之间裂开致命竞态窗口。通过把四单元配置推送协议抽象为可执行的 TLA+ 状态机，TLC 模型检验器在关闭金丝雀必检机制时仅生成 28 个状态（22 个唯一状态）便确定性打印出 5 步穿透反例，而在启用控制面硬守卫后穷举全部 162 个生成状态（127 个唯一状态、最大深度 25），为严格多数派存活不变量给出零违背的机器证明。

## 核心结论

- **语法合法的动态配置同样具备代码级杀伤力，旁路快车道是全球停机的共同根源**：无论是 Cloudflare 2019 年触发灾难性正则回溯（ReDoS）的 WAF 规则[[1]](https://blog.cloudflare.com/details-of-the-cloudflare-outage-on-july-2-2019/)、Fastly 2021 年由单客户有效 VCL 配置引爆的潜伏缺陷[[2]](https://www.fastly.com/blog/summary-of-june-8-outage)、CrowdStrike 2024 年导致全球约 850 万台 Windows 终端蓝屏的 Channel File 291[[3]](https://www.crowdstrike.com/wp-content/uploads/2024/08/Channel-File-291-Incident-Root-Cause-Analysis-08.06.2024.pdf)，还是 Google Cloud 2025 年跨全球复制的空字段配额策略[[4]](https://status.cloud.google.com/incidents/ow5i3PPK96RduMcb1SsW)与 Cloudflare 2025 年条目翻倍超限的 Bot 特征文件[[5]](https://blog.cloudflare.com/18-november-2025-outage/)，核心失守点都在于团队把「规则/策略/数据文件」豁免于代码发布状态机之外，令其退化为无校验机制全球同步广播。
- **存在金丝雀与自动熔断动作并不等价于安全，异步监控跑不赢并发推送**：在 `labs/tla/ConfigRollout.tla` 与 `ConfigRolloutBuggy.cfg`（`EnableCanaryGate = FALSE`，`MaxVer = 4`）中，系统明明拥有独立 `canary` 单元与故障中止动作 `HaltOnCanaryFail`，但 TLC 仅生成 28 个状态、遍历 22 个唯一状态即在深度 5 捕获 `NoGlobalOutage`（$`\text{Cardinality}(\text{HealthyCells}) \ge 3`$）违背（退出码 12）。根因在于 `PushFleetCell` 与 `HaltOnCanaryFail` 处于并发竞态，异常配置版本 `v2` 刚击溃 `canary` 便抢在熔断前冲入 `cell_a`，瞬间将健康单元从 4 跌至 2。
- **把 `canaryPassed` 写进推送动作的前置硬守卫，可将单次异常配置爆炸半径严格封顶在 1 个单元**：开启 `EnableCanaryGate = TRUE`（`ConfigRolloutFixed.cfg`）后，`PushFleetCell(c)` 必须满足蕴含式 `EnableCanaryGate => canaryPassed` 才可使能。TLC 穷举全部 162 个生成状态、127 个唯一状态（最大深度 25），`TypeOK` 与 `NoGlobalOutage` 全程 0 违背（退出码 0），并可通过强化不变量数学归纳法推广至任意生产单元数 $`N`$ 与无界发布波次。
- **回滚必须坚持「内容退回最后已知良好版本，全局版本号严格单调前滚」**：在 `ConfigRollout.tla` 中，`RollbackCell(c)` 将崩溃单元的运行版本恢复至 `lastGoodVer`，但绝不扣减全局 `targetVer`。异常配置波次收口后，下一轮修复配置直接单调递增签发 `targetVer + 1`（如跳过异常配置 `v2` 发布 `v3`），从协议源头消除版本号复用引发的边缘缓存假命中、分区节点拒拉与新旧版本混淆[[6]](https://sre.google/workbook/configuration-specifics/)[[7]](https://www.envoyproxy.io/docs/envoy/latest/api-docs/xds_protocol)。
- **模型之外的最后一道防线必须下沉到数据面本地自愈（LKG）与前向兼容约定**：有限状态机假定金丝雀能真实触发异常配置且崩溃后控制面依然可达，但真实生产存在「低频特征触发的潜伏异常配置」与「内核蓝屏/路由撤回导致的带内自锁」两条逃逸缝隙。生产落地必须将控制面必检机制、数据面 Envoy xDS 式单调 `ACK/NACK` 校验[[7]](https://www.envoyproxy.io/docs/envoy/latest/api-docs/xds_protocol)与节点本地双槽位 Last Known Good（LKG）看门狗自回退组合成端到端完整链路[[8]](https://aws.amazon.com/builders-library/ensuring-rollback-safety-during-deployments/)[[9]](https://aws.amazon.com/builders-library/avoiding-fallback-in-distributed-systems/)。

### 本章验证档案卡

| 维度 | 本章实跑证据与工程口径 |
|---|---|
| 验证方法 | 显式状态模型检验（TLA+ / TLC 广度优先全状态空间搜索）[[10]](https://lamport.azurewebsites.net/tla/book.html)[[11]](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods) |
| 可执行规约与配置 | `labs/tla/ConfigRollout.tla`、`labs/tla/ConfigRolloutBuggy.cfg`、`labs/tla/ConfigRolloutFixed.cfg` |
| 复现命令（Buggy） | `python3 labs/tla/run_tlc.py --spec ConfigRollout.tla --config ConfigRolloutBuggy.cfg` |
| 复现命令（Fixed） | `python3 labs/tla/run_tlc.py --spec ConfigRollout.tla --config ConfigRolloutFixed.cfg` |
| Buggy 实跑结果 | 违背 `NoGlobalOutage`（`returncode=12`）；`states_generated=28`，`distinct_states=22`，`depth=5`，最短反例 5 步 |
| Fixed 实跑结果 | 全部通过 PASS（`returncode=0`）；`states_generated=162`，`distinct_states=127`，`depth=25`，0 违背 |
| 核心安全不变量 | `TypeOK`（7 个状态变量有限域完整链路）与 `NoGlobalOutage`（$`\text{Cardinality}(\text{HealthyCells}) \ge 3`$） |
| 适用工程边界 | 适用于集中式配置中心、边缘路由/WAF 规则下发、特征开关平台、服务网格 xDS 推送与策略表全球复制；若配置生效即切断通信或令宿主内核宕机，须在数据面叠加本地双槽位 LKG 启动看门狗 |

---

## 第 1 章 · 问题背景与传统测试的盲区

过去十余年间，头部互联网与公有云基础设施在物理容灾上已接近极限：跨机房双路市电、跨可用区独立冷却、跨地域多活与单元化拆分，使任何单点硬件损毁或整座机房断电都难以造成全球停机。然而真实事故史却呈现出一道尖锐的拓扑悖论：多活架构把数据面切分成几十个互不干扰的物理隔水舱，全球配置推送总线、策略复制层与规则热更新通道却像一根贯穿所有隔水舱的公共管道，把所有独立单元重新缝合回了同一个逻辑共因故障域。一旦一份携带运行时致命缺陷的「异常配置（Poison Pill）」进入这根高速管道并缺乏强制状态机校验机制拦截，多活冗余非但无法吸收故障，反而在秒级高扇出广播下把单点逻辑错误同步复制成全球 P0 停机。

### 1.1 异常配置为何比二进制代码缺陷更具非对称杀伤力

传统运维直觉习惯把二进制发布视作高危操作、把动态配置视作轻量参数调整。Meta（Facebook）在 SOSP 2015 发表的全域配置管理论文用实证数据推翻了这一假设：在大规模线上环境中，动态配置变更频次远高于代码部署，且大量高严重级中断直接由配置缺陷触发[[12]](https://research.facebook.com/publications/holistic-configuration-management-at-facebook/)。Google Site Reliability Workbook 第 14–15 章进一步指出，当路由策略、限流阈值、安全正则、配额表与特征权重全部外置为热更新配置后，配置在语义上已经等同于「无编译期保护、却常绕开多波次发布流水线的解释型代码」[[13]](https://sre.google/workbook/configuration-design/)[[6]](https://sre.google/workbook/configuration-specifics/)。

将 2019 至 2025 年间六起拥有权威官方复盘的世界级异常配置事故并排观察，可以看到同一类架构漏洞在不同协议层反复重演：

- **Cloudflare 2019 WAF 正则 ReDoS**：一条语法 100% 合法的嵌套通配符规则（`.*(?:.*=.*)`）绕过金丝雀直接全球广播，面对真实 HTTP 流量触发指数级回溯，几秒内把全球边缘 CPU 打满至 100%，引发 27 分钟全球 502[[1]](https://blog.cloudflare.com/details-of-the-cloudflare-outage-on-july-2-2019/)（详见 [PM-02｜Cloudflare 2019 WAF 事故](https://zyaochen.github.io/outage-anatomy/02-cloudflare-2019-waf-regex/)）。
- **Fastly 2021 全球 503**：一名普通客户提交的有效 VCL 配置经快速同步网络数秒扩散至全球 POP，精准命中数周前随软件部署上线的潜伏缺陷，令全球约 85% 边缘节点返回 503 持续约 49 分钟[[2]](https://www.fastly.com/blog/summary-of-june-8-outage)（详见 [PM-03｜Fastly 2021 全球 503](https://zyaochen.github.io/outage-anatomy/03-fastly-2021-edge-503/)）。
- **Cloudflare 2022 Spine BGP 断流**：一次骨干路由器 BGP 策略前缀列表顺序重构，因灰度边界未能覆盖核心前缀宣告顺序，一次性撤回 19 个核心数据中心对外路由，中断全球约半数流量[[14]](https://blog.cloudflare.com/cloudflare-outage-on-june-21-2022/)（详见 [PM-04｜Cloudflare 2022 19 机房断流](https://zyaochen.github.io/outage-anatomy/04-cloudflare-2022-spine-bgp/)）。
- **CrowdStrike 2024 Channel File 291 内核蓝屏**：快速响应通道文件被定义为非代码内容更新、跳过分阶段灰度直推全球终端；该文件含 21 个输入字段，而 Windows 内核态解析器仅分配 20 个槽位，越界读取触发 BSOD 锁死全球约 850 万台终端，且启动早期蓝屏彻底切断了远端回滚通路[[3]](https://www.crowdstrike.com/wp-content/uploads/2024/08/Channel-File-291-Incident-Root-Cause-Analysis-08.06.2024.pdf)（详见 [PM-18｜CrowdStrike 2024 全球蓝屏](https://zyaochen.github.io/outage-anatomy/18-crowdstrike-2024-kernel-bsod/)）。
- **Google Cloud 2025 Service Control 全球崩溃**：带空白字段的配额策略写入区域库并在数秒内全球复制，触发缺乏空值防御且无分波次灰度保护机制的全球代理陷入循环崩溃，波及数十项核心云服务[[4]](https://status.cloud.google.com/incidents/ow5i3PPK96RduMcb1SsW)（详见 [PM-10｜Google Cloud 2025 全球崩溃](https://zyaochen.github.io/outage-anatomy/10-gcp-2025-service-control/)）。
- **Cloudflare 2025 Bot 特征文件翻倍**：数据库权限细化改变查询行为，使自动生成的 Bot 特征文件返回重复行并突破代理层硬编码的 200 项上限；文件每 5 分钟无校验机制全网广播，触发核心代理周期性恐慌崩溃[[5]](https://blog.cloudflare.com/18-november-2025-outage/)（详见 [PM-05｜Cloudflare 2025 特征文件翻倍](https://zyaochen.github.io/outage-anatomy/05-cloudflare-2025-bot-feature/)）。

这六起跨年代事故共享三条冷酷事实：异常配置在语法与基础格式层面完全合法；杀伤力源自载荷与运行时解析器或真实流量分布的动态耦合；真正将其从局部异常放大为全球停机的，正是控制面缺少「金丝雀未完成运行时验毒，生产舰队物理不可达」的必检机制。

### 1.2 静态校验与「软灰度」制造的两道虚假安全感

团队在经历首次配置事故后，往往沿着三代防线逐步演进，但前两代各自埋伏着一道极具迷惑性的虚假安全感。

第一代防线聚焦上线前静态校验：在 GitOps 流水线里堆叠 JSON Schema、Protobuf 类型检查、正则编译与离线 Linter。静态校验擅长拦截拼写错与类型越界，但从计算理论看永远无法等价于运行时安全证明[[15]](https://sre.google/sre-book/testing-reliability/)——静态检查器无从判定一条合法正则在生产长尾请求下是否触发指数回溯，也无法预知一份自动生成的特征表是否会超出某旧版解析器的硬编码数组上限。

第二代防线随后引入「金丝雀单元 + 外部监控告警自动熔断」。架构图上看似齐备，但大量生产系统实质运行在「软灰度（Soft Canary）」模式下，常见于三种反模式：

1. **异步监控与高速推送的时间常数赛跑**：发布波次开启后，配置总线或 Pull 客户端以 $`T_{\text{push}} \approx 0.5\text{–}5\text{s}`$ 的速率向全网分发，而监控链路需经历打点抓取（15–30s）、TSDB 落盘（5–15s）、规则评估（30–60s）与连续确认窗口（2–3 周期），端到端收敛时长 $`T_{\text{detect}} \approx 60\text{–}180\text{s}`$。在 $`T_{\text{push}} \ll T_{\text{detect}}`$ 的物理现实下，告警熔断几乎必然跑输并发推送。
2. **纯时间盲等式灰度（Fail-Open）**：脚本推完金丝雀后 `sleep 300`，只要期间未收到人工叫停或告警回调便自动放行全网。一旦金丝雀崩溃失联导致指标断流（No Data）或监控系统自身拥塞，无告警信号就会被误判为健康绿灯。
3. **规则/策略/数据旁路直推**：应用二进制走严密的多波次发布控制器，但 WAF 规则、特征文件、内核内容包与跨区数据库策略表走独立同步任务直通全球数据面，等效于硬编码关闭校验机制。

![从全局秒推到状态机必检机制：三代防异常配置方案的演进与盲区](assets/06-config-rollout-poison-pill/fig-01.svg)

只有跃迁至第三代——把信任模型从「默认放行、告警再停（Fail-Open）」翻转为「默认锁死、凭当前版本在金丝雀上的显式健康签章解锁（Fail-Closed）」，并叠加全局单调版本前滚与数据面本地 LKG 自愈——配置推送才具备确定性的安全边界。

### 1.3 传统单元测试与预发回归为什么抓不住这 5 步并发穿透

拥有高单测覆盖率的配置中心依然频发异常配置穿透，根源在于传统测试存在三道盲区：

- **单元测试的单动作串行偏置**：开发者会分别测试 `PublishConfig` 递增版本号、`HaltOnCanaryFail` 将崩溃波次置为 `Halted`、`RollbackCell` 恢复 `lastGoodVer`，每个接口单独看都 100% 正确；但单测总是按理想串行顺序调用，绝少在 `PushCanary` 刚崩、`HaltOnCanaryFail` 尚未落盘的窗口内插入并发的 `PushFleetCell("cell_a")`。
- **集成测试桩人为消灭了异步交错**：预发回归大多验证「好配置能否全网收敛」，即便写了异常配置回滚用例，测试脚本也常以同步步骤轮询驱动，掩盖了真实生产中异步分发工作池与边缘定时 Pull 客户端的抢跑竞态[[16]](https://sre.google/workbook/canarying-releases/)[[17]](https://aws.amazon.com/builders-library/automating-safe-hands-off-deployments/)。
- **跨多波次的状态重置漏洞极难手工穷举**：连续经历「好配置升级 → 异常配置熔断回滚 → 再次发布异常配置或修复配置」时，若新波次漏掉重置 `canaryPassed`、或健康探针未核验金丝雀已运行最新 `targetVer`、或回滚误改全局版本号，手工挑几个场景测试极易漏网。正如 AWS 在 CACM 2015 中所验证的，这类并发交错与跨波次状态重置缺陷恰恰是 TLA+ 与 TLC 模型检验器的绝对主场[[11]](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)。

---

## 第 2 章 · 数学建模与形式化规约

为了把架构争论转化为可由机器裁决的数学命题，我们用 TLA+（Temporal Logic of Actions）将配置发布控制面与多单元数据面抽象为初始谓词 `Init` 与非确定性状态转移关系 `Next`[[10]](https://lamport.azurewebsites.net/tla/book.html)。本节逐段拆解仓库中的可执行规约 `labs/tla/ConfigRollout.tla`（149 行）及其双配置文件 `ConfigRolloutBuggy.cfg` 与 `ConfigRolloutFixed.cfg`。

### 2.1 模型拓扑、常量与 7 个状态变量

打开 `labs/tla/ConfigRollout.tla` 顶部声明区，规约将全球舰队建模为 1 个金丝雀单元 `canary` 与 3 个生产单元 `FleetCells = {"cell_a", "cell_b", "cell_c"}`，仅由 `MaxVer` 与 `EnableCanaryGate` 两个常量控制：

```tla
EXTENDS Naturals, FiniteSets

CONSTANTS
    MaxVer,             \* Maximum configuration version modeled
    EnableCanaryGate    \* Guard: enforce canary health gate before fleet push

FleetCells == {"cell_a", "cell_b", "cell_c"}
Cells == {"canary"} \cup FleetCells

VARIABLES
    targetVer,          \* 1..MaxVer (latest published config version)
    lastGoodVer,        \* 1..MaxVer (most recent verified healthy version)
    verKind,            \* [1..MaxVer -> {"Good", "Poison"}]
    rolloutPhase,       \* {"Idle", "Staged", "Rolling", "Halted"}
    canaryPassed,       \* BOOLEAN (canary passed health check on targetVer)
    cellVer,            \* [Cells -> 1..MaxVer]
    cellHealth          \* [Cells -> {"Healthy", "Crashed"}]

HealthyCells == {c \in Cells : cellHealth[c] = "Healthy"}
```

7 个状态变量的类型域、冷启动初值（`Init`，L47–L54）与真实工程语义精确对照如下：

| 状态变量 | 所属角色 | 类型域（`TypeOK`） | 初始值（`Init`） | 工程语义映射 |
|---|---|---|---|---|
| `targetVer` | 发布控制面 | $`1..\text{MaxVer}`$ | 1 | 全局配置版本发号器的当前最新版本号（如 Envoy xDS `version_info`），跨波次严格单调不减 |
| `lastGoodVer` | 发布控制面 | $`1..\text{MaxVer}`$ | 1 | 最近一个在金丝雀验证保持健康的最后已知良好版本号（LKG 回滚基线） |
| `verKind` | 外部配置属性 | `[1..MaxVer -> {"Good", "Poison"}]` | 全 `"Good"` | 各版本号的真实运行时属性：正常生效（`"Good"`）或触发崩溃的合法语法异常配置（`"Poison"`） |
| `rolloutPhase` | 发布控制面 | `{"Idle", "Staged", "Rolling", "Halted"}` | `"Idle"` | 当前波次生命周期阶段：空闲、已暂存、推送中、已熔断等待回滚 |
| `canaryPassed` | 发布控制面 | `BOOLEAN` | `TRUE` | 针对当前 `targetVer`，金丝雀健康探针是否已签发通过凭证 |
| `cellVer` | 4 个数据面单元 | `[Cells -> 1..MaxVer]` | 全 1 | `canary` 与 `cell_a`、`cell_b`、`cell_c` 各自当前实际运行的配置版本号 |
| `cellHealth` | 4 个数据面单元 | `[Cells -> {"Healthy", "Crashed"}]` | 全 `"Healthy"` | 四个单元各自的运行时健康态；加载 `"Poison"` 即跌入 `"Crashed"` |

这套最小充分模型包含两处核心建模取舍：第一，选择「1 金丝雀 + 3 生产单元」配合严格多数派底线 $`\text{Cardinality}(\text{HealthyCells}) \ge 3`$，直接映射单元化架构中的 $`N+1`$ 冗余容量约定（参见 [CTL-13｜配置秒级推送与异常配置防护](https://zyaochen.github.io/sre-control/13-config-push-poison-pill/) 与 [SRE-12｜多活与单元化](https://zyaochen.github.io/sre-runbook/12-multi-active-cells/)）——允许金丝雀试毒牺牲，但绝不允许异常配置越界波及哪怕 1 个生产 Cell；第二，用非确定性二值 `verKind` 贯彻零信任静态校验原则，迫使安全证明在任意一轮发布都可能是致命异常配置的最坏假设下成立。

### 2.2 8 个原子动作、版本单调约定与非确定性交错语义

`ConfigRollout.tla` 用 8 个原子动作刻画完整的配置发布、试毒、批准/熔断、生产推进、故障回滚与波次收口（L57–L131）。前半段 5 个动作负责签发单调版本与金丝雀判定：

```tla
PublishConfig(kind) ==
    /\ rolloutPhase = "Idle"
    /\ targetVer < MaxVer
    /\ kind \in {"Good", "Poison"}
    /\ LET nextV == targetVer + 1
       IN  /\ targetVer' = nextV
           /\ verKind' = [verKind EXCEPT ![nextV] = kind]
           /\ rolloutPhase' = "Staged"
           /\ canaryPassed' = FALSE
    /\ UNCHANGED <<lastGoodVer, cellVer, cellHealth>>

StartRollout ==
    /\ rolloutPhase = "Staged"
    /\ rolloutPhase' = "Rolling"
    /\ UNCHANGED <<targetVer, lastGoodVer, verKind, canaryPassed, cellVer, cellHealth>>

PushCanary ==
    /\ rolloutPhase = "Rolling"
    /\ cellVer["canary"] < targetVer
    /\ cellVer' = [cellVer EXCEPT !["canary"] = targetVer]
    /\ cellHealth' = [
           cellHealth EXCEPT !["canary"] =
               IF verKind[targetVer] = "Poison" THEN "Crashed" ELSE "Healthy"
       ]
    /\ UNCHANGED <<targetVer, lastGoodVer, verKind, rolloutPhase, canaryPassed>>

ApproveCanary ==
    /\ rolloutPhase = "Rolling"
    /\ ~canaryPassed
    /\ cellVer["canary"] = targetVer
    /\ cellHealth["canary"] = "Healthy"
    /\ canaryPassed' = TRUE
    /\ lastGoodVer' = targetVer
    /\ UNCHANGED <<targetVer, verKind, rolloutPhase, cellVer, cellHealth>>

HaltOnCanaryFail ==
    /\ rolloutPhase = "Rolling"
    /\ cellVer["canary"] = targetVer
    /\ cellHealth["canary"] = "Crashed"
    /\ rolloutPhase' = "Halted"
    /\ UNCHANGED <<targetVer, lastGoodVer, verKind, canaryPassed, cellVer, cellHealth>>
```

后半段 3 个动作负责生产舰队推送、熔断回滚与波次收尾，其中 `PushFleetCell(c)` 第 109 行的 `(EnableCanaryGate => canaryPassed)` 是区分 Buggy 与 Fixed 架构的唯一分水岭：

```tla
PushFleetCell(c) ==
    /\ c \in FleetCells
    /\ rolloutPhase = "Rolling"
    /\ cellVer[c] < targetVer
    /\ (EnableCanaryGate => canaryPassed)
    /\ cellVer' = [cellVer EXCEPT ![c] = targetVer]
    /\ cellHealth' = [
           cellHealth EXCEPT ![c] =
               IF verKind[targetVer] = "Poison" THEN "Crashed" ELSE "Healthy"
       ]
    /\ UNCHANGED <<targetVer, lastGoodVer, verKind, rolloutPhase, canaryPassed>>

RollbackCell(c) ==
    /\ rolloutPhase = "Halted"
    /\ cellHealth[c] = "Crashed"
    /\ cellVer' = [cellVer EXCEPT ![c] = lastGoodVer]
    /\ cellHealth' = [cellHealth EXCEPT ![c] = "Healthy"]
    /\ UNCHANGED <<targetVer, lastGoodVer, verKind, rolloutPhase, canaryPassed>>

FinishWave ==
    /\ rolloutPhase \in {"Rolling", "Halted"}
    /\ \A c \in Cells : cellHealth[c] = "Healthy"
    /\ (rolloutPhase = "Rolling" => \A c \in Cells : cellVer[c] = targetVer)
    /\ rolloutPhase' = "Idle"
    /\ UNCHANGED <<targetVer, lastGoodVer, verKind, canaryPassed, cellVer, cellHealth>>
```

这 8 个动作通过析取（`\/`）组成 `Next`，暗含五条极易在工程代码里写漏的状态机约定：

1. **单波次串行互斥（`rolloutPhase = "Idle"`）**：禁止在上一轮异常配置尚未回滚收口前并发签发新版本，避免集群落入半新半旧多波次交错的混乱态。
2. **新版本签发强制清零校验机制签章（`canaryPassed' = FALSE`）**：防止上一轮 `Good` 版本遗留的 `canaryPassed = TRUE` 放行新一轮 `Poison` 版本。
3. **版本对齐批准与唯一 `lastGoodVer` 推进点**：`ApproveCanary` 同时断言 `cellVer["canary"] = targetVer` 与 `cellHealth["canary"] = "Healthy"`，既防「金丝雀尚在跑旧版本就被误判通过」的假绿漏洞，也保证回滚基线 `lastGoodVer` 永不被未验证异常配置污染。
4. **内容回退而全局版本号严格单调前滚**：`RollbackCell(c)` 仅把崩溃节点的运行版本退回 `lastGoodVer`，却把全局 `targetVer` 锁在 `UNCHANGED` 中。当异常配置 `v2` 熔断回滚并 `FinishWave` 后，下一轮 `PublishConfig` 自动推进至 `nextV = 3`，既满足全网 `cellVer[c] = 1 < 3` 的平滑覆盖，又彻底避免版本号倒退或复用引发的缓存与分区节点版本混淆[[6]](https://sre.google/workbook/configuration-specifics/)[[7]](https://www.envoyproxy.io/docs/envoy/latest/api-docs/xds_protocol)。
5. **蕴含式校验机制的开关语义**：在命题逻辑中 `EnableCanaryGate => canaryPassed` 等价于 `(~EnableCanaryGate) \/ canaryPassed`。校验机制关闭时该条件恒真，允许 `PushFleetCell` 与 `HaltOnCanaryFail` 无序竞态；校验机制开启后，在 `ApproveCanary` 执行前全部生产单元的推送入口被彻底锁死。

![ConfigRollout.tla 的四阶段发布控制面状态机：8 个动作如何驱动 7 个状态变量](assets/06-config-rollout-poison-pill/fig-02.svg)

如上图所示，校验机制关闭时 `PushFleetCell` 混在 `Rolling` 节点的紫色自环上直接与 `PushCanary` 竞跑；开启必检机制后，生产推送被完全隔离进右下角的绿色 `CanaryPassed` 域，异常配置只能沿 `Halted -> Recovered -> Idle` 完整链路自愈。

### 2.3 安全不变量 `NoGlobalOutage` 与双配置对照设计

规约底部定义了类型完整链路不变量 `TypeOK` 与核心可用性不变量 `NoGlobalOutage`：

```tla
NoGlobalOutage ==
    Cardinality(HealthyCells) >= 3
```

两份对照配置 `ConfigRolloutBuggy.cfg` 与 `ConfigRolloutFixed.cfg` 仅 `EnableCanaryGate` 一行取值不同，构成严格的 A/B 形式化验证：

```cfg
\* labs/tla/ConfigRolloutBuggy.cfg（Fixed 仅将 EnableCanaryGate 改为 TRUE）
SPECIFICATION Spec

CONSTANTS
    MaxVer = 4
    EnableCanaryGate = FALSE

INVARIANTS
    TypeOK
    NoGlobalOutage

CHECK_DEADLOCK FALSE
```

将 `MaxVer` 设为 4 而非 2，是为了从初始态 `v1` 完整覆盖 3 轮连续波次（`v2`、`v3`、`v4`），一次性穷举全部 $`2^3 = 8`$ 种跨波次好/异常配置交替组合以及 3 个生产 Cell 的 $`3! = 6`$ 种并发推送排列，同时把验证耗时压在 3 秒以内；设置 `CHECK_DEADLOCK FALSE` 则是因为有界守卫 `targetVer < MaxVer` 会在第 3 轮波次收口到 `Idle` 后自然截断后继动作，避免把预期的有界终态误判为协议死锁。

---

## 第 3 章 · 机器实跑证据：5 步反例 Trace 解剖与全状态空间证明

完成建模后，我们使用仓库内置的纯标准库驱动脚本 `labs/tla/run_tlc.py`（自动校验并调用官方 `tla2tools.jar v1.8.0`）实跑双配置，以获取可 100% 复现的机器证据。

### 3.1 两条可复现命令与真实 TLC 实跑输出

在仓库根目录执行以下两条命令：

```bash
python3 labs/tla/run_tlc.py --spec ConfigRollout.tla --config ConfigRolloutBuggy.cfg
python3 labs/tla/run_tlc.py --spec ConfigRollout.tla --config ConfigRolloutFixed.cfg
```

实跑终端输出如下（由 `python3 labs/tla/run_tlc.py --verify` 实跑验证）：

```text
ConfigRollout.tla + ConfigRolloutBuggy.cfg: VIOLATED(NoGlobalOutage, trace=5 states) | generated=28 distinct=22 depth=5 (1.43s)
  trace: Init -> PublishConfig("Poison") -> StartRollout -> PushCanary -> PushFleetCell("cell_a")

ConfigRollout.tla + ConfigRolloutFixed.cfg: PASS | generated=162 distinct=127 depth=25 (2.50s)
```

双配置实跑量化对比汇总如下：

| 配置名称 | `EnableCanaryGate` | `MaxVer` | 检验结论 | 退出码（`returncode`） | 违背不变量 | 生成状态数（`states_generated`） | 唯一状态数（`distinct_states`） | 搜索深度（`depth`） |
|---|---|---|---|---|---|---|---|---|
| `ConfigRolloutBuggy.cfg` | `FALSE` | 4 | `VIOLATED`（5 步反例） | 12 | `NoGlobalOutage` | 28 | 22 | 5 |
| `ConfigRolloutFixed.cfg` | `TRUE` | 4 | PASS（全图 0 违背） | 0 | 无 | 162 | 127 | 25 |

之所以安全版本的 `ConfigRolloutFixed.cfg` 状态数（162 / 127）和深度（25）反超有缺陷的 `ConfigRolloutBuggy.cfg`（28 / 22 / 5），原因在于 TLC 的广度优先搜索（BFS）提前终止机制：Buggy 模式刚展开到第 5 层便命中违背不变量的反例并立即带着退出码 12 退出，只探索了全状态空间的极小一角；而 Fixed 模式因全程零违背，TLC 必须将 3 轮波次的全部合法状态穷举到深度 25 的最末叶子节点，逐一查验完全部 127 个去重唯一状态后才签发 PASS（退出码 0）。证伪一个协议只需一条 5 步反例，证明有界安全必须走遍全部 127 个可达状态。

### 3.2 5 步最短反例 Trace 逐状态解剖

下表逐状态复原 `ConfigRolloutBuggy.cfg` 实跑捕获的 5 步最短反例 Trace，全部 7 个状态变量与规约源码行号取自 TLC 实跑反例（表中 `verKind` 简记 `G="Good"`、`P="Poison"`，`cellHealth` 简记 `H="Healthy"`、`C="Crashed"`）：

| 状态步 | 触发动作与规约源码位置 | `targetVer` / `lastGoodVer` | `verKind` (v1..v4) | `rolloutPhase` | `canaryPassed` | `cellVer` (`canary`,`a`,`b`,`c`) | `cellHealth` (`canary`,`a`,`b`,`c`) | `|HealthyCells|` |
|---|---|---|---|---|---|---|---|---|
| State 1 | `Init`（初始谓词） | 1 / 1 | `(G, G, G, G)` | `"Idle"` | `TRUE` | `(1, 1, 1, 1)` | `(H, H, H, H)` | 4（安全） |
| State 2 | `PublishConfig("Poison")`（L58–L66） | 2 / 1 | `(G, P, G, G)` | `"Staged"` | `FALSE` | `(1, 1, 1, 1)` | `(H, H, H, H)` | 4（安全） |
| State 3 | `StartRollout`（L70–L72） | 2 / 1 | `(G, P, G, G)` | `"Rolling"` | `FALSE` | `(1, 1, 1, 1)` | `(H, H, H, H)` | 4（安全） |
| State 4 | `PushCanary`（L76–L83） | 2 / 1 | `(G, P, G, G)` | `"Rolling"` | `FALSE` | `(2, 1, 1, 1)` | `(C, H, H, H)` | 3（临界） |
| State 5 | `PushFleetCell("cell_a")`（L106–L115） | 2 / 1 | `(G, P, G, G)` | `"Rolling"` | `FALSE` | `(2, 2, 1, 1)` | `(C, C, H, H)` | `2 < 3`（违背） |

将这张状态迁移表投影至控制面与四单元泳道，得到如下 5 步反例时空图：

![TLC 实跑 5 步最短反例：EnableCanaryGate = FALSE 下异常配置抢跑击穿 NoGlobalOutage](assets/06-config-rollout-poison-pill/fig-03.svg)

这条 5 步反例精准击碎了三类工程错觉：

1. **即使「先推金丝雀」也照样击穿**：State 4 确实先执行了 `PushCanary`，令 `canary` 崩溃并把健康单元压到临界值 3，此时自动熔断动作 `HaltOnCanaryFail` 的所有前置条件也已全部满足。
2. **State 4 爆发 1 对 3 的并发竞态**：在 State 4，控制面同时面对 1 条止损边（`HaltOnCanaryFail`）和 3 条越界推送边（`PushFleetCell` 推向 `cell_a`/`cell_b`/`cell_c`）。因为 `EnableCanaryGate = FALSE` 使守卫恒为 `TRUE`，尽管内存里明明白白记录着 `canaryPassed = FALSE`，只要分发总线或客户端 Pull 轮询比监控告警收敛快一步，系统就会落入 State 5：`cell_a` 加载异常配置 `v2` 崩溃，健康集合收缩为 `{"cell_b", "cell_c"}`（基数 `2 < 3`），`NoGlobalOutage` 当场破裂。
3. **同深度的直接绕过等价类**：在 `EnableCanaryGate = FALSE` 下，深度 5 还存在不经 `PushCanary`、连续执行 `PushFleetCell("cell_a")` 与 `PushFleetCell("cell_b")` 的对称反例，直接对应 Cloudflare 2019 / 2025、CrowdStrike 2024 与 Google Cloud 2025 等旁路直推事故。

### 3.3 `EnableCanaryGate = TRUE` 的状态纸带分叉、深度 25 算术与无界归纳证明

将完全相同的 State 1 → State 4 序列注入 `ConfigRolloutFixed.cfg`（`EnableCanaryGate = TRUE`），命运在 State 4 彻底分叉：由于 `canaryPassed = FALSE`，三条 `PushFleetCell` 越界出边全部被守卫 `TRUE => FALSE` 剪断，`ApproveCanary` 与 `FinishWave` 亦不满足前置条件，系统被迫沿着唯一合法的自愈轨迹推进——State 5 执行 `HaltOnCanaryFail` 切入 `"Halted"`，State 6 执行 `RollbackCell("canary")` 将金丝雀恢复至 `lastGoodVer = 1` 且重回 4/4 全绿，State 7 由 `FinishWave` 释放波次锁回到 `"Idle"`，State 8 发布修复配置时因 `targetVer` 维持 2 不倒退，直接单调签发 `v3` 绕开被污染的 `v2`。

![同一异常配置 v2 在 Buggy 与 Fixed 状态纸带上的分叉：穿透失守与金丝雀自愈](assets/06-config-rollout-poison-pill/fig-04.svg)

顺着纸带可以精确复算 `ConfigRolloutFixed.cfg` 的 `depth = 25` 与 `distinct_states = 127`：

- **单轮 `"Good"` 波次恰好消耗 8 步**：`PublishConfig` (1) + `StartRollout` (1) + `PushCanary` (1) + `ApproveCanary` (1) + 3 个生产 Cell 任意顺序推送 (3) + `FinishWave` (1) = 8 次转移。中间 3 个生产 Cell 构成 3 维布尔超立方体（$`2^3 = 8`$ 态），加前后 4 个线性态共产生 12 个新唯一状态。
- **单轮 `"Poison"` 波次恰好消耗 6 步**：`PublishConfig` (1) + `StartRollout` (1) + `PushCanary` (1) + `HaltOnCanaryFail` (1) + `RollbackCell("canary")` (1) + `FinishWave` (1) = 6 次转移，呈纯线性无分支结构，产生 6 个新唯一状态。
- **最大深度严格等于 25**：`Init` 占深度 1，`MaxVer = 4` 允许最多 3 轮波次。对包含 $`g`$ 轮好配置与 $`p`$ 轮异常配置（$`g + p = 3`$）的任意发布史，终态深度精确满足：

$$
\text{Depth}(g, p) = 1 + 8g + 6p \in \{19, 21, 23, 25\}
$$

当连续 3 轮均发布 `"Good"` 配置（$`g = 3, p = 0`$）时，恰好取得全局最大深度 $`1 + 3 \times 8 = 25`$，与 TLC 实跑输出 `depth = 25` 严丝合缝。同时无论好配置还是异常配置都能完整回到 `"Idle"`，证实了中间波次无协议死锁。

#### 无界规模的数学归纳证明与三根承重柱检验

为了将有限界验证（$`|\text{FleetCells}| = 3, \text{MaxVer} = 4`$）推广至任意生产单元规模 $`N \ge 1`$ 与无界版本演进 $`\text{MaxVer} \in \mathbb{N}^+`$，构造三合一强化归纳不变量 $`I_{\text{strong}} \triangleq I_1 \land I_2 \land I_3`$：

$$
\begin{aligned}
I_1 &\triangleq \text{verKind}[\text{lastGoodVer}] = \text{"Good"} \\
I_2 &\triangleq \text{canaryPassed} \implies \text{verKind}[\text{targetVer}] = \text{"Good"} \\
I_3 &\triangleq \forall c \in \text{FleetCells} : \text{cellHealth}[c] = \text{"Healthy"}
\end{aligned}
$$

- **归纳基（Base Case）**：在 `Init` 下，`lastGoodVer = targetVer = 1`，`verKind` 全为 `"Good"`，所有 Cell 均 `"Healthy"`，故 $`I_1, I_2, I_3`$ 全部成立。
- **归纳步（Inductive Step）**：假设在状态 $`s`$ 中 $`I_{\text{strong}}`$ 成立且 `EnableCanaryGate = TRUE`，逐项检查 8 个动作：
  1. `PublishConfig(kind)`：由于 `nextV = targetVer + 1 > lastGoodVer`（`lastGoodVer` 永不超过 `targetVer`），`verKind'[lastGoodVer]` 不变，$`I_1`$ 保持；`canaryPassed'` 强制清零为 `FALSE`，蕴含式 $`I_2`$ 前件为假自动成立；`cellHealth` 未变，$`I_3`$ 保持。
  2. `StartRollout`、`HaltOnCanaryFail`、`FinishWave`：不修改 $`I_{\text{strong}}`$ 涉及的任何变量，平凡保持。
  3. `PushCanary`：仅修改 `"canary"` 的状态，而 `"canary" \notin \text{FleetCells}`，故 $`I_1, I_2, I_3`$ 全保持。
  4. `ApproveCanary`：前置条件要求 `cellVer["canary"] = targetVer` 且 `cellHealth["canary"] = "Healthy"`，结合 `PushCanary` 语义必推出 `verKind[targetVer] = "Good"`。因此赋值 `canaryPassed' = TRUE` 与 `lastGoodVer' = targetVer` 后，$`I_1, I_2`$ 同时成立；`cellHealth` 不变，$`I_3`$ 保持。
  5. `PushFleetCell(c)`：在 `EnableCanaryGate = TRUE` 下强制要求 `canaryPassed = TRUE`。由归纳假设 $`I_2`$ 立即推得 `verKind[targetVer] = "Good"`，故 `cellHealth'[c]` 必取 `"Healthy"`，$`I_3`$ 严格保持；其余变量未变，$`I_1, I_2`$ 保持。
  6. `RollbackCell(c)`：仅将崩溃单元恢复为 `"Healthy"`，不破坏 $`I_3`$，也不改写其余变量，$`I_{\text{strong}}`$ 保持。
- **导出全局安全不变量**：由 $`I_3`$ 恒成立直接得出 $`\text{FleetCells} \subseteq \text{HealthyCells}`$，因此在任意 $`N`$ 单元全球舰队中恒有：

$$
\text{Cardinality}(\text{HealthyCells}) \ge |\text{FleetCells}| = N
$$

当 $`N = 3`$ 时即永久满足 `NoGlobalOutage`（$`\ge 3`$）。更重要的是，这段归纳证明锁定了协议里缺一不可的三根承重柱：一旦代码遗漏 `PublishConfig` 中的 `canaryPassed' = FALSE`（首轮好配置残留签章将在次轮直接放行异常配置）、或遗漏 `ApproveCanary` 中的 `cellVer["canary"] = targetVer`（探针拿着旧版本健康态给新异常配置盖绿章并污染 `lastGoodVer`）、或关闭 `PushFleetCell` 的硬守卫，归纳链条就会立刻断裂。

---

## 第 4 章 · 模型抽象边界与落到真实生产的保护机制

TLC 返回 PASS 证明的是「在规约刻画的抽象世界里，安全不变量绝对成立」；真实生产中的高危逃逸往往藏在模型为了收敛状态空间而简化的物理假设里。本章逐一拆解 `ConfigRollout.tla` 的六道抽象边界，并给出可落地的控制面与数据面双端工程约定。

### 4.1 诚实拆解 `ConfigRollout.tla` 的六道抽象边界

1. **金丝雀流量代表性与潜伏型异常配置边界**：`PushCanary` 用确定性分支假设异常配置在金丝雀上必然立即崩溃。但真实异常配置常依赖特定低频请求特征、边缘编码或大客户策略组合触发（如 Fastly 2021[[2]](https://www.fastly.com/blog/summary-of-june-8-outage)）。若金丝雀只接内部或合成流量，异常配置会在金丝雀伪装为 `"Healthy"` 骗取 `ApproveCanary`。生产金丝雀必须采样具有统计代表性的真实流量切片，并结合序贯假设检验控制漏检率[[16]](https://sre.google/workbook/canarying-releases/)，详见 [CTL-15｜金丝雀的统计判定](https://zyaochen.github.io/sre-control/15-canary-sequential-testing/)。
2. **隐蔽旁路同步通道边界**：规约假定 `PublishConfig` 是全网唯一入口，但现实中数据库周期导出的特征文件（Cloudflare 2025[[5]](https://blog.cloudflare.com/18-november-2025-outage/)）、跨区异步复制的配额策略表（Google Cloud 2025[[4]](https://status.cloud.google.com/incidents/ow5i3PPK96RduMcb1SsW)）与安全通道文件（CrowdStrike 2024[[3]](https://www.crowdstrike.com/wp-content/uploads/2024/08/Channel-File-291-Incident-Root-Cause-Analysis-08.06.2024.pdf)）常绕开发布控制面直推全球。任何能改写关键路径执行流的数据同步都必须收拢进同一套波次状态机。
3. **带内回滚自依赖边界**：`RollbackCell(c)` 假设崩溃中的单元仍可接收控制面下发的 `lastGoodVer`。一旦异常配置撤回骨干 BGP 路由（Cloudflare 2022[[14]](https://blog.cloudflare.com/cloudflare-outage-on-june-21-2022/)）、令配置拉取进程在启动期 CrashLoop 或令内核态直接蓝屏（CrowdStrike 2024[[3]](https://www.crowdstrike.com/wp-content/uploads/2024/08/Channel-File-291-Incident-Root-Cause-Analysis-08.06.2024.pdf)），控制面通往受害节点的带内通信链路会被异常配置亲手剪断，远端回滚彻底瘫痪，必须依靠节点本地自愈或带外应急通道破局，参见 [PLT-08｜应急变更通道与 Break-Glass 工程](https://zyaochen.github.io/sre-platform/08-break-glass-emergency-delivery/)。
4. **回滚本身非绝对安全边界**：AWS Builders' Library 明确指出，回滚本质上是反方向的新发布[[8]](https://aws.amazon.com/builders-library/ensuring-rollback-safety-during-deployments/)——若新配置期间已写入不可逆 Schema、新二进制已移除旧配置项，或集群存在类似 Knight Capital 2012 年的漏发漂移，不对称回滚反而会放大故障（参见 [PM-19｜Knight Capital 2012 45 分钟崩盘](https://zyaochen.github.io/outage-anatomy/19-knight-capital-2012-deploy/)）。
5. **慢速异常配置与 Bake Time 观测滞后边界**：模型将健康变化压缩进单步原子转移，省略了物理时间。针对缓慢内存泄漏、连接池渐进耗尽或缓存命中率缓降等慢速异常配置，金丝雀必须设立足够覆盖故障时间常数的强制 Bake Time，且健康探针须覆盖 CPU、堆内存斜率、GC 停顿与 P99 尾延迟而非仅盯 5xx[[17]](https://aws.amazon.com/builders-library/automating-safe-hands-off-deployments/)。
6. **单 Cell 内部非原子与进程内配置撕裂边界**：真实 Cell 含数百台实例且进程常订阅多份关联配置；若进程热重载缺少原子不可变快照替换（RCU / Atomic Pointer Swap），请求会读到「旧路由配新鉴权」的内存撕裂态，详见 [RT-18｜热配置加载、SDK 依赖与进程内故障半径](https://zyaochen.github.io/sre-runtime/18-runtime-config-reload-sdk-bloat/)。

### 4.2 经典异常配置事故与工业级配置推送系统的防线对照

把上述世界级事故与 Meta Configerator、Envoy xDS、AWS AppConfig 三套超大规模工业配置体系并排映射到 `ConfigRollout.tla` 的保护机制坐标系中，防线差异一目了然：

![经典异常配置事故与工业推送系统的防线对照矩阵](assets/06-config-rollout-poison-pill/fig-05.svg)

三类工业标杆系统补齐模型边界的核心做法值得直接复用：

- **Meta Configerator（消灭旁路 + 统一波次 + 本地磁盘快照）**：Tang 等人（SOSP 2015）介绍 Meta 将数十万项配置统一收敛进单一 Config-as-Code 仓库与语义校验流水线，强制走「沙箱 → 单小流量集群 → 逐区域扩展」的硬金丝雀波次，并在宿主机本地磁盘缓存 LKG 快照，确保全局配置控制面彻底宕机时业务重启仍维持静态稳定[[9]](https://aws.amazon.com/builders-library/avoiding-fallback-in-distributed-systems/)[[12]](https://research.facebook.com/publications/holistic-configuration-management-at-facebook/)。
- **Envoy xDS 协议（严格单调 `version_info` + 数据面 `ACK/NACK` 拒收）**：Envoy xDS 每次下发 `DiscoveryResponse` 携带严格单调的 `version_info` 与唯一 `nonce`[[7]](https://www.envoyproxy.io/docs/envoy/latest/api-docs/xds_protocol)。数据面先在内存沙箱完整校验并预构建路由图谱，校验通过才原子切指针并回传新 `version_info` 的 `ACK`；一旦发现非法或越界配置，原地拒收、继续用旧 LKG 无损服务，并回传携带旧 `version_info` 与 `error_detail` 的 `NACK` 触发控制面熔断。
- **AWS AppConfig 与 hands-off 多波次流水线**：AWS 将不可变单调版本、JSON Schema/Lambda 语义校验、按 AZ/Region 隔离的渐进部署策略、强制 `FinalBakeTimeInMinutes` 与 CloudWatch 告警自动回滚整合为托管状态机[[17]](https://aws.amazon.com/builders-library/automating-safe-hands-off-deployments/)[[18]](https://docs.aws.amazon.com/appconfig/latest/userguide/what-is-aws-appconfig.html)。云原生渐进交付与大规模 GitOps 协调详见 [CTL-14｜渐进发布控制器](https://zyaochen.github.io/sre-control/14-progressive-delivery-controllers/) 与 [PLT-07｜大规模 GitOps 协调运维](https://zyaochen.github.io/sre-platform/07-gitops-at-scale/)。

### 4.3 控制面与数据面双端落地的四类标准工程约定

1. **控制面多级波次必检机制与 Pull 视图统一收口**：生产舰队应按故障域划分为指数级波次（Wave 0 离线/影子 → Wave 1 单 AZ 1% 金丝雀 → Wave 2 单 Region 10% → Wave 3 跨区逐批全量），且 Push 调度器与 Pull 拉取 API 必须共用同一个强一致授权函数，杜绝 Pull 客户端抢跑：

```go
// 控制面多波次硬门禁（与 ConfigRollout.tla L89 & L109 严格同构）
func (c *RolloutController) AuthorizeCellVersion(cell CellID) (uint64, error) {
    state, err := c.store.LoadRolloutState()
    if err != nil {
        return 0, err
    }
    // 非 Rolling 阶段（含 Halted 熔断态）一律只返回已验证的 lastGoodVer
    if state.Phase != PhaseRolling {
        return state.LastGoodVer, nil
    }
    wave := c.topology.WaveOf(cell)
    if wave == WaveCanary {
        return state.TargetVer, nil
    }
    prev := state.Waves[wave-1]
    if prev.VerifiedVer != state.TargetVer ||
        !prev.HealthPassed ||
        prev.BakeElapsed < prev.MinBakeDuration ||
        prev.NackRate > c.policy.MaxAllowedNackRate {
        return state.LastGoodVer, nil
    }
    return state.TargetVer, nil
}
```

2. **内容回滚而版本号严格单调前滚（Immutable Roll-Forward）**：熔断回滚时绝不把全局最新版本号从 `v42` 倒退回 `v41`，而是把 `v41` 的不可变字节流重新签发为新版本号 `v43`（附 `content_sha256`、`reverted_poison_version: 42` 与签名）。客户端只需恪守「仅接受 `incoming.version > local.version` 且验签通过」的单一规则：误吸异常配置 `v42` 的金丝雀节点因 `43 > 42` 立即回退止血；停留在 `v41` 的生产节点看到 `content_sha256` 一致则原地更新版本号零开销跳过重载，彻底消除边缘缓存与网络分区节点的版本倒退混乱。

3. **数据面双槽位本地 LKG 与崩溃看门狗自愈（破解带内自锁）**：针对生效即断网或内核蓝屏的高危配置，每个数据面节点在本地磁盘维护只读 `lkg.cfg`、待试运行 `candidate.cfg` 与带校验和的 `trial.meta = {candidate_ver, boot_attempts, state}`：
   - **沙箱预检与原子写候选槽**：新配置完成验签、Schema 与条目数上限检查后，经 `write -> fsync -> atomic rename` 写入 `candidate.cfg` 并标记 `TRIAL_PENDING`、`boot_attempts = 0`，绝不覆盖 `lkg.cfg`。
   - **先落盘计数式启动试跑（Fail-Closed Boot Watchdog）**：加载 `candidate.cfg` 前先将 `boot_attempts` 递增为 1 并 `fsync` 落盘，再应用新配置。即便 1 毫秒后进程猝死或内核蓝屏，`boot_attempts = 1` 已留证于磁盘。
   - **崩溃重启自动拉黑异常配置并回退 LKG**：看门狗或引导器重启服务时首读 `trial.meta`，一旦发现 `TRIAL_PENDING` 且 `boot_attempts >= 1`，立即跳过并本地拉黑 `candidate_ver`、无条件加载 `lkg.cfg` 恢复业务与网络连通，并向控制面上报 `NACK(ver=42, reason="boot_watchdog_reverted")` 驱动全局熔断。
   - **存活考核通过后原子晋升**：唯有 `candidate.cfg` 连续健康运行满本地考核窗（如 60 秒无崩溃、CPU/内存未越界、控制面心跳正常），才通过原子 `rename("candidate.cfg", "lkg.cfg")` 晋升为新 LKG。

4. **生成期边界断言与两阶段 Schema 兼容**：对数据库或算法流水线自动生成的特征/策略配置，在签发前强制校验三道断言——关键字段非空（防 GCP 2025）、条目数低于解析器硬编码安全水位（防 Cloudflare 2025 / CrowdStrike 2024）、相对上一 LKG 增减幅度不超 $`\pm 25\%`$；涉及配置 Schema 变更时严格执行两阶段 Expand-and-Contract（先全网升级兼容新旧格式的解析器二进制，下一波再推新格式配置），保证回滚永远安全[[8]](https://aws.amazon.com/builders-library/ensuring-rollback-safety-during-deployments/)。

![全局配置与规则热推防异常配置扩散架构决策树：把 TLA+ 校验机制与本地 LKG 压进生产](assets/06-config-rollout-poison-pill/fig-06.svg)

### 4.4 防止「规约已证明、代码却漂移」的四条生产保护机制

- **季度清点并物理封堵「伪装成数据的动态配置旁路」**：把 WAF 规则、BGP 策略、特征文件、配额策略表与内核内容包全部登记为一级发布资产，通过 IAM 与网络策略撤销上游作业直写全球广播总线的权限。
- **彻底删除常驻 `--skip-canary` 参数，紧急变更走「双人审批缩窄 Bake Time」**：即使面对 P0 止损，也只允许经双人审批将金丝雀烘烤时长从 30 分钟压至 2 分钟（至少完成 1 个真实流量金丝雀节点加载存活与零 NACK 核验），绝不把 `EnableCanaryGate` 置为 `FALSE`。
- **把 TLC 5 步反例与断网 LKG 自愈固化为 CI 并发测试与月度演练**：将第 3.2 节的 5 步反例编入控制面 CI——在金丝雀注入崩溃的同时并发向 `cell_a` 发起推/拉请求并断言必须被硬守卫拦截；同时每月在金丝雀单元执行断网异常配置演练，实测本地 `lkg.cfg` 看门狗能否在 1 次重启周期内自主回退。如何将 TLA+ 反例持续接入确定性故障仿真 CI 流水线，将在 [VER-16](./16-from-spec-to-dst-ci.md) 系统展开。
- **架构评审必答两问**：每次评审全局配置或规则热推设计时，追问设计者两句话——第一，当语法合法但致崩的异常配置进入发布流，哪一行强一致守卫代码保证它在金丝雀拿到当前版本健康签章前绝不可能流向第二个生产单元；第二，若该异常配置在启动第 1 秒即致节点断网崩溃，节点如何不依赖远端控制面自主回到 LKG。配合练习 [DRILL-07｜IaC 爆炸半径、多集群升级与零依赖冷启动五题推演](https://zyaochen.github.io/sre-review-drills/07-platform-iac-cold-start/) 可巩固白板推演直觉；而在下一篇 [VER-07](./07-cert-rotation-webhook-lockout.md) 中，我们将剖析另一类高危控制面依赖环路——短周期 TLS 证书轮换与 Kubernetes 准入 Webhook 耦合时，单步替换信任包如何在 5 步内把整个集群反锁在门外。

---

## 参考文献

[1] Cloudflare (2019), Details of the Cloudflare outage on July 2, 2019 [https://blog.cloudflare.com/details-of-the-cloudflare-outage-on-july-2-2019/](https://blog.cloudflare.com/details-of-the-cloudflare-outage-on-july-2-2019/)

[2] Fastly (2021), Summary of June 8 outage [https://www.fastly.com/blog/summary-of-june-8-outage](https://www.fastly.com/blog/summary-of-june-8-outage)

[3] CrowdStrike (2024), External Technical Root Cause Analysis — Channel File 291 [https://www.crowdstrike.com/wp-content/uploads/2024/08/Channel-File-291-Incident-Root-Cause-Analysis-08.06.2024.pdf](https://www.crowdstrike.com/wp-content/uploads/2024/08/Channel-File-291-Incident-Root-Cause-Analysis-08.06.2024.pdf)

[4] Google Cloud (2025), Service Health Incident Report: Multiple Google Cloud products impacted [https://status.cloud.google.com/incidents/ow5i3PPK96RduMcb1SsW](https://status.cloud.google.com/incidents/ow5i3PPK96RduMcb1SsW)

[5] Cloudflare (2025), Cloudflare outage on November 18, 2025 [https://blog.cloudflare.com/18-november-2025-outage/](https://blog.cloudflare.com/18-november-2025-outage/)

[6] Google Site Reliability Workbook, Chapter 15: Configuration Specifics [https://sre.google/workbook/configuration-specifics/](https://sre.google/workbook/configuration-specifics/)

[7] Envoy Proxy Documentation, xDS REST and gRPC Protocol [https://www.envoyproxy.io/docs/envoy/latest/api-docs/xds_protocol](https://www.envoyproxy.io/docs/envoy/latest/api-docs/xds_protocol)

[8] AWS Builders' Library, Ensuring rollback safety during deployments [https://aws.amazon.com/builders-library/ensuring-rollback-safety-during-deployments/](https://aws.amazon.com/builders-library/ensuring-rollback-safety-during-deployments/)

[9] Jacob Gabrielson (AWS Builders' Library), Avoiding fallback in distributed systems [https://aws.amazon.com/builders-library/avoiding-fallback-in-distributed-systems/](https://aws.amazon.com/builders-library/avoiding-fallback-in-distributed-systems/)

[10] Leslie Lamport (2002), Specifying Systems: The TLA+ Language and Tools for Hardware and Software Engineers [https://lamport.azurewebsites.net/tla/book.html](https://lamport.azurewebsites.net/tla/book.html)

[11] Chris Newcombe, Tim Rath, Fan Zhang, Bogdan Munteanu, Marc Brooker & Michael Deardeuff (CACM 2015), How Amazon Web Services Uses Formal Methods [https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)

[12] Chunqiang Tang et al. (SOSP 2015), Holistic Configuration Management at Facebook [https://research.facebook.com/publications/holistic-configuration-management-at-facebook/](https://research.facebook.com/publications/holistic-configuration-management-at-facebook/)

[13] Google Site Reliability Workbook, Chapter 14: Configuration Design and Best Practices [https://sre.google/workbook/configuration-design/](https://sre.google/workbook/configuration-design/)

[14] Cloudflare (2022), Cloudflare outage on June 21, 2022 [https://blog.cloudflare.com/cloudflare-outage-on-june-21-2022/](https://blog.cloudflare.com/cloudflare-outage-on-june-21-2022/)

[15] Google SRE Book, Chapter 17: Testing for Reliability [https://sre.google/sre-book/testing-reliability/](https://sre.google/sre-book/testing-reliability/)

[16] Google Site Reliability Workbook, Chapter 16: Canarying Releases [https://sre.google/workbook/canarying-releases/](https://sre.google/workbook/canarying-releases/)

[17] Clare Liguori (AWS Builders' Library), Automating safe, hands-off deployments [https://aws.amazon.com/builders-library/automating-safe-hands-off-deployments/](https://aws.amazon.com/builders-library/automating-safe-hands-off-deployments/)

[18] AWS AppConfig Documentation, What is AWS AppConfig? [https://docs.aws.amazon.com/appconfig/latest/userguide/what-is-aws-appconfig.html](https://docs.aws.amazon.com/appconfig/latest/userguide/what-is-aws-appconfig.html)

---

上一篇：[VER-05](./05-2pc-saga-idempotent-workflow.md) · [目录](./README.md) · 下一篇：[VER-07](./07-cert-rotation-webhook-lockout.md)
