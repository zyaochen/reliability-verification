# VER-12｜离散事件仿真｜采集与冷启动滞后引发的 HPA 锯齿振荡与稳态边界

> 静态容量公式告诉你，只要按当前利用率与目标利用率的比值等比例扩容，Kubernetes HPA 就能把副本数平滑推到稳态水位；但只要把 30s 指标采集滞后与 45s 容器冷启动放进离散事件仿真器，激进 HPA 就会在流量阶跃后走出剧烈的反相锯齿——理想副本只需 12 pods，控制器却反复冲顶至 30 pods 又恐慌跌穿至 3 pods 与 2 pods，全周期折返 4 次、总变更 123 pods、过载 255 s。只有同时落齐历元对齐、在途副本追踪、死区滤波与 180s 缩容稳定窗，控制器才能以 1 次折返与 14 pods 变更精准收敛至 12 pods，把过载压回物理下界 105 s。

## 核心结论

- **双滞后环路会把无害的比例控制器改造成极限环振荡器**：在 `tools/sim.py hpa_oscillation`（`seed=42`）的 3.2x 阶跃流量场景中（t=60..300s 由 100 跃升至 320 req/s，t=300s 回落至 140 req/s，目标利用率 70% 对应稳态 12 pods），叠加 30s 监控滞后与 45s 冷启动后，激进 HPA 因盲视在途副本且跨历元误乘，两次冲顶 30 pods、两次跌穿至 3 pods 与 2 pods，折返 4 次、总变更 123 pods、过载 255 s。
- **单靠调大 `stabilizationWindowSeconds` 治标不治本，历元对齐才是止冲顶核心**：消融实验表明，仅加 180s 缩容稳定窗（组 A）虽把折返压至 1 次、过载降至 90 s，但峰值仍冲顶 30 pods（变更 50 pods），白烧 2.5x 算力；仅计入 `starting_pods` 而不对齐滞后基数（组 B），峰值仍达 29 pods、折返 4 次、过载 255 s。唯有改用同历元估算 `obs_pods * (obs_util / target_util)`，才能一刀把峰值压回 12 pods。
- **完整四重阻尼方案在 20 组随机种子上零方差收敛**：组合历元对齐、在途副本追踪（`planned = ready_pods + starting_pods`）、`±10%` 死区、`min(4, gap)` 限速与 180s 缩容稳定窗（配 `starting_pods == 0` 互锁）后，`seeds=42..61` 共 20/20 通过 4 项断言：稳定窗方案四项指标零方差（峰值 12、变更 14、折返 1、过载 105 s），激进基线 20/20 失稳（变更 122–124，均值 123.45；过载恒 255 s）。
- **冷启动与采集滞后各自独立诱发振荡，共同锁定反应式物理下界**：即便冷启动为 0 s，仅 30s 指标滞后即可令激进 HPA 折返 7 次、变更 179 pods、过载 199 s；即便指标滞后为 0 s，仅 45s 冷启动亦令其冲顶 25 pods、折返 11 次。稳定窗 HPA 则全程贴合线性物理下界 $`60 + \tau_{\text{cold}}`$ 与 $`75 + \tau_{\text{lag}}`$。
- **缩容稳定窗是「抗短谷回弹过载」与「算力滞留成本」的帕累托权衡**：含 60s 短谷的双峰回弹流量下，`stabilizationWindowSeconds` 设为 0s/30s 使过载飙至 195 s/180 s（折返 3 次）；跨过 60s 后过载断崖跌回 105 s（折返 1 次），平均副本增 15.4%（`7.94 → 9.16 pods`）。快于 $`\tau_{\text{lag}} + \tau_{\text{cold}}`$ 的秒级洪峰须交由预测缓冲与入口限流备用保护。

### 本章验证档案卡

| 维度 | 实跑与验证明细 |
|---|---|
| 验证轴与方法 | 离散事件仿真（DES，纯 Python 标准库优先队列内核 `DESEngine`，确定性 MT19937 PRNG） |
| 可执行载体与命令 | `python3 tools/sim.py hpa_oscillation --json` / `--export-plot figures/12-hpa-delay-oscillation/03.json` |
| 核心模型参数 | 单 Pod 容量 40.0 req/s，目标利用率 0.70，采集滞后 30 s（15s 均值窗），冷启动 45 s，同步周期 15 s，流量 `100 → 320 → 140 req/s`（`±4%` 抖动），理想高峰稳态 12 pods |
| Buggy 基线指标（`seed=42`） | 激进 HPA（无对齐 / 无在途计数 / 0s 稳定窗）：峰值 30 pods，总变更 123 pods，折返 4 次，过载 255 s，终态 17 pods，全周期均值 8.82 pods |
| Fixed 治理指标（`seed=42`） | 稳定窗 HPA（历元对齐 + 在途计数 + `±10%` 死区 + 限速 4 + 180s 缩容窗）：峰值 12 pods，总变更 14 pods，折返 1 次，过载 105 s，终态 6 pods，全周期均值 9.49 pods |
| 多随机种子稳定性 | `seeds=42..61` 共 20 组独立种子 20/20 通过；激进基线总变更 122–124 pods（均值 123.45）、过载恒 255 s；稳定窗方案全指标零方差（`12 / 14 / 1 / 105 s`） |
| 关键解析稳态界 | 物理过载下界 $`T_{\text{overload, min}} \ge \tau_{\text{lag}} + \tau_{\text{sync}} + \tau_{\text{cold}}`$；双峰防误缩容门槛 $`W_{\text{down}} \ge \max(T_{\text{lull}},\, 2(\tau_{\text{lag}} + \tau_{\text{cold}}))`$ |
| 模型抽象边界 | 线性单 Pod 吞吐、定长 45s 冷启动（未叠加节点扩容）、单指标无多控制器耦合、同步瞬时缩容（未计优雅排空与缓存冷损）（见第 4 章） |

---

## 第 1 章 · 问题背景与静态比例扩缩的盲区

水平自动扩缩（Horizontal Pod Autoscaler, HPA）已是云原生无状态服务的标配。上线评审时，团队常对 HPA 怀有一种线性直觉：设好目标 CPU 利用率 70%、最小副本 4、最大副本 30，波峰一来控制器按比例补齐缺口，波谷一到迅速回收冗余实例以压缩云账单。但真实值班大盘反复给出截然相反的画面：入口流量明明是一条平整的矩形阶跃，后端副本数却在 `maxReplicas` 与 `minReplicas` 之间剧烈画锯齿——先盲目冲顶，紧接着垂直腰斩跌破安全水位把延迟再次打爆，随后报复性弹射冲顶。更糟的是，当团队为了「加快响应」把评估周期调短或把缩容冷却窗口砍成 0 s 时，锯齿频率反而加快，一次短暂爬坡被放大成长达数十分钟的自激振荡。

### 1.1 静态比例公式掩盖的双重物理滞后

Kubernetes 官方文档给出的 HPA 核心决策方程极为简洁[[1]](https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/)：

$$\text{desiredReplicas} = \left\lceil \text{currentReplicas} \times \frac{\text{currentMetricValue}}{\text{desiredMetricValue}} \right\rceil$$

按该式估算：单副本上限 40 req/s、目标利用率 70%（即目标承载 28 req/s）。入口流量从 100 req/s（4 pods，利用率 62.5%）跃升至 320 req/s 时，瞬时利用率达 200%，静态公式一步给出理想稳态：

