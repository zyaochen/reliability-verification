# VER-13｜离散事件仿真｜熔断器半开惊群与 Little 定律自适应并发限制仿真

> 下游服务容灾演练或半数实例故障让可用容量从 500 req/s 腰斩到 250 req/s 时，传统三态熔断器非但保不住残余产能，反而在 16.25 s 到 45.25 s 之间连续跳闸 8 次，把本可承接 250 req/s 的系统硬生生震荡成 48.70 req/s 的间歇黑洞与 420.96 ms 的超高尾延迟。更反直觉的是，即便把朴素全量放闸换成教科书级的 5 请求半开探测，有效吞吐依然只有 40.52 req/s；只有换用基于 Little 定律估算排队深度的 Vegas/AIMD 连续自适应并发限制器，才能把降级期有效吞吐稳稳贴在 240.81 req/s（剩余容量的 96.3%）且把 P99 压在 82.22 ms、超时僵尸请求归零。

## 核心结论

- **二值熔断器在部分降级（Brownout）下陷入周期性震荡**：在 `tools/sim.py adaptive_limit`（`seed=42`）模型中，入口稳态流量 320 req/s 低于健康容量 500 req/s，但当 t=15..45s 下游容量腰斩为 10 槽（250 req/s）时，固定并发 120 叠加 25% 失败率熔断器会陷入 4.0–4.5 s 周期开合死循环，30 秒内连续跳闸 8 次，降级期 Goodput 跌至 48.70 req/s（剩余容量的 19.5%）、P99 飙升至 420.96 ms，并在 t=45 s 恢复后仍被末次跳闸拖黑至 48.25 s。
- **教科书半开探测（Half-Open Probe）同样救不了部分降级**：六组消融证明，关闭熔断器仅留高限 120 时 Goodput 直接归零（0.00 req/s，P99 510.13 ms，6,782 次超时僵尸）；加上 5 请求半开探测后，5 笔探测落在 10 个空闲槽上全在 40 ms 左右成功，熔断器误判恢复并瞬间全量关闸，仍触发 8 次跳闸，Goodput 反降至 40.52 req/s（P99 423.49 ms）。
- **静态并发限额陷入健康期错杀与深度降级失守的两难**：硬编码 `limit = 14` 可将 50% 降级期 Goodput 提到 244.67 req/s（P99 84.42 ms），却在健康期把正常 320 req/s 错杀至 273.38 req/s；折中设为 `limit = 20` 虽能扛住 50% 跌落，一旦遭遇 80% 跌落（4 槽、100 req/s），Goodput 立刻塌方至 14.19 req/s（P99 241.36 ms，2,307 次超时）。
- **Little 定律 Vegas/AIMD 连续控制器全区间紧贴剩余容量**：通过 $`\hat{q} = L \cdot \bigl(1 - \text{minRTT} / \text{RTT}_{p50}\bigr)`$ 在超时前捕捉浅排队，在死区 $`[\alpha=2.5, \beta=5.0]`$ 内把并发自动收紧至均值 12.58（`[11.12, 12.63]`），降级期稳住 240.81 req/s Goodput（96.3% 剩余容量）、82.22 ms P99 与 0 次超时（总弃载 2,807 次）；20 组随机种子（`seeds=42..61`）20/20 全绿，剩余容量 100–500 req/s 扫参全程贴合理论上限 $`\min(C, 320)`$ 且 P99 ≤ 124.84 ms。
- **持续过载下的 `minRTT` 基线漂移必须靠周期重采样或双窗梯度设防**：宽死区 `[6.0, 12.0]` 叠加偏快上移系数 0.05 时，300 秒持续过载会把 `minRTT` 从 30 ms 漂移至 114.51 ms、并发限额推高到 38.17；生产落地必须配合 Envoy 周期重采样窗或 Netflix Gradient2，并与端点舱壁隔离、CoDel/LIFO 弃载、重试预算正交组合。

### 本章验证档案卡

| 维度 | 实跑与验证明细 |
|---|---|
| 验证轴与方法 | 离散事件仿真（DES，纯 Python 标准库优先队列内核 `DESEngine`，确定性 PRNG） |
| 可执行载体与命令 | `python3 tools/sim.py adaptive_limit --json` / `--export-plot figures/13-circuit-breaker-adaptive-limit/03.json` |
| 核心模型参数 | 入口到达 320 req/s（泊松），单请求耗时 `30 ms + Exp(10 ms)`（均值 40 ms），超时 180 ms；健康期 20 槽（500 req/s），t=15..45s 容量腰斩至 10 槽（250 req/s） |
| Buggy 基线指标（`seed=42`） | 固定并发 120 + 朴素半开熔断（500 ms 窗、错误率 >25% 熔断 3.0 s）：降级期 Goodput = 48.70 req/s，P99 = 420.96 ms，跳闸 8 次，超时僵尸 1,104 次，总弃载 7,690 次 |
| Fixed 治理指标（`seed=42`） | Vegas/AIMD 自适应并发限制（250 ms 周期、`α=2.5`、`β=5.0`、`+1.5 / ×0.88`）：降级期 Goodput = 240.81 req/s（96.3% 剩余容量），P99 = 82.22 ms，超时 0 次，总弃载 2,807 次 |
| 多随机种子稳定性 | `seeds=42..61` 共 20 组独立种子 20/20 通过断言；Fixed 降级期 Goodput 235.56–241.93 req/s（均值 240.39），P99 79.18–85.29 ms（均值 82.96） |
| 关键解析关系 | Little 定律排队估测 $`\hat{q} = L \cdot (1 - \text{minRTT} / \text{RTT}_{p50})`$；临界容量相变点 $`C_{\text{crit}} = \lambda = 320\text{ req/s}`$ |
| 模型抽象边界 | 单一均匀接口耗时分布、单集中式并发计数器、无客户端重试叠加、FIFO 队列未建模 CoDel/LIFO 优先级弃载（见第 4 章） |

---

## 第 1 章 · 问题背景与传统测试的盲区

