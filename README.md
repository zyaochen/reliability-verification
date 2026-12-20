# 可靠性形式化验证与故障仿真

- 在线阅读：<https://zyaochen.github.io/reliability-verification/>
- 目录入口：[`book/README.md`](./book/README.md)（`VER-00`）
- 交互游乐场：<https://zyaochen.github.io/reliability-verification/playground/>，10 台真实 TLC 反例回放器（拖时间轴对照 Buggy 最短反例与 Fixed 全绿穷举，从 `labs/tla/` 20 份 `.cfg` 真机跑出，含 `VER-18` 拜占庭多 Agent 仲裁）、1 台 DES 相变实验室（4 主题拖参看雪崩拐点）、1 条 18 章「形式化 vs 仿真」时间剧场，零后端纯浏览器运行（免装 OpenJDK、免跑 tla2tools.jar）

一本把大规模基础设施可靠性推进到「机器可证明、单种子可重放」的个人工程笔记，也是五卷 SRE 编外体系的收官卷。全书包含三阶段共 **17 篇正文** 与 **1 篇全景总索引**（`VER-01` 至 `VER-18`，另加总览 `VER-00`，合计约 **58.9 万字符**），配套 **10 套** 双配置可运行 TLA+ 规约（20 个 Buggy/Fixed `.cfg`，合计 1,682 行 `.tla`）、**11 个** 纯 Python 标准库离散事件仿真器（`tools/sim.py`，2,711 行，全部内置相变断言）、**108 张** 零第三方依赖生成的 Excalidraw 手绘风矢量图、**330 条次** 权威技术文献引用，以及覆盖十二卷 SRE 正传与编外姊妹书的跨书回链。

## 这本书写什么、不写什么

- **写什么**：
  - **形式化状态机（`VER-01`–`VER-07`）**：用 7 套双配置 TLA+ 规约演示如何把心跳假超时脑裂、GC 停顿僵尸写、跨区切换、在线双写回填、Saga 崩溃重入、全局毒丸配置与证书轮换自锁写成数学不变量，由 TLC 广度优先在 5–9 步内构造最短反例，再穷举证明修复边界。
  - **离散事件仿真（`VER-08`–`VER-13`）**：以纯 Python 标准库优先队列与确定性 MT19937 构建 `DESEngine`，用 6 个仿真器定量复现重尾排空、重试滞回锁死、连接池僵尸请求、缓存惊群、HPA 滞后振荡与半开熔断惊群的相变拐点。
  - **跨层验证落地与索引（`VER-14`–`VER-18`）**：把状态机与排队仿真合璧验证跨 Cell 切流与洗牌分片，量化万卡训练 ETTR 与推理 PD 分离抢占，用 `CIWorkflow.tla` 与 200 种子确定性故障仿真（DST）堵死规约漂移，用 `AgentArbiter.tla` 与 `agent_arbiter` 仿真证明拜占庭多 Agent 告警仲裁的防欺骗边界，并在 [VER-17](./book/17-verification-atlas-index.md) 收束全部实跑清单、相变阈值速查表、方法选型决策树与互链地图。