$$R_{\text{steady}} = \left\lceil 4 \times \frac{2.00}{0.70} \right\rceil = \left\lceil \frac{320}{28} \right\rceil = \lceil 11.43 \rceil = 12\text{ pods}$$

这行静态算术隐含了两个在生产集群里不成立的前提：传感零时延与执行器零时延。信号从流量打中入口网关到新副本真正拉低监控读数，必须串联穿过传感采集与容器冷启动两条物理管线：

| 滞后链路 | 物理环节 | 典型延迟 | 成因与相移贡献 |
|---|---|---|---|
| Metrics Server 传感 | cgroup → cAdvisor → Metrics Server 抓取 | 25–75 s | 默认 60s 抓取，调优后仍需 15s[[2]](https://github.com/kubernetes-sigs/metrics-server) |
| Prometheus 自定义 | `scrape_interval` + `rate([W])` + Adapter 缓存 | 30–90 s | `rate()` 窗引入约 $`W/2`$ 群延迟[[3]](https://prometheus.io/docs/prometheus/latest/configuration/configuration/)[[4]](https://prometheus.io/docs/prometheus/latest/querying/functions/)[[5]](https://github.com/kubernetes-sigs/prometheus-adapter) |
| HPA 同步量化 | `kube-controller-manager` 轮询 | 0–15 s | 默认 `sync-period=15s`，随机相位对齐[[1]](https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/) |
| 容器冷启动 | 调度 + 拉镜像 + 初始化 + `startup/readinessProbe` | 25–105 s | 大镜像与探针阈值延后 EndpointSlice 接入[[6]](https://kubernetes.io/docs/concepts/workloads/pods/probes/) |
| 二级节点扩容 | Cluster Autoscaler / Karpenter 申请节点 | 60–300 s | 节点池耗尽时冷启动跳升至分钟级[[7]](https://github.com/kubernetes/autoscaler/tree/master/cluster-autoscaler)[[8]](https://karpenter.sh/docs/concepts/nodepools/) |

即便已做基础调优且节点池留有空槽，标准集群的端到端滞后仍落在 30s 传感 + 45s 冷启动 = 75 s。控制器看着「30 秒前的旧照片」，指令却在「45 秒后」生效；把无记忆比例控制器挂在 75 s 纯滞后环路上，纠偏必然精准打在反相波峰上。

### 1.2 控制论解剖：纯滞后、相位反转与跨历元错配

Hellerstein 等人在 *Feedback Control of Computing Systems* 中将自动扩缩抽象为带纯时间延迟（Dead Time）的负反馈完整链路[[9]](https://www.wiley.com/en-us/shop/general-introductory-electrical-electronics-engineering/feedback-control-of-computing-systems-p-9780471266372)。总滞后 $`\tau = \tau_{\text{lag}} + \tau_{\text{cold}}`$ 的纯延时环节拉普拉斯传递函数为：

$$D(s) = e^{-s\tau}$$

它在全频段幅值增益恒为 1（不衰减任何振荡能量），却线性叠加滞后相角 $`\Delta\phi(\omega) = -\omega\tau`$[[10]](https://www.cds.caltech.edu/~murray/books/AM08/pdf/fbs-public_24Jul2020.pdf)。一旦滞后在系统增益穿越频率 $`\omega_c`$ 处引入额外 $`180^\circ`$（$`\pi`$ 弧度）相移，负反馈便在该频率翻转为正反馈，相位裕度归零并自激出周期约 $`2\tau`$ 至 $`3\tau`$ 的持续振荡：

$$\omega_c (\tau_{\text{lag}} + \tau_{\text{cold}}) \ge \pi \implies T_{\text{osc}} = \frac{2\pi}{\omega_c} \approx 2(\tau_{\text{lag}} + \tau_{\text{cold}})$$

代入本章基线 $`\tau = 30 + 45 = 75\text{ s}`$，理论振荡周期约 150–180 s——与第 3.1 节实跑中两次冲顶间隔 180 s（`t=195s → 375s`）、两次谷底间隔 165 s（`t=255s → 420s`）严丝合缝。而在离散 HPA 实现中，还有两记直接把开环增益推穿稳态边界的放大器：

1. **忽略在途副本（In-Flight Blindness）**：在 45s 冷启动黑箱内，已下单的 `starting_pods` 尚未贡献算力，监控利用率仍钉在 200%。只看 `ready_pods` 而不扣除在途副本的控制器，会在 45s 内每隔 15s 重复下达 3 笔 +8 订单，把扩容规模直接放大 3 倍。
2. **跨历元基数错配（Epoch Mismatch）**：当首批 8 个 Pod 于 t=150s 就绪、`ready_pods` 升至 12 时，`obs_util` 仍反映 30s 前只有 4 个 Pod 时的 2.004。用新基数乘旧利用率算出 `ceil(12 * 2.004 / 0.70) = 35`（触顶 30），继续盲目加码；反之在缩容段，现役副本已开始下跌，却不断乘以 30s 前 30 pods 遗留的超低利用率 0.268，把副本沿几何级数连环腰斩至 3 pods 甚至 2 pods。

![30s 指标滞后叠加 45s 冷启动：激进 HPA 如何从过冲一路反相跌穿](assets/12-hpa-delay-oscillation/fig-01.svg)

图 1 勾勒了这场反相锯齿的因果链条：仅凭 t=60s 一次矩形阶跃，激进 HPA 便在 t=105..255s 完成「三连重单 → 跨历元冲顶 30 → 滞后低载斩杀至 3」的完整循环，并在 t=255s 制造出 267% 极端过载，点燃下一轮更大振幅的锯齿风暴。

### 1.3 工业界真实镜像：反向缩容与自动扩缩风暴

真实生产事故多次印证了这种控制环失稳。2021 年 1 月 4 日 Slack 复工日停机复盘中，云厂商 Transit Gateway 短暂丢包先阻塞了前端流量，导致后端应用收到的请求量骤降；自动扩缩环路读到滞后且失真的低载信号后触发了反向缩容，待网络恢复、重连潮反扑时，缩瘪后的集群根本跨不过分钟级冷启动门槛，陷入长时间供给亚稳态[[11]](https://slack.engineering/slacks-outage-on-january-4th-2021/)。同年底 AWS `us-east-1` 内部网络拥塞同样暴露了多路自动扩缩控制器在监控滞后下的级联风暴（两起事故的完整时间线剖析见 [PM-13｜Slack 2021 复工瘫痪](https://zyaochen.github.io/outage-anatomy/13-slack-2021-tgw-metastable/) 与 [PM-08｜AWS us-east-1 2021 内部网络拥塞](https://zyaochen.github.io/outage-anatomy/08-aws-useast1-2021-network-auto/)）。单元测试只验证静态公式取整，稳态压测通常提前扩好副本，二者天然看不见双滞后交错；唯有把控制环写进离散事件仿真器，才能在上线前亲眼捕获并标定稳态边界。

---

## 第 2 章 · 离散事件控制环建模

在《SRE 控制工程》的 [CTL-09｜自动扩缩控制环](https://zyaochen.github.io/sre-control/09-autoscaling-loops/) 与 [CTL-04｜控制器振荡与稳定性](https://zyaochen.github.io/sre-control/04-oscillation-stability/) 中，我们已经建立了自动扩缩完整链路的工程框架。本节将其离散化为 `tools/sim.py hpa_oscillation` 的可执行代码模型，拆解事件偏序、激进与稳态双支路的差分方程，并导出反应式扩缩的物理过载下界。

### 2.1 `tools/sim.py hpa_oscillation` 场景口径与三类离散事件

`tools/sim.py hpa_oscillation` 基于统一内核 `DESEngine`（见 `VER-08`），在 `horizon = 540 s` 虚拟时间轴上调度三类事件：`on_second(t)`（每秒推进业务负载并写入监控历史）、`on_hpa_eval(t)`（每 15s 执行一次 HPA 评估）与 `add_ready()`（45s 冷启动到期后将副本转入 `ready_pods`）。核心参数口径如下：

| 参数 | 变量与取值 | 工程物理含义与对应稳态值 |
|---|---|---|
| 单 Pod 上限 / 目标水位 | `pod_cap=40.0 req/s`, `target_util=0.70` | 单副本目标承载 28.0 req/s，过载红线 `cur_util > 0.95` |
| 传感滞后 / 抓取窗 | `metric_lag=30 s`, 窗口 15 s | 模拟 Metrics Server / Prometheus `rate()` 滞后与均值平滑 |
| 冷启动 / 同步周期 | `cold_start=45 s`, `eval_period=15 s` | 模拟容器就绪延迟与 `kube-controller-manager` 15s 协调周期 |
| 三段式流量（`±4%` 抖动） | `100 / 320 / 140 req/s` | `t<60s` 需 4 pods；`60<=t<300s` 需 12 pods；`t>=300s` 踩 5.0 整数界（5–6 pods） |

每秒推进函数 `on_second(t)` 维护真实利用率与历史数组：

```python
    def on_second(t: int) -> None:
        nonlocal overload_seconds
        # Add small deterministic traffic jitter (±4%)
        load = traffic_at(t) * (1.0 + eng.uniform(-0.04, 0.04))
        cur_util = load / max(1.0, ready_pods * pod_cap)
        if cur_util > 0.95:
            overload_seconds += 1
        util_history.append(cur_util)
        pods_history.append(ready_pods)
        ready_series.append([float(t), float(ready_pods)])
        if t + 1 <= horizon:
            eng.schedule_in(1.0, lambda: on_second(t + 1))
```

三处设计细节保障仿真精确性：其一，`t>=300s` 的 `140 / 28 = 5.00` 踩在 `math.ceil` 整数临界线上，叠加 `±4%` 抖动后在 5 与 6 间跳变，专门考验抗微抖能力；其二，历史缓冲区预填充 50 个稳态样本（0.625 与 4），避免零点伪影；其三，`DESEngine` 按 `(timestamp, _seq)` 确定性出队，在整 15s 节点上先执行 45s 前入队的 `add_ready()`，次执行 15s 前入队的 `on_hpa_eval`，最后由 `on_second` 记录本秒生效的 `ready_pods`。

控制器在 `on_hpa_eval(t)` 开头截取滞后 30s 的 15s 滑动观测窗口：

```python
        lag_end = len(util_history) - metric_lag
        lag_start = max(0, lag_end - 15)
        obs_util = mean(util_history[lag_start:lag_end]) if lag_end > lag_start else 0.7
        obs_pods = (
            mean([float(x) for x in pods_history[lag_start:lag_end]])
            if lag_end > lag_start
            else float(ready_pods)
        )
```

由于 t=90s 评估时右开切片 `[45, 60)` 仍止步于 t=60s 阶跃之前，直到 t=105s 切片 `[60, 75)` 才首次覆盖高载样本——30s 采集滞后叠加 15s 评估窗对齐，使首次感知阶跃耗去整整 45 s。

### 2.2 激进 HPA（Buggy 基线）的离散差分方程与三重缺陷

激进支路（`stabilized=False`）仅 10 行代码，却复现了线上最致命的三重失稳源：

```python
        if not stabilized:
            # Aggressive HPA: ignores pending pods and has 0s stabilization window
            raw_desired = max(2, math.ceil(ready_pods * (obs_util / target_util)))
            raw_desired = min(30, raw_desired)
            if raw_desired > ready_pods:
                delta = raw_desired - ready_pods
                starting_pods += delta
                for _ in range(delta):
                    eng.schedule_in(float(cold_start), add_ready)
            elif raw_desired < ready_pods:
                ready_pods = raw_desired
```

设第 $`k`$ 拍（$`t_k = 15k`$）现役副本为 $`R_k`$，滞后 $`L = 2`$ 拍（30s）前的窗口负荷与副本为 $`\bar{\lambda}_{k-L}`$、$`R_{k-L}`$，则 $`U_{\text{obs},k} = \bar{\lambda}_{k-L} / (R_{k-L} \cdot C_{\text{pod}})`$。代入激进公式得：

$$R_{\text{raw},k} = \left\lceil R_k \cdot \frac{\bar{\lambda}_{k-L}}{R_{k-L} \cdot C_{\text{pod}} \cdot U_{\text{target}}} \right\rceil = \left\lceil \left(\frac{R_k}{R_{k-L}}\right) \cdot R_{\text{true},k-L} \right\rceil$$

括号内冒出的跨历元畸变因子 $`\gamma_k = R_k / R_{k-L}`$ 解释了全部发散过程：

1. **冷启动黑箱重单与扩容滚雪球（$`\gamma_k > 1`$）**：t=105..135s 因不计 `starting_pods`，控制器连发 `3×(+8)` 共 24 个在途 Pod；到 t=150s 首批 8 个就绪、`R_k` 跃升至 12 而 `R_{k-L}` 仍为 4 时，$`\gamma_k = 3.0`$，公式把真实 12 pods 需求放大为 35（截断至 30），当场再追加 +18 个在途 Pod。
2. **缩容几何级数连环腰斩（$`\gamma_k < 1`$）**：冲顶 30 pods 后低载信号抵达。t=210s 至 t=255s 间，现役副本已跌至 `23 → 11 → 5`，却仍持续乘以 30s 前 20..30 pods 打出的低利用率 `0.398 → 0.285 → 0.268 → 0.350`，畸变因子跌至 0.37 以下，把副本一路砍成 `30 → 23 → 11 → 5 → 3`。明明业务流量纹丝不动停在 320 req/s，集群却被自我折上折砸进 267% 二次过载。
3. **「扩慢缩快」非对称性与零稳定窗共振**：扩容需苦等 45s 冷启动，缩容（`ready_pods = raw_desired`）却是 0s 瞬时生效。零稳定窗让每一次滞后低载都以 100% 瞬时增益清零现役算力，下一秒立刻触发新一轮反弹。

### 2.3 稳定窗 HPA（Fixed 治理）的四重阻尼与 Smith 预估机理

治理支路（`stabilized=True`）用四道正交阻尼同时封堵上述缺陷：

```python
        else:
            # Stabilized HPA: aligns lagged metric with lagged pod count, accounts for starting pods,
            # applies ±10% deadband and 180s scaleDown stabilizationWindow
            planned = ready_pods + starting_pods
            est_needed = max(2, min(24, math.ceil(obs_pods * (obs_util / target_util))))
            if abs(est_needed - planned) <= max(1, int(planned * 0.10)):
                rec = planned
            else:
                rec = est_needed
            desired_history.append((t, rec))
            recent = [d for ts, d in desired_history if t - ts <= 180]
            if rec > planned:
                delta = min(4, rec - planned)
                starting_pods += delta
                for _ in range(delta):
                    eng.schedule_in(float(cold_start), add_ready)
            else:
                stable_target = max(recent) if recent else rec
                if stable_target < ready_pods and starting_pods == 0:
                    ready_pods = max(2, stable_target)
```

改写其需求差分方程可见，滞后基数 $`R_{k-L}`$ 在分子分母中精确约去，畸变因子 $`\gamma_k`$ 恒等归 1：

$$R_{\text{est},k} = \left\lceil R_{k-L} \cdot \frac{\bar{\lambda}_{k-L}}{R_{k-L} \cdot C_{\text{pod}} \cdot U_{\text{target}}} \right\rceil = \left\lceil \frac{\bar{\lambda}_{k-L}}{C_{\text{pod}} \cdot U_{\text{target}}} \right\rceil = R_{\text{true},k-L}$$

下表给出每行阻尼代码、对应控制理论原语与真实云原生组件的精确映射：

| 代码机制 | 控制原语 | 消除病灶 | 真实云原生对应 |
|---|---|---|---|
| `obs_pods * (obs_util / target_util)` | 同历元对齐（$`\gamma_k \equiv 1`$） | 斩断冲顶 30 与连环腰斩至 3 | 绝对流量/队列指标（KEDA/KPA）或同窗基数对齐[[1]](https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/)[[12]](https://keda.sh/docs/latest/concepts/) |
| `planned = ready_pods + starting_pods` | 离散 Smith 预估器 | 消除 45s 冷启窗内 `3×(+8)` 重单 | `spec.replicas` 计在途 + AWS `DefaultInstanceWarmup`[[13]](https://docs.aws.amazon.com/autoscaling/ec2/userguide/ec2-auto-scaling-default-instance-warmup.html) |
| `abs(est - planned) <= max(1, 0.1*planned)` | `±10%` 死区滤波 | 滤除 `±4%` 噪声在 5/6 边界微抖 | HPA 默认 `--horizontal-pod-autoscaler-tolerance=0.1`[[1]](https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/) |
| `delta = min(4, rec - planned)` | 扩容速率限幅 | 防采集尖刺一次冲爆下游与节点配额 | HPA v2 `behavior.scaleUp.policies`[[14]](https://kubernetes.io/docs/reference/kubernetes-api/autoscaling/horizontal-pod-autoscaler-v2/)[[15]](https://github.com/kubernetes/enhancements/tree/master/keps/sig-autoscaling/853-configurable-hpa-scale-velocity) |
| `max(recent 180s)` 且 `starting == 0` | 非对称滞回 + 缩容互锁 | 抵消「扩慢缩快」，防短谷误裁与在途反向缩容 | `scaleDown.stabilizationWindowSeconds` 与 Autopilot 峰值记忆[[14]](https://kubernetes.io/docs/reference/kubernetes-api/autoscaling/horizontal-pod-autoscaler-v2/)[[16]](https://research.google/pubs/autopilot-workload-autoscaling-at-google-scale/) |

其中 `planned = ready_pods + starting_pods` 在控制论上即离散版 Smith 预估器（Otto Smith, 1957）：控制器维护在途控制指令清单，把已承诺但未显影的容量提前记入预期输出，将纯冷启延时 $`e^{-s\tau_{\text{cold}}}`$ 移出完整链路特征方程分母，使冷启动只表现为开环线性平移[[10]](https://www.cds.caltech.edu/~murray/books/AM08/pdf/fbs-public_24Jul2020.pdf)。

![HPA 控制环离散状态机：从激进盲扩到四重阻尼稳态收敛](assets/12-hpa-delay-oscillation/fig-02.svg)

图 2 将上述状态转移与三条安全不变量（历元对齐、在途守恒、非对称阻尼）汇总为完整状态机。

### 2.4 反应式扩缩的物理过载下界推导

由此可直接导出纯反应式控制器面对 `t_0 = 60 s` 矩形阶跃时的不可压缩物理过载下界：

1. **传感盲区**：窗口首次完整覆盖高载样本的时刻为 $`t_{\text{detect}} = t_0 + \tau_{\text{lag}} + \Delta t_{\text{sync}} = 60 + 30 + 15 = 105\text{ s}`$（耗去 45 s）。
2. **无速率限制时的绝对物理极小值**：首批扩容于 $`t_{\text{detect}} + \tau_{\text{cold}} = 150\text{ s}`$ 就绪，若一步扩齐 8 pods 达 12 pods，过载在 t=150s 解除：
   $$T_{\text{overload, abs-min}} = \tau_{\text{lag}} + \Delta t_{\text{sync}} + \tau_{\text{cold}} = 30 + 15 + 45 = 90\text{ s}$$
3. **带单步限速 `min(4, gap)` 后的稳态理论值**：8 pods 缺口分两波在 t=105s（+4）与 t=120s（+4）下发。t=150s 仅 8 pods 就绪（容量 320 req/s，利用率 `100% > 95%` 仍过载），直到 t=165s 第二波补齐 12 pods 才彻底解脱，故理论过载时长精确锁定为：
   $$T_{\text{overload, stab}} = \tau_{\text{lag}} + 2\Delta t_{\text{sync}} + \tau_{\text{cold}} = 60 + \tau_{\text{cold}} = 105\text{ s}$$

这堵由因果律（看见之前无法动作、冷启完成之前无法服务）筑起的硬墙，任何反应式参数调优都无法击穿；企图靠激进调参硬撞此墙，只会把 105 s 的有限过渡炸成 255 s 的连环锯齿。

---

## 第 3 章 · 机器实跑证据：锯齿极限环解剖与多维敏感度扫参

读者可在仓库根目录直接复现本章核心数据与实跑曲线：

```bash
# 运行 VER-12 仿真并输出 JSON 指标与断言
python3 tools/sim.py hpa_oscillation --seed 42 --json

# 导出官方实跑 series_plot 规格文件（即图 3）
python3 tools/sim.py hpa_oscillation --seed 42 \
  --export-plot figures/12-hpa-delay-oscillation/03.json
```

`seed=42` 下全部 4 项相变断言 PASS：激进 HPA 峰值 30 pods、总变更 123 pods、折返 4 次、过载 255 s；稳定窗 HPA 峰值 12 pods、总变更 14 pods、折返 1 次、过载 105 s。

### 3.1 `seed=42` 逐刻轨迹解剖：同秒自杀与谷期自残

图 3 是 `tools/sim.py hpa_oscillation --export-plot` 直接导出的 540 秒演化曲线：

![30s 指标滞后 + 45s 冷启动：激进 HPA 锯齿振荡 vs 稳定窗收敛](assets/12-hpa-delay-oscillation/fig-03.svg)

下表提取两条支路在关键评估点的真实内部状态，逐拍还原红线四折返锯齿与绿线单步收敛的微观机理：

| 仿真时刻 | 流量 | 激进 HPA（`obs` / `ready` / `start` / 动作） | 稳定窗 HPA（`obs` / `obs_pods` / `ready` / `start` / 动作） | 关键动力学事件 |
|---|---|---|---|---|
| 60..90s | 320 | 0.62 / 4 / 0 / `hold` | 0.62 / 4.0 / 4 / 0 / `hold` | 30s 滞后 + 15s 对齐窗盲区 |
| 105s | 320 | 2.009 / 4 / 8 / +8 | 2.009 / 4.0 / 4 / 4 / +4 | 首次察觉；稳定窗限速首批 +4 |
| 120..135s | 320 | 2.00 / 4 / `16→24` / `+8, +8` | 2.00 / 4.0 / 4 / 8 / `+4, hold` | 激进盲视在途连下重单；稳定窗 `planned=12` 静默 |
| 150..165s | 320 | 2.004 / `12→20` / `34→36` / `+18, +10` | 2.004 / 4.0 / `8→12` / `4→0` / `hold` | 激进跨历元暴扩；稳定窗补齐 12 解过载（105s） |
| 195s | 320 | 0.665 / 30 / 12 / `-16 -> 30` | 0.997 / 8.0 / 12 / 0 / `hold` | 激进 18 新 Pod 就绪推至 46 同秒自杀 16 个 |
| 210..255s | 320 | `0.398→0.268` / `23→11→5→3` / 0 | 0.666 / 12.0 / 12 / 0 / `hold` | 激进滞后低载连环打折，折返 #1 砸穿至 3 pods |
| 270..300s | 320 | `0.726→2.682` / 3 / `1→14` | 0.668 / 12.0 / 12 / 0 / `hold` | 激进 3 pods 扛 320 爆 268% 过载，折返 #2 |
| 315..375s | 140 | `2.657→0.437` / `4→29→30` | `0.665→0.296` / 12.0 / 12 / 0 / `hold` | 流量已退潮，激进靠惯性二次冲顶 30 并同秒杀 21 |
| 390..420s | 140 | `0.207→0.116` / `13→3→2` / 0 | `0.293→0.291` / 12.0 / 12 / 0 / `hold` | 激进折返 #3 砸至 2 pods（容量 80），谷期自残 |
| 450..540s | 140 | `1.158→1.771` / `2→17` / 32 | 0.291 / 12.0 / `525s: -6 -> 6` / 0 | 激进折返 #4 再起波峰；稳定窗 525s 一步收至 6 |

逐刻日志揭示了三个极反直觉的细节：

1. **「刚就绪即被同秒处决」的隐形折损**：t=195s 与 t=375s 出现 `-16 -> 30` 与 `-21 -> 30`，是因 45s 前超发的在途副本在该秒集体就绪（瞬间推至 46 与 51），同刻执行的 `on_hpa_eval` 立刻将其截回上限 30。即便不计这 37 个同秒生死的隐形 Pod，仅算每秒末 `ready_pods` 差值总和，激进基线总变更也高达 123 pods（`8+8+8+2 + 7+12+6+2 + 1+4+9+12+1 + 17+10+1 + 2+3+4+6`），是稳定窗 14 pods（`4+4+6`）的 8.8 倍。
2. **「业务下班后控制器仍在自造 P0 事故」**：t=300s 流量已回落至 140 req/s（仅需 5–6 pods），激进 HPA 却靠前波积压的 268% 滞后高载记忆在 t=375s 二次冲顶 30 pods，随即又被 11.6% 冰点利用率一路砍到下限 2 pods（总容量仅 `80 req/s < 140 req/s`，利用率 175%），在平静的谷期时段（t=420..494s）硬生生给自己制造出 75 s 的第三轮过载，并于 t=495s 再次向上折返。
3. **稳定窗 HPA 退潮释放的精确时钟**：t=300s 流量回落后，因 30s 滞后直到 t=330s 评估点仍记录 `(330, 12)`。此后虽连续算出 5 或 6，但直至 t=510s（`510 - 330 = 180`）该高峰记录才到达窗口边缘；到 t=525s（`525 - 330 = 195 > 180`）滑出后，近 180s 最大值为 6，控制器执行唯一一次干净缩容 `12 -> 6`。

### 3.2 八组消融实验与 20 种子鲁棒性检验：戳破「单配稳定窗万能论」

运维经验常把 HPA 锯齿归咎于「忘了配 `stabilizationWindowSeconds`」。我们在同构 DES 内核上（`seed=42`，`lag=30s`，`cold_start=45s`）对四项治理机制做控制变量消融，并对官方双方案运行 `seeds=42..61` 共 20 组随机种子检验。

![八组消融实验与 20 种子实跑对照：哪条阻尼防线才是止振核心](assets/12-hpa-delay-oscillation/fig-04.svg)

图 4 彻底打破了三个常见误区：

- **误区一：「只加 180s 缩容稳定窗就能治本」（消融组 A）**：单加 180s 稳定窗确能像单向棘轮一样锁住向下暴跌（折返降至 1 次、过载压至 90 s），但它拦不住向上盲目超发——集群依然冲顶 30 pods（总变更 50 pods），在高峰与稳定窗内持续空转 2.5x 冗余算力。
- **误区二：「只要把启动中的 Pending Pod 计入总数，就不会过冲」（消融组 B）**：单靠 `planned = ready_pods + starting_pods` 虽抑制了 t=105..135s 的重复下单，但 t=150s 首批 8 个 Pod 就绪瞬间，新基数 12 撞上 30s 前旧读数 2.004 仍触发跨历元爆冲至 29 pods，随后跌穿，最终变更 82 pods、折返 4 次、过载仍高达 255 s。
- **误区三：「死区与稳定窗在单次阶跃里无关紧要」（消融组 C/D vs E/F/G）**：仅启用同历元对齐 `obs_pods * (obs_util / 0.70)`（消融组 C）便一刀把峰值从 30 pods 精准压回 12 pods、过载压至理论极小值 90 s；但无死区与稳定窗的 C、D 两组在 `t>=345s` 谷期仍受 `±4%` 抖动在 5/6 间牵引折返 3 次（变更 17 pods）。消融组 E（加死区与限速但无 180s 稳定窗）虽在单阶跃下恰好测得 `12 / 14 / 1 / 105 s`，但第 3.4 节双峰回弹实验将立证其一旦遭遇短谷反弹便会触发二次过载。
- **20 组随机种子稳定性扫描（`seeds=42..61`）**：连续 20 个种子上 `sim_hpa_oscillation` 全部 20/20 通过 4 项断言。激进基线全数失稳（峰值恒 30、折返恒 4、过载恒 255 s、总变更 122–124 pods，均值 123.45）；稳定窗 HPA 四项核心指标全零方差（12 pods / 14 pods / 1 次 / 105 s），证明锯齿相变源于结构性滞后而非随机巧合。

### 3.3 冷启动时延与指标滞后双维度扫参：检验物理下界

为覆盖轻量网关（15s 冷启）、中型 JVM/Python 服务（45–90s）直至大模型权重拉取（`120s+`，见 [AI-12｜大模型冷启动、权重分发与推理自动伸缩](https://zyaochen.github.io/sre-ai-infra/12-model-weight-distribution-scaling/)）的全谱系，我们在 `seed=42` 下执行两轮正交扫参：固定 `metric_lag=30s` 扫描 `cold_start ∈ [0, 120] s`，以及固定 `cold_start=45s` 扫描 `metric_lag ∈ [0, 90] s`。

![冷启动时延扫参（0–120s）：稳定窗 HPA 贴合线性物理下界，激进 HPA 陷入混沌过载带](assets/12-hpa-delay-oscillation/fig-05.svg)

图 5 与下方两张实跑对照表呈现出极具穿透力的规律：

| 冷启动 $`\tau_{\text{cold}}`$（固定 `lag=30s`） | 激进 HPA：峰值 / 变更 / 折返 / 过载 | 局部修复（无对齐无稳定窗）：变更 / 过载 | 稳定窗 HPA：峰值 / 变更 / 折返 / 过载 | 稳定窗理论下界 $`60 + \tau_{\text{cold}}`$ |
|---|---|---|---|---|
| 0 s（瞬时启动） | 30 / 179 pods / 7 次 / 199 s | 90 pods / 199 s | 12 / 14 pods / 1 次 / 61 s | 60 s |
| 15 s | 30 / 169 pods / 6 次 / 255 s | 104 pods / 226 s | 12 / 14 pods / 1 次 / 75 s | 75 s |
| 30 s | 30 / 166 pods / 5 次 / 256 s | 85 pods / 225 s | 12 / 14 pods / 1 次 / 90 s | 90 s |
| 45 s（主基线） | 30 / 123 pods / 4 次 / 255 s | 54 pods / 225 s | 12 / 14 pods / 1 次 / 105 s | 105 s |
| 60 s | 30 / 101 pods / 4 次 / 301 s | 47 pods / 120 s | 12 / 14 pods / 1 次 / 120 s | 120 s |
| 75 s | 30 / 65 pods / 3 次 / 196 s | 50 pods / 255 s | 12 / 14 pods / 1 次 / 135 s | 135 s |
| 90 s | 30 / 68 pods / 4 次 / 270 s | 47 pods / 285 s | 12 / 14 pods / 1 次 / 150 s | 150 s |
| 105 s | 30 / 87 pods / 4 次 / 300 s | 35 pods / 315 s | 12 / 14 pods / 1 次 / 165 s | 165 s |
| 120 s | 30 / 66 pods / 3 次 / 301 s | 16 pods / 180 s | 12 / 14 pods / 1 次 / 180 s | 180 s |

| 指标滞后 $`\tau_{\text{lag}}`$（固定 `cold_start=45s`） | 激进 HPA：峰值 / 变更 / 折返 / 过载 | 稳定窗 HPA：峰值 / 变更 / 折返 / 过载 | 稳定窗理论下界 $`75 + \tau_{\text{lag}}`$ |
|---|---|---|---|
| 0 s（实时观测） | 25 / 57 pods / 11 次 / 60 s | 12 / 14 pods / 1 次 / 75 s | 75 s |
| 15 s | 27 / 77 pods / 5 次 / 150 s | 12 / 14 pods / 1 次 / 90 s | 90 s |
| 30 s（主基线） | 30 / 123 pods / 4 次 / 255 s | 12 / 14 pods / 1 次 / 105 s | 105 s |
| 45 s | 30 / 110 pods / 3 次 / 301 s | 12 / 14 pods / 1 次 / 120 s | 120 s |
| 60 s | 30 / 109 pods / 3 次 / 241 s | 12 / 8 pods / 0 次 / 135 s | 135 s |
| 75 s | 30 / 82 pods / 2 次 / 270 s | 12 / 8 pods / 0 次 / 150 s | 150 s |
| 90 s | 30 / 63 pods / 2 次 / 300 s | 12 / 8 pods / 0 次 / 165 s | 165 s |

四条核心结论呼之欲出：

1. **双滞后各自充分诱发振荡**：哪怕 `cold_start = 0 s`，单靠 30s 指标滞后即可令激进 HPA 折返 7 次、变更高达 179 pods、过载 199 s（瞬时启动反而缩短振荡周期、加快拍打频率）；反之哪怕 `metric_lag = 0 s`，单靠 45s 冷启动亦令其冲顶 25 pods、抽搐折返 11 次。
2. **非线性相位拍频制造混沌调参陷阱**：激进 HPA 在 `cold_start = 60s → 75s → 105s` 时过载竟呈 `301s → 196s → 300s` 非单调跳动，局部修复组亦在 60s 凹陷至 120s 又在 105s 反扑至 315s。这是锯齿周期与 240s 峰宽发生相位拍频的结果——靠一次压测碰运气调参极易在换个波宽后全线崩溃。
3. **稳定窗 HPA 精确收敛于线性物理下界**：全部 16 个扫参点上，绿色曲线毫无偏差地贴合 $`60 + \tau_{\text{cold}}`$ 与 $`75 + \tau_{\text{lag}}`$（0s 点为 61s 属边界秒计入），峰值恒为 12 pods，彻底剥离所有二次振荡过载（表二 `lag >= 60s` 时因高峰记忆加 180s 稳定窗越过 540s 终态，呈 8 pods 变更与 0 折返）。

### 3.4 缩容稳定窗扫参与「抗抖动 vs 算力冗余」帕累托边界

为回答「稳定窗究竟该设多长」，我们在原单阶跃（对照未对齐基数变体 `NO_OBS_ALIGN`）与双峰回弹工况（`double_dip`：t=60..210s 为 320，t=210..270s 短暂回落 60s 至 140，t=270..390s 反弹回 320，t=390..540s 退潮）下，扫描 `stab_window ∈ [0, 300] s`（`seed=42`，`lag=30s`，`cold_start=45s`）：

| 缩容稳定窗 $`W_{\text{down}}`$ | 单阶跃·无对齐（峰/变/折/过载） | 双峰·完整稳定窗（过载/变/折） | 双峰均副本 / Pod-秒 | 动力学诊断 |
|---|---|---|---|---|
| 0 s | `23 / 54 / 4 / 225 s` | `195 s / 26 / 3` | 7.28 / 3,936 | 短谷误缩至 6，反弹再挨 90s 过载 |
| 30 s | `24 / 39 / 1 / 105 s` | `180 s / 26 / 3` | 7.94 / 4,296 | 窗短于 60s 短谷，反弹前误裁雪崩 |
| 60 s（拐点） | `24 / 39 / 1 / 105 s` | `105 s / 14 / 1` | 9.16 / 4,956 | 跨过短谷，二次过载归零，算力 +15.4% |
| 90 s | `24 / 38 / 1 / 105 s` | `105 s / 14 / 1` | 9.49 / 5,136 | 过载保持 105 s，退潮多留 30s 高位 |
| 120 s | `24 / 38 / 1 / 105 s` | `105 s / 8 / 0` | 9.67 / 5,232 | 覆过尾段观测期，零折返保留 12 pods |
| 180 s（基线） | `24 / 38 / 1 / 105 s` | `105 s / 8 / 0` | 9.67 / 5,232 | 抵御 3 分钟短谷，兼顾稳态与释放 |
| 300 s（K8s 默认） | `24 / 26 / 1 / 105 s` | `105 s / 8 / 0` | 9.67 / 5,232 | 强抗回弹，退潮算力释放延后 5 分钟 |

在完成历元对齐与在途计数的稳定窗 HPA 下，只要 $`W_{\text{down}}`$ 跨过短谷宽度 $`T_{\text{lull}} = 60\text{ s}`$，双峰二次过载即断崖归零；生产落地则建议按保守上界 $`\max(T_{\text{lull}},\, 2(\tau_{\text{lag}} + \tau_{\text{cold}})) = 150\text{ s}`$（默认 180 s）留足非对齐振荡裕量，继续拉长只增加退潮算力滞留——这与 Google Autopilot（EuroSys 2020）以滑动峰值记忆与非对称缓慢缩容、将生产 Slack 从 46% 压至 23% 的实践完全一致[[16]](https://research.google/pubs/autopilot-workload-autoscaling-at-google-scale/)。

### 3.5 反直觉的 FinOps 陷阱：为何振荡失控的 HPA 看起来更「省钱」

主基线（`cold_start=45s`, `lag=30s`）下，激进 HPA 全周期平均仅占 8.82 pods（`4,772 Pod-秒`），稳定窗 HPA 占 9.49 pods（`5,134 Pod-秒`）——失控版本在报表上反而显得「省了 7.1%」（`cold_start=120s` 时为 7.18 vs 8.38 pods，看似省 14%）。但那 7% 是激进 HPA 在高峰误缩成 3 pods、谷期误缩成 2 pods、拿 255 s 严重过载与 8.8x 启停颠簸硬抠出来的虚假省钱。评审校验机制必须同时盯住过载秒数、峰值超调与副本抖动三项瞬态红线。

---

## 第 4 章 · 模型抽象边界与落到真实生产的保护机制

将仿真结论落地到真实生产集群前，必须先诚实标定模型省略了哪些物理耦合，再将四重阻尼精准映射到云原生生态组件与架构防线。

### 4.1 `hpa_oscillation` 模型的五条抽象边界

| 抽象维度 | 模型简化 | 生产环境偏差与放大风险 |
|---|---|---|
| 单 Pod 过载曲线 | 线性容量，过载不降低有效吞吐 | 利用率越过 90%–100% 会触发线程争用、Full GC 与重试放大（见 `VER-09`），扩齐后仍可能锁死亚稳态 |
| 冷启动时延分布 | 定长 45 s，假设节点池随时有空槽 | 超出节点池触发 Cluster Autoscaler / Karpenter 买机，$`\tau_{\text{cold}}`$ 跳至 120–300 s[[7]](https://github.com/kubernetes/autoscaler/tree/master/cluster-autoscaler)[[8]](https://karpenter.sh/docs/concepts/nodepools/)，并发拉镜易拖慢制品库 |
| 缩容停机与预热 | 缩容瞬时生效，未计优雅排空与预热损失 | 受 `preStop` / `terminationGracePeriodSeconds` 约束，缩掉「熟 Pod」后反弹新扩「生 Pod」前 60s 吞吐仅剩 30%–50%（见 [RT-17](https://zyaochen.github.io/sre-runtime/17-graceful-shutdown-startup-probes/)） |
| 指标真值失真 | 假设 `util_history` 忠实反映负载 | 上游丢包、网关 502 或下游死锁致后端 CPU 暴跌，裸 CPU 驱动 HPA 误判低峰反向缩容[[11]](https://slack.engineering/slacks-outage-on-january-4th-2021/) |
| 单控制器孤立 | 仅建模单一 HPA 环路 | 与 VPA、Cluster Autoscaler、网格异常摘除共享指标或在相近频段争夺副本会诱发跨控制器共振[[1]](https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/) |

### 4.2 从仿真机制映射到真实生产组件与配置保护机制

#### 1. 在 Kubernetes HPA v2 中固化非对称 `behavior` 保护机制

Kubernetes `autoscaling/v2` 与 KEP-853 原生提供 `behavior.scaleUp` / `scaleDown` 策略[[14]](https://kubernetes.io/docs/reference/kubernetes-api/autoscaling/horizontal-pod-autoscaler-v2/)[[15]](https://github.com/kubernetes/enhancements/tree/master/keps/sig-autoscaling/853-configurable-hpa-scale-velocity)。在线核心服务应显式声明非对称阻尼配置：

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: checkout-api
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: checkout-api
  minReplicas: 4
  maxReplicas: 24
  behavior:
    scaleUp:
      stabilizationWindowSeconds: 0
      selectPolicy: Max
      policies:
        - type: Pods
          value: 4
          periodSeconds: 15
        - type: Percent
          value: 50
          periodSeconds: 30
    scaleDown:
      stabilizationWindowSeconds: 180
      selectPolicy: Min
      policies:
        - type: Percent
          value: 20
          periodSeconds: 60
```

上述配置与仿真治理支路逐一对应：`scaleUp` 保持 0s 响应窗口并限速每 15s 至多 +4 pods；`scaleDown` 锁定 180s（剧烈波动业务保留默认 300s）滑动最大值窗口并配 `selectPolicy: Min`（每分钟最多缩 20%），彻底杜绝单拍暴砍。同时应配合 HPA 的 `--horizontal-pod-autoscaler-cpu-initialization-period`（默认 5m）、`--horizontal-pod-autoscaler-initial-readiness-delay`（默认 30s）[[1]](https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/)[[17]](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale-walkthrough/) 以及云主机组的 AWS `DefaultInstanceWarmup`[[13]](https://docs.aws.amazon.com/autoscaling/ec2/userguide/ec2-auto-scaling-default-instance-warmup.html)，把热身中的新实例隔离在指标决策分母之外。

#### 2. 压缩传感滞后并升级为前馈绝对负荷信号

切忌把 HPA `sync-period` 调得远小于指标采集滞后——这只会空耗 API Server 配额并放大相位错配。正确路径是缩短基础采集链路（如将 Metrics Server `--metric-resolution` 设为 15s[[2]](https://github.com/kubernetes-sigs/metrics-server)，核对 Prometheus `scrape_interval`、`rate()` 窗口群延迟与 Prometheus Adapter 缓存之和[[3]](https://prometheus.io/docs/prometheus/latest/configuration/configuration/)[[4]](https://prometheus.io/docs/prometheus/latest/querying/functions/)[[5]](https://github.com/kubernetes-sigs/prometheus-adapter)，绝不拿 `rate([5m])` 喂给 15s 周期 HPA），并尽量按消融组 C 的启示切向绝对负荷前馈信号：异步消费侧用 KEDA 按 Kafka Lag / 队列深度扩缩[[12]](https://keda.sh/docs/latest/concepts/)；同步在线服务侧借鉴 Knative KPA 的并发度驱动与 60s Stable / 6s Panic 双窗切换，兼得抗锯齿与突发快扩[[18]](https://knative.dev/docs/serving/autoscaling/kpa-specific/)。

#### 3. 压缩冷启动黑箱与多控制器解耦

- **容器与节点双层降冷启**：配置独立 `startupProbe` 与 `readinessProbe` 在摘流期完成连接池与本地缓存预热[[6]](https://kubernetes.io/docs/concepts/workloads/pods/probes/)；用低优先级 Pause 占位 Pod 保留热节点缓冲池，或以 Karpenter 替代传统 Cluster Autoscaler 压缩买机时延，并配置 `consolidateAfter` 防止节点级反复震荡[[7]](https://github.com/kubernetes/autoscaler/tree/master/cluster-autoscaler)[[8]](https://karpenter.sh/docs/concepts/nodepools/)。
- **跨控制器正交隔离与时间尺度分离**：严禁 HPA 与 VPA 共享同一 CPU/内存指标互相拔河[[1]](https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/)；外环稳定时间至少设为内环的 3–5 倍（毫秒级入口限流 → 180–300s Pod 缩容稳定窗 → 5–15m 节点回收窗）；核心链路设稳妥的 `minReplicas` 地板并叠加「高 5xx 错误率时冻结缩容」防线，封死 Slack 2021 类反向缩容风险[[11]](https://slack.engineering/slacks-outage-on-january-4th-2021/)。

#### 4. 承认反应式极限：三层跨时间尺度协同备用保护

面对快于物理下界 $`\tau_{\text{lag}} + \tau_{\text{cold}}`$ 的整点秒杀或切流洪峰，任何纯反应式 HPA 都不可能在前 90 s 保住 SLO，必须由三层防线分工承接：分钟至小时尺度靠定时预热与预测扩缩（如 Google Autopilot 历史周期预置[[16]](https://research.google/pubs/autopilot-workload-autoscaling-at-google-scale/)，见 [CTL-10｜预测式扩缩与容量缓冲](https://zyaochen.github.io/sre-control/10-predictive-scaling-headroom/)）；秒至分钟尺度由本章四重阻尼 HPA 稳态追踪，并在大促前将实测滞后与历史流量代入 `tools/sim.py hpa_oscillation` 同构模型做离线扫参校验机制；毫秒至秒尺度则由静态 `headroom` 与入口自适应并发限制（见下一篇 `VER-13`）兜住有效吞吐，为冷启动赢得宝贵的 60–120 s 缓冲窗。

![生产环境自动扩缩防振荡选型与调参决策树](assets/12-hpa-delay-oscillation/fig-06.svg)

图 6 将上述判断收束为一张面向架构评审的选型决策树，明确标出了「盲目调小 `sync-period`」这一高频反模式。

### 4.3 延伸阅读与跨书索引

- **控制与自动扩缩体系**：[CTL-09｜自动扩缩控制环](https://zyaochen.github.io/sre-control/09-autoscaling-loops/)、[CTL-04｜控制器振荡与稳定性](https://zyaochen.github.io/sre-control/04-oscillation-stability/)、[CTL-10｜预测式扩缩与容量缓冲](https://zyaochen.github.io/sre-control/10-predictive-scaling-headroom/)。
- **公开事故复盘与白板推演**：[PM-13｜Slack 2021 复工瘫痪与反向缩容](https://zyaochen.github.io/outage-anatomy/13-slack-2021-tgw-metastable/)、[PM-08｜AWS us-east-1 2021 自动扩缩风暴](https://zyaochen.github.io/outage-anatomy/08-aws-useast1-2021-network-auto/)、[DRILL-05｜重试亚稳态、HPA 振荡与熔断器五题推演](https://zyaochen.github.io/sre-review-drills/05-metastable-control-loops/)。
- **冷启动预热与大模型弹性**：[RT-17｜优雅启动、预热与零中断停机](https://zyaochen.github.io/sre-runtime/17-graceful-shutdown-startup-probes/)、[AI-12｜大模型冷启动、权重分发与推理自动伸缩](https://zyaochen.github.io/sre-ai-infra/12-model-weight-distribution-scaling/)。

---

## 参考文献

[1] Kubernetes Documentation — Horizontal Pod Autoscaling: Algorithm Details, Tolerance, and Scaling Policies [https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/](https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/)

[2] Kubernetes SIG Instrumentation — Metrics Server Repository & Scraping Resolution [https://github.com/kubernetes-sigs/metrics-server](https://github.com/kubernetes-sigs/metrics-server)

[3] Prometheus Documentation — Configuration (`scrape_interval` & `evaluation_interval`) [https://prometheus.io/docs/prometheus/latest/configuration/configuration/](https://prometheus.io/docs/prometheus/latest/configuration/configuration/)

[4] Prometheus Documentation — Querying Functions (`rate()` & `irate()` Window Smoothing) [https://prometheus.io/docs/prometheus/latest/querying/functions/](https://prometheus.io/docs/prometheus/latest/querying/functions/)

[5] Kubernetes SIG Instrumentation — Prometheus Adapter for Kubernetes Metrics APIs [https://github.com/kubernetes-sigs/prometheus-adapter](https://github.com/kubernetes-sigs/prometheus-adapter)

[6] Kubernetes Documentation — Liveness, Readiness, and Startup Probes [https://kubernetes.io/docs/concepts/workloads/pods/probes/](https://kubernetes.io/docs/concepts/workloads/pods/probes/)

[7] Kubernetes Autoscaler — Cluster Autoscaler Repository & Node Provisioning Latency [https://github.com/kubernetes/autoscaler/tree/master/cluster-autoscaler](https://github.com/kubernetes/autoscaler/tree/master/cluster-autoscaler)

[8] Karpenter Documentation — NodePools Provisioning & Consolidation Controls [https://karpenter.sh/docs/concepts/nodepools/](https://karpenter.sh/docs/concepts/nodepools/)

[9] Hellerstein, J. L., Diao, Y., Parekh, S., & Tilbury, D. M. — *Feedback Control of Computing Systems*, Wiley-IEEE Press, 2004 [https://www.wiley.com/en-us/shop/general-introductory-electrical-electronics-engineering/feedback-control-of-computing-systems-p-9780471266372](https://www.wiley.com/en-us/shop/general-introductory-electrical-electronics-engineering/feedback-control-of-computing-systems-p-9780471266372)

[10] Åström, K. J., & Murray, R. M. — *Feedback Systems: An Introduction for Scientists and Engineers*, Princeton University Press [https://www.cds.caltech.edu/~murray/books/AM08/pdf/fbs-public_24Jul2020.pdf](https://www.cds.caltech.edu/~murray/books/AM08/pdf/fbs-public_24Jul2020.pdf)

[11] Slack Engineering — *Slack's Outage on January 4th 2021* [https://slack.engineering/slacks-outage-on-january-4th-2021/](https://slack.engineering/slacks-outage-on-january-4th-2021/)

[12] KEDA Documentation — Kubernetes Event-driven Autoscaling Concepts & Architecture [https://keda.sh/docs/latest/concepts/](https://keda.sh/docs/latest/concepts/)

[13] AWS Documentation — Amazon EC2 Auto Scaling Default Instance Warmup [https://docs.aws.amazon.com/autoscaling/ec2/userguide/ec2-auto-scaling-default-instance-warmup.html](https://docs.aws.amazon.com/autoscaling/ec2/userguide/ec2-auto-scaling-default-instance-warmup.html)

[14] Kubernetes API Reference — HorizontalPodAutoscaler v2 (`autoscaling/v2`), `behavior` & `stabilizationWindowSeconds` [https://kubernetes.io/docs/reference/kubernetes-api/autoscaling/horizontal-pod-autoscaler-v2/](https://kubernetes.io/docs/reference/kubernetes-api/autoscaling/horizontal-pod-autoscaler-v2/)

[15] Kubernetes SIG Autoscaling — KEP-853: Configurable HPA Scale Velocity [https://github.com/kubernetes/enhancements/tree/master/keps/sig-autoscaling/853-configurable-hpa-scale-velocity](https://github.com/kubernetes/enhancements/tree/master/keps/sig-autoscaling/853-configurable-hpa-scale-velocity)

[16] Rzadca, K., Findeisen, P., Świderski, J., et al. — *Autopilot: Workload Autoscaling at Google*, EuroSys 2020 [https://research.google/pubs/autopilot-workload-autoscaling-at-google-scale/](https://research.google/pubs/autopilot-workload-autoscaling-at-google-scale/)

[17] Kubernetes Documentation — HorizontalPodAutoscaler Walkthrough [https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale-walkthrough/](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale-walkthrough/)

[18] Knative Documentation — Configuring the Knative Pod Autoscaler (KPA Stable/Panic Windows) [https://knative.dev/docs/serving/autoscaling/kpa-specific/](https://knative.dev/docs/serving/autoscaling/kpa-specific/)

---

上一篇：[VER-11](./11-cache-stampede-coalescing.md) · [目录](./README.md) · 下一篇：[VER-13](./13-circuit-breaker-adaptive-limit.md)
