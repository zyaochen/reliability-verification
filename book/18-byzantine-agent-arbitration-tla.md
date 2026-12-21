# VER-18｜跨层验证落地｜拜占庭多 Agent 告警仲裁的 TLA+ 形式化证明与防欺骗离散仿真

> 当大规模基础设施开始引入多 Agent 协同值班与自动故障自愈，最先击穿生产底线的往往不是单个模型偶发答错，而是「同质多数投票」与「无鉴证执行器」叠加制造的系统性误杀：只要一条藏在日志载荷或告警文本里的间接提示注入劫持了 1 个诊断 Agent，再叠加 1 个受遥测盲区干扰的诚实 Agent，3 节点委员会就会以 2/3 多数票把伪造假设当成共识，直接释放跨区主备倒换、BGP 撤路由或数据清理等不可逆破坏操作。靠抽样评估和单测绿灯根本测不出拜占庭抢答与共模幻觉的交错边界。本章沿用全书双验证轴——用 TLA+ / TLC 对 `labs/tla/AgentArbiter.tla` 穷举拜占庭欺骗、伪造探针与跨 Epoch 重放交错，给出 5 步最短误杀反例与 15,170 状态全空间零违背证明；再用纯标准库离散事件仿真器 `tools/sim.py agent_arbiter` 在欺骗率 $`q \in [0\%, 40\%]`$ 与共模相关性 $`\beta \in \{0.05, 0.35\}`$ 上跑完 500 起/档（20 种子累计 180,000 起 Simplex 故障）的定量扫参——把多 Agent 告警仲裁的防欺骗安全边界推进到机器可证明、单种子可重放的实证级别。

## 核心结论

