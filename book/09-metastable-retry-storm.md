# VER-09｜离散事件仿真｜亚稳态重试风暴相变：滞回曲线、退避抖动与重试预算仿真

> 均值排队公式告诉你，60% 利用率的服务在 20 秒慢查询结束之后会自动恢复如初；但一旦客户端叠加了无界 3 次重试，离散事件仿真会在 t=30s 之后拉出一条触目惊心的水平死线：故障已经彻底消失，系统却永久锁死在 `P99 = 495.0 ms` 与 0.0% 有效吞吐。只有把时间步进队列、超时僵尸工作与令牌桶重试预算放进确定性仿真器里实跑，才能看清滞回相变的精确悬崖，并证明为何单靠指数退避抖动无法打破持续过载。

## 核心结论

- **瞬态故障可以诱发永久锁死（亚稳态滞回）**：在 `tools/sim.py retry_storm`（`seed=42`）的 10 槽服务端模型中，稳态流量 500 req/s 仅占健康容量 833.3 req/s 的 60%（$`\rho_0 = 0.60`$）。只要在 t=10..30s 注入 20 秒的 3 倍慢查询故障，无界 3 次重试就会把等待队列锁死在上限 280（满队排空时延 `336 ms > 120 ms` 超时）；t=30s 故障消失后，恢复后期（t=50..80s）平均 P99 仍死锁在 495.0 ms（$`4 \times 120 + 3 \times 5\text{ ms}`$），Goodput 为 0.0%，全周期共制造 104,507 次重试（恢复后期 45,004 次）。
- **单靠指数退避与 Full Jitter 挡不住持续亚稳态**：消融实验表明，去掉重试预算、仅保留 Full Jitter 退避时，恢复后期 Goodput 仍为 0.0%，总重试仍达 103,462 次（恢复后期 44,704 次），P99 甚至因退避拉长升至 788.82 ms。退避抖动只打散时间轴上的同步尖峰，并不削减稳态重试到达率，有效负载依然维持在 2000 req/s（2.4x 健康容量）。
- **重试预算是切断正反馈的必要条件，相变临界点满足 $`b_{\text{crit}} = 1/\rho_0 - 1`$**：叠加 10% 令牌桶重试预算与 Full Jitter 后，系统在故障结束约 3 秒内排空队列，恢复后期 P99 降至 55.9 ms、Goodput 恢复 100.0%，总重试压至 1,069 次（恢复后期仅 1 次），在 20 组连续随机种子（`seeds=42..61`）上 20/20 零失手。扫参进一步验证：$`\rho_0 = 0.60`$ 时相变悬崖在 60%–70%（理论 66.7%）；$`\rho_0 = 0.80`$ 时悬崖左移至 25%–30%（理论 25.0%）。
- **陷入无预算滞回锁死后，撤回故障无济于事，必须深度弃载跨过逃逸阈值**：无故障时系统可平稳承载 750 req/s（$`\rho = 0.90`$，Goodput 100.0%）；一旦锁入无界 3 次重试亚稳态，即便入口降到 250 req/s（$`\rho = 0.30`$）仍锁死在 495.0 ms 与 0.0% Goodput。必须将流量强行压至 $`\lambda_{\text{escape}} < C_{\text{healthy}}/(1+k) \approx 208.3\text{ req/s}`$（降载超 55%）排空队列才能逃逸。
- **生产防线需四层耦合**：线上治理必须把幂等边界收口、单层重试禁止逐跳 $`(1+k)^d`$ 叠乘、10%–20% 动态重试预算 + Full Jitter 以及服务端 Deadline 取消 + LIFO/CoDel 队列保护组合落地。

### 本章验证档案卡

| 维度 | 实跑与验证明细 |
|---|---|
| 验证轴与方法 | 离散事件仿真（DES，纯 Python 标准库优先队列内核 `DESEngine`，确定性 PRNG） |
| 可执行载体与命令 | `python3 tools/sim.py retry_storm --json` / `--export-plot figures/09-metastable-retry-storm/03.json` |
| 核心模型参数 | `servers=10`，`max_queue=280`，健康服务均值 12 ms（833.3 req/s），故障窗 t=10..30s 降速至 36 ms（277.8 req/s），新鲜到达 500 req/s（$`\rho_0=0.60`$），单次超时 120 ms |
| Buggy 基线指标（`seed=42`） | 无界 3 次重试 + 5 ms 固定退避：恢复后期 P99 = 495.0 ms，Goodput = 0.0%，总重试 104,507 次（恢复后 45,004 次） |
| Fixed 治理指标（`seed=42`） | Full Jitter + 10% 令牌桶预算（`+0.10/req`，桶深 20）：恢复后期 P99 = 55.9 ms，Goodput = 100.0%，总重试 1,069 次（恢复后 1 次） |
| 多随机种子稳定性 | `seeds=42..61` 共 20 组独立种子 20/20 通过断言；Fixed 恢复后期 P99 区间 52.94–56.13 ms（均值 54.63 ms） |
| 关键解析相变界 | 预算自愈上限 $`b_{\text{crit}} = 1/\rho_0 - 1`$；无预算滞回逃逸上限 $`\lambda_{\text{escape}} < C_{\text{healthy}}/(1+k)`$ |
| 模型抽象边界 | 稳态泊松到达、指数无记忆服务时间、单跳全局令牌桶、未建模服务端主动取消与多跳连接池耦合（见第 4 章） |

---

## 第 1 章 · 问题背景与均值排队模型的盲区

在大规模分布式系统的事故史上，最让值班工程师感到挫败的一类故障，往往发生在「根因已经被修复之后」。网络链路抖动明明只持续了十几秒，慢 SQL 索引明明已经回滚，某个下游可用区的丢包也已经彻底清零，但监控大盘上的报错率依然死死钉在 100%，P99 延迟像被水泥浇筑一样横在超时线之上纹丝不动。重启一两台无状态实例毫无作用，甚至把故障触发源从拓扑里彻底摘除，整个集群依旧像陷入泥沼一样无法自拔，直到值班团队狠心切断大半入口流量、让系统静默冷却几十秒后，绿灯才突然一齐亮起。