- **不写什么**：
  - 不替代值班 Runbook、监控面板模板或内核参数手册；落地工程细节通过跨书回链直达十二卷 SRE 正传对应章节。
  - 不逐分钟复原完整事故历史，也不编写架构面试考官话术；这两类主题分别归在编外姊妹卷 [《世界级生产事故解剖录》](https://zyaochen.github.io/outage-anatomy/) 与 [《SRE 架构评审与故障推演》](https://zyaochen.github.io/sre-review-drills/)。

## 全书 18 篇目录总表

| 阶段 | 篇号 | 标题 | 绑定可执行载体 |
|---|---|---|---|
| 总览 | VER-00 | [可靠性形式化验证与故障仿真：地图、篇目与阅读路径](./book/README.md) | — |
| 形式化状态机 | VER-01 | [为什么单测拦不住切换缺陷：不变量与 TLC 双配置工作流](./book/01-why-formal-and-tlc-workflow.md) | `labs/tla/SimpleFailover.tla` |
| 形式化状态机 | VER-02 | [租约、GC 停顿与单调 Fencing Token 防僵尸写证明](./book/02-lease-gc-fencing-tokens.md) | `labs/tla/LeaseFencing.tla` |
| 形式化状态机 | VER-03 | [跨区域自动切主、分区隔离与仲裁任期防双主脑裂](./book/03-region-failover-split-brain.md) | `labs/tla/RegionFailover.tla` |
| 形式化状态机 | VER-04 | [在线双写迁移、历史回填与切读窗口零丢数不变量](./book/04-dual-write-online-migration.md) | `labs/tla/DualWriteMigration.tla` |
| 形式化状态机 | VER-05 | [2PC 阻塞窗、Saga 补偿顺序与持久化工作流崩溃重入](./book/05-2pc-saga-idempotent-workflow.md) | `labs/tla/SagaCompensation.tla` |
| 形式化状态机 | VER-06 | [全局配置推送版本单调性、金丝雀与回滚状态机防毒丸](./book/06-config-rollout-poison-pill.md) | `labs/tla/ConfigRollout.tla` |
| 形式化状态机 | VER-07 | [短周期证书双信任窗、准入 Webhook 环路与防自锁证明](./book/07-cert-rotation-webhook-lockout.md) | `labs/tla/CertRotationLock.tla` |
| 离散事件仿真 | VER-08 | [纯标准库离散事件仿真内核：优先队列、M/G/c 与瞬态突发尾延迟](./book/08-des-engine-tail-latency.md) | `tools/sim.py des_queue` |
| 离散事件仿真 | VER-09 | [亚稳态重试风暴相变：滞回曲线、退避抖动与重试预算仿真](./book/09-metastable-retry-storm.md) | `tools/sim.py retry_storm` |
| 离散事件仿真 | VER-10 | [连接池耗尽、队头阻塞与全链路 Deadline 传播动力学](./book/10-connection-pool-hol-blocking.md) | `tools/sim.py conn_pool` |
| 离散事件仿真 | VER-11 | [缓存同步 TTL 惊群、Singleflight 合并与 XFetch 概率早刷新](./book/11-cache-stampede-coalescing.md) | `tools/sim.py cache_stampede` |
| 离散事件仿真 | VER-12 | [采集与冷启动滞后引发的 HPA 锯齿振荡与稳态边界](./book/12-hpa-delay-oscillation.md) | `tools/sim.py hpa_oscillation` |
| 离散事件仿真 | VER-13 | [熔断器半开惊群与 Little 定律自适应并发限制仿真](./book/13-circuit-breaker-adaptive-limit.md) | `tools/sim.py adaptive_limit` |
| 跨层验证落地 | VER-14 | [跨区切流溢出与 Shuffle Sharding：状态机路由与排队联合验证](./book/14-cell-failover-shuffle-sharding.md) | `labs/tla/CellRouting.tla` + `tools/sim.py cell_failover` |
| 跨层验证落地 | VER-15 | [万卡训练 Checkpoint ETTR 拐点与推理 PD 分离抢占仿真](./book/15-ai-cluster-ettr-inference-des.md) | `tools/sim.py ai_training_ettr` + `ai_inference_pd` |
| 跨层验证落地 | VER-16 | [从 TLA+ 规约到实现：属性测试、确定性故障仿真与 CI 猎雷](./book/16-from-spec-to-dst-ci.md) | `labs/tla/CIWorkflow.tla` + `tools/sim.py mini_chaos_dst` |
| 跨层验证落地 | VER-18 | [拜占庭多 Agent 告警仲裁的 TLA+ 形式化证明与防欺骗离散仿真](./book/18-byzantine-agent-arbitration-tla.md) | `labs/tla/AgentArbiter.tla` + `tools/sim.py agent_arbiter` |
| 索引与方法选型 | VER-17 | [10 套 TLA+ 验证清单、11 个 DES 相变阈值速查与方法选型树](./book/17-verification-atlas-index.md) | 全书双轴总清单与全景互链地图 |

## 本地复现与全量校验

仓库内的 DES 仿真引擎、手绘 SVG 引擎与门禁脚本均只依赖 Python 3 标准库；TLA+ 回归脚本依赖本机 OpenJDK，首次运行会自动按 SHA-256 校验并缓存 `tla2tools-v1.8.0.jar`。

```bash
# 1. 复跑全部 10 套 TLA+ 规约（20 个 Buggy/Fixed .cfg，验证全部反例与穷举证明）
python3 labs/tla/run_tlc.py --verify

# 2. 复跑全部 11 个纯标准库 DES 仿真并校验相变断言（默认 seed=42，支持 --json）
python3 tools/sim.py --verify-all

# 3. 单独导出任意仿真器的真实曲线并重新生成手绘 SVG
python3 tools/sim.py retry_storm --export-plot figures/09-metastable-retry-storm/03.json
python3 tools/sketch_svg.py 09

# 4. 校验全部 108 张手绘 SVG 与 figures/*/*.json 字节一致且无几何碰撞
python3 tools/sketch_svg.py --check

# 5. 运行全书结构、引用 1:1 对账、图题、跨书链接与文风门禁
python3 tools/check_book.py --all

# 6. 运行工具与站点构建钩子单元测试
python3 -m unittest discover -s tools
python3 -m unittest discover -s docs-site

# 7. 本地预览 MkDocs 在线阅读站
pip install -r docs-site/requirements.txt
mkdocs serve
```

## SRE 正传十二书与五卷编外体系

本仓与另外四卷编外专著共同构成十二卷 SRE 正传之外的五卷深度编外体系：

- **SRE 正传十二书**：
  [SRE-RunBook](https://zyaochen.github.io/sre-runbook/) ·
  [SRE-Network](https://zyaochen.github.io/sre-network/) ·
  [SRE-System](https://zyaochen.github.io/sre-system/) ·
  [SRE-Data](https://zyaochen.github.io/sre-data/) ·
  [SRE-Security](https://zyaochen.github.io/sre-security/) ·
  [SRE-Observability](https://zyaochen.github.io/sre-observability/) ·
  [SRE-Control](https://zyaochen.github.io/sre-control/) ·
  [SRE-Facility](https://zyaochen.github.io/sre-facility/) ·
  [SRE-AI Infra](https://zyaochen.github.io/sre-ai-infra/) ·
  [SRE-Runtime](https://zyaochen.github.io/sre-runtime/) ·
  [SRE-Platform](https://zyaochen.github.io/sre-platform/) ·
  [SRE-Edge](https://zyaochen.github.io/sre-edge/)
- **五卷编外体系**：
  [分布式算法演进录](https://zyaochen.github.io/distributed-algorithms/)（算法演进与企业源码分叉） ·
  [世界级生产事故解剖录](https://zyaochen.github.io/outage-anatomy/)（22 起公开事故逐分钟跨层解剖） ·
  [SRE 架构评审与故障推演](https://zyaochen.github.io/sre-review-drills/)（50 题开放推演、算术复算与考官标尺） ·
  **可靠性形式化验证与故障仿真**（本仓：10 套 TLA+ × 11 个 DES 机器验证闭环） ·
  [生产故障现场取证与排障实录](https://zyaochen.github.io/sre-debugging-labs/)（18 起六大故障域现场取证与 `tools/forensics.py`）

## 限制

- **模型边界与规约漂移**：`labs/tla/*.tla` 证明的是有限约束界（`MaxEpoch`、`MaxToken`、`MaxVer` 等）下的协议设计安全不变量，不能自动保证生产实现代码无并发笔误、序列化错误或内核级故障；真实落地须叠加实现层属性测试、确定性故障仿真与 Trace 校验。
- **离散仿真的分布抽象**：`tools/sim.py` 中的 11 个仿真器采用泊松到达、双峰/指数服务与抽象故障窗来定位动力学相变拐点，参数均为示意配置，不替代目标生产集群的全链路压测与真实混沌演练。
- **外部运行时依赖**：执行 `labs/tla/run_tlc.py` 需要本机安装 OpenJDK 并首次下载官方 `tla2tools.jar`；使用 `tools/sketch_svg.py --preview` 导出本地 PNG 依赖本机 Chrome/Chromium；日常运行 `tools/sim.py`、生成 SVG、执行 `--check` 与 `check_book.py` 均零第三方依赖。

## 许可

[MIT](./LICENSE)。正文引用的论文、标准文档与开源工具文档版权归原作者所有。