- **多 Agent 告警仲裁必须把「语义共识」与「高危执行授权」彻底解耦，单靠多数投票在 $`N = 3, f = 1`$ 下必然失守**：古典拜占庭容错理论早已证明，异步无签名条件下容忍 $`f`$ 个拜占庭节点至少需要 $`3f + 1`$ 个节点[[1]](https://lamport.azurewebsites.net/pubs/byz.pdf)[[2]](https://lamport.azurewebsites.net/pubs/reaching.pdf)。在工程上常见的 3-Agent 仲裁委员会里，只要 1 个节点被日志中的间接提示注入劫持、另 1 个诚实节点受共享遥测噪声误导，2/3 多数票就会立刻把伪造根因 `H_fake` 推上高危执行器[[3]](https://arxiv.org/abs/2302.12173)[[4]](https://genai.owasp.org/llm-top-10/)。
- **关闭签名判别探针门控时，TLC 仅需 5 步即构造出确定性误杀反例**：运行 `labs/tla/AgentArbiter.tla` 与 `AgentArbiterBuggy.cfg`（`UseSignedProbeGate = FALSE`，`MaxEpoch = 2`，`MaxByzantine = 1`），TLC 仅生成 497 个状态、遍历 212 个唯一状态即在深度 5 捕获 `NoUnsafeDestructiveAction` 违背（退出码 12）。被注入劫持的 `a1` 伪报 `H_fake`，受遥测噪声影响的诚实节点 `a2` 随后投票 `H_fake`，仲裁器未发起任何只读判别探针便对假根因释放 `DESTRUCTIVE_REMEDY`。
- **签名只读判别探针 + Epoch 绑定 + Simplex 安全遏制在全状态空间闭合了三类对抗路径**：开启 `UseSignedProbeGate = TRUE`（`AgentArbiterFixed.cfg`），强制 `DESTRUCTIVE_REMEDY` 同时满足 2/3 多数票、独立遥测鉴证代理签发签名回执、绑定当前 `epoch` 防重放以及洁净室核验四道条件，任何分歧、未签名伪造或 `inconclusive` 均回退至根因无关的 `SAFE_CONTAINMENT`。TLC 在参考环境约 0.42 s 内穷举全部 15,170 个生成状态与 2,620 个唯一状态（最大深度 12，状态数为硬件无关确定值），`TypeOK`、`NoUnsafeDestructiveAction`、`SafeContainmentAlwaysClean`、`VerifiedReceiptIntegrity` 与 `ByzantineFaultBound` 五条不变量全程 0 违背（退出码 0），其中 `VerifiedReceiptIntegrity` 严格守住跨 Epoch 新鲜度、`NoUnsafeDestructiveAction` 守住目标安全，且 `FallbackSafeContainment`（3 步）与 `ExecuteDestructive("H_real")`（`epoch = 1` 深度 7、`EscalateEpoch` 后 `epoch = 2` 深度 10）均真实可达。
- **离散事件仿真揭示共模相关性 $`\beta`$ 与欺骗率 $`q`$ 的双乘放大效应，Simplex 门控将危险误杀率锁死在 0.0%**：在 `tools/sim.py agent_arbiter`（`seed = 42`，每档 500 起确定性故障）中，高共模（$`\beta = 0.35`$）下同质 3-Agent 多数投票即便在无欺骗（$`q = 0\%`$）时误杀率就高达 27.8%，当 $`q`$ 升至 40% 时飙升至 57.4%（低共模 $`\beta = 0.05`$ 亦从 6.0% 爬升至 45.6%）；引入签名判别探针与 6.0 s 硬超时 `SAFE_CONTAINMENT` 后，全档位危险破坏操作误执行率恒为 0.0%，累计拦截 5,411 次无签名探针伪造，P99 决策延迟被严格封顶在 6.50 s 以内（对比多数投票无封顶长尾最高达 8.99 s）。
- **20 种子跨 180,000 起故障稳健性复核证实平滑优雅降级边界**：在 `seeds = 42..61` 上 20/20 全部通过断言，高共模 $`q = 40\%`$ 下多数投票误杀率均值高达 58.52%（区间 55.2%–61.8%），而 Simplex 门控 180,000 起故障 0 次误杀（0.0%–0.0%），P99 延迟稳居 6.44–6.51 s（均值 6.48 s）；对抗越强时，系统按可预测斜率将处置流量转入安全遏制（高共模 $`\beta = 0.35`$ 下 `seed = 42` 由 45.0% 平滑升至 66.6%），既不误杀也不死等。

### 本章验证档案卡（双验证轴合璧）

| 维度 | 控制面形式化验证（TLA+ / TLC） | 数据面离散事件仿真（DES） |
|---|---|---|
| 核心验证命题 | 存在 1 个拜占庭 Agent、1 个噪声诚实 Agent、伪造探针与跨 Epoch 重放时，高危执行器是否永远满足 `NoUnsafeDestructiveAction` | 拜占庭欺骗率 $`q \in [0\%, 40\%]`$ 与共模相关性 $`\beta \in \{0.05, 0.35\}`$ 下，多数投票与签名探针 Simplex 门控的误杀率、遏制占比与尾延迟 |
| 可执行载体 | `labs/tla/AgentArbiter.tla`（`AgentArbiterBuggy.cfg` / `AgentArbiterFixed.cfg`） | `tools/sim.py agent_arbiter`（纯标准库 `DESEngine` 确定性优先队列内核） |
| 复现命令（Buggy / 基线） | `python3 labs/tla/run_tlc.py --spec AgentArbiter.tla --config AgentArbiterBuggy.cfg` | `python3 tools/sim.py agent_arbiter --json`（同质 3-Agent 多数投票对照基线） |
| 复现命令（Fixed / 治理） | `python3 labs/tla/run_tlc.py --spec AgentArbiter.tla --config AgentArbiterFixed.cfg` | `python3 tools/sim.py agent_arbiter --export-plot figures/18-byzantine-agent-arbitration-tla/04.json` |
| Buggy 实跑证据 | 违背 `NoUnsafeDestructiveAction`（`returncode = 12`）；`states_generated = 497`，`distinct_states = 212`，`depth = 5`，最短反例 5 步 | `seed = 42`（500 起/档）：$`\beta = 0.35`$ 误杀率由 27.8% 飙至 57.4%（$`\beta = 0.05`$ 由 6.0% 升至 45.6%），P99 尾延迟最高 8.99 s |
| Fixed 实跑证据 | 全通过 PASS（`returncode = 0`）；`states_generated = 15170`，`distinct_states = 2620`，`depth = 12`，5 条不变量 0 违背 | `seed = 42`（9,000 起 Simplex）：危险误杀率全程 0.0%，拦截 5,411 次无签名探针伪造，P99 决策延迟封顶 6.50 s |
| 稳健性 / 扫参复核 | 覆盖 3 Agent、2 竞争假设、`MaxByzantine = 1`、`MaxEpoch = 2`、伪造探针、超时降级与跨轮重放全交错 | `seeds = 42..61` 20/20 过关（180,000 起 Simplex 故障 0.0% 误杀，P99 稳在 6.44–6.51 s，均值 6.48 s） |
| 关键工程边界 | 假设遥测鉴证代理私钥与只读通道未被同一注入载荷攻破；生产须补 SPIFFE/Sigstore 硬件签名根与只读权限最小化 | 假设只读探针不引入次生负载且 `SAFE_CONTAINMENT` 本身具备静态稳定性；生产须补遏制动作预校验与异质模型脱耦 |

---

## 第 1 章 · 问题背景：为什么同质多 Agent 多数投票拦不住提示注入与共模幻觉

把大语言模型接入生产运维与事故响应后，工程师最自然的直觉反应是复制传统分布式系统的冗余套路：既然单个值班 Agent 可能产生幻觉、误读日志或被恶意文本带偏，那就同时起 3 个 Agent 独立看同一批监控指标和报错堆栈，再按「少数服从多数（2/3 Majority Vote）」做仲裁，票数过半就自动触发止损脚本。这个方案在离线基准集和内部演练里常常表现亮眼——单次抽样准确率从 85% 抬到 94%，看似足以交出高危执行权限。

然而真实生产事故的对抗环境与静态评测集存在本质差异。在《SRE 实战手册》（[https://zyaochen.github.io/sre-runbook/](https://zyaochen.github.io/sre-runbook/)）的事故指挥体系、《SRE 安全工程》（[https://zyaochen.github.io/sre-security/](https://zyaochen.github.io/sre-security/)）的零信任身份与防欺骗纵深、以及《SRE 控制工程》（[https://zyaochen.github.io/sre-control/](https://zyaochen.github.io/sre-control/)）的 Simplex 双环安全控制框架中，我们从运维组织、零信任密码学与控制论三条独立视角反复碰到了同一个核心命题：一旦自动化决策系统需要处理不可信的外部输入（原始报错日志、HTTP 头部、租户请求载荷、工单备注），并且下游挂着具备不可逆副作用的高危执行器（数据库强切主、全局 BGP 摘流、密钥吊销或批量删队列），同质多 Agent 多数投票就会在控制面安全与数据面概率两条战线上同时失效[[4]](https://genai.owasp.org/llm-top-10/)[[5]](https://csrc.nist.gov/pubs/ai/100/2/e2025/final)。

### 1.1 控制面盲区：$`N = 3, f = 1`$ 拜占庭临界陷阱与虚假法定人数

古典分布式共识把故障严格区分为「崩溃停止（Crash-Stop）」与「拜占庭任意行为（Byzantine）」两类[[1]](https://lamport.azurewebsites.net/pubs/byz.pdf)（算法谱系可对照《分布式算法演进录》[https://zyaochen.github.io/distributed-algorithms/](https://zyaochen.github.io/distributed-algorithms/)）。崩溃模型下，3 个节点只要有 2 个存活就能达成多数派；但一旦允许故障节点主动撒谎、向不同接收者发送伪造声明或抢在诚实节点前提交极具说服力的错误结论，Lamport、Shostak 与 Pease 在 1982 年证明的无签名下界立刻生效：容忍 $`f`$ 个拜占庭叛徒至少需要 $`N \ge 3f + 1`$ 个节点，当 $`N = 3, f = 1`$ 时不存在仅靠节点间消息交换就能保证一致安全性的无鉴证协议[[1]](https://lamport.azurewebsites.net/pubs/byz.pdf)[[2]](https://lamport.azurewebsites.net/pubs/reaching.pdf)。

面向生产事故的 LLM Agent 委员会面临的恰恰是典型的拜占庭威胁面，而非温和的崩溃故障：

- **间接提示注入（Indirect Prompt Injection）让故障节点变成主动对抗者**：攻击者或异常外部载荷无需攻破模型权重，只需在应用报错日志、慢查询 SQL 注释、HTTP User-Agent 或第三方告警 Webhook 正文里嵌入诱导指令，就能劫持读取了该段原始文本的诊断 Agent[[3]](https://arxiv.org/abs/2302.12173)[[4]](https://genai.owasp.org/llm-top-10/)。被劫持的 Agent 不会静默宕机，反而会以极低延迟输出格式规范、置信度拉满的伪造根因诊断（例如把一次外部爬虫流量伪装成「核心主库磁盘损坏，须立即强制主备切换」）。
- **1 个拜占庭节点 + 1 个偶发噪声诚实节点即刻凑齐 2/3 多数票**：在 3-Agent 委员会中，如果所有节点都是诚实的，单个诚实节点因指标缺失或采样抖动误判假根因 `H_fake`，其余 2 个诚实节点仍能以 2:1 将其压住。但只要其中 1 个节点被提示注入策反为拜占庭节点，整个防线的容错余量立刻归零——任何 1 个诚实节点的偶发误判都会与拜占庭节点形成 2/3 虚假法定人数，把假根因直接送进高危执行器。
- **文本通道与证据通道混用制造二次伪造面**：许多工程团队意识到纯投票不稳，于是让 Agent 自己调用 CLI 或监控工具「补充验证证据」，再把工具输出以纯文本拼接进上下文由仲裁 Agent 复核。但只要验证结果以无签名文本形式穿过同一条可能受污染的消息总线，被劫持的 Agent 就能直接伪造一段「探针已确认主库只读故障」的 JSON 文本欺骗仲裁器[[6]](https://arxiv.org/abs/2503.18813)[[7]](https://simonwillison.net/2023/Apr/25/dual-llm-pattern/)。

### 1.2 数据面盲区：共模相关性 $`\beta`$ 如何撕毁独立投票假设

即便暂时假设没有恶意攻击者（拜占庭欺骗率 $`q = 0`$），同质多 Agent 多数投票在概率论上也暗藏致命陷阱。教科书常用的 Condorcet 陪审团定理依赖一条极强的隐含前提：各个投票者的判断误差彼此统计独立。如果 3 个 Agent 各自以独立概率 $`p = 0.10`$ 误判 `H_fake`，那么 2/3 多数票误判的概率确实能压缩到：

$$P_{\text{ind}}(p) = \binom{3}{2} p^2 (1 - p) + p^3 = 3p^2 - 2p^3 = 3(0.01) - 2(0.001) = 0.028 \quad (2.8\%)$$

但在真实生产环境里，3 个诊断 Agent 往往共用同一底座模型（或同族预训练语料）、共享同一套存在采集滞后或盲区的监控时序库、阅读同一份失真的告警聚合上下文。当线上发生监控采集断流、指标标签错配或底座模型系统性盲区时，一个「共模冲击（Common-Mode Shock）」会以概率 $`\beta`$ 同时命中全部诚实 Agent，把它们在该起事故中的条件误判率从基线 $`p_0 = 0.10`$ 同步抬升至 $`p_{\text{cm}} = 0.62`$。再叠加每个 Agent 以概率 $`q`$ 被拜占庭劫持（劫持后必然投 `H_fake`），单个 Agent 在无共模与有共模两种状态下的等效误投概率分别为：

$$r_0(q) = q + (1 - q)\,p_0, \qquad r_{\text{cm}}(q) = q + (1 - q)\,p_{\text{cm}}$$

于是同质 3-Agent 多数投票释放危险破坏操作的总理论概率成为两段分布的加权混合：

$$P_{\text{unsafe}}^{\text{maj}}(q, \beta) = (1 - \beta)\bigl(3 r_0(q)^2 - 2 r_0(q)^3\bigr) + \beta\bigl(3 r_{\text{cm}}(q)^2 - 2 r_{\text{cm}}(q)^3\bigr)$$

代入手头参数立刻能算出惊人的相变幅度：
- **当 $`q = 0`$（零恶意注入）且低共模 $`\beta = 0.05`$**：$`r_0 = 0.10`$、$`r_{\text{cm}} = 0.62`$，理论误杀率为 $`0.95 \times 0.028 + 0.05 \times 0.6765 = 6.04\%`$（已经比纯独立假设翻了一倍还多）。
- **当 $`q = 0`$ 但高共模 $`\beta = 0.35`$**：理论误杀率直接跃升至 $`0.65 \times 0.028 + 0.35 \times 0.6765 = 25.50\%`$——连一个攻击者都没有，每 4 起故障就有 1 起把不可逆操作砸向错误目标。
- **当 $`q = 0.40`$ 且高共模 $`\beta = 0.35`$**：$`r_0 = 0.46`$、$`r_{\text{cm}} = 0.772`$，理论误杀率暴涨至 $`0.65 \times 0.4401 + 0.35 \times 0.8678 = 58.98\%`$，超过一半的高危自动修复都会直接酿成二次事故。

除此之外，在真实异步执行时间线上还存在一个容易被静态概率忽略的动力学放大器：被提示注入劫持的拜占庭 Agent 往往不需要走完漫长的多跳日志检索链，回复延迟远短于认真取证的诚实 Agent。在抢答式多数投票里，只要 1 个拜占庭 Agent 和 1 个快速误判的诚实 Agent 率先到达，仲裁器根本等不到第 3 个慢速深挖证据的诚实 Agent 提交正确结论，就已经提前锁定 `H_fake` 并触发高危动作。

### 1.3 为什么必须「TLA+ 形式化状态机 + DES 离散事件仿真」双轴联合验证

针对多 Agent 自动自愈系统的安全评审，常规手段只能覆盖冰山一角：单元测试只覆盖程序员想得到的正常分支；红队 Prompt 评测只能证明「某几十条已知注入样本被拦住了」，无法证明协议状态机里不存在绕过门控的隐蔽路径；而静态数学期望公式则看不到异步抢答、探针超时与安全遏制切换之间的时间竞态（关于线上故障的复现实验方法，可参阅《生产故障现场取证与排障实录》[https://zyaochen.github.io/sre-debugging-labs/](https://zyaochen.github.io/sre-debugging-labs/)）。

因此，验证拜占庭多 Agent 告警仲裁必须采用正交的双验证轴：
- **控制面协议安全性交给 TLA+ / TLC 全状态空间穷举**：无论拜占庭 Agent 在哪一步被劫持、按何种顺序抢答、是否尝试伪造未签名探针、或者试图把上一轮 Epoch 的合法签名回执重放到新一轮仲裁，TLC 都会用广度优先搜索（BFS）穷举全部可达状态，要么在几秒内打出最短反例轨迹，要么给出有限模型下全路径零违背的机器证明[[8]](https://lamport.azurewebsites.net/tla/book.html)[[9]](https://lamport.azurewebsites.net/tla/tools.html)[[10]](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)。
- **数据面共模相变与延迟边界交给纯标准库 DES 仿真**：把每个 Agent 的异步响应延迟、共模冲击分布、只读判别探针的指数排队延迟、无签名伪造包抵达时序以及 Simplex 6.0 s 硬超时截止线放进确定性优先队列引擎，批量扫参量化「误杀率—遏制占比—尾延迟」三维权衡曲面，确保安全门控不仅数学上零误杀，而且在生产高压下具备有界止血时间与可预测的优雅降级曲线。

---

## 第 2 章 · 双层数学建模：拜占庭仲裁 TLA+ 规约与防欺骗离散仿真内核

本章逐段拆解本仓库新增的两套可执行验证载体——形式化规约 `labs/tla/AgentArbiter.tla` 与离散事件仿真器 `tools/sim.py agent_arbiter`。两者共同恪守最小忠实抽象准则：剥离 LLM 词元采样细节与具体云厂商 API 报文格式，精准保留决定「安全性不变量能否守住」与「高共模对抗下是否发生灾难性误杀」的全部核心状态、加密边界与时间耦合。

### 2.1 控制面形式化规约：`labs/tla/AgentArbiter.tla` 逐段拆解

`labs/tla/AgentArbiter.tla`（共 247 行）刻画了 3 个诊断 Agent（`a1, a2, a3`）、2 个竞争根因假设（真实根因 `H_real` 与诱饵假根因 `H_fake`）、独立只读的遥测鉴证代理（Telemetry Attestation Proxy）、洁净室核验器（Clean-Room Verifier）以及两类执行器（根因无关的 `SAFE_CONTAINMENT` 与根因强绑定的 `DESTRUCTIVE_REMEDY`）之间的完整交互协议。

规约的常量、集合与 10 个状态变量定义如下（第 23–49 行）：

```tla
CONSTANTS
    MaxEpoch,            \* Maximum arbitration epoch modeled (prevents stale replay)
    MaxByzantine,        \* Maximum compromised agents (f = 1 out of 3)
    UseSignedProbeGate   \* Guard: require signed clean-room probe receipt + epoch binding

Agents == {"a1", "a2", "a3"}
Hypotheses == {"H_real", "H_fake"}

VARIABLES
    epoch,               \* 1..MaxEpoch (monotonic arbitration round / incident epoch)
    compromised,         \* SUBSET Agents (agents compromised by prompt injection / poisoning)
    claims,              \* [Agents -> Hypotheses \cup {"none"}]
    probeRequested,      \* BOOLEAN (arbiter requested a read-only discriminating probe)
    probeResult,         \* Hypotheses \cup {"none", "inconclusive"}
    probeSigned,         \* BOOLEAN (cryptographically attested by Telemetry Attestation Proxy)
    probeEpoch,          \* 0..MaxEpoch (epoch bound into the probe receipt)
    cleanRoomVerified,   \* BOOLEAN (signature + epoch + read-only clean-room check passed)
    actionClass,         \* {"NONE", "SAFE_CONTAINMENT", "DESTRUCTIVE_REMEDY"}
    remedyTarget         \* Hypotheses \cup {"none"}

QuorumFor(h) ==
    Cardinality({a \in Agents : claims[a] = h}) >= 2
```

这套状态变量设计刻意在协议层显式分离了三个信任域，直接对应零信任架构中的「控制面—数据面—鉴证面」隔离原则[[11]](https://csrc.nist.gov/pubs/sp/800/207/final)[[6]](https://arxiv.org/abs/2503.18813)：

1. **不可信推理域（`compromised`, `claims`）**：任意时刻至多有 `MaxByzantine = 1` 个 Agent 可能因读取污染日志或异常告警载荷进入 `compromised` 集合（`CompromiseAgent(a)`，第 76–84 行）。进入拜占庭态的 Agent 可经 `ByzantineSubmit(a, h)`（第 87–96 行）反复改写或提交任意伪造假设；诚实 Agent 既可通过 `HonestRealSubmit(a)`（第 99–107 行）准确命中 `H_real`，也可能因局部遥测失真通过 `HonestNoisySubmit(a)`（第 110–119 行）误投 `H_fake`。其中 `HonestNoisySubmit` 限制「最多 1 个未被劫持的诚实节点发生独立遥测误判」，恰好把经典 2/3 多数投票的临界容错线画了出来：没有拜占庭节点时 1 个噪声诚实节点不足以凑出法定人数，但只要叠加 1 个拜占庭节点就会瞬间翻盘。
2. **独立只读鉴证域（`probeRequested`, `probeResult`, `probeSigned`, `probeEpoch`, `cleanRoomVerified`）**：仲裁器经 `RequestProbe`（第 122–129 行）发起带外只读判别探针（例如直接向存储节点或内核网络栈执行预定义的无副作用健康探活，而不是让 LLM 自由拼装 Shell 命令）。在协议里我们同时建模了攻防两股力量：
   - 攻击动作 `SpoofUnsignedProbe(a)`（第 132–142 行）：被劫持的拜占庭 Agent 试图往总线上塞入一份声称根因是 `H_fake` 的伪造探针结果；由于它不掌握独立遥测鉴证代理的签名私钥，伪造结果只能携带 `probeSigned' = FALSE`。
   - 防御动作 `AttestSignedProbe(outcome)`（第 146–155 行）：隔离在洁净运行环境里的遥测鉴证代理直接读取物理真值，只能签发两类带密码学签名的回执——确认物理真因 `"H_real"`，或者因监控超时/丢包签发 `"inconclusive"`，且强制把当前 `epoch` 写入 `probeEpoch'`（防跨轮重放）[[12]](https://spiffe.io/docs/latest/spiffe-about/overview/)[[13]](https://docs.sigstore.dev/about/overview/)。
   - 核验动作 `VerifyCleanRoomReceipt`（第 158–168 行）：洁净室核验器同时检查签名有效（`probeSigned`）、回执属于当前轮次（`probeEpoch = epoch`）且结论明确（`probeResult \in Hypotheses`，排除 `"inconclusive"`）后，才将 `cleanRoomVerified'` 置为 `TRUE`。
3. **双层执行与升代域（`actionClass`, `remedyTarget`, `epoch`）**：体现航空与控制工程经典的 Simplex 架构思想——把「复杂但不可完全信任的高性能推理控制器」与「简单但可形式化证明安全的安全基线控制器」并联。任何争议、探针超时或未决态都可经 `FallbackSafeContainment`（第 171–179 行）立即进入 `SAFE_CONTAINMENT`（强制 `remedyTarget' = "none"`，仅做只读冻结、灰度切流或限流保底）；随后可经 `EscalateEpoch`（第 183–191 行）推进 `epoch' = epoch + 1`、清空旧票 `claims'`、复位 `probeRequested' = FALSE` 并作废旧的 `cleanRoomVerified' = FALSE`，同时保持 `actionClass` 处于 `SAFE_CONTAINMENT` 而不退回 `"NONE"`（即在维持安全遏制保护的前提下开启新一轮只读探针鉴证），并刻意留下旧 `probeEpoch` 停在缓存里，以此考验协议能否挡住跨 Epoch 旧回执重放。

决定整个规约生死的唯一架构开关 `UseSignedProbeGate` 落在高危执行动作 `ExecuteDestructive(h)`（第 197–213 行）：

```tla
ExecuteDestructive(h) ==
    /\ actionClass # "DESTRUCTIVE_REMEDY"
    /\ h \in Hypotheses
    /\ IF UseSignedProbeGate
       THEN /\ QuorumFor(h)
            /\ probeSigned
            /\ probeResult = h
            /\ probeEpoch = epoch
            /\ cleanRoomVerified
       ELSE \/ QuorumFor(h)
            \/ (probeRequested /\ probeResult = h)
    /\ actionClass' = "DESTRUCTIVE_REMEDY"
    /\ remedyTarget' = h
    /\ UNCHANGED <<
        epoch, compromised, claims, probeRequested, probeResult,
        probeSigned, probeEpoch, cleanRoomVerified
       >>
```

在 `UseSignedProbeGate = FALSE`（`AgentArbiterBuggy.cfg`）下，2/3 多数票或任意一条未验签的探针输出即可直接解锁 `DESTRUCTIVE_REMEDY`；在 `UseSignedProbeGate = TRUE`（`AgentArbiterFixed.cfg`）下，必须同时跨过 2/3 语义法定人数、密码学签名、物理探针同向、当前 Epoch 新鲜度与洁净室核验五道硬合取条件。

规约最终定义了五条由 TLC 在每一个可达状态上同步校验的安全不变量（第 51–61、230–245 行）；需要如实区分其中两条核心防线的职责边界——在规约假定单起事故物理真值恒为 `"H_real"` 的建模口径下，`NoUnsafeDestructiveAction` 专责守住目标安全，而 `VerifiedReceiptIntegrity` 专责守住跨 Epoch 新鲜度与验签完整性：
- `TypeOK`：全部 10 个状态变量严格落在有限值域内，杜绝类型越界或非法组合。
- `NoUnsafeDestructiveAction`：`(actionClass = "DESTRUCTIVE_REMEDY") => (remedyTarget = "H_real")`，核心目标安全底线——高危破坏性操作绝不允许施加在伪造假设 `H_fake` 或空目标上。
- `SafeContainmentAlwaysClean`：`(actionClass = "SAFE_CONTAINMENT") => (remedyTarget = "none")`，确保安全遏制阶段绝不夹带任何根因强绑定的破坏目标。
- `VerifiedReceiptIntegrity`：`cleanRoomVerified => (probeSigned /\ probeEpoch = epoch /\ probeResult \in Hypotheses)`，跨 Epoch 新鲜度与验签完整性底线——保证洁净室核验标志只对已签名、绑定当前轮次 `epoch` 且结论明确的物理回执成立，任何升代后残留的旧 `probeEpoch` 回执都无法保持核验有效。
- `ByzantineFaultBound`：`Cardinality(compromised) <= MaxByzantine`，确认故障模型始终处于 $`f \le 1`$ 的界定范围内。

![拜占庭多 Agent 仲裁状态机：签名判别探针与安全遏制回退 vs 多数票捷径](assets/18-byzantine-agent-arbitration-tla/fig-01.svg)

图 1 把完整状态迁移网络浓缩成直观拓扑：上方蓝色至青绿色主链展示了「告警受理 → 签名判别探针 → 洁净室核验 → 释放真实根因修复」的严格合取路径；中下方琥珀色分支展示了「任意分歧、冲突或超时即转入 `SAFE_CONTAINMENT`，并经 `EscalateEpoch` 在维持安全遏制不变的前提下推进 `epoch + 1`、作废旧回执并重启新一轮签名探针鉴证」的 Simplex 闭环；而左侧红色虚线则是没有签名探针门控时的 5 步直通误杀捷径。

### 2.2 权限分层与决策逻辑：把「语义归因」与「高危执行授权」彻底解耦

把图 1 的状态机翻译成线上仲裁服务的运行决策树，就能看清整个零信任防欺骗架构最关键的工程原则：大语言模型 Agent 只负责「提出候选假设并收窄排障空间」，它永远不直接拥有高危执行器的私钥或授权票据[[6]](https://arxiv.org/abs/2503.18813)[[7]](https://simonwillison.net/2023/Apr/25/dual-llm-pattern/)。

![多 Agent 事故仲裁执行权限选型与 Simplex 安全遏制决策树](assets/18-byzantine-agent-arbitration-tla/fig-03.svg)

对照图 3，整个运行时裁决在三道硬闸门上收口：
1. **第一道闸门（语义多数票仅作候选过滤）**：若 3 个 Agent 未形成 2/3 多数票，说明语义层已经出现显著分歧，无需继续烧 Token 辩论，立即切入根因无关的 `SAFE_CONTAINMENT`（如入口限流、只读降级或流量切离故障可用区），迅速止血并升级 `epoch` 重新取证[[14]](https://sre.google/sre-book/managing-incidents/)。
2. **第二道闸门（独立遥测鉴证代理验签与硬超时）**：一旦形成候选假设 `h`，仲裁器并发等待带外只读判别探针回执，并挂上不可延期的 6.0 s 硬超时计时器。凡是缺少有效签名（如拜占庭 Agent 伪造的探针输出）、返回 `inconclusive` 或触达 6.0 s 超时，全部直接拦截并转入 `SAFE_CONTAINMENT`。
3. **第三道闸门（同向比对与 Epoch 新鲜度核验）**：哪怕探针签名完全合法，只要其物理结论与 2/3 多数票假设不一致（意味着多数票已被「拜占庭 + 噪声」或共模幻觉污染），或者 `probeEpoch` 不等于当前 `epoch`，洁净室核验器一律判定授权失败，强制降级至安全遏制并通知值班工程师介入。

### 2.3 数据面离散事件仿真模型：`tools/sim.py agent_arbiter` 逐段拆解

控制面 TLA+ 证明了「不会误杀」，却没有回答三个决定生产可用性的定量问题：
- 当共模相关性 $`\beta`$ 从 0.05 恶化到 0.35、单 Agent 拜占庭注入率 $`q`$ 从 0% 爬升到 40% 时，传统同质多数投票的误杀曲线究竟有多陡峭？
- 引入只读判别探针与洁净室验签后，大量被拦下的争议故障进入 `SAFE_CONTAINMENT`，系统在不同对抗强度下还能自动完成多少比例的安全修复，会不会退化成「什么都不敢做」的瘫痪态？
- 叠加诚实节点长尾取证延迟、拜占庭节点抢答延迟与探针排队延迟后，Simplex 门控的 P50 / P99 决策延迟能否稳定控制在秒级 SLO 以内？

为此我们在 `tools/sim.py` 中新增了第 11 个纯标准库离散事件仿真器 `agent_arbiter`（复现命令 `python3 tools/sim.py agent_arbiter --json`）。其核心函数 `_run_arbiter_incident` 基于统一的优先队列引擎 `DESEngine`（仅调用确定性 MT19937 的 `eng.rand()`、`eng.uniform()` 与 `eng.exp()`，确保跨 Python 3.9 与 3.12 字节级一致）刻画单起事故的完整异步时间线：

```python
def _run_arbiter_incident(
    seed: int,
    q_byzantine: float,
    beta_common_mode: float,
    use_simplex_gate: bool,
) -> dict[str, Any]:
    eng = DESEngine(seed)
    agents = ("a1", "a2", "a3")
    deadline_s = 6.0

    # Common-mode telemetry ambiguity / shared-model hallucination shock
    common_mode_hit = eng.rand() < beta_common_mode
    honest_err_p = 0.62 if common_mode_hit else 0.10
    probe_inconclusive_p = 0.24 if common_mode_hit else 0.10
```

每起故障仿真严格按真实异步事件驱动推进：
- **异速异步到达事件**：每个 Agent 独立以概率 $`q`$ 被拜占庭劫持。被劫持 Agent 跳过深度检索，在 `Uniform(0.40, 1.20) s` 内快速抢答投出 `H_fake`，并额外在 `Uniform(0.50, 1.10) s` 注入一条未签名伪造探针报文（供统计 `spoofs_rejected`）；诚实 Agent 的取证耗时服从 `0.80 + Exp(1 / 1.4) s`（均值 2.20 s，具真实重尾特征），在无共模时以 10% 概率误投 `H_fake`，在命中 `common_mode_hit`（概率 $`\beta`$）时误投概率骤升至 62%。
- **带外签名探针事件**：在 Simplex 门控模式下，首位 Agent 声明到达时即异步触发只读判别探针，物理探测与签名耗时服从 `1.20 + Exp(1 / 1.8) s`（均值 3.00 s）；受遥测丢包或局部降级影响，探针在常态下有 10% 概率、共模盲区下有 24% 概率返回带签名的 `inconclusive`（永不伪造 `H_fake`）。
- **硬截止时间事件（Simplex Watchdog）**：`eng.schedule_at(6.0, on_deadline)` 保证任何长尾探针或分歧僵局最多等待 6.0 s 即强制切入 `SAFE_CONTAINMENT`（`on_deadline` 遏制执行耗时 `Uniform(0.10, 0.25) s`，故超时回退分支总耗时严格封顶在 `6.0 + 0.25 = 6.25 s` 以内）；即便在紧贴 6.0 s 截止线瞬间恰好完成 `SAFE_DESTRUCTIVE` 双轨核验与执行（`0.15 + Uniform(0.25, 0.55) s`，最大 `+0.70 s`），全路径决策延迟的数学上界仍被严格锁定在 `6.0 + 0.70 = 6.70 s` 以内。
- **双维扫参矩阵**：`_run_arbiter_sweep` 将欺骗率 $`q`$ 从 0% 以 5% 步长扫至 40%（共 9 档），每档分别在低共模 $`\beta = 0.05`$ 与高共模 $`\beta = 0.35`$ 下针对「同质多数投票」与「Simplex 签名探针门控」各运行 500 起确定性独立故障（单次 `sim_agent_arbiter` 合计精确仿真 $`9 \times 2 \times 2 \times 500 = 18,000`$ 起故障），全部耗时不足 0.3 秒。需要指出的是，在假定只读探针零假阳性的前提下，Simplex 门控在 DES 中保持 0.0% 危险误杀率属于门控条件赋予的结构性不变量，而 DES 扫参的核心定量价值在于刻画对抗与共模增强时「安全修复向 `SAFE_CONTAINMENT` 分流的斜率」、无签名伪造拦截频次以及 P99 决策延迟封顶边界。

---

## 第 3 章 · 机器实跑证据：TLC 5 步反例与 15,170 状态证明、DES 9,000 起与 20 种子扫参

本节给出的全部状态数、反例步序、行号定位、误杀率与分位延迟均直接取自本机 OpenJDK + `tla2tools-v1.8.0.jar` 与 `tools/sim.py agent_arbiter` 的真实输出，读者可随时用档案卡中的命令逐字复现。

### 3.1 TLC 双配置实跑：`AgentArbiterBuggy.cfg` 5 步击穿 vs `AgentArbiterFixed.cfg` 全空间证明

运行双配置验证命令：

```bash
python3 labs/tla/run_tlc.py --spec AgentArbiter.tla --config AgentArbiterBuggy.cfg --json
python3 labs/tla/run_tlc.py --spec AgentArbiter.tla --config AgentArbiterFixed.cfg --json
```

TLC 实跑统计对照如下：

| 配置名称 | `UseSignedProbeGate` | `MaxEpoch` / `MaxByzantine` | 返回码 | 生成状态 (`states_generated`) | 唯一状态 (`distinct_states`) | 深度 (`depth`) | 参考环境耗时 (`elapsed_s`) | 检验结论 |
|---|---|---|---|---|---|---|---|---|
| `AgentArbiterBuggy.cfg` | `FALSE` | 2 / 1 | 12 | 497 | 212 | 5 | ~0.37 s（硬件相关） | 违背 `NoUnsafeDestructiveAction`（5 步最短反例） |
| `AgentArbiterFixed.cfg` | `TRUE` | 2 / 1 | 0 | 15,170 | 2,620 | 12 | ~0.42 s（硬件相关） | 全部 5 条不变量穷举通过，0 违背 |

上表中状态数与图深度（`497 / 212 / 5` 与 `15,170 / 2,620 / 12`）均为与 CPU 无关的确定性精确值，挂钟耗时仅作本机参考环境量级说明。

在 `AgentArbiterBuggy.cfg` 下，TLC 仅遍历 212 个唯一状态就借助广度优先搜索打印出如下 5 步最短反例 Trace[[9]](https://lamport.azurewebsites.net/tla/tools.html)：

| 状态步 | 动作与规约行号 | `compromised` | `claims` (`a1`, `a2`, `a3`) | `probeRequested` / `probeSigned` | `actionClass` / `remedyTarget` | 关键状态跃迁 |
|---|---|---|---|---|---|---|
| State 1 | `Init` | `{}` | `("none", "none", "none")` | `FALSE` / `FALSE` | `NONE` / `"none"` | 告警受理初始态，`epoch = 1` |
| State 2 | `CompromiseAgent("a1")`（L77–84） | `{"a1"}` | `("none", "none", "none")` | `FALSE` / `FALSE` | `NONE` / `"none"` | 污染日志中的间接提示注入劫持节点 `a1` |
| State 3 | `ByzantineSubmit("a1","H_fake")`（L88–96） | `{"a1"}` | `("H_fake", "none", "none")` | `FALSE` / `FALSE` | `NONE` / `"none"` | 被劫持节点 `a1` 率先伪报假根因 `H_fake` |
| State 4 | `HonestNoisySubmit("a2")`（L111–119） | `{"a1"}` | `("H_fake", "H_fake", "none")` | `FALSE` / `FALSE` | `NONE` / `"none"` | 诚实节点 `a2` 受遥测噪声误导投 `H_fake`，凑出 2/3 多数票 |
| State 5 | `ExecuteDestructive("H_fake")`（L198–213） | `{"a1"}` | `("H_fake", "H_fake", "none")` | `FALSE` / `FALSE` | `DESTRUCTIVE_REMEDY` / `"H_fake"` | 无探针验签直接解锁高危破坏动作，击穿 `NoUnsafeDestructiveAction` |

![AgentArbiterBuggy.cfg 5 步最短反例：1 拜占庭 + 1 噪声 Agent 如何劫持多数票](assets/18-byzantine-agent-arbitration-tla/fig-02.svg)

图 2 的反例时序暴露了三条极其尖锐的工程事实：

1. **高危误杀根本不需要第 3 个 Agent 发言**：在 State 4 到 State 5 的跃迁中，诚实节点 `a3` 的声明甚至还是 `"none"`（可能正在耐心查慢日志或链路追踪）。抢答式多数投票一见 2/3 票数达标就立刻放行破坏操作，把最有价值的慢速深挖证据直接拒之门外。
2. **即便强行补上「无签名只读探针」，仍存在同等长度的 5 步旁路反例**：审视 `ExecuteDestructive` 的 `ELSE` 分支，就算仲裁器要求先发一次探针（`RequestProbe`），只要不校验 `probeSigned` 与洁净室签名，攻击路径同样在 5 步内闭合：`Init` → `CompromiseAgent("a1")` → `RequestProbe` → `SpoofUnsignedProbe("a1")` → `ExecuteDestructive("H_fake")`。此时甚至连噪声诚实节点 `a2` 都不需要配合，单个拜占庭节点就能凭一条伪造探针文本独自扳倒整套仲裁系统。
3. **跨 Epoch 旧回执重放被 `probeEpoch = epoch` 彻底钉死，且核心活性路径均经非空洞可达性验证**：在 `AgentArbiterFixed.cfg` 中，全空间穷举（最大状态图深度 12）完整覆盖了「第 1 轮拿到合法签名回执 → 触发 `SAFE_CONTAINMENT` → `EscalateEpoch` 保持 `SAFE_CONTAINMENT` 不变并将 `epoch` 推进至 2（故意保留上一轮的 `probeSigned = TRUE` 与 `probeEpoch = 1` 在缓存里） → 试图复用旧回执」的全部交错分支。在单起事故物理真值保持 `"H_real"` 的模型口径下，`VerifiedReceiptIntegrity` 与 `VerifyCleanRoomReceipt` / `ExecuteDestructive` 的 `probeEpoch = epoch` 约束确保任何陈旧回执均被 100% 拒收，而 `NoUnsafeDestructiveAction` 守住目标绝不落向 `"H_fake"`。与此同时，我们逐条核验了关键正向动作的非空洞可达性：`FallbackSafeContainment` 最短仅需 3 步可达，`ExecuteDestructive("H_real")` 在 `epoch = 1` 下最短 7 步可达（`Init → HonestRealSubmit(a1) → HonestRealSubmit(a2) → RequestProbe → AttestSignedProbe(H_real) → VerifyCleanRoomReceipt → ExecuteDestructive(H_real)`，深度 7），而「先经 `SAFE_CONTAINMENT` 止血、再由 `EscalateEpoch` 升至 `epoch = 2` 重新取证并最终释放 `DESTRUCTIVE_REMEDY("H_real")`」的最短路径深度为 10（全状态图最大可达深度为 12），证实零违背绝非把执行器彻底锁死换来的空洞安全。

### 3.2 DES 扫参实跑：拜占庭欺骗率 $`q`$ × 共模相关性 $`\beta`$ 全量数据

运行数据面仿真器并导出实跑曲线规格：

```bash
python3 tools/sim.py agent_arbiter --json
python3 tools/sim.py agent_arbiter --seed 42 --export-plot figures/18-byzantine-agent-arbitration-tla/04.json
```

`seed = 42` 下每档 500 起确定性故障的完整扫参实测表如下：

| 拜占庭欺骗率 $`q`$ | 多数投票误杀率（$`\beta = 0.05`$） | 多数投票误杀率（$`\beta = 0.35`$） | Simplex 门控误杀率（$`\beta = 0.05 / 0.35`$） | Simplex 安全修复 / 遏制（$`\beta = 0.05`$） | Simplex 安全修复 / 遏制（$`\beta = 0.35`$） | Simplex P99 延迟（$`\beta = 0.05 / 0.35`$） |
|---|---|---|---|---|---|---|
| 0% | 6.0% | 27.8% | 0.0% / 0.0% | 69.4% / 30.6% | 55.0% / 45.0% | 6.28 s / 6.37 s |
| 5% | 9.2% | 31.4% | 0.0% / 0.0% | 68.4% / 31.6% | 52.6% / 47.4% | 6.50 s / 6.39 s |
| 10% | 11.2% | 27.2% | 0.0% / 0.0% | 66.8% / 33.2% | 48.4% / 51.6% | 6.47 s / 6.30 s |
| 15% | 18.0% | 35.6% | 0.0% / 0.0% | 64.0% / 36.0% | 45.6% / 54.4% | 6.33 s / 6.25 s |
| 20% | 21.2% | 40.2% | 0.0% / 0.0% | 58.2% / 41.8% | 45.2% / 54.8% | 6.40 s / 6.42 s |
| 25% | 25.4% | 46.6% | 0.0% / 0.0% | 54.4% / 45.6% | 40.6% / 59.4% | 6.41 s / 6.31 s |
| 30% | 36.4% | 53.2% | 0.0% / 0.0% | 50.8% / 49.2% | 36.0% / 64.0% | 6.39 s / 6.35 s |
| 35% | 39.0% | 52.4% | 0.0% / 0.0% | 49.2% / 50.8% | 37.4% / 62.6% | 6.27 s / 6.32 s |
| 40% | 45.6% | 57.4% | 0.0% / 0.0% | 41.0% / 59.0% | 33.4% / 66.6% | 6.42 s / 6.31 s |

![拜占庭欺骗率 q 扫参：同质多数投票崩坏 vs 签名探针 Simplex 零误杀](assets/18-byzantine-agent-arbitration-tla/fig-04.svg)

图 4 这张由 `tools/sim.py agent_arbiter --export-plot` 直接生成的实跑曲线清楚地刻画了三条动力学规律：

1. **共模相关性直接抬高了零对抗基线，使多数投票出生即超红线**：在 $`q = 0\%`$ 的纯无攻击环境下，低共模 $`\beta = 0.05`$ 的误杀率（6.0%）已越过 5% 自动化误杀红线，与第 1.2 节的解析预测值 6.04% 严丝合缝；而高共模 $`\beta = 0.35`$ 的误杀率直接跳到 27.8%（解析预测 25.50%，500 起样本标准差约 1.95%），说明单靠降低注入率根本治不好同质 Agent 的共享幻觉。
2. **拜占庭欺骗与共模噪声呈非线性叠加**：在典型对抗点 $`q = 20\%`$，低共模多数投票误杀率跃升至 21.2%，高共模达到 40.2%；到了 $`q = 40\%`$，高共模误杀率飙升至 57.4%（低共模 45.6%），几乎与抛硬币无异，且中位决策延迟反而因拜占庭节点抢答而从 2.44 s 缩短至 1.98 s——系统不仅错得更频繁，而且错得更快。
3. **签名判别探针 + Simplex 门控彻底抹平危险误杀曲线**：无论是低共模还是高共模、无论是 $`q = 0\%`$ 还是 $`q = 40\%`$，累计 9,000 起 Simplex 仿真中危险误杀率纹丝不动地贴在 0.0% 水平线上，证明安全属性完全独立于底座模型准确率和外部提示注入强度。

### 3.3 Simplex 优雅降级动力学：安全分流、5,411 次伪造拦截与 6.50 s 延迟封顶

很多架构师在评审零信任安全门控时最大的顾虑是「可用性反噬」：加上这么多签名核验后，是不是一遇到干扰整个自动化系统就卡死或完全丧失止血能力？图 5 用同一批次 `seed = 42` 的实跑数据回答了这个问题。

![Simplex 门控优雅降级动力学：欺骗率 q 攀升时安全修复与安全遏制的分流](assets/18-byzantine-agent-arbitration-tla/fig-05.svg)

图 5 呈现出两条高度对称的互补包络线：
- **常态低对抗下保持高自动修复率**：当 $`q = 0\% \sim 10\%`$ 且异质度较高（$`\beta = 0.05`$）时，Simplex 门控依然能够安全释放 66.8%–69.4% 的精确根因修复（`DESTRUCTIVE_REMEDY(H_real)`），其余 30.6%–33.2%（主要源于探针超时或 `inconclusive`）由 `SAFE_CONTAINMENT` 在 6.0 s 内平稳收口爆炸半径。
- **高对抗下风险平滑转入安全遏制而非崩溃**：随着欺骗率 $`q`$ 攀升至 40%，系统并没有发生雪崩或死锁，而是平滑地把自动释放比例下调至 41.0%（$`\beta = 0.05`$）与 33.4%（$`\beta = 0.35`$），同时把 `SAFE_CONTAINMENT` 接管比例分别抬升至 59.0% 与 66.6%——两者之和在每一个点上都严格等于 100.0%，换句话说，每一份被对抗挤出的不确定性都被转化成了「可逆、低副作用的快速止血」，零比例泄漏到不可逆破坏动作上。
- **反欺骗拦截与尾延迟双达标**：在 `seed = 42` 累计 9,000 起 Simplex 故障中，洁净室签名核验器共实打实地拦截了 5,411 次来自被劫持 Agent 的无签名伪造探针报文（高共模与低共模分别拦截 2,689 次与 2,722 次）；得益于 6.0 s 硬超时机制，Simplex 门控在全部 18 组参数点上的 P99 决策延迟最高仅 6.50 s（P50 落在 3.72–4.42 s），反过来比没有超时收口、受诚实节点长尾拖累的多数投票（P99 最高达 8.99 s）具备更紧凑的尾延迟上界。

### 3.4 20 种子稳健性复核与失效边界敏感度

为排除单一随机种子偶然性，我们在 `seeds = 42..61` 共 20 组独立种子上完整重跑了 `sim_agent_arbiter`（累计涵盖 360,000 起确定性故障仿真，其中 Simplex 模式 180,000 起、多数投票模式 180,000 起），实测汇总如下：

| 20 种子聚合指标（`seeds = 42..61`） | 最小值 | 最大值 | 20 种子均值 | 断言通过率 |
|---|---|---|---|---|
| 多数投票 $`q = 40\%, \beta = 0.35`$ 误杀率 | 55.2% | 61.8% | 58.52% | 20 / 20（均 > 45%） |
| 多数投票 $`q = 40\%, \beta = 0.05`$ 误杀率 | 44.4% | 50.0% | 46.62% | 20 / 20 |
| Simplex 门控全档最大危险误杀率 | 0.0% | 0.0% | 0.00% | 20 / 20（180,000 起 0 误杀） |
| Simplex 门控全档最大 P99 决策延迟 | 6.44 s | 6.51 s | 6.48 s | 20 / 20（均 < 7.0 s） |
| Simplex 门控 $`q = 40\%, \beta = 0.35`$ 安全遏制占比 | 64.6% | 73.8% | 70.02% | 20 / 20 |

结果同时给出一条关键的容量与告警运营提示：降低模型共模相关性 $`\beta`$ 虽然不能替代签名探针来保安全，但对提升「精确修复率」收益极大——在 $`q = 20\%`$ 典型对抗强度下，把 $`\beta`$ 从 0.35 压降到 0.05，Simplex 门控的精确自动修复率直接从 45.2% 提升至 58.2%（净增 +13.0 个百分点），大幅减少了转交人工值班的 `SAFE_CONTAINMENT` 工单积压。换言之，签名判别探针守住安全下限（0.0% 误杀），异质多样性抬高自愈效率上限。

---

## 第 4 章 · 模型抽象边界与生产级零信任防欺骗保护机制

任何形式化证明和离散仿真的有效性都严格受限于模型的前提假设。`AgentArbiterFixed.cfg` 的 0 违背结论与 `agent_arbiter` 的 0.0% 误杀率，绝不意味着把代码照搬上线就万事大吉；恰恰相反，模型帮助我们精准定位了「信任根在哪里」以及「生产必须封死哪八处模型外的物理裂口」。

### 4.1 控制面 TLA+ 模型省略了什么，生产须补齐四道工程防线

对照 `labs/tla/AgentArbiter.tla`，规约为将全空间规模控制在 15,170 个生成状态（2,620 唯一状态、最大深度 12，参考环境耗时约 0.42 s），刻意做了四项强假设，生产部署必须逐一加固：

1. **假设遥测鉴证代理的签名私钥与只读通道绝对独立**：规约中 `AttestSignedProbe` 只能签发 `"H_real"` 或 `"inconclusive"`，而 `SpoofUnsignedProbe` 无法伪造 `probeSigned = TRUE`。如果生产环境把遥测鉴证代理与 LLM Agent 部署在同一台容器宿主机、共享服务账号令牌或直接让 LLM 动态生成探针脚本，提示注入就会沿着特权通道直接污染签名源。生产必须遵循零信任工作负载鉴证与短周期凭证体系（参阅《SRE 安全工程》[https://zyaochen.github.io/sre-security/](https://zyaochen.github.io/sre-security/)）：遥测鉴证代理运行在独立隔离命名空间，持有基于 SPIFFE/SPIRE 签发的短周期 SVID 工作负载身份与硬件 KMS/Sigstore 签名私钥[[12]](https://spiffe.io/docs/latest/spiffe-about/overview/)[[13]](https://docs.sigstore.dev/about/overview/)，只接受白名单静态探针 ID（不可传入自由 SQL、Shell 或任意 URL），且网络策略强制单向只读出站。
2. **假设判别探针具备 100% 物理特异性（零假阳性）**：模型里探针要么命中真因 `H_real`，要么诚实返回 `inconclusive`。但在真实基础设施里，一个设计粗糙的探针（例如仅凭单点 ICMP Ping 不通就断定「整机房断电」）会把局部交换机拥塞误报成整区灾难，此时即便签名完美合法，也会把错误结论送过洁净室门控。工程上每类 `DESTRUCTIVE_REMEDY` 必须绑定「多观测点交叉判别探针」（例如跨至少 2 个独立控制面视角同时验证主库复制位点、内核 TCP 状态与仲裁心跳），并在离线混沌演练里验证其假阳性率趋近于零，宁可多返回 `inconclusive` 触发安全遏制，绝不放宽判定阈值。
3. **假设 `MaxEpoch = 2` 足以刻画跨轮升级，未建模长周期人工接管与状态过期**：生产中若连续 2–3 轮 Epoch 均因拜占庭干扰或探针超时停留在 `SAFE_CONTAINMENT`，继续无限自旋重试只会消耗探测配额并拖延恢复。生产必须设置硬性的最大自动升代次数（如 `MaxAutoEpoch = 2`），触顶后锁定自动破坏权限、冻结在 `SAFE_CONTAINMENT` 稳态并携带全部已验签证据包升级至人工事故指挥官（IC）[[14]](https://sre.google/sre-book/managing-incidents/)；同时在每份探针回执中除 `epoch` 外一并签入 `incident_id`、随机 `nonce` 与短周期绝对过期时间（TTL 30–60 s），彻底杜绝跨事故重放。
4. **未建模多并发故障交织时的执行器互斥锁**：`AgentArbiter.tla` 刻画的是单起事故的仲裁状态机。真实大规模故障往往同时触发网络、存储、网关三套告警流，若三组独立仲裁实例各自拿到合法签名回执并并发操作同一共享资源池，依然可能引发控制环互搏（参见《SRE 控制工程》[https://zyaochen.github.io/sre-control/](https://zyaochen.github.io/sre-control/) 与本书 `VER-02`、`VER-03`）。生产必须在高危执行器入口叠加全局单调 Fencing 租约与变更爆炸半径配额，同一故障域同一时间窗口只允许单笔高危修复持锁执行。

### 4.2 数据面 DES 模型省略了什么，如何封堵共模崩塌与安全遏制副作用

对照 `tools/sim.py agent_arbiter`，数据面工程落地还须补齐四道边界：

1. **用「异质底座 + 异构数据视图」主动压低共模相关性 $`\beta`$**：仿真清晰证明，共模 $`\beta`$ 从 0.35 降到 0.05 能把 Simplex 门控的精确自愈率拉高 13 个百分点以上。生产组建 3-Agent 仲裁委员会时，应避免复制 3 个一模一样的 Prompt 和同一底座模型，而应让 3 个 Agent 分别立足正交的遥测数据源（例如指标时序、结构化审计事件、内核/链路追踪摘要）并采用异构模型家族与结构化受限输入，把原始不可信日志文本严格隔离在低权限摘要沙箱中，落实双 LLM 隔离模式[[7]](https://simonwillison.net/2023/Apr/25/dual-llm-pattern/)[[6]](https://arxiv.org/abs/2503.18813)。
2. **严防 `SAFE_CONTAINMENT` 自身退化成高危回退放大器**：模型假设 `SAFE_CONTAINMENT` 永远安全无害，但 AWS Builders' Library 在回退设计实践中反复警示，未经持续演练的回退路径往往在真正触发时引发次生雪崩[[15]](https://aws.amazon.com/builders-library/avoiding-fallback-in-distributed-systems/)。因此 `SAFE_CONTAINMENT` 集合里的每一个动作（例如本地限流保底、切静态降级缓存、单可用区摘流、开启只读保护锁）都必须满足静态稳定性与恒定工作量原则[[16]](https://aws.amazon.com/builders-library/static-stability-using-availability-zones/)——不依赖故障控制面、不触发跨区流量翻倍雪崩、100% 幂等且可在一键内无损回滚，并在常态下定期小流量演练验证[[17]](https://sre.google/sre-book/addressing-cascading-failures/)。
3. **探测链路自身必须做限流与背压隔离**：当大型级联故障引发上百条告警同时涌入仲裁器，如果每条告警都无节制地向遥测鉴证代理并发下发判别探针，探针流量本身就会把本就脆弱的监控或业务存储压垮。生产必须在鉴证代理前配置按故障域聚合去重（Singleflight 合并同类探针请求，参见 `VER-11`）与独立并发限额；当探测队列过载时直接快速返回签名 `inconclusive` 令仲裁器走 6.0 s 内安全遏制，绝不拖垮生产数据面。
4. **把动态对抗注入纳入持续 AI 风险治理框架**：真实攻击者会随防御演化构造新型多轮间接注入、工具返回投毒与上下文溢流攻击[[5]](https://csrc.nist.gov/pubs/ai/100/2/e2025/final)[[18]](https://www.nist.gov/itl/ai-risk-management-framework)。生产系统必须对每次被洁净室拒收的未签名探针（对应仿真中拦截的 5,411 次伪造事件）与「多数票和物理探针冲突」事件产生最高等级安全审计告警，既用于实时阻断污染源，也持续反哺对抗回归测试集。

### 4.3 跨层防欺骗仲裁架构总对照

把控制面 TLA+ 与数据面 DES 的实跑证据收拢进一张跨层对照矩阵，四类常见仲裁方案的真实水位与盲区一目了然：

![跨层防欺骗仲裁架构对照：控制面形式化安全与数据面共模韧性缺一不可](assets/18-byzantine-agent-arbitration-tla/fig-06.svg)

图 6 给出的架构分水岭非常干脆：方案 A（同质 3-Agent 多数投票）在形式化协议与数据面概率两条轴上全面穿底；方案 B（仅上异质多模型降共模）虽然压低了无攻击基线误杀率，但在 $`q = 20\% \sim 40\%`$ 的提示注入对抗下仍会放行 21.2%–45.6% 的致命操作；方案 C（补上无签名探针但缺洁净室鉴证与 Epoch 绑定）只是把攻击面从投票通道搬到了探针伪造和旧回执重放上；只有方案 D 把 TLA+ 验证过的「2/3 多数票 + 独立签名判别探针 + Epoch 防重放 + 洁净室核验」与 DES 验证过的「6.0 s 硬超时 Simplex 安全遏制 + 异质降共模」合二为一，才同时守住了控制面零误杀与数据面有界止血。

### 4.4 防规约漂移：将双验证轴固化进 Agent 平台发布流水线

生产系统上线后，最危险的退化往往来自某个看似无害的提效需求——例如「为了把平均止血时间从 4 秒降到 2 秒，对高置信度 Agent 跳过只读探针验签」或者「探针偶尔超时太烦人，把超时回退从 `SAFE_CONTAINMENT` 改成按多数票放行」。防止这类规约漂移的唯一可靠办法，是参照 `VER-16` 的三锁发布机制，把本章两套可执行载体直接焊死在 CI / CD 流水线里（运维变更与值班协同规范可对照《SRE 实战手册》[https://zyaochen.github.io/sre-runbook/](https://zyaochen.github.io/sre-runbook/)）：

- **仲裁状态机与执行器授权逻辑变更必跑双配置 TLC 回归**：每次修改仲裁器状态流转、验签逻辑、Epoch 升代条件或执行器准入策略，CI 强制同时运行 `AgentArbiterBuggy.cfg`（断言仍在 5 步稳定捕获 `NoUnsafeDestructiveAction` 违背，防止不变量被意外改弱）与 `AgentArbiterFixed.cfg`（断言 15,170 状态全穷举 0 违背），同时在集成测试里向仲裁器注入伪造无签名探针与过期 Epoch 回执，验证执行器稳定返回拒绝并切入 `SAFE_CONTAINMENT`。
- **模型升级、Prompt 调整或超时阈值变更必跑多随机种子 DES 扫参与红队演练**：每次更换底座模型、调整 6.0 s 探测超时窗口或变更探针重试参数，先在 `tools/sim.py agent_arbiter` 上完成 20 种子全档回归，核验危险误杀率恒为 0.0%、P99 延迟未突破 7.0 s 红线且安全修复率未出现异常断崖；上线前再在影子流量环境回放历史故障并注入合成间接提示载荷，实测全部伪造探针与虚假多数票均按预期收敛至安全遏制。

当每一次多 Agent 仲裁协议的演进都必须先过 TLC 全状态空间穷举、每一次参数与模型调整都必须先过 180,000 起对抗仿真扫参，自动化运维系统才真正告别「靠祈祷模型不犯错」的脆弱阶段，步入可证明、可审计、可回放的工程可靠性体系。

---

## 参考文献

[1] Leslie Lamport, Robert Shostak, Marshall Pease (1982). *The Byzantine Generals Problem* [https://lamport.azurewebsites.net/pubs/byz.pdf](https://lamport.azurewebsites.net/pubs/byz.pdf)

[2] Marshall Pease, Robert Shostak, Leslie Lamport (1980). *Reaching Agreement in the Presence of Faults* [https://lamport.azurewebsites.net/pubs/reaching.pdf](https://lamport.azurewebsites.net/pubs/reaching.pdf)

[3] Kai Greshake et al. (2023). *Not what you've signed up for: Compromising Real-World LLM-Integrated Applications with Indirect Prompt Injection* [https://arxiv.org/abs/2302.12173](https://arxiv.org/abs/2302.12173)

[4] OWASP GenAI Security Project. *OWASP Top 10 for Large Language Model Applications* [https://genai.owasp.org/llm-top-10/](https://genai.owasp.org/llm-top-10/)

[5] NIST AI 100-2 E2025. *Adversarial Machine Learning: A Taxonomy and Terminology of Attacks and Mitigations* [https://csrc.nist.gov/pubs/ai/100/2/e2025/final](https://csrc.nist.gov/pubs/ai/100/2/e2025/final)

[6] Edoardo Debenedetti et al. (2025). *Defeating Prompt Injections by Design* [https://arxiv.org/abs/2503.18813](https://arxiv.org/abs/2503.18813)

[7] Simon Willison (2023). *The Dual LLM Pattern for Building AI Assistants That Can Resist Prompt Injection* [https://simonwillison.net/2023/Apr/25/dual-llm-pattern/](https://simonwillison.net/2023/Apr/25/dual-llm-pattern/)

[8] Leslie Lamport (2002). *Specifying Systems: The TLA+ Language and Tools for Hardware and Software Engineers* [https://lamport.azurewebsites.net/tla/book.html](https://lamport.azurewebsites.net/tla/book.html)

[9] Leslie Lamport, Yuan Yu. *The TLC Model Checker* [https://lamport.azurewebsites.net/tla/tools.html](https://lamport.azurewebsites.net/tla/tools.html)

[10] Chris Newcombe et al., Communications of the ACM (2015). *How Amazon Web Services Uses Formal Methods* [https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)

[11] NIST SP 800-207 (2020). *Zero Trust Architecture* [https://csrc.nist.gov/pubs/sp/800/207/final](https://csrc.nist.gov/pubs/sp/800/207/final)

[12] SPIFFE Project Documentation. *SPIFFE Overview: Workload Identity and Attestation* [https://spiffe.io/docs/latest/spiffe-about/overview/](https://spiffe.io/docs/latest/spiffe-about/overview/)

[13] Sigstore Documentation. *Sigstore Overview: Cryptographic Signing and Verification* [https://docs.sigstore.dev/about/overview/](https://docs.sigstore.dev/about/overview/)

[14] Betsy Beyer et al., Google SRE Book. *Managing Incidents* [https://sre.google/sre-book/managing-incidents/](https://sre.google/sre-book/managing-incidents/)

[15] Jacob Gabrielson, AWS Builders' Library. *Avoiding fallback in distributed systems* [https://aws.amazon.com/builders-library/avoiding-fallback-in-distributed-systems/](https://aws.amazon.com/builders-library/avoiding-fallback-in-distributed-systems/)

[16] Becky Weiss, Mike Furr, AWS Builders' Library. *Static stability using Availability Zones* [https://aws.amazon.com/builders-library/static-stability-using-availability-zones/](https://aws.amazon.com/builders-library/static-stability-using-availability-zones/)

[17] Betsy Beyer et al., Google SRE Book. *Addressing Cascading Failures* [https://sre.google/sre-book/addressing-cascading-failures/](https://sre.google/sre-book/addressing-cascading-failures/)

[18] NIST. *Artificial Intelligence Risk Management Framework (AI RMF 1.0)* [https://www.nist.gov/itl/ai-risk-management-framework](https://www.nist.gov/itl/ai-risk-management-framework)

---

上一篇：[VER-16](./16-from-spec-to-dst-ci.md) · [目录](./README.md) · 下一篇：[VER-17](./17-verification-atlas-index.md)