2021 年 HotOS 论文 *Metastable Failures in Distributed Systems* 首次把这种现象抽离出统一的工程模型，命名为亚稳态故障（Metastable Failure）[[1]](https://sigops.org/s/conferences/hotos/2021/papers/hotos21-s11-bronson.pdf)。次年 OSDI 2022 的实证研究 *Metastable Failures in the Wild* 系统梳理了工业界 22 起公开的重大停机复盘，指出亚稳态故障具有共同的三段式生命周期：系统平时处于看似安全却存在隐患的脆弱态（Vulnerable State），某次短暂扰动充当触发器（Trigger）把系统推入劣化态，随后系统内部的某种负效反馈机制充当维持效应（Sustaining Effect），即便原始触发器完全撤除，维持效应也会源源不断地制造额外工作量或压低有效容量，把系统长久锁死在故障态[[2]](https://www.usenix.org/system/files/osdi22-huang-lexiang.pdf)。在所有已解剖的真实维持效应里，客户端重试引发的工作量放大（Work Amplification）长期高居榜首。

### 1.1 为什么稳态排队论与单元测试会集体失明

当一个团队在架构评审会上评估某项核心接口的容量时，最常用的工具是教科书里的 M/M/c 稳态排队公式或简单的均值容量估算。假设我们面对这样一组再寻常不过的配置：后端服务拥有 $`c = 10`$ 个并发工作槽，健康状态下平均单次处理耗时 $`E[S] = 12\text{ ms}`$，因此单集群理论吞吐上限为：

$$C_{\text{healthy}} = \frac{c}{E[S]} = \frac{10}{0.012\text{ s}} \approx 833.33\text{ req/s}$$

线上常规业务的新鲜请求到达率是 $`\lambda_{\text{fresh}} = 500\text{ req/s}`$，稳态利用率仅为：

$$\rho_0 = \frac{\lambda_{\text{fresh}}}{C_{\text{healthy}}} = \frac{500}{833.33} = 0.60$$

单看这组数字，任何传统容量评审都会亮起绿灯。根据 Erlang-C 公式，一个利用率 60% 的 M/M/10 队列，请求需要排队的概率仅约 10.1%，平均排队等待时间只有不到 1 毫秒，端到端响应时间的 99 分位也仅仅落在 55 毫秒上下。团队顺手给客户端 SDK 配上了业界看似「稳健」的默认容错策略：单次 RPC 超时设为 120 ms（大约是健康 P99 的两倍多），超时后自动重试最多 3 次，每次重试间隔 5 ms 以快速掩盖偶发丢包。

在单元测试和常规集成测试里，这套配置不仅毫无破绽，甚至表现优异：

- **功能单测只看单请求路径**：Mock 下游第一次返回超时、第二次返回 200 OK，测试断言「客户端在 130 ms 内成功拿回结果」，重试机制漂亮地提升了单请求的局部可用性。
- **稳态压测只看无故障工况**：在 500 req/s 的稳态流量下持续压测半小时，队列几乎为空，极少触发超时，重试比率趋近于零，压测报告得出「系统余量充足，支持 1.6 倍突发」的乐观结论。
- **静态排队模型假设到达率与系统状态无关**：经典 M/M/c 模型默认到达过程 $`\lambda`$ 是独立于队列长度 $`L`$ 的外生泊松流，且服务完成即贡献有效吞吐。它完全忽略了两个在真实工程里普遍存在的耦合项——一是超时后由客户端注入的内生重试流 $`\lambda_{\text{retry}}(W_q)`$，二是服务端仍在消耗算力处理已超时请求的僵尸工作（Zombie Work）[[3]](https://sre.google/sre-book/addressing-cascading-failures/)。

### 1.2 触发效应与维持效应的完整完整链路

只要把视角从静态均值切换到瞬态时间线，上述看似无懈可击的 60% 利用率系统就会暴露出一个致命的非线性正反馈环路。假设在某个瞬间（比如 t=10s），下游数据库发生了一次短暂的计划跳变、锁竞争或垃圾回收停顿，导致服务端平均处理耗时从 12 ms 退化到 36 ms，持续仅仅 20 秒后于 t=30s 彻底恢复。

在这短短 20 秒内，后端真实处理能力骤降为原来的三分之一：

$$C_{\text{fault}} = \frac{10}{0.036\text{ s}} \approx 277.78\text{ req/s} < 500\text{ req/s}$$

到达率超过处理能力，服务端等待队列迅速累积。在我们的仿真模型中，服务端配有一个容量为 `max_queue = 280` 的有界 FIFO 队列（现实中的 Tomcat `acceptCount`、Netty 业务线程池队列或 gRPC 服务端缓冲队列都扮演同样角色）。当这 280 个排队槽位在不到 2 秒内被填满后，一场不可逆的相变就完成了点火：

![20 秒慢查询故障消失后，无界重试如何在满队列中自我锁死](assets/09-metastable-retry-storm/fig-01.svg)

图 1 完整勾勒了触发效应向维持效应交接的时空链条。关键的转折点发生在 t=30s 故障消失的那一秒——此时服务端每个工作槽已经恢复到健康的 12 ms 处理速度，总服务速率重新回到 833.33 req/s。但是，排在 280 个有界队列尾部的任何一笔新到达请求，即便在满负荷健康处理下，光排队等待出队就需要：

$$W_{q,\text{full}} = \frac{Q_{\max}}{C_{\text{healthy}}} = \frac{280}{833.33\text{ req/s}} = 336\text{ ms}$$

这个数字是客户端 120 ms 单次超时阈值的 2.8 倍。更糟糕的是，客户端在 120 ms 时虽然单方面放弃等待并立即发起重试，服务端队列里的旧请求却没有被同步摘除。它们继续排满 336 ms 后进入 10 个业务工作槽，消耗掉宝贵的 CPU 与 I/O，最后把一份客户端早已丢弃的僵尸响应发回空网络[[4]](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/)。

于是，整个系统陷入了自持死循环：

1. 因为队列满载 280，排队耗时 `336 ms > 120 ms`，每一笔进入队列的尝试几乎注定超时失败（有效失败概率 $`p_{\text{fail}} \to 1`$）。
2. 因为客户端配置了无界 3 次重试，每笔失败的新鲜请求一共向服务端发送 1 次初始请求 + 3 次重试，共 4 次尝试。
3. 有效到达率被放大为 $`\lambda_{\text{eff}} = (1 + 3) \times 500 = 2000\text{ req/s}`$，是健康容量 833.33 req/s 的 2.4 倍。
4. 哪怕超出 280 队长的多余请求被服务端当场丢弃，每秒涌入的 2000 次尝试也绰绰有余地把队列持续灌满到 280，使排队时延永远停留在 336 ms，无法降回 120 ms 超时线以下。

这就构成了亚稳态故障最反直觉的物理特征：在同一套系统参数、同一组健康硬件和同一水平 500 req/s 业务流量下，系统同时存在两个稳定平衡点（Bistability）——一个是排队接近于零、P99 约 55 ms、有效吞吐 100% 的健康平衡点；另一个是队列锁死在 280、P99 锁死在 495 ms、有效吞吐 0% 的故障平衡点[[5]](https://brooker.co.za/blog/2021/05/24/metastable.html)。两个平衡点之间横亘着一道势垒，一次短暂的 20 秒扰动就能把系统推过山脊滚进故障深坑；而一旦落坑，撤除最初的扰动并不会让它自动爬回山脊。

在真实工业界事故里，这种滞回锁死并不罕见。2021 年 1 月 4 日 Slack 复工日瘫痪事故中，云厂商 Transit Gateway 的短暂丢包先充当了触发器，引发健康检查失败与客户端重连重试放大，随后资源供给与负载均衡控制环路的滞后又构成维持效应，即便底层网络丢包早已消除，系统仍在亚稳态里持续挣扎了数小时[[6]](https://slack.engineering/slacks-outage-on-january-4th-2021/)。这类问题在《世界级生产事故解剖录》的 [PM-13｜Slack 2021 复工瘫痪与资源供给亚稳态](https://zyaochen.github.io/outage-anatomy/13-slack-2021-tgw-metastable/) 与《SRE 控制工程》的 [CTL-03｜亚稳态故障：触发与维持效应、迟滞环与降载深度](https://zyaochen.github.io/sre-control/03-metastable-failures/) 中都有从事故复盘与控制论视角的剖析；本章其余部分将把这套动力学翻译成逐行可执行的离散事件代码，亲手把相变曲线与临界阈值跑出来。

---

## 第 2 章 · 离散事件动力学建模

要把「重试风暴的滞回锁死」从定性故事推进到机器可复现的定量证明，我们需要一个不依赖任何第三方仿真框架、且在不同 Python 版本间比特级确定性一致的离散事件仿真器。本仓库的 `tools/sim.py` 提供了统一内核 `DESEngine` 以及面向本章的子命令 `retry_storm`。本节按代码结构逐层拆解其事件队列机制、重试放大状态机、Full Jitter 指数退避公式以及 10% 令牌桶重试预算的数学约定。

### 2.1 `DESEngine` 确定性离散事件内核

传统时间步进仿真（Time-Stepping Simulation）每隔固定步长 $`\Delta t`$ 扫描一次全系统状态，不仅在高并发微秒级事件下算力浪费严重，还容易因为步长离散化把同一毫秒内的超时与响应到达揉成一团。离散事件仿真（Discrete Event Simulation, DES）直接跳过空闲时段，用最小堆（`heapq`）维护按时间戳排序的未来事件表（Future Event List），每次弹出全局最早事件、将仿真时钟 `self.now` 推进到该事件时刻并执行回调。

在 `tools/sim.py` 中，`DESEngine` 的核心调度逻辑只有不到 40 行纯标准库代码：

```python
class DESEngine:
    def __init__(self, seed: int = 42) -> None:
        self.seed = int(seed)
        self.now: float = 0.0
        self.rng = random.Random(self.seed)
        self._seq: int = 0
        self._queue: list[tuple[float, int, Callable[[], None]]] = []

    def schedule_at(self, time: float, fn: Callable[[], None]) -> None:
        t = max(time, self.now)
        self._seq += 1
        heapq.heappush(self._queue, (t, self._seq, fn))

    def schedule_in(self, delay: float, fn: Callable[[], None]) -> None:
        self.schedule_at(self.now + max(0.0, delay), fn)
```

这段内核包含三处保障确定性的设计：

1. **单调序列号 `_seq` 打破同时间戳平局**：入堆元组为 `(t, self._seq, fn)`，同毫秒事件按 `_seq` 严格 FIFO 排序，不比较回调内存地址，消除进程地址随机化带来的非确定性。
2. **仅从 53 位浮点 `self.rng.random()` 派生随机分布**：手工用反变换构造 `exp(rate)` 与 `uniform(lo, hi)`，确保 Python 3.9 到 3.12 在相同 `seed` 下输出比特级一致的轨迹。
3. **非倒退时钟钳位 `max(time, self.now)`**：防止浮点舍入或负延迟令虚拟时钟倒流，保障因果偏序单调。

### 2.2 `tools/sim.py retry_storm` 的事件状态机与僵尸工作建模

在 `tools/sim.py` 的 `_run_retry_variant` 函数中，一个请求从诞生到终结被拆解为四类相互调度的离散事件：`on_fresh`（新鲜请求泊松到达）、`send_attempt`（客户端投递第 $`k`$ 次尝试，$`k \in \{0, 1, 2, 3\}`$）、`finish`（服务端槽位完成本次尝试并拉取下一条排队尝试）以及 `on_timeout`（客户端等待 120 ms 后触发的超时定时器）。

先看服务端槽位与有界队列的真实代码逻辑：

```python
    def start_attempt(attempt_start: float, req: dict[str, Any]) -> None:
        nonlocal busy
        busy += 1
        st = svc_time()

        def finish() -> None:
            nonlocal busy
            busy -= 1
            if (eng.now - attempt_start) <= timeout_s and not req["done"]:
                complete_req(req, success=True)
            if wait_q:
                na, nr = wait_q.popleft()
                start_attempt(na, nr)

        eng.schedule_in(st, finish)
```

注意 `finish()` 内部的条件判断 `if (eng.now - attempt_start) <= timeout_s and not req["done"]`。这里精准刻画了真实分布式系统中最常见、也最致命的「无服务端主动取消（No Server-Side Cancellation）」语义：

- **队列满时的静默丢弃（Tail Drop）**：在 `send_attempt` 中，当 10 个服务端槽位全忙且 `len(wait_q) >= max_queue`（280）时，新尝试既不入队也不立刻返回快速失败错误，而是被队列丢弃，客户端必须傻等到 120 ms 后由 `on_timeout` 感知失败（对应真实网络中 TCP `somaxconn` 溢出静默丢 SYN 或代理层连接超时）。
- **已超时请求照样吃干抹净算力（Zombie Work）**：只要某次尝试挤进了 280 长度的 FIFO 队列，即便它在队列里苦等了 336 ms（早就超过了 120 ms 超时线），当它终于排到队首被 `wait_q.popleft()` 弹出时，`start_attempt` 仍然会把它放进业务槽位，消耗完整的指数随机服务时间 `st`；直到处理完毕调用 `finish()` 时，才发现 `eng.now - attempt_start > timeout_s`（或该请求已因更早的重试完成或全部超时而被标记 `req["done"] = True`），于是本次宝贵的计算成果被静默作废，Goodput 计数不加一。

这种「付出 100% 服务端算力，产出 0% 有效业务吞吐」的机制，正是 Google SRE 书籍与 AWS Builders' Library 反复警告的过载放大器[[4]](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/)[[7]](https://sre.google/sre-book/handling-overload/)。

### 2.3 重试倍率方程、Full Jitter 退避与 10% 令牌桶预算

接下来看客户端在 `on_timeout` 处的分叉逻辑——这也是整个模拟器里 Buggy 基线与 Fixed 治理版本的唯一代码差异：

```python
        def on_timeout() -> None:
            nonlocal retry_tokens
            if req["done"] or eng.now >= horizon:
                return
            if attempt_no < 3:
                if use_budget:
                    if retry_tokens < 1.0:
                        complete_req(req, success=False)
                        return
                    retry_tokens -= 1.0
                    backoff = eng.uniform(0.0, min(1.0, 0.05 * (2**attempt_no)))
                else:
                    backoff = 0.005
                b = int(eng.now)
                if 0 <= b < n_bins:
                    bin_retries[b] += 1
                eng.schedule_in(backoff, lambda: send_attempt(req, attempt_no + 1))
            else:
                complete_req(req, success=False)
```

同时，每当一笔新鲜业务请求在 `on_fresh()` 中到达时，若开启预算开关，客户端令牌桶按 10% 比例补充令牌，并以 `max_retry_tokens = 20.0` 封顶：

```python
        if use_budget:
            retry_tokens = min(max_retry_tokens, retry_tokens + 0.10)
```

把这段不到 20 行的代码翻译成控制动力学方程，可以清晰地看到两套机制在物理维度上的根本区别。

#### 1. 无界重试的放大倍率方程

设单次尝试在当前排队状态下的超时失败概率为 $`p = P(W_q + S > T_{\text{timeout}})`$，每笔请求允许的最大重试次数为 $`k`$（模型中 $`k = 3`$）。在每次尝试近似独立的简化视角下，单笔新鲜请求产生的期望总尝试次数（即负载放大因子 $`M(p, k)`$）为几何级数之和：

$$M(p, k) = \sum_{j=0}^{k} p^j = \frac{1 - p^{k+1}}{1 - p}$$

于是到达服务端的总有效负载率写为：

$$\lambda_{\text{eff}} = \lambda_{\text{fresh}} \cdot M(p, k)$$

当系统健康时，$`p \approx 0`$，$`M(p, k) \approx 1`$，重试几乎不产生任何额外压力；一旦短时故障把队列灌满、推高排队延迟超过超时线，$`p \to 1`$，放大因子便迅速爬升至硬上限 $`M(1, k) = 1 + k`$。对 $`k = 3`$ 而言，总到达率飙升至 $`4 \lambda_{\text{fresh}} = 2000\text{ req/s}`$。即便在故障解除后，只要队列尚未排空，$`p`$ 仍维持在接近 1，$`\lambda_{\text{eff}} = 2000\text{ req/s} \gg C_{\text{healthy}} = 833.33\text{ req/s}`$，这就把失败概率 $`p \to 1`$ 变成了一个自我强化的不动点（Fixed Point）。

#### 2. 指数退避与 Full Jitter 的时间轴作用

在 Fixed 路径中，第 $`j`$ 次重试（$`j = \text{attempt\_no} \in \{0, 1, 2\}`$）采用 AWS 架构博客经典推荐的 Full Jitter 指数退避公式[[8]](https://aws.amazon.com/blogs/architecture/exponential-backoff-and-jitter/)：

$$d_{\text{backoff}}(j) \sim \text{Uniform}\!\left(0,\; \min\!\left(T_{\text{cap}},\; T_{\text{base}} \cdot 2^{j}\right)\right)$$

在 `tools/sim.py` 中，基础退避窗 $`T_{\text{base}} = 50\text{ ms}`$，封顶值 $`T_{\text{cap}} = 1.0\text{ s}`$，因此三次重试的等待区间分别为 $`[0, 50\text{ ms}]`$、$`[0, 100\text{ ms}]`$ 与 $`[0, 200\text{ ms}]`$。相比 Buggy 基线的固定 5 ms 退避，Full Jitter 能把原本集中在同一毫秒回涌的重试波峰均匀摊平，在偶发瞬断或局部锁竞争场景里极大降低二次碰撞概率。

然而，从流守恒（Flow Conservation）的眼光审视，延迟投递并不消灭流量。假设一段持续过载的时间远大于退避窗上限（例如 20 秒故障远大于 200 ms 退避），只要客户端仍然对每一笔失败请求放行 $`k = 3`$ 次重试，那么在经过一个短短几百毫秒的暂态延迟后，单位时间内进入服务端的稳态重试流速率依然满足：

$$\lambda_{\text{retry, steady}} = \lambda_{\text{fresh}} \cdot \sum_{j=1}^{k} p^j \xrightarrow{p \to 1} k \cdot \lambda_{\text{fresh}}$$

换言之，指数退避抖动改变的是到达流的二阶统计特性（方差与突发性），却丝毫没有改写一阶稳态流量方程。第 3 章的消融实验将用机器实跑数据直观印证这一反直觉结论。

#### 3. 10% 令牌桶重试预算的增益截断方程

要从根本上摧毁亚稳态不动点，必须把放大因子 $`M`$ 的上界锁死在系统健康容量的安全余量之内。`tools/sim.py` 实现的令牌桶重试预算本质上等价于 Google SRE Book 第 21 章与 gRPC gRFC A6 规范的令牌桶限流思想[[7]](https://sre.google/sre-book/handling-overload/)[[9]](https://github.com/grpc/proposal/blob/master/A6-client-retries.md)：

- 令牌桶状态变量 $`B(t) \in [0, B_{\max}]`$，初始值为 15.0，桶深上限 $`B_{\max} = 20.0`$。
- 每到达一笔新鲜请求，桶内补充 $`b = 0.10`$ 枚令牌（受 $`B_{\max}`$ 截断），即每 10 笔新鲜请求最多换取 1 次重试额度。
- 每当一次尝试超时并准备发起重试时，必须检验 $`B(t) \ge 1.0`$；若满足则扣除 1.0 枚令牌并按 Full Jitter 调度重试；若令牌不足则立即调用 `complete_req(req, success=False)` 执行快速失败（Fail-Fast），不再消耗后续重试机会，也不再往服务端队列里塞入新的僵尸尝试。

在这条令牌守恒约束下，任何时间窗口 $`\Delta t`$ 内客户端能发出的总重试次数严格受限于「桶内余量 + 窗口内新鲜补充量」：

$$N_{\text{retry}}(\Delta t) \le B_{\max} + b \cdot N_{\text{fresh}}(\Delta t)$$

除以 $`\Delta t`$ 取稳态上限，总有效到达率被一条硬天花板彻底封顶：

$$\lambda_{\text{eff}}^{\max} = (1 + b)\,\lambda_{\text{fresh}}$$

在默认配置 $`\lambda_{\text{fresh}} = 500\text{ req/s}`$、$`b = 0.10`$ 下，哪怕服务端处于 100% 故障期间，客户端允许压向服务端的稳态流量也绝不会超过 550 req/s。一旦 t=30s 故障消失、后端容量回升至 833.33 req/s，服务端立刻获得至少 283.33 req/s 的净排空速率（$`C_{\text{healthy}} - \lambda_{\text{eff}}^{\max} = 833.33 - 550 = 283.33\text{ req/s}`$），积压的 280 个队列槽位只需约 1 秒就能清零，排队时延瞬间跌破 120 ms 超时线，失败率 $`p`$ 骤降至零，系统自动滑回健康平衡点。

由此可以直接推导出系统能够自动脱离亚稳态的解析相变判据：

$$(1 + b)\,\lambda_{\text{fresh}} < C_{\text{healthy}} \iff b < b_{\text{crit}} = \frac{C_{\text{healthy}}}{\lambda_{\text{fresh}}} - 1 = \frac{1}{\rho_0} - 1$$

![亚稳态重试风暴的四态动力学与 10% 重试预算截断机制](assets/09-metastable-retry-storm/fig-02.svg)

图 2 将上述四态转移关系与三条核心安全保护收敛在一张状态机视图中。请注意这里隐藏着一个极具工程价值的推论：稳态利用率 $`\rho_0`$ 越高，系统能承受的临界重试预算 $`b_{\text{crit}}`$ 就越窄。当 $`\rho_0 = 0.60`$ 时，$`b_{\text{crit}} = 66.7\%`$；当晚高峰把利用率推高到 $`\rho_0 = 0.80`$，$`b_{\text{crit}}`$ 急剧收缩到 25.0%；而如果峰值利用率触及 $`\rho_0 = 0.85`$，即便是许多代理组件默认的 20% 重试预算也会跨过 17.6% 的悬崖失灵[[10]](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/circuit_breaking)。这正是为什么行业最佳实践往往把默认重试预算定在 10%（可覆盖高达 $`\rho_0 \approx 90.9\%`$ 的稳态负载）的数学根源。

---

## 第 3 章 · 机器实跑证据：故障撤除后的亚稳态滞回与参数相变

理论推导给出了清晰的相变方程，但在真实的随机离散事件系统里，指数服务时间的重尾波动、有限桶深 20 的突发吸收效应以及队列满载边界的离散截断，都会在临界点附近制造细微偏离。本节全部基于 `tools/sim.py` 的真实运行输出与同构扫参实验，用可逐行复现的命令与原始数据验证每一条判断。

### 3.1 一键复现与 `seed=42` 基准实跑结果

在仓库根目录执行以下两条命令，即可复现本章全部基准指标并直接导出第 3 张手绘相变曲线的 JSON 规格文件：

```bash
python3 tools/sim.py retry_storm --json
python3 tools/sim.py retry_storm --export-plot figures/09-metastable-retry-storm/03.json
```

`seed=42` 下的机器原始 JSON 输出摘要（由 `python3 tools/sim.py --verify-all --seed 42` 实跑产出）：

```json
{
  "simulator": "retry_storm",
  "chapter": "VER-09",
  "seed": 42,
  "metrics": {
    "fault_window_s": [10, 30],
    "client_timeout_ms": 120.0,
    "unbounded_post_recovery_p99_ms": 495.0,
    "budgeted_post_recovery_p99_ms": 55.9,
    "unbounded_post_recovery_goodput_ratio": 0.0,
    "budgeted_post_recovery_goodput_ratio": 1.0,
    "unbounded_total_retries": 104507,
    "budgeted_total_retries": 1069,
    "unbounded_post_recovery_retries": 45004,
    "budgeted_post_recovery_retries": 1
  },
  "assertions": {
    "unbounded_stuck_in_metastable_p99": true,
    "budgeted_self_heals_p99": true,
    "budgeted_goodput_restored": true,
    "unbounded_goodput_collapsed": true
  },
  "passed": true
}
```

把 `tools/sim.py retry_storm --export-plot` 导出的 80 秒逐秒 P99 序列渲染为手绘曲线，得到的就是整章最具冲击力的相变证据图：

![亚稳态重试风暴滞回：20s 故障消失后无界重试仍永久锁死](assets/09-metastable-retry-storm/fig-03.svg)

对照图 3 中的红绿两条轨迹与逐秒原始采样点，可以把 80 秒仿真过程拆成四个物理阶段：

| 仿真时段 | 物理阶段 | 无界 3 次重试 P99（`ms`） | 退避抖动 + 10% 预算 P99（`ms`） | 队列与反馈环路机制解读 |
|---|---|---|---|---|
| t=1..10s | 健康基线期 | 44.57–64.64（t=10s 为 55.54） | 44.57–64.64（t=10s 为 55.54） | 两条曲线完全重合；$`\rho_0=0.60`$，几乎零超时与零重试 |
| t=10..30s | 20s 慢查询触发窗 | 骤跳并锁平在 495.00 | 升至 282.75–289.56（t=21..23s 少量重试尾部峰达 392.46） | 故障期容量 `277.8 req/s < 500`；无界组全员打满 4 次尝试失败，预算组 90% 超时请求在 120 ms 快速失败，仅 10% 消耗令牌做 Full Jitter 重试 |
| t=30..33s | 故障撤除后的分岔口 | t=31..33s 仍纹丝不动 495.00 | `t=31s: 287.34` → `t=32s: 105.88` → `t=33s: 58.07` | 后端容量在 t=30s 恢复 833.3 req/s；无界组因 2000 req/s 持续压爆满队列，永远排不空；预算组在 t=32s 便跌破 120 ms 超时线，第 3 秒彻底恢复基线 |
| t=50..80s | 恢复后期滞回检验窗 | 均值精确 495.00，Goodput 0.0%，重试 45,004 次 | 均值 55.90，Goodput 100.0%，重试仅 1 次 | 同一健康系统在完全撤除故障 20 秒后呈现出天壤之别的双稳态命运 |

有两处细节需要重点拆解：

1. **为什么无界重试的 P99 像尺子画出来一样精确等于 495.00 ms？**
   打开 `_run_retry_variant` 的计时口径：每一笔新鲜请求从 `origin_t` 诞生，第 0 次尝试在 120 ms 后触发 `on_timeout`，固定等待 5 ms 后发起第 1 次尝试，依次重复直到第 3 次尝试（总第 4 次尝试）再等 120 ms 后超时失败，并在 `complete_req(req, success=False)` 记录端到端延迟。因此，一笔走完 4 次尝试全部失败的请求，其端到端延迟是严格确定的常数：
   $$T_{\text{fail, unbounded}} = 4 \times 120\text{ ms} + 3 \times 5\text{ ms} = 495.0\text{ ms}$$
   在 t=50..80s 这 30 秒内，总共到达约 15,000 笔新鲜请求，几乎每一笔都在满载 280 队列的 336 ms 排队墙前全军覆没，所以 30 秒产生 45,004 次重试（恰好约等于 $`3 \times 15,000`$），且窗口 P99 纹丝不动地钉死在 495.00 ms。
2. **为什么故障窗内预算组的 P99 是 ~287 ms 而不是 120 ms？**
   因为预算组允许 10% 的失败请求获得令牌发起 Full Jitter 重试。虽然 90% 的超时请求在首次 120 ms 时就因令牌耗尽而快速失败（所以 P50 与 P85 都在 120 ms），但剩下的 10% 拿到了重试令牌，会额外经历一次 $`\text{Uniform}(0, 50\text{ ms})`$ 的退避和第二次 120 ms 超时（总计约 240–290 ms），极少数连续拿到两次令牌的请求还会叠加 $`\text{Uniform}(0, 100\text{ ms})`$ 退避冲高到 390 ms 左右，自然把 99 分位推高到 ~287 ms。这提醒我们：故障窗内的客户端 P99 略高并不意味着策略失效，关键要看故障撤除后的排空速度与恢复期 Goodput。

### 3.2 四组消融实验与 20 种子稳定性检验：戳破「退避抖动万能论」

工程团队初次遭遇重试风暴后，常见第一反应是把固定 5 ms 重试改成指数退避加 Full Jitter[[8]](https://aws.amazon.com/blogs/architecture/exponential-backoff-and-jitter/)。为了剥离退避抖动与重试预算各自的真实贡献，我们在相同的 `retry_storm` 离散事件模型与 `seed=42` 下执行了 2×2 四组消融实验，并对 `tools/sim.py` 的官方双方案加跑了 `seeds=42..61` 共 20 组独立随机种子扫描。

![四组消融与 20 种子实跑对照：为何单靠退避抖动挡不住亚稳态](assets/09-metastable-retry-storm/fig-04.svg)

图 4 的对照矩阵给出了直接可复现的机器结论：

- **消融组 A（仅指数退避 + Full Jitter，无重试预算）彻底失败**：恢复后期（t=50..80s）Goodput 依然是 0.0%，总重试次数高达 103,462 次（仅比无界固定基线的 104,507 次少了 1%），恢复后期仍制造 44,704 次无效重试；由于每次失败请求在 3 次重试之间平均多等了 $`25 + 50 + 100 = 175\text{ ms}`$ 的抖动退避时间（尾部最大接近 350 ms），端到端失败 P99 反而从 495.00 ms 恶化到了 788.82 ms。这直接验证了 Marc Brooker 在 2022 年复盘文章 *Fixing Retries with Token Buckets and Circuit Breakers* 中的核心洞见：退避抖动解决的是多客户端在同一毫秒齐射的相位同步问题，对持续性稳态过载没有任何降载作用[[11]](https://brooker.co.za/blog/2022/02/28/retries.html)。
- **消融组 B（仅 10% 重试预算，固定 5 ms 无抖动）能够自愈**：恢复后期 P99 降至 55.54 ms，Goodput 回到 100.0%，全周期总重试骤降至 1,062 次（恢复后期仅 1 次）。可见，切断正反馈增益的必要控制变量是重试预算，而非退避时长。
- **完整方案仍须同时保留 Full Jitter 与 10% 重试预算**：在持续过载里，固定 5 ms + 10% 预算已能排空队列；但在生产环境的短暂毛刺（如 50 ms 主从切换或单次 GC 停顿）里，若无 Full Jitter，桶内积攒的 `max_retry_tokens = 20` 枚令牌会在超时瞬间齐刷刷在 5 ms 后打向刚恢复的下游。二者正交分工：重试预算守住一阶流量天花板（防亚稳态滞回），Full Jitter 抚平二阶瞬时方差（防瞬断惊群）。
- **20 种子鲁棒性扫描（`seeds=42..61`）**：连续 20 个随机种子下，`tools/sim.py retry_storm` 全部 20/20 通过 4 项相变断言。无界基线恢复后期 P99 在全部 20 组中零偏差钉死在 495.00 ms、Goodput 恒为 0.0%、总重试 103,108–105,801 次（均值 104,332.0 次）；10% 预算 + Full Jitter 恢复后期 P99 收敛于 52.94–56.13 ms（均值 54.63 ms）、Goodput 恒为 100.0%、总重试 1,035–1,078 次（均值 1,055.0 次），排除了随机种子巧合。

### 3.3 重试预算比例扫参：一阶相变悬崖的实测定位

既然 10% 预算可以自愈而无界 300% 重试必然锁死，自然会引出第二个关键工程问题：从 0% 到 100% 逐步放宽重试预算比例 $`b`$ 时，系统是平缓退化的，还是在某个临界点发生断崖式坍塌？

我们使用与 `tools/sim.py retry_storm` 同构的仿真脚本（`seed=42`，Full Jitter，故障窗 t=10..30s），分别在中负载 $`\rho_0 = 0.60`$（500 req/s）与高负载 $`\rho_0 = 0.80`$（667 req/s）两组工况下，将重试预算比例 $`b`$ 从 0% 扫描至 100%，观测恢复后期（t=50..80s）的平均 P99 延迟与有效吞吐比例。

![重试预算比例扫参相变悬崖：稳态利用率决定可承受的预算上限](assets/09-metastable-retry-storm/fig-05.svg)

图 5 与下方实跑数据表呈现了教科书级的一阶相变（First-Order Phase Transition）——系统在临界点左侧纹丝不动地保持 `~55–58 ms` 与 100% Goodput，一旦跨过临界点，仅仅多给 5 个百分点的重试预算，延迟便垂直跳升 7–10 倍（如高负载 25% → 30% 跳升 9.6×，中负载 65% → 70% 跳升 7.2×），有效吞吐瞬间跌穿为零：

| 重试预算比例 $`b`$ | 中负载 $`\rho_0=0.60`$ 恢复后期 P99（`ms`） | 中负载 Goodput | 高负载 $`\rho_0=0.80`$ 恢复后期 P99（`ms`） | 高负载 Goodput |
|---|---|---|---|---|
| 0%（禁止重试） | 55.94 | 100.0% | 57.20 | 100.0% |
| 5% | 54.53 | 100.0% | 58.59 | 100.0% |
| 10%（推荐保护机制） | 55.90 | 100.0% | 58.17 | 100.0% |
| 20%（Envoy 默认） | 55.69 | 100.0% | 57.74 | 100.0% |
| 25%（$`\rho_0=0.80`$ 理论临界） | 55.00 | 100.0% | 57.75 | 100.0% |
| 30% | 55.89 | 100.0% | 556.44（坍塌） | 0.0% |
| 50% | 55.66 | 100.0% | 698.17（锁死） | 0.0% |
| 60% | 55.30 | 100.0% | 723.86（锁死） | 0.0% |
| 65%（逼近 $`\rho_0=0.60`$ 临界） | 101.46（临界抖动） | 95.4% | 730.01（锁死） | 0.0% |
| 70% | 728.68（坍塌） | 0.0% | 731.86（锁死） | 0.0% |
| 100% | 755.97（锁死） | 0.0% | 754.37（锁死） | 0.0% |

*(注：因窗口边缘少数在 t=49.99s 到达、于 t=50.01s 完成的跨秒边界请求，原始比值 `post_good / post_fresh` 在满吞吐稳态下会出现 `±0.08%` 的统计边界微扰，上表按 100.0% 归一化列示，与 `tools/sim.py` 的两位小数四舍五入输出口径一致。)*

这组实跑数据揭示了两个极易被线上运维忽视的架构陷阱：

1. **相变临界值与理论公式 $`b_{\text{crit}} = 1/\rho_0 - 1`$ 严丝合缝**：在 $`\rho_0 = 0.60`$ 下，理论临界点是 66.7%，实测在 60% 仍完全健康（55.30 ms），65% 开始出现临界慢化与部分失败（101.46 ms，Goodput 滑落至 95.4%），70% 彻底崩塌（728.68 ms，Goodput 0.0%）。在 $`\rho_0 = 0.80`$ 下，理论临界点是 25.0%，实测 25% 勉强守住（57.75 ms），30% 立即崩塌（556.44 ms，Goodput 0.0%）。
2. **「平时压测有效」的预算配置会在大促高峰瞬间失效**：假设某服务平时利用率 60%，团队在线下混沌演练里把重试预算设为 30% 或 40%，测试发现故障注入后 3 秒自愈，于是放心上线。几个月后业务自然增长或大促把日常高峰利用率推高到 80%，此时原来安稳无比的 30% 预算已经悄无声息地跨过了 25% 悬崖——下一次短短 20 秒的下游慢查询就会把整个核心链路打成永久全红。正因如此，重试预算的设定绝不能按平均利用率拍脑袋，必须按集群峰值利用率 $`\rho_{\text{peak}}`$ 留出安全裕度：设 $`b = 10\%`$，才能保证只要峰值利用率不超过 90.9%（考虑随机抖动与队列排空裕量，工程上对应 $`\rho_{\text{peak}} \le 85\%`$），系统就始终留在亚稳态悬崖的安全一侧。

### 3.4 完整滞回环与逃逸降载深度：进坑容易出坑难

前两节回答了「事前如何靠预算防止入坑」。但如果一套遗留系统或外部移动端客户端根本没有部署重试预算，在线上已经掉进了无界 3 次重试的亚稳态陷阱，值班工程师该把入口流量砍掉多少才能把系统救出来？

我们在同一仿真内核中对比了三条分支曲线：
- **正向无故障分支（Clean Forward）**：无任何故障注入，直接以恒定速率 $`\lambda \in [150, 850]\text{ req/s}`$ 跑满 80 秒，测量 t=50..80s 的稳态 P99 与 Goodput。
- **反向故障后滞回分支（Post-Fault Unbounded）**：在 t=10..30s 注入 20 秒慢查询让无界 3 次重试锁死后，于 t=35s 起通过入口强行降载把新鲜到达率下调至目标值 $`\lambda_{\text{shed}}`$，观测 t=60..80s 能否排空队列逃出生天。
- **预算保护机制故障后分支（Post-Fault Budgeted 10%）**：同样经历 20 秒慢查询故障，直接以目标速率 $`\lambda`$ 持续运行且不做任何人工降载，观测 t=50..80s 的自愈区间。

实跑数据完整画出了经典物理学中的滞回环（Hysteresis Loop）：

| 新鲜到达率 $`\lambda`$（`req/s`） | 利用率 $`\rho_0`$ | 无故障分支 Goodput / P99 | 故障后无界重试降载分支 Goodput / P99 | 故障后 10% 预算自愈分支 Goodput / P99 |
|---|---|---|---|---|
| 150 | 0.18 | 100.0% / 49.9 ms | 100.0% / 51.0 ms（成功逃逸） | 100.0% / 48.8 ms |
| 200 | 0.24 | 100.0% / 52.9 ms | 100.0% / 52.0 ms（成功逃逸） | 100.0% / 51.3 ms |
| 220 | 0.26 | 99.9% / 51.5 ms | 99.9% / 52.7 ms（较长排空后逃逸） | 100.0% / 52.9 ms |
| 250 | 0.30 | 100.0% / 53.6 ms | 0.0% / 495.0 ms（仍被锁死） | 100.0% / 53.8 ms |
| 300 | 0.36 | 100.0% / 52.9 ms | 0.0% / 495.0 ms（仍被锁死） | 100.0% / 55.1 ms |
| 400 | 0.48 | 100.0% / 53.1 ms | 0.0% / 495.0 ms（仍被锁死） | 99.9% / 55.7 ms |
| 500 | 0.60 | 100.0% / 55.7 ms | 0.0% / 495.0 ms（仍被锁死） | 100.0% / 55.9 ms |
| 600 | 0.72 | 99.9% / 56.5 ms | 0.0% / 495.0 ms（仍被锁死） | 100.0% / 55.7 ms |
| 700 | 0.84 | 100.0% / 59.5 ms | 0.0% / 495.0 ms（仍被锁死） | 100.0% / 59.8 ms |
| 750 | 0.90 | 100.0% / 67.2 ms | 0.0% / 495.0 ms（仍被锁死） | 100.0% / 65.4 ms |
| 800 | 0.96 | 0.0% / 495.0 ms（自身过载） | 0.0% / 495.0 ms（锁死） | 0.0% / 312.4 ms（$`(1+0.1)\times 800=880>833`$） |

这张滞回对照表把亚稳态的「不可逆成本」量化到了极致的清晰度：

1. **长达 500 req/s 的宽阔双稳态滞回带**：在 $`\lambda \in [250, 750]\text{ req/s}`$（$`\rho_0 \in [0.30, 0.90]`$）这片宽达 60 个百分点的利用率区间里，系统走正向路径时健康如常，走故障后反向路径时却完全瘫痪。
2. **线上急救的「挤牙膏式限流」注定失败**：当业务平时跑在 500 req/s 时，事故现场很多值班同学出于对业务受损的顾虑，往往先切掉 20% 流量（降到 400 req/s），看大盘没反应，再慢慢降到 40%（300 req/s）甚至 50%（250 req/s）。从表里可以看到，哪怕已经忍痛砍掉一半业务流量（降到 250 req/s），$`4 \times 250 = 1000\text{ req/s}`$ 仍然高于健康容量 833.33 req/s，大盘监控依旧是一条纹丝不动的 0% 成功率死线，极易误导排障团队以为「不是过载问题，一定是代码或底层硬件坏了」。
3. **一次性跌破逃逸阈值才能破局**：唯有把流量一口气砸穿逃逸线 $`\lambda_{\text{escape}} = C_{\text{healthy}}/(1+k) = 833.33/4 = 208.33\text{ req/s}`$（在 t=45s 启动降载的更严苛场景下，实测 220 req/s 在 35 秒内仅恢复到 22.5% Goodput、210 req/s 仅恢复到 31.3%，直到压低至 200 req/s 才回到 100.0% Goodput 与 53.98 ms P99），队列才能在几秒内排空，之后再平缓放量回 500 req/s 即可回到健康平衡点。
4. **10% 预算彻底抹平了工作区内的滞回环**：在 150 到 750 req/s（$`\rho_0 \le 0.90`$）的全域工作区间内，10% 预算分支几乎完全贴合无故障正向分支，彻底消除了双稳态滞回带。直到 800 req/s（$`\rho_0 = 0.96`$）时，$`(1 + 0.10) \times 800 = 880 > 833.33`$ 才首次越界——这再次从侧面印证了 $`b_{\text{crit}} = 1/\rho_0 - 1`$ 在边界附近的精确预测力（$`\rho_0 = 0.90`$ 时临界预算为 `11.1% > 10%`，刚好安全；$`\rho_0 = 0.96`$ 时临界预算为 `4.2% < 10%`，立即越界）。

---

## 第 4 章 · 模型抽象边界与落到真实生产的保护机制

任何形式化模型或离散事件仿真器，只有在被诚实地标明其抽象边界之后，结论才具备工程指导价值。`tools/sim.py retry_storm` 用不到 130 行代码抓住了亚稳态重试风暴最本质的非线性动力学，但它在五个维度上对真实生产系统做了刻意简化；理解这些简化在真实世界里会朝哪个方向偏离，正是把仿真结论安全翻译成生产架构保护机制的前提。

### 4.1 `retry_storm` 模型的五条抽象边界

| 抽象维度 | `tools/sim.py retry_storm` 的模型简化 | 真实生产环境中的偏差方向与风险后果 |
|---|---|---|
| 到达过程与服务分布 | 平稳泊松到达 + 指数无记忆服务时间（健康 12 ms / 故障 36 ms） | 真实业务存在突发脉冲与重尾服务时间（参见 `VER-08`），重尾服务会令同一平均利用率下的队列膨胀速度更快、触发滞回的故障窗口更短（无需 20 秒，几秒即可点火） |
| 令牌桶部署粒度 | 全局共享的单一客户端令牌桶（`max_retry_tokens=20`，`+0.10/req`） | 真实微服务往往有数百个上游客户端 Pod 各自维护本地令牌桶；若 `min_retry_concurrency` 或本地桶深设得过大，百个实例并发突发仍可能合力击穿下游，且低 QPS 客户端容易因桶补充过慢而误伤单次偶发故障 |
| 调用链拓扑深度 | 单跳调用（Client → Server），放大上限为 $`1 + k = 4`$ | 真实微服务链路往往有 $`d = 3\text{–}5`$ 跳；如果每一跳都独立配置 3 次重试，最坏放大系数呈指数爆炸为 $`(1+k)^d = 4^3 = 64`$ 甚至 $`4^5 = 1024`$[[4]](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/)，逃逸所需的降载深度趋近于 99% |
| 服务端排队与取消语义 | 纯 FIFO 有界队列（280），无服务端 Deadline 主动取消、无连接池占坑耦合 | 一方面，若服务端升级为 LIFO/CoDel 队列并支持 gRPC Context 取消，可以大幅削减僵尸工作，使实际逃逸门槛更宽松；另一方面，若叠加有限数据库连接池或同步线程阻塞（参见 `VER-10`），慢重试会锁死池槽位引发跨接口连带受波及 |
| 客户端连接与请求成本 | 仅模拟业务处理耗时，未计入 TLS/TCP 建连开销与非幂等写副作用 | 真实弱网或网关 502 重试往往伴随冷连接重建与 TLS 握手放大；对非幂等写接口盲目开启重试还会直接制造重复扣款、脏数据与业务对账灾难[[12]](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-apis/) |

### 4.2 从仿真机制映射到真实生产组件

把第 2–3 章验证过的动力学结论落到线上基础设施时，不需要从零发明轮子，主流云原生代理、RPC 框架与过载控制协议都已经内置了对应原语，只是默认参数和开启方式往往藏着陷阱。

#### 1. 重试预算的工业标准实现对照

- **Twitter Finagle（2016，滑动时间窗比例预算）**：最早推广重试预算概念，在 10s 滑动窗内限定额外重试不超过总请求的 20%（`percentCanRetry = 0.2`），配 `minRetriesPerSec = 10` 保底照顾低流量接口[[13]](https://finagle.github.io/blog/2016/02/08/retry-budgets/)。
- **Envoy Proxy（`retry_budget`）**：在集群 `circuit_breakers.thresholds` 中以动态 `retry_budget` 取代静态并发上限，默认 `budget_percent = 20%`、`min_retry_concurrency = 3`[[10]](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/circuit_breaking)[[14]](https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_filters/router_filter)。对照第 3.3 节扫参，若大促峰值利用率可能触及 80%–85%，应将 `budget_percent` 收紧至 10%，并核对上游 Pod 数与 `min_retry_concurrency` 的乘积，防数百 Sidecar 保底额度拼出隐蔽风暴。
- **gRPC（gRFC A6 `retryThrottling` 令牌桶）**：按上游维度维护令牌桶（`maxTokens ≤ 1000`，成功补 `tokenRatio`、失败扣 1），余额跌破半桶（$`\text{tokenCount} \le \text{maxTokens} / 2`$）即停发全部重试与对冲请求[[15]](https://grpc.io/docs/guides/retry/)[[9]](https://github.com/grpc/proposal/blob/master/A6-client-retries.md)[[16]](https://research.google/pubs/the-tail-at-scale/)。取 `tokenRatio = 0.1` 时，下游失败率持续超 9.1% 便快速抽干至半桶线并关停重试。
- **Google SRE 客户端自适应限流（Adaptive Throttling）**：每个客户端统计近 2 分钟请求数 `requests` 与下游接受数 `accepts`，按拒绝概率
  $$P_{\text{reject}} = \max\!\left(0,\; \frac{\text{requests} - K \cdot \text{accepts}}{\text{requests} + 1}\right)$$
  主动在本地弃载（通常取 $`K = 2`$，严苛场景 $`K = 1.1`$），把「过载时主动收缩发送速率」写进客户端传输层[[7]](https://sre.google/sre-book/handling-overload/)。

#### 2. 多层调用链、幂等边界与服务端反压协同

除客户端预算外，生产架构还须补齐四道协同保护机制：

1. **严守幂等边界**：IETF RFC 9110 第 9.2.2 节区分了幂等 HTTP 方法（`GET`/`HEAD`/`PUT`/`DELETE`）与非幂等方法（`POST`/`PATCH`）[[17]](https://datatracker.ietf.org/doc/html/rfc9110)。支付、扣库存等非幂等写操作，只有在协议层强制全局唯一幂等键并完成服务端持久化去重后，才允许有限重试[[12]](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-apis/)。
2. **多层链路收口为单层重试**：在 $`d = 4`$ 跳微服务链路里，严禁每层独立开启重试；只在最外层业务边界或幂等叶子层保留受预算约束的重试，中间层仅透传剩余 Deadline 与快速向上传递错误（见下一篇 `VER-10` 与 [CTL-07｜重试预算与截止时间传播](https://zyaochen.github.io/sre-control/07-retry-budget-deadline/)）。
3. **服务端以 LIFO/CoDel 与 `Retry-After` 反向破局**：队列积压时由 FIFO 切为受控 LIFO + CoDel，优先服务最新鲜请求以挽救 Goodput[[18]](https://aws.amazon.com/builders-library/using-load-shedding-to-avoid-overload/)；服务端返回 429/503 时附带标准 `Retry-After` 响应头，且严禁将过载拒绝码放进客户端无脑重试白名单[[17]](https://datatracker.ietf.org/doc/html/rfc9110)。
4. **对冲请求（Hedged Requests）共享重试预算池**：Dean 与 Barroso 提出的对冲请求同样属于按延迟触发的二次流量注入[[16]](https://research.google/pubs/the-tail-at-scale/)，必须与重试共扣同一令牌桶以防过载期演变为第二条维持效应通道[[9]](https://github.com/grpc/proposal/blob/master/A6-client-retries.md)。

![生产环境重试保护机制设计与亚稳态逃逸选型决策树](assets/09-metastable-retry-storm/fig-06.svg)

图 6 将上述判断逻辑浓缩为一张面向架构评审与线上排障的选型决策树：先卡幂等语义，再卡调用链深度，最后区分事前防线（10% 预算 + Full Jitter + 服务端 Deadline 取消）与事后逃逸（强制深度弃载至 $`\lambda < C/(1+k)`$ + 切断重试 + 排空队列）。

### 4.3 延伸阅读与跨书索引

本章从确定性离散事件仿真的角度证明了亚稳态重试风暴的滞回环与相变悬崖，如需从控制理论、运行时机制、真实事故时间线或架构白板推演等相邻视角继续深入，可按需跳转以下兄弟书目章节：

- 控制论与过载数学基础设施：《SRE 控制工程》[CTL-03｜亚稳态故障：触发与维持效应、迟滞环、重试放大与恢复所需的降载深度](https://zyaochen.github.io/sre-control/03-metastable-failures/)、[CTL-06｜弃载：自适应 LIFO 与 CoDel、优先级与按成本弃载](https://zyaochen.github.io/sre-control/06-load-shedding/)、[CTL-07｜重试预算与截止时间传播](https://zyaochen.github.io/sre-control/07-retry-budget-deadline/)。
- SRE 依赖治理实践：《SRE 工程手册》[SRE-15｜依赖治理：超时、重试预算、熔断、降级与亚稳态故障](https://zyaochen.github.io/sre-runbook/15-dependency-governance/)。
- 进程内队列与背压机制：《SRE 应用运行时》[RT-08｜进程内队列、缓冲与背压：Bounded Queue 与慢消费者内存拖垮](https://zyaochen.github.io/sre-runtime/08-inprocess-backpressure-memory-queues/)。
- 真实工业界亚稳态事故解剖：《世界级生产事故解剖录》[PM-13｜Slack 2021 复工瘫痪：TGW 丢包、反向缩容与资源供给亚稳态](https://zyaochen.github.io/outage-anatomy/13-slack-2021-tgw-metastable/)。
- 60 分钟白板推演题组：《SRE 架构评审与故障推演》[DRILL-05｜重试亚稳态、HPA 振荡与熔断器五题推演](https://zyaochen.github.io/sre-review-drills/05-metastable-control-loops/)。
- 分布式算法视角背压综述：《分布式算法演进录》[DIST-23｜亚稳态故障与背压控制：为什么协议完全正确的系统照样雪崩](https://zyaochen.github.io/distributed-algorithms/23-metastable-overload-control/)。

---

## 参考文献

[1] Nathan Bronson, Abutalib Aghayev, Aleksey Charapko, Timothy Zhu. *Metastable Failures in Distributed Systems*. ACM HotOS 2021 [https://sigops.org/s/conferences/hotos/2021/papers/hotos21-s11-bronson.pdf](https://sigops.org/s/conferences/hotos/2021/papers/hotos21-s11-bronson.pdf)

[2] Lexiang Huang, Matthew Magnusson, Abishek Bangalore Muralikrishna, Salman Estyak, Rebecca Isaacs, Abutalib Aghayev, Timothy Zhu, Aleksey Charapko. *Metastable Failures in the Wild*. USENIX OSDI 2022 [https://www.usenix.org/system/files/osdi22-huang-lexiang.pdf](https://www.usenix.org/system/files/osdi22-huang-lexiang.pdf)

[3] Mike Ulrich. *Addressing Cascading Failures*. Site Reliability Engineering, Chapter 22, Google / O'Reilly [https://sre.google/sre-book/addressing-cascading-failures/](https://sre.google/sre-book/addressing-cascading-failures/)

[4] Marc Brooker. *Timeouts, retries, and backoff with jitter*. Amazon Builders' Library [https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/)

[5] Marc Brooker. *Metastability and Distributed Systems*. Brooker's Blog, 2021 [https://brooker.co.za/blog/2021/05/24/metastable.html](https://brooker.co.za/blog/2021/05/24/metastable.html)

[6] Slack Engineering. *Slack's Outage on January 4th 2021*. Slack Engineering Blog, 2021 [https://slack.engineering/slacks-outage-on-january-4th-2021/](https://slack.engineering/slacks-outage-on-january-4th-2021/)

[7] Alejandro Forero Cuervo. *Handling Overload*. Site Reliability Engineering, Chapter 21, Google / O'Reilly [https://sre.google/sre-book/handling-overload/](https://sre.google/sre-book/handling-overload/)

[8] Marc Brooker. *Exponential Backoff And Jitter*. AWS Architecture Blog, 2015 [https://aws.amazon.com/blogs/architecture/exponential-backoff-and-jitter/](https://aws.amazon.com/blogs/architecture/exponential-backoff-and-jitter/)

[9] gRPC Authors. *gRFC A6: Client Retries*. gRPC Proposal Repository [https://github.com/grpc/proposal/blob/master/A6-client-retries.md](https://github.com/grpc/proposal/blob/master/A6-client-retries.md)

[10] Envoy Proxy Contributors. *Circuit Breaking — Retry Budgets*. Envoy Proxy Official Documentation [https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/circuit_breaking](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/circuit_breaking)

[11] Marc Brooker. *Fixing Retries with Token Buckets and Circuit Breakers*. Brooker's Blog, 2022 [https://brooker.co.za/blog/2022/02/28/retries.html](https://brooker.co.za/blog/2022/02/28/retries.html)

[12] Malcolm Featonby. *Making retries safe with idempotent APIs*. Amazon Builders' Library [https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-apis/](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-apis/)

[13] Twitter Finagle Team. *Retry Budgets: Preventing Retry Storms*. Finagle Engineering Blog, 2016 [https://finagle.github.io/blog/2016/02/08/retry-budgets/](https://finagle.github.io/blog/2016/02/08/retry-budgets/)

[14] Envoy Proxy Contributors. *HTTP Router Filter — Retry Policy Configuration*. Envoy Proxy Official Documentation [https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_filters/router_filter](https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_filters/router_filter)

[15] gRPC Authors. *gRPC Retries — Retry Policy and Retry Throttling*. gRPC Official Guides [https://grpc.io/docs/guides/retry/](https://grpc.io/docs/guides/retry/)

[16] Jeffrey Dean, Luiz André Barroso. *The Tail at Scale*. Communications of the ACM, Vol. 56 No. 2, 2013 [https://research.google/pubs/the-tail-at-scale/](https://research.google/pubs/the-tail-at-scale/)

[17] R. Fielding, M. Nottingham, J. Reschke. *HTTP Semantics*. IETF RFC 9110, 2022 [https://datatracker.ietf.org/doc/html/rfc9110](https://datatracker.ietf.org/doc/html/rfc9110)

[18] David Yanacek. *Using load shedding to avoid overload*. Amazon Builders' Library [https://aws.amazon.com/builders-library/using-load-shedding-to-avoid-overload/](https://aws.amazon.com/builders-library/using-load-shedding-to-avoid-overload/)

---

上一篇：[VER-08](./08-des-engine-tail-latency.md) · [目录](./README.md) · 下一篇：[VER-10](./10-connection-pool-hol-blocking.md)
