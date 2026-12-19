# VER-00｜索引｜可靠性形式化验证与故障仿真：地图、篇目与阅读路径

> 当架构评审陷入「我认为不会脑裂」与「我觉得重试不会雪崩」的口水争执，或者核心基础设施在压测全绿后依然被一次 30 秒网络抖动拖进瘫痪态，靠经验判断已经不够。本书以 10 套双配置 TLA+ 状态机（20 个 `.cfg`）与 11 个纯 Python 标准库离散事件仿真器（`tools/sim.py`）作为双验证轴，覆盖形式化状态机、离散事件仿真与跨层验证落地三阶段共 17 篇正文与 1 篇全景总索引（`VER-01` 至 `VER-18`，全书约 58.9 万字符，配 108 张零依赖手绘矢量图与 330 条次权威文献引用），把大规模基础设施的可靠性分析推进到机器可证明、单种子可重放的定量实证阶段。

## 全书定位与分工边界

本书是 SRE 工程电子书四卷编外体系的收官卷，与十二卷 SRE 正传及另外三卷编外专著各守边界、双向互链：

- **与十二卷 SRE 正传的分工**：正传十二卷按基础设施技术域（通用运维、网络、系统、数据、安全、观测、控制、设施、AI Infra、运行时、平台、边缘）纵向讲透底层机制、容量算术、配置参数与值班 Runbook；本书刻意不重复编写排障命令手册，而是把正传里最关键、最容易在并发交错或过载相变中失效的架构保护机制抽成可执行规约与仿真器，反过来在正文 16 篇与 [VER-17](./17-verification-atlas-index.md) 中向十二卷正传建立了覆盖 68 个唯一章节的精确回链。
- **与《分布式算法演进录》的分工**：[《分布式算法演进录》](https://zyaochen.github.io/distributed-algorithms/) 聚焦 1978–2026 年间共识、时钟、事务与亚稳态的理论起源、协议演进与开源源码分叉；本书把这些抽象不变量翻译成围绕真实 SRE 故障面（GC 停顿、跨区切换、双写回填、Saga 重入、异常配置推送、证书自锁与发布校验）的百行可跑 `.tla` 规约与双配置反例证明。
- **与《世界级生产事故解剖录》的分工**：[《世界级生产事故解剖录》](https://zyaochen.github.io/outage-anatomy/) 逐分钟复原 2012–2025 年间 22 起公开生产事故的全栈级联历史；本书把这些事故背后反复出现的脑裂、亚稳态滞回、异常配置与自锁放大器提炼为可参数化复现的状态机与离散事件仿真，让读者在本机几秒钟内亲眼看到防线开关从 `FALSE` 拨到 `TRUE` 后的行为跃迁。
- **与《SRE 架构评审与故障推演》的分工**：[《SRE 架构评审与故障推演》](https://zyaochen.github.io/sre-review-drills/) 提供 50 道覆盖 12 层基础设施的开放评审推演、快速量级估算与考官三档标尺；本书承接白板推演之后的下一步——当手算近似不再足以定论时，用 TLC 广度优先反例与纯标准库 DES 曲线给出机器级证据。
- **双配置与确定性约定**：书中全部 10 套 TLA+ 规约均配齐 Buggy（必违背、返退出码 12）与 Fixed（穷举零违背、返退出码 0）双 `.cfg`；全部 11 个 DES 仿真器基于纯 Python 标准库优先队列与确定性 MT19937 伪随机数生成器，任何单种子结果均可在不同机器上精确复现。

## 三阶段与总索引 18 篇目录总表

全书正文 17 篇（`VER-01` 至 `VER-16`、`VER-18`，合计 553,893 字符）按「形式化状态机 → 离散事件仿真 → 跨层验证落地」三阶段展开，收尾于全景总索引 `VER-17`（34,867 字符，全书 18 篇共 588,760 字符、108 张原生 SVG）。

### 一、形式化不变量与状态机（VER-01 至 VER-07，7 套 TLA+ / 14 配置）

| 篇号 | 标题 | 绑定可执行载体 | Buggy 违背不变量（最短步） | Fixed 穷举规模（深度） |
|---|---|---|---|---|
| VER-01 | [为什么单测拦不住切换缺陷：不变量与 TLC 双配置工作流](./01-why-formal-and-tlc-workflow.md) | `labs/tla/SimpleFailover.tla` | `SingleLeaderSafety`（5 步，生成 39） | 生成 1,435 / 唯一 404（深度 16） |
| VER-02 | [租约、GC 停顿与单调 Fencing Token 防僵尸写证明](./02-lease-gc-fencing-tokens.md) | `labs/tla/LeaseFencing.tla` | `NoStaleWrite`（9 步，生成 218） | 生成 803 / 唯一 421（深度 13） |
| VER-03 | [跨区域自动切主、分区隔离与仲裁任期防双主脑裂](./03-region-failover-split-brain.md) | `labs/tla/RegionFailover.tla` | `SingleActiveRegion`（5 步，生成 59） | 生成 4,509 / 唯一 968（深度 23） |
| VER-04 | [在线双写迁移、历史回填与切读窗口零丢数不变量](./04-dual-write-online-migration.md) | `labs/tla/DualWriteMigration.tla` | `NoDataRegression`（5 步，生成 71） | 生成 2,350 / 唯一 650（深度 13） |
| VER-05 | [2PC 阻塞窗、Saga 补偿顺序与持久化工作流崩溃重入](./05-2pc-saga-idempotent-workflow.md) | `labs/tla/SagaCompensation.tla` | `ConsistentOutcome`（7 步，生成 22） | 生成 181 / 唯一 126（深度 19） |
| VER-06 | [全局配置推送版本单调性、金丝雀与回滚状态机防异常配置扩散](./06-config-rollout-poison-pill.md) | `labs/tla/ConfigRollout.tla` | `NoGlobalOutage`（5 步，生成 28） | 生成 162 / 唯一 127（深度 25） |
| VER-07 | [短周期证书双信任窗、准入 Webhook 环路与防自锁证明](./07-cert-rotation-webhook-lockout.md) | `labs/tla/CertRotationLock.tla` | `NoClusterLockout`（5 步，生成 6） | 生成 479 / 唯一 146（深度 24） |

### 二、离散事件仿真与瞬态动力学（VER-08 至 VER-13，6 个纯标准库 DES）

| 篇号 | 标题 | 绑定可执行载体 | 核心相变实测对照（`seed = 42`） |
|---|---|---|---|
| VER-08 | [纯标准库离散事件仿真内核：优先队列、M/G/c 与瞬态突发尾延迟](./08-des-engine-tail-latency.md) | `tools/sim.py des_queue` | 同均值 20 ms 重尾基线 P99 225.13 ms（M/M/8 95.72 ms），突发排空 28.0 s vs 9.0 s |
| VER-09 | [亚稳态重试风暴相变：滞回曲线、退避抖动与重试预算仿真](./09-metastable-retry-storm.md) | `tools/sim.py retry_storm` | 无界重试恢复后锁死 P99 495.0 ms（Goodput 0.0%）；Full Jitter + 10% 预算自愈至 55.9 ms（100.0%） |
| VER-10 | [连接池耗尽、队头阻塞与全链路 Deadline 传播动力学](./10-connection-pool-hol-blocking.md) | `tools/sim.py conn_pool` | 无 Deadline 故障窗 Goodput 0.0 req/s（僵尸 100.0%）；全链路传播保住 121.83 req/s |
| VER-11 | [缓存同步 TTL 惊群、Singleflight 合并与 XFetch 概率早刷新](./11-cache-stampede-coalescing.md) | `tools/sim.py cache_stampede` | 同步 TTL 峰值回源 81 req/s（P999 844.92 ms）；Singleflight 总回源 6 次，XFetch P999 仅 1.0 ms |
| VER-12 | [采集与冷启动滞后引发的 HPA 锯齿振荡与稳态边界](./12-hpa-delay-oscillation.md) | `tools/sim.py hpa_oscillation` | 激进 HPA 折返 4 次（峰值 30 pods，变更 123）；稳定窗 HPA 仅折返 1 次并收敛至 12 pods |
| VER-13 | [熔断器半开惊群与 Little 定律自适应并发限制仿真](./13-circuit-breaker-adaptive-limit.md) | `tools/sim.py adaptive_limit` | 容量腰斩时固定并发+半开熔断 Goodput 48.7 req/s；Vegas/AIMD 稳住 240.81 req/s（P99 82.22 ms） |

### 三、跨层验证与工程落地（VER-14 至 VER-16、VER-18，3 套 TLA+ + 5 个 DES/DST）

| 篇号 | 标题 | 绑定可执行载体 | 核心验证结论 |
|---|---|---|---|
| VER-14 | [跨区切流溢出与 Shuffle Sharding：状态机路由与排队联合验证](./14-cell-failover-shuffle-sharding.md) | `labs/tla/CellRouting.tla` + `tools/sim.py cell_failover` | TLA+ 5 步抓跨 Cell 双写、661 状态证 Epoch 排空安全；洗牌分片 $`C(16, 2)`$ 将爆炸半径从 23.81% 压至 0.0% |
| VER-15 | [万卡训练 Checkpoint ETTR 拐点与推理 PD 分离抢占仿真](./15-ai-cluster-ettr-inference-des.md) | `tools/sim.py ai_training_ettr` + `tools/sim.py ai_inference_pd` | 异步 Ckpt + 2% 热备将万卡 ETTR 由 70.85% 提至 89.22%（+18.37 pp）；PD 分离将 Decode TPOT P99 由 508.38 ms 压至 25.21 ms |
| VER-16 | [从 TLA+ 规约到实现：属性测试、确定性故障仿真与 CI 缺陷排查](./16-from-spec-to-dst-ci.md) | `labs/tla/CIWorkflow.tla` + `tools/sim.py mini_chaos_dst` | TLA+ 5 步抓热修旁路、779 状态证三锁完整链路；200 种子 DST 捕 Buggy 135/200（`seed = 42` 哈希一致），Fixed 200/200 零违背 |
| VER-18 | [拜占庭多 Agent 告警仲裁的 TLA+ 形式化证明与防欺骗离散仿真](./18-byzantine-agent-arbitration-tla.md) | `labs/tla/AgentArbiter.tla` + `tools/sim.py agent_arbiter` | TLA+ 5 步抓多数票误杀、15,170 状态证签名探针与 Epoch 防重放安全；Simplex 门控 0.0% 误杀且 P99 封顶 6.50 s |

### 索引与方法选型（VER-17）

| 篇号 | 标题 | 用途 |
|---|---|---|
| VER-17 | [10 套 TLA+ 验证清单、11 个 DES 相变阈值速查与方法选型树](./17-verification-atlas-index.md) | 10 套 TLA+ 20 配置实跑清单、11 个 DES 相变阈值与公式总表、四层验证方法选型决策树，以及编外体系 × 十二卷正传全景互链与症状反查表 |

## 本机一键运行 TLC、DES 与绘图校验

仓库内所有 Python 工具与离散事件仿真器均只依赖 Python 3 标准库；运行 TLC 模型检验仅需本机已安装 OpenJDK（`run_tlc.py` 会自动校验 SHA-256 并缓存官方 `tla2tools-v1.8.0.jar`）：

```bash
# 1. 一键跑完 10 套 TLA+ 规约（20 个 Buggy/Fixed .cfg）并核验全部预期断言
python3 labs/tla/run_tlc.py --verify

# 2. 单独调试任意一套规约的 Buggy 反例与 Fixed 穷举
python3 labs/tla/run_tlc.py --spec LeaseFencing.tla --config LeaseFencingBuggy.cfg
python3 labs/tla/run_tlc.py --spec LeaseFencing.tla --config LeaseFencingFixed.cfg

# 3. 一键运行全部 11 个纯标准库 DES 仿真并校验全部相变阈值断言（11/11 PASS）
python3 tools/sim.py --verify-all

# 4. 单独运行某一仿真并导出 series_plot 曲线 JSON，再用 sketch_svg.py 渲染为手绘 SVG
python3 tools/sim.py retry_storm --json
python3 tools/sim.py retry_storm --export-plot figures/09-metastable-retry-storm/03.json
python3 tools/sketch_svg.py 09

# 5. 全书 108 张 SVG 字节一致性校验与全书结构/引用/文风门禁检查
python3 tools/sketch_svg.py --check
python3 tools/check_book.py --all
```

## 按角色推荐四条阅读路径

- **分布式存储与控制面架构师（攻克并发协议脑裂与漂移）**：`VER-01` → `VER-02` → `VER-03` → `VER-04` → `VER-05` → `VER-14` → `VER-16` → `VER-17`。
- **稳定性治理与流控工程师（驯服亚稳态与反馈振荡）**：`VER-08` → `VER-09` → `VER-10` → `VER-11` → `VER-12` → `VER-13` → `VER-17`。
- **云原生平台与变更安全负责人（防异常配置与控制面自锁）**：`VER-01` → `VER-06` → `VER-07` → `VER-12` → `VER-14` → `VER-16` → `VER-17`。
- **AI 基础设施与大模型推理 / Agent SRE（量化万卡 ETTR、PD 分离与多 Agent 防欺骗仲裁）**：`VER-08` → `VER-10` → `VER-12` → `VER-15` → `VER-16` → `VER-18` → `VER-17`。

## SRE 正传十二书与四卷编外体系导航

| 体系与书名 | 核心主题与分工边界 | 在线阅读 |
|---|---|---|
| SRE-RunBook | 可靠性目标、度量、事故指挥、变更管理、多活单元化、依赖治理与大规模组织演进 | [进入阅读](https://zyaochen.github.io/sre-runbook/) |
| SRE-Network | 协议栈、TCP 拥塞、Clos 机房、DCI 骨干、互联网 BGP Anycast、容器 CNI 与 AI 织网 | [进入阅读](https://zyaochen.github.io/sre-network/) |
| SRE-System | Linux 调度、VFS/NVMe、多路 NUMA、启动链与内核韧性、cgroups v2 与混部隔离 | [进入阅读](https://zyaochen.github.io/sre-system/) |
| SRE-Data | 存储引擎、多数派共识、Fencing 租约、主从高可用、备份 PITR 与分布式流存储 | [进入阅读](https://zyaochen.github.io/sre-data/) |
| SRE-Security | 工程密码学、mTLS 与 PKI 轮换、准入 Webhook、eBPF 检测、WAF 与洁净室恢复 | [进入阅读](https://zyaochen.github.io/sre-security/) |
| SRE-Observability | 采集背压、独立观测故障域、分布式时序、持续剖析、黑盒 RUM 与 AI 遥测 | [进入阅读](https://zyaochen.github.io/sre-observability/) |
| SRE-Control | 排队论、亚稳态故障、弃载与重试预算、自动扩缩、异常配置与渐进发布控制 | [进入阅读](https://zyaochen.github.io/sre-control/) |
| SRE-Facility | 供电链、UPS 与柴油发电机、机柜功率预算、液冷热容、物理故障域与固件机群 | [进入阅读](https://zyaochen.github.io/sre-facility/) |
| SRE-AI Infra | GPU 算力调度、大规模训练 ETTR、在线推理显存、量化评测校验与 Agent 保护机制 | [进入阅读](https://zyaochen.github.io/sre-ai-infra/) |
| SRE-Runtime | GC 与内存分配、线程池与舱壁、进程内背压、HTTP/2 客户端池与优雅下线 | [进入阅读](https://zyaochen.github.io/sre-runtime/) |
| SRE-Platform | IaC 状态与漂移、CI/CD 破环、Break-Glass 应急通道、多集群舰队与区域冷启动 | [进入阅读](https://zyaochen.github.io/sre-platform/) |
| SRE-Edge | Anycast 接入、全球 DNS 调度、多 CDN 护源、弱网退避、RUM 与 95 计费 FinOps | [进入阅读](https://zyaochen.github.io/sre-edge/) |
| 分布式算法演进录（编外卷） | 1978–2026 共识、时钟、事务、亚稳态与形式化验证的理论推演与源码分叉 | [进入阅读](https://zyaochen.github.io/distributed-algorithms/) |
| 世界级生产事故解剖录（编外卷） | 2012–2025 共 22 起世界级公开生产事故的跨层解剖、级联分类学与正传反查 | [进入阅读](https://zyaochen.github.io/outage-anatomy/) |
| SRE 架构评审与故障推演（编外卷） | 50 道覆盖 12 层基础设施的生产级开放推演、快速量级复算、三档标尺与反模式图谱 | [进入阅读](https://zyaochen.github.io/sre-review-drills/) |
| 可靠性形式化验证与故障仿真（本卷 · 编外卷） | 10 套双配置 TLA+ 状态机、11 个纯标准库 DES 仿真、方法选型树与防规约漂移 CI 校验 | 本书总览 |