过去十余年里，微服务架构评审清单上最常被勾选的一条高可用防线，就是「给下游调用加上熔断器（Circuit Breaker）」。从早期 Michael Nygard 提出的经典模式、Martin Fowler 的三态状态机总结[[1]](https://martinfowler.com/bliki/CircuitBreaker.html)，到 Hystrix、Resilience4j[[2]](https://resilience4j.readme.io/docs/circuitbreaker) 以及服务网格 Envoy 的上游熔断与异常摘除[[3]](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/circuit_breaking)，工程师早已习惯把熔断器视为防雪崩的万能安全阀：正常时处于闭合态（CLOSED）全量放行；一旦滑动窗口内的失败率或超时率越过阈值（例如 25% 或 50%），立刻跳闸进入断开态（OPEN）快速失败，给下游留出几秒到几十秒的喘息冷却期；冷却到期后切入半开态（HALF_OPEN）放行探活流量，成功则闭合恢复，失败则再次断开。

这套设计对「彻底断联（Blackout）」类的故障非常有效——当下游数据库彻底宕机、网络分区让 100% 请求卡死到超时才返回时，熔断器能够迅速切断上游线程池的无谓阻塞，避免调用方资源被拖垮[[4]](https://sre.google/sre-book/addressing-cascading-failures/)。然而，真实生产环境里发生频率更高、持续时间更长、也最折磨值班团队的故障，往往属于「部分降级（Brownout）」：一次机房局部供电波动让下游集群损失了一半可用区实例，或者后台大索引重建与垃圾回收拖慢了存储节点，导致集群的总处理能力从 500 req/s 腰斩到 250 req/s，而入口业务流量依然维持在 320 req/s。

在这类 Brownout 工况下，下游并没有彻底死亡——它依然能够以健康延迟稳定消化 250 req/s 的合法业务请求，只是承接不了全部 320 req/s。理想中的过载保护机制应当精准放行约 240–250 req/s 的有效流量并优雅丢弃超出容量的那 70–80 req/s（约 22% 流量），从而保住近八成核心业务在线可用[[5]](https://sre.google/sre-book/handling-overload/)。可一旦线上挂着的是高静态并发上限加传统熔断器，系统表现出的行为却与直觉背道而驰。

### 1.1 为什么静态并发上限与三态熔断器会在部分降级时集体翻车

先看最基础的排队算术。假设下游单请求平均处理时间为 $`E[S] = 40\text{ ms}`$（30 ms 固定底噪加上均值 10 ms 的指数随机尾部），每个工作槽每秒可处理 $`1 / 0.040 = 25\text{ req/s}`$。健康状态下共有 20 个并发工作槽，理论容量为：

$$C_{\text{healthy}} = 20 \times 25 = 500\text{ req/s}$$

入口流量 $`\lambda = 320\text{ req/s}`$ 仅占健康容量的 64%。根据 Little 定律，健康稳态下正在执行中的平均并发请求数为：

$$L_{\text{healthy}} = \lambda \cdot E[S] = 320 \times 0.040 = 12.8$$

为了应付日常流量尖峰与突发排队，架构师通常会在网关或客户端 SDK 上给这条上游链路配置一个看似宽裕的静态并发上限，比如 `max_concurrency = 120`（大约是健康均值的 9 倍），再配上一个 180 ms 的 RPC 超时阈值（约为健康 P99 78 ms 的 2.3 倍）以及「500 ms 统计窗内失败率超过 25% 即熔断 3.0 s」的熔断规则。

当 t=15.0 s 下游可用工作槽减半到 10 个时，真实可用容量跌为：

$$C_{\text{degraded}} = 10 \times 25 = 250\text{ req/s} < 320\text{ req/s}$$

到达率超出剩余容量 70 req/s。在没有熔断器、只靠 120 静态并发限流的情况下，短短不到 2 秒，下游内部等待队列就会被灌满至 110 条（10 条在执行 + 110 条在排队 = 120 并发上限）。此时任何一笔刚获准进入队列的请求，其预期端到端往返耗时（排队加执行）高达：

$$E[\text{RTT}_{\text{full}}] = \frac{110}{250\text{ req/s}} + 0.040\text{ s} = 440\text{ ms} + 40\text{ ms} = 480\text{ ms} \gg 180\text{ ms}$$

也就是说，每一笔排进队列的请求在轮到工作槽执行之前，客户端 180 ms 超时定时器早已响起；下游 10 个完好无损的工作槽拼尽全力每秒处理 250 笔请求，换来的却是 100% 已被上游丢弃的超时僵尸响应，有效吞吐（Goodput）彻底归零。这就是过载控制中最经典的「有效吞吐塌方（Goodput Collapse）」现象[[6]](https://aws.amazon.com/builders-library/using-load-shedding-to-avoid-overload/)。

![下游容量腰斩后，半开惊群如何制造 4 秒周期的震荡黑洞](assets/13-circuit-breaker-adaptive-limit/fig-01.svg)

加上熔断器之后，情况并没有变好，只是从「连续归零」变成了「锯齿状间歇黑洞」（图 1）。在 `tools/sim.py adaptive_limit` 的真实仿真轨迹中，这一震荡完整链路可以精确追踪到每一毫秒：

1. **队列膨胀触发首次跳闸（`t=15.00 s → 16.25 s`）**：容量腰斩后，队列在 1 秒多一点的时间内越过超时临界深度 $`Q_{\text{crit}} = (0.180 - 0.040) \times 250 = 35`$ 条。到 t=16.25 s 评估窗口结算时，超时失败率突破 25%，熔断器果断跳闸进入 `OPEN` 态。
2. **冷却期 3 秒彻底空转（`t=16.25 s → 19.25 s`）**：在这 3.0 秒内，入口全部 320 req/s 被直接拒绝。下游的 10 个健康工作槽在最初 0.4 秒内排空残留僵尸队列后，剩下的 2.6 秒完全闲置空转，白白浪费了约 650 笔本可正常完成的业务请求。
3. **半开惊群重演雪崩（`t=19.25 s → 20.25 s`）**：3.0 秒冷却期一到，朴素熔断器直接重新放闸，将 320 req/s 的全量洪流与高达 120 的并发闸门瞬间打开。最初约 0.5–0.7 秒内，因为队列从 0 起步尚未堆积到 35 条，确实有一小批请求抢在 180 ms 之前侥幸成功（这就是 `fixed_cb` 之所以还有 48.70 req/s 残余吞吐的全部来源）；但不到 1.0 秒，净流入速率 +70 req/s 叠加瞬时泊松突发再度把队列冲到 105 条、P99 飙到 420.96 ms，于是在 t=20.25 s 触发新一轮跳闸。
4. **周期性极限环一直拖累到故障恢复之后**：从 t=16.25 s 到 t=45.25 s，这台熔断器精确重复了 8 轮开合震荡；即便 t=45.00 s 下游已经恢复全部 20 个工作槽（500 req/s），t=45.25 s 结算窗口里积压的最后一批超时样本仍然触发了第 8 次跳闸，把本已完全健康的服务又强行拖黑了整整 3 秒（直到 t=48.25 s）。

### 1.2 为什么单元测试与「加几个半开探测请求」都踩空了

当评审会上有人质疑朴素半开会引发惊群时，最常见的回应是把 Resilience4j 的 `permittedNumberOfCallsInHalfOpenState` 设为 5 或 10，先放几笔探测试试水。但单元测试只验证下游 100% 报错回退 `OPEN` 或 100% 正常切回 `CLOSED`，从不模拟「5 并发下完全健康、320 req/s 下超时崩盘」的中间态。

Marc Brooker 指出，二值开关式熔断器本质是增益无穷大的继电器控制器，只有 0% 和 100% 两档[[7]](https://brooker.co.za/blog/2022/02/28/retries.html)。部分降级时，`OPEN` 态排空队列后转入 `HALF_OPEN` 放行 5 笔探测面对 10 个空闲工作槽，全部在 40 ms 左右成功返回，熔断器立刻误判痊愈并全量放行 320 req/s，不到 1 秒再度跳闸。第 3 章消融实验实证：加上 5 请求半开探测后，降级期 Goodput 反降至 40.52 req/s，跳闸仍为 8 次。

同样失效的还有静态 QPS 或静态并发限流。正如 Google SRE Book 第 21 章与 Netflix Concurrency Limits 强调的[[5]](https://sre.google/sre-book/handling-overload/)[[8]](https://github.com/Netflix/concurrency-limits)，后端真实产能会随发版 SQL、缓存命中率、CPU 降频或可用区缩水而实时漂移：静态上限配高了降级期队列溢出归零，配低了日常高峰期错杀正常流量。要想在不预知剩余容量的前提下精准贴合黄金工作点，必须引入基于排队论的连续负反馈控制。

---

## 第 2 章 · 数学建模与离散事件仿真架构

在计算机网络领域，工程师早在三十多年前就解决过与微服务部分降级完全同构的问题：发送端并不知道整条互联网路径上最窄的瓶颈链路带宽是多少，也不知道下一秒有没有别的流抢占了一半带宽；如果发送端只按固定高窗口发包，路由器缓冲区就会被塞满引发严重的缓冲膨胀（Bufferbloat）与超时重传；如果发送端一旦丢包就彻底停发三秒再全速重启，链路利用率就会惨不忍睹。

1994 年 Brakmo、O'Malley 与 Peterson 在 ACM SIGCOMM 上发表了经典的 TCP Vegas 论文[[9]](https://www.cs.princeton.edu/courses/archive/fall06/cos561/papers/vegas.pdf)，证明发送端根本无需等到丢包或超时发生，只需观测当前往返时延（RTT）相对无排队基准时延（`BaseRTT` / `minRTT`）的膨胀比例，就能通过 Little 定律直接反推出瓶颈路由器里的排队包数，并用平滑的加性增/乘性减（AIMD）[[10]](https://datatracker.ietf.org/doc/html/rfc5681)把在途窗口稳稳锁在浅队列工作点上。二十四年后，Netflix 团队将这一思想系统性地移植到了应用层 RPC 与微服务并发治理中，开源了 `concurrency-limits` 框架[[8]](https://github.com/Netflix/concurrency-limits)[[11]](https://github.com/Netflix/concurrency-limits/blob/main/concurrency-limits-core/src/main/java/com/netflix/concurrency/limits/limit/VegasLimit.java)，随后 Envoy Proxy 也将其演进为内置的 Adaptive Concurrency 过滤器[[12]](https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_filters/adaptive_concurrency_filter)。

### 2.1 从 Little 定律推导无创排队深度估测

把下游服务抽象为一个包含「等待队列 + 工作执行池」的黑盒系统，记任意时刻获准进入该黑盒的在途并发请求数（In-Flight Concurrency）为 $`L`$，系统当前实际吞吐率为 $`\lambda_{\text{out}}`$，请求从准入到返回完成的端到端耗时为 $`\text{RTT}`$。由排队论中最具普适性、且不依赖任何到达分布或服务分布假设的 Little 定律，在局部准稳态窗口内恒有：

$$L = \lambda_{\text{out}} \cdot \text{RTT}$$

把端到端耗时拆解为「无排队固有处理时间 $`\text{RTT}_{\min}`$」与「排队等待时间 $`W_q`$」两部分，即 $`\text{RTT} = \text{RTT}_{\min} + W_q`$。相应地，在途并发总数 $`L`$ 也精确分解为「正在工作槽里做有效计算的并发数 $`L_{\text{exec}}`$」与「停在队列里等待的积压数 $`q`$」：

$$L = L_{\text{exec}} + q = \lambda_{\text{out}} \cdot \text{RTT}_{\min} + \lambda_{\text{out}} \cdot W_q$$

将上式与 $`\lambda_{\text{out}} = L / \text{RTT}`$ 联立消去未知的实时吞吐 $`\lambda_{\text{out}}`$，立刻得到无需侵入下游内部监控、仅靠调用方或入口代理观测 RTT 就能算出的排队深度估测公式：

$$\hat{q} = L - \lambda_{\text{out}} \cdot \text{RTT}_{\min} = L \cdot \left(1 - \frac{\text{RTT}_{\min}}{\text{RTT}}\right)$$

这正是 TCP Vegas 拥塞控制与 Netflix `VegasLimit` 的核心数学心脏[[9]](https://www.cs.princeton.edu/courses/archive/fall06/cos561/papers/vegas.pdf)[[11]](https://github.com/Netflix/concurrency-limits/blob/main/concurrency-limits-core/src/main/java/com/netflix/concurrency/limits/limit/VegasLimit.java)。它的工程威力体现在三个维度：

- **领先超时一整个数量级的早期预警**：在我们的仿真模型中，固有服务底噪约为 30–40 ms，而 RPC 超时线设在 180 ms。当下游队列刚刚堆积起 4 到 5 条请求（在 250 req/s 下仅增加 16–20 ms 排队时延，总 RTT 才到 55–60 ms）时，熔断器的超时计数还是 0、错误率还是 0%，完全失明；而 Vegas 控制器已经从 $`\text{RTT}_{\min} / \text{RTT} \approx 30 / 55 \approx 0.55`$ 精准嗅到了队列膨胀，立刻乘性收缩并发上限，把过载扼杀在排队萌芽期。
- **天然对底层容量变化自适配**：控制器方程里根本没有出现工作槽数量 $`c`$、CPU 核数或人工填写的 QPS 上限。无论下游工作槽是 20 个、10 个还是只剩 4 个，只要到达率超过当前有效产能，排队 $`\hat{q}`$ 必然上升并把并发限额 $`L`$ 自动压缩到「恰能喂饱当前剩余工作槽 + 极浅缓冲队列」的位置；一旦下游扩容或故障恢复，排队排空、$`\hat{q}`$ 跌破下界，控制器又会自动加性探测爬升，把释放出来的产能全部吃回。
- **把高延迟的排队代价转化为低延迟的入口快拒**：当在途请求达到当前并发限额 $`\text{round}(L)`$ 时，后续到达的超额请求在入口 0 ms 即刻弃载（Fast Shed），既不占用下游线程与内存，也不拉长已准入请求的排队时间，使系统在持续过载下依然保持极低的尾延迟与接近 100% 的残余容量利用率[[6]](https://aws.amazon.com/builders-library/using-load-shedding-to-avoid-overload/)。

### 2.2 `tools/sim.py adaptive_limit` 的离散事件动力学建模

本仓库的 `tools/sim.py` 在 `_run_limiter_variant` 函数中用纯 Python 标准库构建了确定性的离散事件仿真器，把「固定高并发 + 朴素半开熔断（`fixed_cb`）」与「Little 定律 Vegas/AIMD 自适应并发限制（`vegas`）」放在完全相同的随机种子、泊松到达流与双阶段服务时间分布下同台竞技。

先看仿真环境与下游工作负载的物理设定：

- **到达过程与时间窗**：总仿真时长 `horizon = 65.0 s`，新鲜请求按恒定泊松率 `arrival_rate = 320.0 req/s` 到达（平均间隔 3.125 ms）。全过程划分三段：t=0..15 s 健康预热期、t=15..45 s 下游容量腰斩期、t=45..65 s 容量恢复期。为剔除 t=15 s 切换瞬态，核心降级期统计窗固定为 t=18..45 s（共 27 秒整秒分桶）。
- **下游工作池与容量阶跃**：函数 `cur_workers()` 在 `15.0 <= t < 45.0` 时返回 10 个并发工作槽，其余时段返回 20 个工作槽。每笔请求的纯服务时间采用平移指数分布 `st = 0.030 + eng.exp(1.0 / 0.010)`，即 30 ms 刚性底噪加上均值 10 ms 的指数随机尾部，总体均值 `E[S] = 40 ms`，无排队 P99 约为 $`30 + 10 \ln 100 \approx 76.05\text{ ms}`$。因此健康容量精确为 `20 / 0.040 = 500 req/s`，降级容量精确为 `10 / 0.040 = 250 req/s`。
- **超时与有效吞吐口径**：客户端超时阈值 `timeout_s = 0.180 s`（180 ms）。请求进入工作池并在 `finish()` 回调结算真实往返耗时 `rtt = eng.now - arr_t`：只有 `rtt <= 0.180 s` 的完成请求计入 `bin_goodput`（有效吞吐）与 `cb_win_ok`；一旦 `rtt > 0.180 s`，尽管工作槽仍完整消耗了算力（真实还原服务端未取消超时僵尸工作的物理代价），它只计入 `cb_win_fail` 而不贡献任何 Goodput。

![二值熔断器的开关震荡环 vs Little 定律 Vegas/AIMD 连续负反馈环](assets/13-circuit-breaker-adaptive-limit/fig-02.svg)

图 2 并排展示了两种控制回路在 `on_control_tick()` 中的精确状态机差异。直接摘录 `tools/sim.py` 中控制器核心代码以便逐行对照其数学语义：

```python
if mode == "fixed_cb":
    total = cb_win_ok + cb_win_fail
    if cb_state == "CLOSED" and total >= 20 and (cb_win_fail / total) > 0.25:
        cb_state = "OPEN"
        cb_open_until = eng.now + 3.0
    elif cb_state == "OPEN" and eng.now >= cb_open_until:
        # Naive half-open immediately re-admits full traffic
        cb_state = "CLOSED"
    cb_win_ok = 0
    cb_win_fail = 0
    eng.schedule_in(0.5, on_control_tick)
else:
    if recent_rtts:
        p50 = percentile(recent_rtts, 50.0)
        sample_min = percentile(recent_rtts, 5.0)
        if sample_min < min_rtt_s:
            min_rtt_s = sample_min
        else:
            min_rtt_s = min_rtt_s * 0.99 + sample_min * 0.01
        # Little's Law queue estimate
        est_q = vegas_limit * max(0.0, 1.0 - min_rtt_s / max(min_rtt_s, p50))
        if est_q < 2.5:
            vegas_limit = min(60.0, vegas_limit + 1.5)
        elif est_q > 5.0:
            vegas_limit = max(8.0, vegas_limit * 0.88)
        recent_rtts.clear()
    eng.schedule_in(0.25, on_control_tick)
```

这段 30 行的控制循环把两派架构思想的优劣暴露得一清二楚：

1. **控制周期与传感信号延迟**：`fixed_cb` 每 500 ms 结算一次错误率，且必须等到至少 20 笔请求完成、其中超过 25% 越过 180 ms 超时红线才动手跳闸；换言之，它在系统已经严重过载、队列早已溢出之后才迟钝响应。`vegas` 每 250 ms（约 6 个平均 RTT，采样约 60–80 笔完成样本）评估一次中位数延迟 `p50`，用延迟梯度替代错误率作为前置传感器，感知延迟比超时错误早了整整一个量级。
2. **基线估测 `min_rtt_s` 的抗噪设计**：真实网络里单次极小样本可能受局部缓存命中或时钟抖动污染，因此仿真器取当前窗口的 5 分位 `sample_min = percentile(recent_rtts, 5.0)` 而非单点最小值。当观测到更低的无排队延迟时，立刻向下拉低锚点（`min_rtt_s = sample_min`）；当样本高于当前锚点时，只以极缓慢的非对称指数滑动平均（`0.99 / 0.01`）向上微调，既避免偶然低噪点永久锁死基线，又在常规窗口内保持 `min_rtt_s` 贴近 30.2–30.9 ms 的物理底噪。不过我们将在第 3.5 节实测展示，这套非对称 EWMA 在长时间深排队下会暴露出著名的 `minRTT` 基线漂移风险。
3. **死区（Deadband）与非对称 AIMD 律**：控制器引入了双阈值排队目标带 $`[\alpha, \beta] = [2.5, 5.0]`$：
   - 当 $`\hat{q} < 2.5`$ 时，认为排队过浅、工作池可能吃不饱，执行温和的加性增加 $`L \leftarrow \min(60.0, L + 1.5)`$，每 250 ms 向上试探 1.5 个并发槽（每秒至多加 6 槽）。
   - 当 $`2.5 \le \hat{q} \le 5.0`$ 时，落入死区稳态，并发上限 $`L`$ 纹丝不动，既允许下游保留 2–5 条极浅的排队缓冲来吸收泊松到达的微观随机空洞（避免工作槽空闲造成吞吐损失），又把额外排队时延严格压在 $`5 / 250 = 20\text{ ms}`$ 以内。
   - 当 $`\hat{q} > 5.0`$ 时，判定队列正在形成持续积压，执行果断的乘性缩减 $`L \leftarrow \max(8.0, 0.88 \cdot L)`$。从健康期均值 `L ≈ 19.1` 跌落到降级期稳态 `L ≈ 12.6` 只需约 3–4 个 250 ms 周期（不到 1 秒）即可指数收敛，且下限钳位 8.0 保证系统绝不会彻底饿死。

### 2.3 仿真方程与工业界主流实现的映射（Netflix / Envoy / CoDel）

这套离散事件模型并非纸上推演，它的每一项组件都可以与工业界广泛部署的生产系统逐一对齐：

- **Netflix `VegasLimit` 与 `Gradient2Limit`**：Netflix 开源的 `VegasLimit.java`[[11]](https://github.com/Netflix/concurrency-limits/blob/main/concurrency-limits-core/src/main/java/com/netflix/concurrency/limits/limit/VegasLimit.java)使用相同公式估算排队深度，但在高并发节点（$`L`$ 上百甚至上千）下把阈值 $`\alpha, \beta`$ 随 $`\log_{10}(L)`$ 缩放，并加入紧急退避阈值 $`\gamma`$。为克服单一 `minRTT` 在持续过载下的陈旧漂移，Netflix 推出 `Gradient2Limit.java`[[13]](https://github.com/Netflix/concurrency-limits/blob/main/concurrency-limits-core/src/main/java/com/netflix/concurrency/limits/limit/Gradient2Limit.java)，用长短双窗口 RTT 比值 $`g = \text{clamp}(\text{RTT}_{\text{long}} / \text{RTT}_{\text{short}}, 0.5, 1.0)`$ 按 $`L_{t+1} = L_t \cdot g + \sqrt{L_t}`$ 迭代。
- **Envoy Proxy Adaptive Concurrency Filter**：Envoy v3 API[[12]](https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_filters/adaptive_concurrency_filter)[[14]](https://www.envoyproxy.io/docs/envoy/latest/api-v3/extensions/filters/http/adaptive_concurrency/v3/adaptive_concurrency.proto)将梯度控制器内置到 L7 代理数据面：按 `concurrency_update_interval`（默认 0.1 s）与 `sample_aggregate_percentile`（默认 `p50`）计算 $`\text{gradient} = \text{minRTT} / \text{sampleRTT}`$ 并叠加 `headroom` 余量；同时通过 `min_rtt_calc_params` 定期短暂压低并发重测物理底噪，类似 TCP BBR 的 `ProbeRTT`[[15]](https://datatracker.ietf.org/doc/html/draft-cardwell-iccrg-bbr-congestion-control)，从根子上切断 `minRTT` 上漂。
- **CoDel（Controlled Delay）与微秒级 RPC 过载控制**：Vegas/Gradient 管的是入口准入并发数 $`L`$，而 CoDel（RFC 8289）[[16]](https://datatracker.ietf.org/doc/html/rfc8289)与 OSDI 2020 的 Breakwater[[17]](https://www.usenix.org/system/files/osdi20-cho.pdf)管的是已入队请求的驻留时间（Sojourn Time）。当队列最小驻留时间连续超过 `interval` 仍高于 `target`，CoDel 按 $`1/\sqrt{n}`$ 加速弃载。两者完全正交：Vegas 控住门外总并发，CoDel/LIFO 清理门内微突发陈旧积压。

---

## 第 3 章 · 机器实跑证据：震荡动力学、消融对照与相变扫参

下面直接运行本仓库的可复现仿真命令，把上述机理全部落到精确的机器实跑数字上。无需任何第三方依赖，在仓库根目录执行以下命令即可复现本章所有基线指标并重新导出第 3 张手绘相变曲线图：

```bash
python3 tools/sim.py adaptive_limit --json
python3 tools/sim.py adaptive_limit --export-plot figures/13-circuit-breaker-adaptive-limit/03.json
```

### 3.1 `seed=42` 基线实跑解剖：48.70 vs 240.81 req/s

在确定性种子 `seed=42` 下，`tools/sim.py adaptive_limit --json` 全部通过三项断言（`vegas_goodput_gt_fixed_cb`、`vegas_p99_lt_half_fixed_cb`、`vegas_near_remaining_capacity`），输出的核心指标如下表所示：

| 观测阶段与核心指标 | 固定并发 120 + 朴素半开熔断（`fixed_cb`） | Vegas / AIMD 自适应限制（`vegas`） | 相对差异与物理含义 |
|---|---|---|---|
| 健康期 Goodput（t=2..15 s） | 321.00 req/s | 312.54 req/s | Vegas 存在极少量突发微弃载（约 2.6%） |
| 健康期 P99 延迟（t=2..15 s） | 78.84 ms | 76.44 ms | 两者均贴近无排队固有 P99（~76 ms） |
| 降级期 Goodput（t=18..45 s） | 48.70 req/s（剩余容量的 19.5%） | 240.81 req/s（剩余容量的 96.3%） | Vegas 有效吞吐达固定熔断器的 4.94 倍 |
| 降级期 P99 延迟（t=18..45 s） | 420.96 ms（超 180 ms 线 2.34x） | 82.22 ms（仅比健康期高 5.78 ms） | Vegas 尾延迟降低 80.5% |
| 降级期有效完成 / 超时僵尸 | 1,315 成功 / 1,104 超时 | 6,502 成功 / 0 超时 | Vegas 彻底消除超时算力空转 |
| 降级期弃载 / 全周期总弃载 | 6,074 次 / 7,690 次 | 2,203 次 / 2,807 次 | Vegas 总弃载量反而少 63.5% |
| 降级期最大等待队列深度 | 105 条 | 9 条 | 队列积压压低一个数量级 |
| 熔断跳闸次数与恢复拖尾 | 8 次跳闸（末次 `45.25→48.25 s`） | 0 次跳闸（t=46 s 起秒级爬升） | Vegas 故障消除后无黑洞拖尾 |
| 恢复后期 Goodput / P99（t=50..65 s） | 315.80 req/s / 76.11 ms | 312.80 req/s / 77.11 ms | 两者在 t=50 s 后均平稳恢复 |

![下游容量腰斩 50%：半开惊群熔断 vs Vegas/AIMD 自适应并发限制](assets/13-circuit-breaker-adaptive-limit/fig-03.svg)

对照图 3 的逐秒 Goodput 曲线，可以读出三处靠均值分析永远猜不到的瞬态细节：

1. **红色锯齿的精确时间指纹**：`fixed_cb` 的 8 次跳闸精确落在 `t = 16.25, 20.25, 24.75, 29.25, 33.25, 37.25, 41.25, 45.25 s`，对应的 8 次到期全量放闸精确落在 `t = 19.25, 23.25, 27.75, 32.25, 36.25, 40.25, 44.25, 48.25 s`。在图 3 上，这表现为一系列每隔 4.0–4.5 s 冲上 180 req/s 随后瞬间砸回 0.0 req/s 并平躺 3 秒的尖刺——例如 `t=17, 18, 19 s` 连续三秒吞吐为 0.0 req/s，t=20 s 放闸脉冲冲到 186.0 req/s，t=21 s 迅速跌至 19.0 req/s，紧接着 `t=22, 23 s` 再度归零。
2. **绿色平台的微调收敛机制**：在 t=15 s 下游工作槽腰斩后，Vegas 的并发上限 `vegas_limit` 在不到 1 秒内就从健康期均值 19.11 乘性缩减并稳定停驻在降级期均值 12.58（整个 t=18..45 s 区间仅在 `[11.12, 12.63]` 窄带内轻微呼吸），对应的估测排队深度 `est_q` 均值为 3.67（区间 `[2.29, 5.15]`），恰恰落在 `[2.5, 5.0]` 死区正中央。为什么 `L ≈ 12.6` 是如此精准的物理工作点？套用 Little 定律即可验算：10 个工作槽吃满 250 req/s 需要 10 个在执行并发，再加上死区平均 2.6 条浅队列缓冲，合起来恰好是 12.6 并发，对应的期望端到端延迟仅为 `40 ms + 2.6 / 250 = 50.4 ms`，P99 自然稳稳贴在 82.22 ms（仅比 76.44 ms 的无排队底噪高出 5.78 ms）。
3. **故障恢复瞬间的截然不同走势**：在 t=45.0 s 下游恢复 20 槽后，`vegas` 在 `t=46, 47, 48 s` 三秒内就把 Goodput 从 `245 → 273 → 290 → 314 req/s` 平滑拉回满载，`vegas_limit` 自动加性回升到 18.80；而 `fixed_cb` 因为 t=45.25 s 的最后一次窗口统计仍包含了 t=44.75..45.0 s 的超时尾部，强行再断流 3 秒，导致 `t=47, 48 s` 两整秒 Goodput 继续为 0.0 req/s，直到 t=49 s 才迟迟重启。

### 3.2 20 组随机种子稳定性检验（`seeds=42..61`）

离散事件仿真不能只拿单一随机种子的「幸运轨迹」说话。我们将 `seed` 从 42 连续扫至 61（共 20 组独立随机流），汇总断言通过率与关键指标波动区间：

| 策略 | 断言通过率 | 降级期 Goodput 区间（均值） | 降级期 P99 区间（均值） | 全周期弃载区间（均值） |
|---|---|---|---|---|
| `fixed_cb`（Buggy） | 0/20（对比组） | 34.15–49.48 req/s（43.41） | 330.48–463.37 ms（390.14） | — |
| `vegas`（Fixed） | 20/20（100%） | 235.56–241.93 req/s（240.39） | 79.18–85.29 ms（82.96） | 2,476–3,006（2,721.3） |

数据清晰表明，`seed=42` 上 `fixed_cb` 的 48.70 req/s 甚至是 20 组种子里偏乐观的表现（20 种子均值只有 43.41 req/s，最差跌至 34.15 req/s）；而 `vegas` 表现出极强的统计鲁棒性，全部 20 组种子的 Goodput 极差不超过 6.4 req/s（变异系数不到 1%），P99 始终紧锁在 79.18–85.29 ms 窄带之内。

### 3.3 六组消融实验：剥离熔断、半开探测与静态并发限额的真实贡献

为了回答工程评审中最常被追问的四个反事实问题——「不加熔断器只靠高并发上限会怎样？」「把朴素放闸改成 5 请求半开探测能不能治本？」「直接把静态并发限额调低行不行？」——我们在同一 `DESEngine(42)` 与同一故障时间窗下展开六组对照消融实验（图 4）。

![六组消融实跑对照：为何静态并发限额与 5 请求半开探测都救不了部分降级](assets/13-circuit-breaker-adaptive-limit/fig-04.svg)

图 4 里的四条反直觉定量结论值得每一位系统设计师铭记：

- **消融组 A（静态高限 120、关闭熔断器）**：没有熔断器定期清队，队列在 t=16 s 后永久卡死在 110 条，每笔完成请求的平均延迟高达 480 ms（P99 510.13 ms），全降级窗产出 6,782 次超时僵尸完成、0 次有效成功（Goodput = 0.00 req/s）。由此可见，哪怕是满身缺陷的朴素熔断器，至少靠定期 3 s 排空队列抢回了一丁点瞬态成功（48.70 req/s），但代价是极其剧烈的锯齿震荡与超过 80% 的残余产能浪费。
- **消融组 B（静态高限 120 + 教科书 5 请求 `HALF_OPEN` 探测）**：当 3.0 s 冷却结束进入 `HALF_OPEN` 态，熔断器严格只放行 5 笔探测请求，其余到达全部拒绝；只有 5 笔探测全部在 180 ms 内成功返回才允许转入 `CLOSED`，否则立刻重回 `OPEN`。实跑结果却令人警醒：降级期跳闸次数仍然是 8 次，Goodput 从 48.70 反而降到 40.52 req/s（因为 5 笔探测消耗了大约 50–80 ms 才重新打开闸门），P99 依然高达 423.49 ms，超时僵尸反而升至 1,223 次。根本原因很简单：5 笔请求面对 10 个空闲槽位永远 100% 秒过，半开探测检验的是「连通性与单请求存活」，根本测不出「集群能否扛住 320 req/s 的全量洪峰」。
- **消融组 C（静态低限 14、无熔断器）**：既然知道 10 个工作槽最优并发在 12–14 之间，把它硬编码成 `limit = 14` 确实能在降级期跑出惊艳的 244.67 req/s 与 84.42 ms P99、0 次超时；但回头看健康期（t=2..15 s），当下游明明拥有 500 req/s 充裕产能时，`limit = 14` 的天花板硬生生把正常的 320 req/s 业务流量压低到 273.38 req/s，在风平浪静的日常里白白拒绝了近 15% 的合法用户请求。
- **消融组 D（静态中限 20、无熔断器）**：如果事后诸葛亮般精准挑出 `limit = 20`，在 50% 降级场景下确实可以两头兼顾（健康期 312.77 req/s，降级期 248.89 req/s，P99 109.66 ms）。然而一旦把下游故障深度从 50% 加重到 80%（仅剩 4 个工作槽、100 req/s 容量），我们单独复跑验证：`limit = 20` 瞬间失效，等待队列卡满 16 条（排队 `160 ms + 40 ms = 200 ms > 180 ms`），Goodput 暴跌至 14.19 req/s、P99 飙升至 241.36 ms、2,307 次超时；而同一工况下 `vegas` 依然稳稳交出 100.44 req/s 与 124.84 ms P99。静态限额永远是在「为某一个特定故障深度特调」，一旦真实故障幅度偏离预设值，保护机制即刻失守。

### 3.4 剩余容量扫参（100–500 req/s）：`C = λ` 处的悬崖相变

为了完整刻画两种策略在整个容量空间里的表现，我们保持入口到达率 320 req/s 与 `seed=42` 不变，将降级期下游工作槽 `degraded_workers` 从 4 逐步扫至 20（步长 2，对应剩余容量 `100, 150, 200, 250, 300, 350, 400, 450, 500 req/s`，即容量跌落 80% 到 0%），绘制出本章第二张实跑 `series_plot` 相变曲线（图 5）。

![剩余容量扫参（100–500 req/s）：半开熔断越过 320 req/s 悬崖骤跌，Vegas 紧贴容量上限](assets/13-circuit-breaker-adaptive-limit/fig-05.svg)

逐点核对扫参实跑表，可以看到极其锋利的临界相变边界：

| 降级期槽数（剩余容量） | 容量跌落幅度 | `fixed_cb` Goodput / P99 / 跳闸数 | `vegas` Goodput / P99 / 降级弃载 | Vegas 剩余产能保留率 |
|---|---|---|---|---|
| 4 槽（100 req/s） | -80% | 6.70 req/s / 1192.48 ms / 9 次 | 100.44 req/s / 124.84 ms / 5,828 | 100.4%（受随机采样起伏略超均值） |
| 6 槽（150 req/s） | -70% | 13.30 req/s / 809.17 ms / 9 次 | 150.00 req/s / 91.68 ms / 4,559 | 100.0% |
| 8 槽（200 req/s） | -60% | 21.93 req/s / 607.28 ms / 8 次 | 197.93 req/s / 86.98 ms / 3,326 | 99.0% |
| 10 槽（250 req/s） | -50%（基准） | 48.70 req/s / 420.96 ms / 8 次 | 240.81 req/s / 82.22 ms / 2,203 | 96.3% |
| 12 槽（300 req/s） | -40% | 116.11 req/s / 246.68 ms / 6 次 | 275.59 req/s / 78.92 ms / 1,185 | 91.9% |
| 14 槽（350 req/s） | -30%（欠载） | 322.15 req/s / 120.70 ms / 0 次 | 293.78 req/s / 76.52 ms / 635 | 相对入口 91.8% |
| 16 槽（400 req/s） | -20%（欠载） | 321.67 req/s / 78.13 ms / 0 次 | 311.44 req/s / 76.52 ms / 276 | 相对入口 97.3% |
| 18 槽（450 req/s） | -10%（欠载） | 321.00 req/s / 75.37 ms / 0 次 | 316.78 req/s / 76.48 ms / 184 | 相对入口 99.0% |
| 20 槽（500 req/s） | 0%（全健康） | 321.63 req/s / 74.79 ms / 0 次 | 307.37 req/s / 74.39 ms / 176 | 相对入口 96.1% |

图 5 与上表同时揭示了正反两面极具价值的工程真相：

- **过载区（$`C < \lambda = 320\text{ req/s}`$）的悬崖对比**：只要剩余容量比到达率哪怕只低 20 req/s（`C = 300 req/s`），`fixed_cb` 的有效吞吐就断崖式腰斩至 116.11 req/s（跳闸 6 次）；跌到 100 req/s 时，`fixed_cb` 几乎彻底瘫痪（6.70 req/s，P99 高达 1,192.48 ms），而 `vegas` 依然稳稳交出 100.44 req/s 满额有效吞吐且 P99 控在 124.84 ms。值得留意的是，`w=4` 时 `vegas` 的 P99 升至 124.84 ms 而非 82 ms，恰好印证了代码里 `max(8.0, vegas_limit * 0.88)` 下限钳位的物理影响：4 槽配 8 并发意味着恒定留着 4 条排队（$`4 / 100 = 40\text{ ms}`$ 额外排队延迟），所以总 P99 从 ~82 ms 精确抬升了 40 ms 到 124.84 ms。如果线上节点规模可能缩到更低，最小并发下限 `min_limit` 必须随节点数动态缩放或调低，否则下限本身会成为过度准入的漏洞。
- **临界欠载区（$`C = 350\text{ req/s}`$，`ρ = 0.914`$）的代价权衡**：细心的读者会在 `C = 350 req/s` 处发现一个非常真实的权衡——此时 `fixed_cb` 没有触发熔断，拿到了全部 322.15 req/s（代价是 P99 涨到 120.70 ms）；而 `vegas` 为了死守 `[2.5, 5.0]` 的浅队列纪律，把 P99 压在极漂亮的 76.52 ms，但主动丢弃了 635 笔瞬态微突发请求，Goodput 为 293.78 req/s（比 320 低约 8.2%）。这证明了一个核心控制论常识：自适应并发限制器是用「临界饱和区极轻微的保守弃载（换取极稳的低尾延迟）」去买「越过悬崖后 5 倍到 15 倍的生存能力保险」。

### 3.5 Vegas 参数灵敏度扫参：队列目标带 $`[\alpha, \beta]`$ 与 `minRTT` 基线漂移实证

很多团队在上线 Vegas 或 Gradient 并发限制后，常常把队列阈值 `[α, β]` 随意调大以消除健康期的微量误杀，却不知道调大死区会在哪里撞上第二道悬崖。我们在基准 50% 降级场景（10 槽、250 req/s）下系统扫描了 9 组 `[α, β]` 参数组合：

| 队列目标带 $`[\alpha, \beta]`$ | 降级期均值并发 `L` | 降级期 Goodput | 降级期 P99 | 降级期超时僵尸数 | 最大等待队列 | 工作区间定性 |
|---|---|---|---|---|---|---|
| `[0.5, 1.5]` | 8.00（触底） | 175.96 req/s | 75.51 ms | 0 | 0 | 过紧：触发下限钳位，损失 30% 产能 |
| `[1.0, 2.5]` | 8.99 | 196.52 req/s | 74.60 ms | 0 | 0 | 偏紧：无排队但工作槽频繁空闲 |
| `[1.5, 3.5]` | 10.68 | 225.56 req/s | 76.99 ms | 0 | 3 | 偏保守：P99 极优，产能 90.2% |
| `[2.5, 5.0]`（默认） | 12.58 | 240.81 req/s | 82.22 ms | 0 | 9 | 帕累托甜点：产能 96.3%，零超时 |
| `[4.0, 8.0]` | 16.11 | 248.07 req/s | 90.88 ms | 0 | 21 | 高吞吐甜点：产能 99.2%，零超时 |
| `[6.0, 12.0]` | 20.25 | 250.04 req/s | 109.57 ms | 0 | 27 | 产能拉满，但潜伏 `minRTT` 漂移风险 |
| `[10.0, 18.0]` | 25.39 | 250.26 req/s | 130.00 ms | 0 | 36 | 逼近超时安全边际（仅余 50 ms） |
| `[15.0, 25.0]` | 34.90 | 249.52 req/s | 176.79 ms | 45 | 36 | 警戒破口：P99 贴近 180 ms，开始超时 |
| `[25.0, 40.0]` | 51.89 | 80.78 req/s | 253.11 ms | 4,601 | 50 | 失控崩盘：Goodput 暴跌至 32% |

从上表能直接读出清晰的设计准则：安全队列上限 $`\beta`$ 必须严格满足排队时延约束 $`\beta / C_{\min} + \text{RTT}_{p99,\text{noload}} < T_{\text{timeout}}`$。在本模型中，当 $`\beta`$ 超过 25 后，加上固有尾延迟就会直接超出 180 ms 超时红线；而 `[2.5, 5.0]` 到 `[4.0, 8.0]` 构成了吞吐率与尾延迟的帕累托前沿。

更关键的隐藏地雷出现在长时间持续过载场景下。前面只跑了 30 秒的降级窗口；若把 10 槽持续过载延长到 300 秒，对比窄死区 `[2.5, 5.0]` 与宽死区 `[6.0, 12.0]` 在不同 `min_rtt_s` 上移系数 `decay`（默认 0.01 vs 偏快 0.05）下的漂移轨迹，实跑数据直接抓出了 TCP Vegas 家族最著名的「基线漂移（minRTT Drift）」缺陷：

| 死区与 `minRTT` 衰减参数 | t=60 s (`minRTT` / `L` / `P50`) | t=120 s (`minRTT` / `L` / `P50`) | t=180 s (`minRTT` / `L` / `P50`) | t=240 s (`minRTT` / `L` / `P50`) |
|---|---|---|---|---|
| `[2.5, 5.0]`，`decay=0.00` | 30.25 ms / 13.11 / 45.68 ms | 30.25 ms / 12.79 / 43.92 ms | 30.20 ms / 12.57 / 44.27 ms | 30.20 ms / 12.57 / 47.74 ms |
| `[2.5, 5.0]`，`decay=0.01`（默认） | 30.89 ms / 13.11 / 45.68 ms | 30.81 ms / 12.86 / 44.19 ms | 30.80 ms / 12.11 / 42.49 ms | 30.64 ms / 11.76 / 50.51 ms |
| `[6.0, 12.0]`，`decay=0.01` | 35.68 ms / 20.29 / 70.76 ms | 36.29 ms / 20.29 / 70.43 ms | 38.02 ms / 20.68 / 71.84 ms | 47.30 ms / 22.16 / 78.81 ms |
| `[6.0, 12.0]`，`decay=0.05` | 101.35 ms / 34.74 / 126.31 ms | 114.51 ms / 38.17 / 143.78 ms | 53.45 ms / 22.15 / 76.95 ms | 105.19 ms / 35.16 / 155.57 ms |

这组 300 秒长程仿真完美解释了为什么 `[6.0, 12.0]` 看似在 30 秒短窗口里吞吐更高（250.04 req/s），线上跑久了却会慢慢失控：因为当目标死区宽到 6–12 条排队时，等待队列在几百秒内几乎从未排空过，连每个窗口最快的 5% 请求（`sample_min = P5`）都夹带着可观的排队时间。于是非对称 EWMA 逐拍把排队延迟吃进 `min_rtt_s`——`min_rtt_s` 变大后，控制器算出来的 $`\hat{q} = L(1 - \text{minRTT}/\text{P50})`$ 虚假缩小，误以为队列变空了，反而加性推高并发上限 $`L`$，进而制造更深的真实队列与更高的 `sample_min`，形成慢速正反馈漂移（在 `decay=0.05` 时一路漂至 `minRTT = 114.51 ms`、`L = 38.17`、`P50 = 143.78 ms`，直到偶然波动短暂拉低后又重新向上攀爬）。反观默认紧死区 `[2.5, 5.0]`，由于浅队列每隔几秒就会因到达泊松间隙偶发触底归零，`sample_min` 持续把 `min_rtt_s` 重新钉死在 30.6–30.9 ms 的物理地板上，跑满 300 秒纹丝不漂。

---

## 第 4 章 · 模型抽象边界与落到真实生产的保护机制

任何离散事件仿真都是对物理世界的一层有意识抽象。盲目把仿真里的参数原封不动搬上生产，与盲目迷信静态阈值一样危险。在把 Vegas/AIMD 自适应并发限制与熔断器落到线上集群之前，必须先厘清 `tools/sim.py adaptive_limit` 刻意省略了哪些现实维度，以及真实工程里要用哪些正交保护机制补齐这些盲区。

### 4.1 仿真模型的五项抽象边界

1. **单一均匀接口假设 vs 生产多端点延迟异构**：仿真里所有请求共享 `30 ms + Exp(10 ms)` 耗时分布，而真实微服务往往混跑 5 ms 点查、40 ms 事务读与 600 ms 聚合查询。共享全局 Vegas 锁时，重查询占比升高会拉高窗口 `P50` 错杀轻量请求；大量 5 ms 快请求也会把 `sample_min` 钉死在 5 ms，令 40 ms 正常接口被长期压死在下限。
2. **集中式单控制器 vs 多副本分布式无协调限流**：仿真只有单一全局 `inflight` 计数器。生产环境若只把自适应限流做在客户端，各上游样本稀疏且探测相位错位，易引发同步过冲或公平性饥饿；因此 Netflix `concurrency-limits` 与 Envoy Adaptive Concurrency 均建议部署在服务端入口（或贴近后端的 Sidecar Ingress），由各后端实例按本机真实延迟独立维护并发上限，并通过 `429 / 503` 快速反压上游[[8]](https://github.com/Netflix/concurrency-limits)[[12]](https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_filters/adaptive_concurrency_filter)。
3. **固定无重试泊松到达 vs 过载触发客户端重试风暴**：本章剥离了客户端重试以聚焦纯并发控制。真实线上当服务端开始以 `429 / 503` 弃载 22% 超额流量时，若上游无界重试，到达率会瞬间暴涨反噬网关连接数与上游线程池。服务端并发限制必须配合 [VER-09](./09-metastable-retry-storm.md) 的 10%–20% 客户端重试预算及不可重试过载状态码。
4. **纯 FIFO 队列与无优先级弃载 vs 生产分级 SLA**：仿真 `wait_q` 为无差别 FIFO，入口超额直接丢弃。生产流量分核心交易与后台探测，随机弃载虽保住总体 Goodput 却可能伤及关键链路；队列内部需叠加按优先级的 CoDel 或自适应 LIFO 排空[[16]](https://datatracker.ietf.org/doc/html/rfc8289)[[6]](https://aws.amazon.com/builders-library/using-load-shedding-to-avoid-overload/)。
5. **非对称 EWMA 锚定 vs 真实网络延迟跃变与冷启动污染**：除第 3.5 节证实的持续排队上漂外，若跨 AZ 切换将真实固有延迟从 30 ms 永久拉长到 60 ms 而 `min_rtt_s` 锁死旧值，控制器会把并发永久压在最小值 8。生产上必须配周期重采样或双窗口梯度机制。

### 4.2 落到真实生产的正交四层保护机制

将上述边界反过来梳理，便得到一套兼顾 Blackout、Brownout、慢查询与长时过载的正交防线选型树（图 6）。

![生产级过载防线选型树：熔断器、自适应并发限制与 CoDel/LIFO 的分工边界](assets/13-circuit-breaker-adaptive-limit/fig-06.svg)

这套防线的核心原则是各司其职、绝不拿二值熔断器替代连续流控：

1. **按故障域分清熔断器、异常摘除与自适应限流的分工**：
   - **单实例坏死（局部 Blackout）**：交由负载均衡异常摘除（Outlier Detection）[[18]](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/outlier)，显式设置 `max_ejection_percent`（如 30%–50%）防集群连带受波及摘光，恢复期开启慢启动权重爬升。
   - **整下游彻底失联（全局 Blackout）**：由调用方熔断器快速失败止血，配合指数退避冷却与小比例灰度恢复。
   - **容量缩水与慢依赖降级（Brownout）**：交由服务端入口的 Vegas / Gradient2 自适应并发限制器连续收敛并发上限，守住 `95%+` 残余产能与尾延迟 SLO。
2. **服务端舱壁分桶与 `minRTT` 防漂移双保险**：
   - 按「快读 / 写事务 / 重查询」切分独立舱壁（Bulkhead），各自维护独立的 `minRTT`、`vegas_limit` 与队列水位。
   - 采用 Envoy `min_rtt_calc_params` 周期性重采样窗口[[14]](https://www.envoyproxy.io/docs/envoy/latest/api-v3/extensions/filters/http/adaptive_concurrency/v3/adaptive_concurrency.proto)或 Netflix `Gradient2Limit` 长短双窗梯度比[[13]](https://github.com/Netflix/concurrency-limits/blob/main/concurrency-limits-core/src/main/java/com/netflix/concurrency/limits/limit/Gradient2Limit.java)，同时防持续排队上漂与跨 AZ 切换后的旧基线锁死。
   - 设好硬边界：`min_limit` 随实例核数对齐，`max_limit` 严守进程内存与下游连接池天花板。
3. **入口优先级弃载 + 队内 CoDel/LIFO + 全链路 Deadline**：
   - 并发超 80% 动态上限时启动分级准入（Priority-Based Shedding），优先丢弃后台与非核心流量，把最后额度留给 P0 核心交易[[5]](https://sre.google/sre-book/handling-overload/)。
   - 队内叠加 CoDel/LIFO 与 [VER-10](./10-connection-pool-hol-blocking.md) 全链路剩余 Deadline 校验，出队发现预算不足当场放弃，清零僵尸算力。
4. **控制器可观测与 CI 故障仿真回归**：
   - 监控面板同步打点 `current_limit`、`inflight`、`estimated_min_rtt` 与 `shed_rate_by_priority`，提前捕获基线不回落或上限爬升受阻。
   - 把 50% / 80% 阶跃容量跌落场景写成确定性仿真回归接入 CI（见 [VER-16](./16-from-spec-to-dst-ci.md)），防止调参或升级重演锯齿震荡。

### 4.3 与 SRE 正传及编外体系的延伸对照

本章用确定性离散事件代码跑出了半开熔断震荡与 Little 定律自适应并发控制的硬数据，若需进一步把这套模型与完整控制论推导、真实生产事故以及白板推演串联起来，可对照阅读以下兄弟章节：

- 控制论原理与参数调优手册见《SRE 控制工程》的 [CTL-05｜自适应并发限制：AIMD、Vegas、Gradient 算法、最小 RTT 估计与并发上限漂移](https://zyaochen.github.io/sre-control/05-adaptive-concurrency/)、[CTL-06｜弃载：自适应 LIFO 与 CoDel、优先级与按成本弃载](https://zyaochen.github.io/sre-control/06-load-shedding/) 与 [CTL-08｜熔断与异常摘除的动态行为：半开探测、恢复振荡、摘除上限与负载均衡联动](https://zyaochen.github.io/sre-control/08-circuit-breaker-outlier/)。
- 端到端依赖治理与过载防线落地见《SRE 实战手册》的 [SRE-15｜依赖治理：超时、重试预算、熔断、降级与亚稳态故障](https://zyaochen.github.io/sre-runbook/15-dependency-governance/)。
- 算法视角下的背压与亚稳态机理见《分布式算法演进录》的 [DIST-23｜亚稳态故障与背压控制：为什么协议完全正确的系统照样雪崩](https://zyaochen.github.io/distributed-algorithms/23-metastable-overload-control/)。
- 真实工业界控制环路与过载雪崩复盘见《世界级生产事故解剖录》的 [PM-13｜Slack 2021 复工瘫痪：TGW 丢包、反向缩容与资源供给亚稳态](https://zyaochen.github.io/outage-anatomy/13-slack-2021-tgw-metastable/)；面向 60 分钟架构评审白板实战题组见《SRE 架构评审与故障推演》的 [DRILL-05｜重试亚稳态、HPA 振荡与熔断器五题推演](https://zyaochen.github.io/sre-review-drills/05-metastable-control-loops/)。

---

## 参考文献

[1] Fowler, M. (2014). CircuitBreaker. martinfowler.com. [https://martinfowler.com/bliki/CircuitBreaker.html](https://martinfowler.com/bliki/CircuitBreaker.html)

[2] Resilience4j Documentation. CircuitBreaker — Sliding Window and Half-Open State Configuration. [https://resilience4j.readme.io/docs/circuitbreaker](https://resilience4j.readme.io/docs/circuitbreaker)

[3] Envoy Proxy Documentation. Circuit Breaking Architecture Overview. [https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/circuit_breaking](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/circuit_breaking)

[4] Beyer, B., Jones, C., Petoff, J., & Murphy, N. R. (2016). Site Reliability Engineering, Chapter 22: Addressing Cascading Failures. Google / O'Reilly. [https://sre.google/sre-book/addressing-cascading-failures/](https://sre.google/sre-book/addressing-cascading-failures/)

[5] Beyer, B., Jones, C., Petoff, J., & Murphy, N. R. (2016). Site Reliability Engineering, Chapter 21: Handling Overload. Google / O'Reilly. [https://sre.google/sre-book/handling-overload/](https://sre.google/sre-book/handling-overload/)

[6] Yanacek, D. (2019). Using load shedding to avoid overload. Amazon Builders' Library. [https://aws.amazon.com/builders-library/using-load-shedding-to-avoid-overload/](https://aws.amazon.com/builders-library/using-load-shedding-to-avoid-overload/)

[7] Brooker, M. (2022). Fixing Retries with Token Buckets and Circuit Breakers. [https://brooker.co.za/blog/2022/02/28/retries.html](https://brooker.co.za/blog/2022/02/28/retries.html)

[8] Netflix Open Source. Netflix Concurrency Limits — Adaptive Concurrency Limiting for Java Services. [https://github.com/Netflix/concurrency-limits](https://github.com/Netflix/concurrency-limits)

[9] Brakmo, L. S., O'Malley, S. W., & Peterson, L. L. (1994). TCP Vegas: New Techniques for Congestion Detection and Avoidance. ACM SIGCOMM 1994. [https://www.cs.princeton.edu/courses/archive/fall06/cos561/papers/vegas.pdf](https://www.cs.princeton.edu/courses/archive/fall06/cos561/papers/vegas.pdf)

[10] Allman, M., Paxson, V., & Blanton, E. (2009). TCP Congestion Control. IETF RFC 5681. [https://datatracker.ietf.org/doc/html/rfc5681](https://datatracker.ietf.org/doc/html/rfc5681)

[11] Netflix Concurrency Limits. VegasLimit.java — TCP Vegas Inspired Concurrency Limit Implementation. [https://github.com/Netflix/concurrency-limits/blob/main/concurrency-limits-core/src/main/java/com/netflix/concurrency/limits/limit/VegasLimit.java](https://github.com/Netflix/concurrency-limits/blob/main/concurrency-limits-core/src/main/java/com/netflix/concurrency/limits/limit/VegasLimit.java)

[12] Envoy Proxy Documentation. Adaptive Concurrency HTTP Filter. [https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_filters/adaptive_concurrency_filter](https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_filters/adaptive_concurrency_filter)

[13] Netflix Concurrency Limits. Gradient2Limit.java — Dual-Window RTT Gradient Concurrency Limit Implementation. [https://github.com/Netflix/concurrency-limits/blob/main/concurrency-limits-core/src/main/java/com/netflix/concurrency/limits/limit/Gradient2Limit.java](https://github.com/Netflix/concurrency-limits/blob/main/concurrency-limits-core/src/main/java/com/netflix/concurrency/limits/limit/Gradient2Limit.java)

[14] Envoy Proxy API v3. Adaptive Concurrency Proto Specification (`adaptive_concurrency.proto`). [https://www.envoyproxy.io/docs/envoy/latest/api-v3/extensions/filters/http/adaptive_concurrency/v3/adaptive_concurrency.proto](https://www.envoyproxy.io/docs/envoy/latest/api-v3/extensions/filters/http/adaptive_concurrency/v3/adaptive_concurrency.proto)

[15] Cardwell, N., Cheng, Y., Yeganeh, S. H., Swett, I., & Jacobson, V. BBR Congestion Control. IETF Internet-Draft. [https://datatracker.ietf.org/doc/html/draft-cardwell-iccrg-bbr-congestion-control](https://datatracker.ietf.org/doc/html/draft-cardwell-iccrg-bbr-congestion-control)

[16] Nichols, K., Jacobson, V., McGregor, A., & Iyengar, J. (2018). Controlled Delay Active Queue Management (CoDel). IETF RFC 8289. [https://datatracker.ietf.org/doc/html/rfc8289](https://datatracker.ietf.org/doc/html/rfc8289)

[17] Cho, I., Saeed, A., Fried, J., Park, S. J., Alizadeh, M., & Belay, A. (2020). Overload Control for μs-scale RPCs with Breakwater. USENIX OSDI 2020. [https://www.usenix.org/system/files/osdi20-cho.pdf](https://www.usenix.org/system/files/osdi20-cho.pdf)

[18] Envoy Proxy Documentation. Outlier Detection Architecture Overview. [https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/outlier](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/outlier)

---

上一篇：[VER-12](./12-hpa-delay-oscillation.md) · [目录](./README.md) · 下一篇：[VER-14](./14-cell-failover-shuffle-sharding.md)
