# VER-15｜跨层验证落地｜万卡训练 Checkpoint ETTR 拐点与推理 PD 分离抢占仿真

> 单卡可用性 99.9% 的直觉放进 10,000 张紧耦合同步训练的 GPU 集群里，意味着每 4 小时就会遭遇一次全群中断；同理，平均利用率看似宽裕的 8 卡大模型推理集群，只要 4K 长 Prompt 占比从 10% 抬升到 45%，非抢占式长 Prefill 就会把流式 Decode 的 TPOT P99 推上 508.38 ms/token，并在流量回落后拖出十余秒排空尾巴。传统可用性乘法与均值吞吐估算在这两类 AI 负载上同时失明，唯有把检查点提交回滚、热备池算力折算以及 Prefill/Decode 混合排队写进确定性离散事件仿真器实跑，才能同时锁定万卡训练 ETTR 的最优前沿与推理 PD 分离的相变边界。

## 核心结论

- **万卡同步训练的 ETTR 存在陡峭双侧悬崖，必须用两阶段异步快照叠加适度热备池才能突破 85% 达标线**：在 `tools/sim.py ai_training_ettr`（10,000 GPU、指数故障到达 `MTBF = 4.0 h`、30 天仿真、`seed=42`）中，同步 Checkpoint（`6.0 min` 停顿）配冷备重启（`25.0 min`）在最优周期 $`\tau = 45\text{ min}`$ 仅得 `70.85%` ETTR（落盘 `9.61%`、回滚 `9.47%`、重启 `10.07%` 近乎均分损耗）；周期过短（`10 min`）跌至 `54.53%`，过长（`240 min`）跌至 `48.35%`。换用异步 Checkpoint（`0.5 min` 快照）加 `2%` 热备池（`6.0 min` 恢复，且按 `0.98` 实扣 2% 算力）后，最优周期左移至 $`\tau = 20\text{ min}`$，净 ETTR 跃升至 `89.22%`（净增 `+18.37 pp`）。
- **异步快照与热备池互补且热备存在收益拐点**：五组消融显示，仅改异步但留 25 分钟冷备得 `84.19%`（`+13.34 pp`），仍被重启与 23 次恢复期二次故障卡在 `85%` 下；仅加 2% 热备而留 6 分钟同步停顿仅得 `76.12%`（`+5.27 pp`）。若把热备扩至 `5%`（`sf = 0.95`）即便重启压到 `4.0 min`，净 ETTR 反而回落至 `87.19%`，证明过量热备的常驻算力扣除会反超省下的重启时间。
- **长短 Prompt 混布下，PD 共置诱发 10 倍超标毛刺与活跃队列排空拖尾**：在 `tools/sim.py ai_inference_pd`（8 GPU、`12.0 req/s`、每请求 `24` Decode tokens、`seed=42`）中，`t=15..38s` 将 4K 长 Prompt（`300–420 ms`）占比由 `10%` 升至 `45%`。共置模式突增窗 Decode TPOT P99 飙至 `508.38 ms/token`（超 `50 ms` SLO `10.2×`，仅 `62.5%` token 达标），活跃解码数冲至 `99` 条并在 `t=38s` 仍积压 `70` 条，致使 `t=41..55s` 流量回落后 P99 均值仍高达 `499.70 ms`（峰值 `708.53 ms`）。同等 8 卡切为 `4P + 4D` 并计入 `12 ms` KV 传输后，突增窗 TPOT P99 稳锁 `25.21 ms/token`（降 `95.0%`，`100%` 达标），TTFT P95 由 `482.99 ms` 降至 `424.36 ms`，有效吐字反增 `+24.7%`。
- **PD 分离受控于 P/D 配比、长上下文占比与 KV 传输延迟三条硬边界**：若错配为 `1P + 7D` 或 `2P + 6D`，P 池过载会把 TTFT P95 推上 `20,589.25 ms` 与 `1,682.03 ms`；当跨机 KV 传输恶化至 `80 ms` 或 `150 ms`，`4P + 4D` 的 TTFT P95 升至 `654.71 ms` 与 `828.81 ms`。长 Prompt 占比 `< 10%` 时共置加 Chunked Prefill 更轻量；越过 `20%–25%` 拐点（`25%` 时共置 TPOT P99 跳至 `376.89 ms`）且具备 `≤ 30 ms` RDMA 互联时，PD 分离叠加上下文动态配比成为刚需。
- **20 组随机种子验证高度稳健，并暴露离散扫参下界细节**：`seeds=42..61` 上，`ai_inference_pd` 达 `20/20` 全绿（分离 TPOT P99 收敛于 `24.07–25.21 ms`）；`ai_training_ettr` 全部 `20/20` 达成 `ETTR ≥ 88.54%` 与净增 `+16.08–20.00 pp`，仅 `seed=61` 因故障密集将异步最优点推向 `10 min` 左端点触碰严格内点断言，提示线上异步快照候选下界应延展至 `5 min`。

### 本章验证档案卡

| 维度 | VER-15A：万卡训练 ETTR（`ai_training_ettr`） | VER-15B：推理 PD 分离（`ai_inference_pd`） |
|---|---|---|
| 验证方法 | 离散事件仿真（`DESEngine` 确定性优先队列） | 离散事件仿真（`DESEngine` 确定性优先队列） |
| CLI 命令 | `python3 tools/sim.py ai_training_ettr --json` / `--export-plot` | `python3 tools/sim.py ai_inference_pd --json` / `--export-plot` |
| 核心参数 | `10,000 GPU`，`MTBF=4.0 h`（`240 m`），`720 h`（30 天），9 档 `τ ∈ [10..240] m` | `8 GPU`，`12.0 req/s`，`24` Decode tokens，`t=15..38s` 长 Prompt `10% → 45%` |
| Buggy 基线（`seed=42`） | 同步（`C=6m`）+ 冷备（`R=25m`）：最优 `70.85%`（`τ=45m`），`10m` `54.53%`，`240m` `48.35%` | 8 卡共置：突增 TPOT P99 `508.38 ms`（P50 `39.2 ms`，达标 `62.5%`），TTFT P95 `482.99 ms`，拖尾均 `499.70 ms` |
| Fixed 治理（`seed=42`） | 异步（`C=0.5m`）+ 2% 热备（`R=6m, sf=0.98`）：最优 `89.22%`（`τ=20m`），净增 `+18.37 pp` | `4P + 4D`（`12 ms` KV）：突增 TPOT P99 `25.21 ms`（P50 `21.25 ms`，达标 `100%`），TTFT P95 `424.36 ms` |
| 20 种子（`42..61`） | 同步 `69.00–74.62%`（均 `71.10%`）；异步 `88.54–90.70%`（均 `89.22%`）；`seed=61` 触 `10m` 左界 | `20/20` 全绿；共置 `341.24–899.42 ms`（均 `481.21 ms`）；分离 `24.07–25.21 ms`（均 `24.30 ms`） |
| 关键相变界 | Young/Daly $`\tau^* \approx \sqrt{2CM}`$（同步 `52.46m`，异步 `15.35m`）；热备超 `2%–3%` 收益倒挂 | 长 Prompt `10% → 25%` 共置跳涨 `5.4×`；`2P+6D` 或 KV `≥80 ms` 引发 TTFT 恶化 |
| 抽象边界 | 独立指数故障、常量 `C/R`，未建模共因故障、SDC、慢节点与存储恢复风暴 | 固定 24-token 输出，未建模 HBM OOM 驱逐、Prefix Cache、Chunked Prefill 与 RDMA 拥塞 |

---

## 第 1 章 · 问题背景与传统可靠性估算的盲区

互联网 SRE 过去二十年的稳定性直觉建立在两条宽松前提之上：一是副本松耦合，万台无状态节点里坏掉一台只需负载均衡秒级摘除，影响半径锁死在万分之一；二是请求资源同质，操作系统调度器能按毫秒级时间片抢占慢请求。进入大模型时代后，万卡同步预训练与在线大模型推理把这两条前提同时击穿，沿用静态可用性乘法或平均吞吐公式做架构评审会得出与线上真相相去甚远的误判。

### 1.1 万卡同步训练的木桶放大与中断常态化

在 3D 并行（数据并行 DP / 流水线并行 PP / 张量并行 TP）与专家并行（EP）大模型预训练中，每次迭代步反向传播末端都要跨越 NCCL 集合通信原语完成 All-Reduce 或 Reduce-Scatter 同步屏障[[11]](https://docs.nvidia.com/deeplearning/nccl/user-guide/docs/index.html)。从容错拓扑看，这构成一个 $`N = 10{,}000`$ 节点的巨型串联系统：任意一张 GPU 发生 HBM 不可纠正 ECC 错误、NVLink 掉线、光模块闪断或主机挂死，其余 $`N - 1`$ 张健康卡都会在最近屏障处集体卡死直到超时，迫使整群作业中断、隔离坏机并从最近检查点回滚重算。

在独立串联故障假设下，集群故障率按卡数线性放大：

$$\lambda_{\text{cluster}} = N \cdot \lambda_{\text{gpu}}, \qquad \text{MTBF}_{\text{cluster}} = \frac{\text{MTBF}_{\text{gpu}}}{N}$$

即使单卡及其附属链路的等效无故障时间高达 $`\text{MTBF}_{\text{gpu}} = 40{,}000\text{ h}`$（约 4.56 年才触发一次致命异常），串起 10,000 张卡后，集群均值无故障间隔立即坍缩至 `4.0 h`（`240 min`），30 天内预计经历约 180 次全群中断。

公开工业界数据反复印证了这一量级：Meta 在 *The Llama 3 Herd of Models* 中披露，16,384 张 H100 GPU 连续 54 天预训练期间发生 `419` 次意外中断（约每 `3` 小时一次），其中 `58.7%` 来自 GPU 与 HBM3 硬件故障，靠自动化隔离与高频检查点才守住 `90%+` 有效训练时间[[1]](https://arxiv.org/abs/2407.21783)；Jiang 等人与北京大学团队在 USENIX NSDI 2024 发表的 *MegaScale*（12,288 GPU 训练 175B 模型）同样指出，万卡级高频软硬件异常迫使系统将心跳诊断、快速替换与两阶段异步快照内建为主链路能力[[5]](https://www.usenix.org/conference/nsdi24/presentation/jiang-ziheng)；Hu 等人在 NSDI 2024 对数据中心半年期逾 70 万 GPU 作业轨迹的统计也证实，大规模预训练的检查点与恢复开销直接主导集群有效产出[[6]](https://www.usenix.org/conference/nsdi24/presentation/hu)；DeepSeek-AI 在 *DeepSeek-V3 Technical Report* 中同样强调大规模集群容错编排对数百万 GPU 小时零不可恢复回滚的决定性作用[[9]](https://arxiv.org/abs/2412.19437)。底层 GPU 故障率与 RMA 统计可参见《SRE 物理设施工程》[FAC-18｜GPU 机群硬件故障统计](https://zyaochen.github.io/sre-facility/18-gpu-fleet-hardware-failures/)。

### 1.2 静态可用性公式为何算不准万卡 ETTR

套用经典稳态可用性公式 $`A = \text{MTBF}/(\text{MTBF}+\text{MTTR})`$，代入 `MTBF = 240 min` 与冷备重启 `MTTR = 25 min`，会算出看似体面的 `90.57%`。但真实万卡集群跑出的有效训练时间比（Effective Training Time Ratio, ETTR）往往只有 `70%` 出头，凭空蒸发了 20 个百分点。原因在于静态公式把「进程在线时间」等同于「有效推进收敛时间」，漏掉了同步回滚系统的三笔耦合损耗：

1. **同步落盘停顿税**：百亿至千亿参数模型叠加 FP32 优化器状态，单份快照可达数 TB。同步写盘窗口 $`C`$（如 `6.0 min`）内全体万卡停算干等。
2. **未落盘进度回滚税**：指数故障随机打断训练，自上次提交以来的进度全部作废重算；若故障砸在落盘窗口 $`C`$ 内，未原子提交的新快照报废，整周期 $`\tau`$ 连同已耗时一并归零。
3. **恢复期嵌套二次故障**：在 `25 min` 冷重启窗内，其余九千多张卡仍在暴露于故障流，单次恢复再次撞车的概率高达 $`1 - e^{-25/240} = 9.89\%`$，直接把恢复时钟重头拉回 `25 min`。

即便借助 Young（1974）与 Daly（2006）的最优周期闭式公式 $`\tau^* \approx \sqrt{2CM}`$[[2]](https://doi.org/10.1016/j.future.2004.11.016)[[3]](https://inria.hal.science/hal-03830322)，仍回答不了架构师必须拍板的跨层问题：只做异步不配热备能否过 `85%` 红线？拿出 `2%` 还是 `5%` GPU 建热备池在扣除算力税后谁的净产出更高？集群扩至 20,000–40,000 卡时收益曲线如何漂移？这些耦合问题必须交由离散事件仿真定量求解。

### 1.3 在线大模型推理的 Prefill–Decode 双相冲突

在在线大模型推理侧，每条自回归请求在 GPU 上天然分裂为两个物理画像完全相反的计算阶段[[14]](https://www.usenix.org/conference/osdi24/presentation/zhong-yinmin)[[16]](https://arxiv.org/abs/2311.18677)：

- **Prefill（计算密集 / Compute-Bound）**：一次性并行计算完整输入 Prompt 生成首字并写入 KV Cache。单条 4K token 长 Prompt 即可打满高端 GPU 算力 `300–420 ms`，主导首字延迟 TTFT（Time To First Token）。
- **Decode（显存带宽密集 / Memory-Bandwidth-Bound）**：每步仅输入 1 个新 token，却必须从 HBM 完整搬运整套权重与历史 KV Cache，单步耗时仅 `18–25 ms`，靠多请求合批拉高带宽利用率，主导流式阅读每词延迟 TPOT（Time Per Output Token）。

OSDI 2022 的 *Orca* 提出迭代级连续批处理[[12]](https://www.usenix.org/conference/osdi22/presentation/yu)，SOSP 2023 的 *vLLM* 用 *PagedAttention* 消除 KV Cache 显存外碎片[[13]](https://arxiv.org/abs/2309.06180)，大幅提升了单卡吞吐。但当 Prefill 与 Decode 共置在同一张 GPU 的非抢占执行流上时，长短 Prompt 混布会引爆剧烈的跨相干扰[[14]](https://www.usenix.org/conference/osdi24/presentation/zhong-yinmin)[[15]](https://www.usenix.org/conference/osdi24/presentation/agrawal)。

静态均值评审同样在此失明：在 8 卡、到达率 `12.0 req/s`、45% 长 Prompt（均 `360 ms`）+ 55% 短 Prompt（均 `26 ms`）工况下，全集群每秒 Prefill 算力需求仅 $`12 \times 0.1763 = 2.116\text{ GPU-s/s}`$，平摊到 8 卡仅占 `26.5%` 算力，均值利用率远低于饱和。可落在毫秒级时间轴上，一旦某张正在流式吐字的卡接进一条 `300–420 ms` 的不可中断长 Prefill，该卡所有在线 Decode 当场冻结超 300 毫秒（远超 `50 ms/token` 人类阅读 SLO）；单请求生命周期被拉长又借 Little 定律推高活跃解码并发数，在突增结束后继续拖出漫长排空尾巴。推理排队与 KV 动力学详见《SRE AI 基础设施》[AI-09｜推理服务的排队论与显存动力学](https://zyaochen.github.io/sre-ai-infra/09-inference-queueing-kv-memory/) 与 [AI-10｜Prefill 与 Decode 分离部署](https://zyaochen.github.io/sre-ai-infra/10-prefill-decode-disaggregation/)。

两条战线虽相差六个时间数量级，失效本质完全同构：大粒度同步阻塞与高频随机事件共享同一执行轴。破局范式同样同构——以解耦分池切断阻塞，主动支付可控的显式小税负（2% 热备算力 / 12 ms KV 传输），再用确定性 DES 内核精确核定盈亏边界。

---

## 第 2 章 · 双仿真离散事件动力学建模

本仓库 `tools/sim.py` 复用 `VER-08` 的零依赖优先队列内核 `DESEngine`（`heapq` 最小堆 + 单调序号打破平局 + 仅由 `random.Random.random()` 反变换派生分布，保障 Python 3.9–3.12 比特级确定性复现），实现 `ai_training_ettr`（`VER-15A`）与 `ai_inference_pd`（`VER-15B`）两套独立仿真模型。

### 2.1 `tools/sim.py ai_training_ettr`：三态事件机、回滚契约与热备折算

`_run_training_ettr` 在 `horizon_min = 43200.0`（30 天 / `720 h`）时间窗内，将 10,000 卡同步集群建模为 `"train"`、`"ckpt"`、`"recover"` 三态事件机，用单调世代令牌 `step_token` 实现零堆删除的精确回调撤销（摘自 `tools/sim.py` 第 1660–1720 行）：

```python
    def schedule_next_ckpt() -> None:
        step_token[0] += 1
        tok = step_token[0]
        rem = max(0.01, ckpt_interval_min - state["since_ckpt"])

        def on_ckpt_start() -> None:
            if tok != step_token[0] or eng.now >= horizon_min:
                return
            state["useful"] += eng.now - state["phase_start"]
            state["phase"] = "ckpt"
            state["phase_start"] = eng.now

            def on_ckpt_done() -> None:
                if tok != step_token[0] or eng.now >= horizon_min:
                    return
                state["since_ckpt"] = 0.0
                state["phase"] = "train"
                state["phase_start"] = eng.now
                schedule_next_ckpt()

            eng.schedule_in(ckpt_stall_min, on_ckpt_done)

        eng.schedule_in(rem, on_ckpt_start)

    def on_failure() -> None:
        if eng.now >= horizon_min:
            return
        step_token[0] += 1
        if state["phase"] == "ckpt":
            state["useful"] = max(0.0, state["useful"] - ckpt_interval_min)
        state["since_ckpt"] = 0.0
        state["phase"] = "recover"
        state["phase_start"] = eng.now
        tok = step_token[0]

        def on_recovered() -> None:
            if tok != step_token[0] or eng.now >= horizon_min:
                return
            state["phase"] = "train"
            state["phase_start"] = eng.now
            schedule_next_ckpt()

        eng.schedule_in(restart_min, on_recovered)
        eng.schedule_in(eng.exp(1.0 / mtbf_min), on_failure)
```

配合图 1 可清晰核对四条核心建模语义：

![万卡同步训练三态生命周期：检查点提交、故障打断与未落盘回滚](assets/15-ai-cluster-ettr-inference-des/fig-01.svg)

1. **原子提交与双路径回滚**：`"train"` 中途故障不累加 `useful`，自动作废未落盘段；故障砸在 `"ckpt"` 阶段时，代码显式扣回刚暂记的 `ckpt_interval_min`，精准惩罚未写完即损毁的快照。
2. **`step_token` 杜绝幽灵回调**：任意故障立即递增 `step_token[0]`，使堆中残存的旧 `on_ckpt_start`、`on_ckpt_done` 或未完 `on_recovered` 弹出时自动失效。
3. **恢复期嵌套二次故障**：`on_failure` 独立排入下一次指数故障，因此在重启窗 $`R`$ 内再次撞车会重置恢复时钟。真实期望恢复时长为 $`E[T_{\text{rec}}] = M(e^{R/M} - 1)`$：当 $`M=240\text{ min}`$ 时，冷备 $`R=25\text{ min}`$ 放大至 `26.35 min`（二次撞车率 `9.89%`），热备 $`R=6\text{ min}`$ 仅 `6.08 min`（撞车率 `2.47%`）。
4. **热备算力税与公共随机数对照**：最终输出按总采购卡数统一折算：
   $$\text{ETTR}(\tau) = 100\% \times \frac{T_{\text{useful}}}{T_{\text{horizon}}} \times f_{\text{spare}}$$
   同步基线取 `C = 6.0 m`、`R = 25.0 m`、`f_spare = 1.00`；异步 + 2% 热备取 `C = 0.5 m`、`R = 6.0 m`、`f_spare = 0.98`（扣除 200 张热备 GPU 算力）。两方案在全部 9 档周期共享同一 `seed`，遭遇完全一致的故障时间序列（Common Random Numbers），彻底消除抽样噪声。

### 2.2 Young / Daly 闭式解析公式与 DES 理论坐标

在稳态更新近似下，单位墙钟时间里的非有效损耗约由落盘停顿、回滚重算与重启等待三项构成：

$$W_{\text{loss}}(\tau) \approx \frac{C}{\tau + C} + \frac{\tau}{2M} + \frac{R}{M}$$

令 $`\frac{d}{d\tau}(C/\tau + \tau/(2M)) = 0`$，即得 Young（1974）一阶最优周期[[3]](https://inria.hal.science/hal-03830322)与 Daly（2006）含重启 $`R`$ 的高阶微扰修正[[2]](https://doi.org/10.1016/j.future.2004.11.016)[[4]](https://inria.hal.science/hal-04767137)：

$$\tau_{\text{Young}} = \sqrt{2 C M}, \qquad \tau_{\text{Daly}} = \sqrt{2 C (M + R)}\left(1 + \frac{1}{3}\sqrt{\frac{C}{2(M + R)}} + \frac{1}{9}\cdot\frac{C}{2(M + R)}\right) - C$$

代入模型参数：`sync`（`C=6, R=25, M=240`）理论最优为 $`\tau_{\text{Young}} = 53.67\text{ m}`$、$`\tau_{\text{Daly}} = 52.46\text{ m}`$（紧贴 DES 格点 `45 m / 60 m`）；`async`（`C=0.5, R=6, M=240`）理论最优左移 $`\sqrt{12}\approx 3.46\times`$ 至 $`\tau_{\text{Young}} = 15.49\text{ m}`$、$`\tau_{\text{Daly}} = 15.35\text{ m}`$（紧贴 DES 格点 `10 m / 20 m`）。同时，最优点的最小停顿加回滚下界满足 $`\sqrt{2C/M}`$：同步基线仅这两项下界就高达 `22.36%`，叠加 `10.4%` 冷重启注定锁死在 `70%` 附近；把 `C` 压至 `0.5 m` 后该下界骤降至 `6.45%`，再配合 `6 m` 热备切换才具备突破 `89%` 的物理基础。

### 2.3 `tools/sim.py ai_inference_pd`：共置非抢占队列 vs PD 分离流水线

`_run_inference_variant` 在 `horizon = 55.0 s` 内以泊松到达率 `12.0 req/s` 驱动 8 张同构 GPU，每条请求做 1 次 Prefill 与 `24` 步 Decode。外生流量在 `t ∈ [15, 38) s` 将 4K 长 Prompt（$`\text{Uniform}(300, 420)\text{ ms}`$）占比由 `10%` 抬升至 `45%`（短 Prompt 为 $`\text{Uniform}(20, 32)\text{ ms}`$），`t >= 38 s` 回落至 `10%` 检验排空恢复。

两分支核心调度方程如下（摘自 `tools/sim.py` 第 1855–1949 行）：

```python
# Colocated (8 GPUs sharing non-preemptive gpu_busy_until)
start = max(eng.now, gpu_busy_until[gid])
step_dur = 0.018 + 0.0008 * gpu_active_decodes[gid]
finish = start + step_dur
gpu_busy_until[gid] = finish

# PD Disaggregated (4 Prefill GPUs + 4 Decode GPUs, +12ms KV transfer)
start = max(eng.now, p_busy_until[pgid])
finish = start + prefill_dur + 0.012  # +12ms KV transfer
p_busy_until[pgid] = finish
# On Decode GPU (pure continuous batching, immune to long prefill):
step_dur = 0.018 + 0.0012 * max(0, d_active[dgid] - 1) + eng.uniform(0.0, 0.004)
```

这套对比模型在设计上保持严格克制与公平：
1. **总卡数守恒**：两种方案均为 `8` 张同构 GPU，分离方案把 P、D 各砍半为 `4P + 4D`。
2. **显式惩罚分离成本**：每条请求必须先付 `12 ms` 跨机 KV 传输时间（既计入 TTFT 也延长 P 卡占槽），且 D 池单卡批次斜率设得更陡（`1.2 ms/req` vs 共置 `0.8 ms/req`）外加 `0–4 ms` 随机抖动。
3. **唯一变量是跨相阻塞耦合**：共置模式下，KV 显存粘性将 24 步 Decode 锁死在原 Prefill 卡上，任何一条长 Prompt 插入都会把 `gpu_busy_until[gid]` 后推 `300–420 ms`，迫使同卡全部活跃 Decode 串行排队，并借 Little 定律推高 `gpu_active_decodes[gid]` 引发次生积压；分离模式则将两相队列物理隔断，D 池只受同类 Decode 并发影响。

---

## 第 3 章 · 机器实跑证据：ETTR 拐点扫参与 PD 分离相变曲线

### 3.1 `ai_training_ettr` 实跑曲线与 30 天逐分钟时间拆解

在仓库根目录执行以下命令复现 30 天（`43,200 min`）全量扫参并导出图 2：

```bash
python3 tools/sim.py ai_training_ettr --seed 42 --json
python3 tools/sim.py ai_training_ettr --seed 42 --export-plot figures/15-ai-cluster-ettr-inference-des/02.json
```

在 `seed=42` 下四项内置断言全过，图 2 为实跑导出的 `series_plot` 相变曲线：

![万卡训练集群 ETTR 曲线：同步落盘 vs 异步 Checkpoint + 2% 热备池](assets/15-ai-cluster-ettr-inference-des/fig-02.svg)

全部 9 档周期的精确 DES 实跑数值如下：

| 周期 $`\tau`$（`min`） | 同步（`C=6m`）+ 冷备（`R=25m`） | 异步（`C=0.5m`）+ 2% 热备（`R=6m, sf=0.98`） | 净增益（`pp`） | 主导损耗区 |
|---|---|---|---|---|
| `10` | `54.53%` | `89.01%` | `+34.48` | 同步侧停顿占比达 `33.08%`；异步侧贴近平台 |
| `20` | `65.85%` | `89.22%`（最优） | `+23.37` | 异步+热备登顶（临近 Daly `15.35m`） |
| `30` | `69.47%` | `88.06%` | `+18.59` | 异步侧稳守 85% 线上方 |
| `45` | `70.85%`（最优） | `85.41%` | `+14.56` | 同步侧登顶（临近 Daly `52.46m`） |
| `60` | `70.72%` | `82.96%` | `+12.24` | 同步宽平顶部；异步跌破 85% 线 |
| `90` | `68.35%` | `77.24%` | `+8.89` | 故障回滚主导区 |
| `120` | `64.47%` | `74.11%` | `+9.64` | 每次中断平均作废约 1 小时梯度 |
| `180` | `57.94%` | `64.17%` | `+6.23` | 周期达 0.75× MTBF |
| `240` | `48.35%` | `56.14%` | `+7.79` | 周期等于 MTBF，无故障熬完概率仅 `36.8%` |

进一步对 `seed=42` 整 30 天（`43,200 min`、共 `184` 次随机故障）做逐事件时间归因拆解：

| 工况（`43,200 m`，`184` 次故障） | 有效提交 `useful` | 落盘 `ckpt` | 回滚 `rework` | 重启 `recover` | 故障落点（训/盘/恢） | 完成落盘 | 净 ETTR |
|---|---|---|---|---|---|---|---|
| 同步 @ `10 m` | `23,559.0 m` (`54.53%`) | `14,288.7 m` (`33.08%`) | `1,001.8 m` (`2.32%`) | `4,350.5 m` (`10.07%`) | `107 / 54 / 23` | `2,355` | `54.53%` |
| 同步 @ `45 m`（最优） | `30,609.0 m` (`70.85%`) | `4,151.5 m` (`9.61%`) | `4,089.1 m` (`9.47%`) | `4,350.5 m` (`10.07%`) | `140 / 21 / 23` | `680` | `70.85%` |
| 同步 @ `240 m` | `20,889.0 m` (`48.35%`) | `530.7 m` (`1.23%`) | `17,429.8 m` (`40.35%`) | `4,350.5 m` (`10.07%`) | `158 / 3 / 23` | `87` | `48.35%` |
| 异步+2%热备 @ `20 m`（最优） | `39,327.5 m` (`91.04%`) | `985.8 m` (`2.28%`) | `1,797.5 m` (`4.16%`) | `1,089.2 m` (`2.52%`) | `172 / 8 / 4` | `1,966` | `89.22%` |
| 异步+2%热备 @ `240 m` | `24,748.0 m` (`57.29%`) | `51.5 m` (`0.12%`) | `17,311.3 m` (`40.07%`) | `1,089.2 m` (`2.52%`) | `180 / 0 / 4` | `103` | `56.14%` |

三点定量洞见一目了然：
1. **最优点的损耗均分律**：同步 @ `45 m` 时，落盘停顿 `9.61%` 与故障回滚 `9.47%` 几乎完全相等，严格验证微积分极值条件；但两者之和（`19.08%`）加冷重启（`10.07%`）把天花板焊死在 `70.85%`，靠调周期绝无可能突破 `85%`。
2. **落盘窗与恢复窗内的隐藏撞车**：同步 @ `10 m` 竟有 `54` 次故障直接砸毁正在写的快照，全部冷备工况都在 `25 m` 重启窗里遭遇 `23` 次二次嵌套故障；切到异步 + 2% 热备 @ `20 m` 后，尽管落盘频次增至 `1,966` 次，落盘总耗时反而骤降至 `985.8 m`（`2.28%`），恢复期二次故障从 `23` 次降至 `4` 次，9,800 张活跃卡跑出 `91.04%` 裸时间效率，乘以 `0.98` 仍稳获 `89.22%`。
3. **周期拉长到 4 小时等于白烧 12 天算力**：`τ = 240 m` 时两套架构回滚重算均超 `40%`（超 12 天万卡算力付诸东流），说明硬件与周期参数必须协同。

### 3.2 训练侧五组消融、MTBF 规模扩展与 20 种子边界检验

#### 1. 五组消融实验：异步与热备的互补性及 5% 过量热备反噬

| 消融方案 | 停顿 `C` | 重启 `R` | `sf` | 最优 `τ*` | 净 ETTR | 相对基线 | 达标（`≥85%`） |
|---|---|---|---|---|---|---|---|
| 基线：同步 + 冷备 | `6.0 m` | `25.0 m` | `1.00` | `45 m` | `70.85%` | 基线 | 否 |
| 消融 A：仅异步 + 冷备 | `0.5 m` | `25.0 m` | `1.00` | `20 m` | `84.19%` | `+13.34 pp` | 否（差 `0.81 pp`） |
| 消融 B：同步 + 2% 热备 | `6.0 m` | `6.0 m` | `0.98` | `45 m` | `76.12%` | `+5.27 pp` | 否 |
| 推荐：异步 + 2% 热备 | `0.5 m` | `6.0 m` | `0.98` | `20 m` | `89.22%` | `+18.37 pp` | 是（`+4.22 pp`） |
| 对照：异步 + 5% 热备 | `0.5 m` | `4.0 m` | `0.95` | `20 m` | `87.19%` | `+16.34 pp` | 过量倒退 `-2.03 pp` |

异步快照贡献最大单点涨幅（`+13.34 pp`），但必须配 2% 热备砍掉冷重启长尾（再增 `+5.03 pp`）才能越过 `85%`。同时，热备扩增 $`\Delta s`$ 净赚的数学条件是时间回收率高于算力扣损率 $`\Delta R / M > \Delta s / (1 - s)`$：从 `2%` 扩至 `5%`（$`\Delta s = 0.03`$）需再压低 `R` 超 `7.3 min` 才不亏本，而现实仅能再挤 `2 min`（受制于 NCCL 重建与读快照），净 ETTR 反跌 `2.03 pp`。

#### 2. 跨规模 MTBF 扫参（`1.0 h` 到 `16.0 h`）

| 集群 `MTBF` | 等效规模参照 | 同步+冷备最优 ETTR（`τ*`） | 异步+2%热备最优 ETTR（`τ*`） | 净增益 |
|---|---|---|---|---|
| `1.0 h`（`60 m`） | 40,000 卡或早期磨合期 | `41.16%`（`20 m`） | `77.41%`（`10 m`） | `+36.25 pp` |
| `2.0 h`（`120 m`） | 20,000 卡级旗舰集群 | `60.00%`（`45 m`） | `85.48%`（`10 m`） | `+25.48 pp` |
| `4.0 h`（`240 m`） | 10,000 卡标准万卡基线 | `70.85%`（`45 m`） | `89.22%`（`20 m`） | `+18.37 pp` |
| `8.0 h`（`480 m`） | 5,000 卡成熟集群 | `80.20%`（`90 m`） | `92.17%`（`20 m`） | `+11.97 pp` |
| `16.0 h`（`960 m`） | 2,500 卡中小规模集群 | `85.64%`（`180 m`） | `93.77%`（`45 m`） | `+8.13 pp` |

在 2,500 卡下同步落盘尚能勉强摸到 `85.64%`，到了万卡至四万卡则崩盘至 `70.85% → 41.16%`；异步 + 2% 热备在两万卡（`2 h`）仍守住 `85.48%`，在四万卡仍拉开 `+36.25 pp` 代差。

#### 3. 20 种子稳定性与 `seed=61` 格点边界启示

在 `seeds=42..61` 上，同步最优落于 `69.00%–74.62%`（均 `71.10%`，`τ* ∈ {45, 60}`）；异步 + 2% 热备落于 `88.54%–90.70%`（均 `89.22%`），净增 `+16.08–20.00 pp`（均 `+18.12 pp`），20 组全部远超 `85%` 线。其中 `19/20` 四项断言全绿，仅 `seed=61` 触发 `async_has_interior_optimum = False`——该种子随机故障略密，把连续最优点从 `15.35 m` 拉向左侧，使格点左端点 `10 m`（`88.55%`，净增 `+18.39 pp`）略高于 `20 m`。这提示生产部署异步内存快照后，候选周期网格应向下覆盖至 `5 min` 甚至步级细粒度快照[[7]](https://www.usenix.org/conference/fast21/presentation/mohan)[[8]](https://www.cs.rice.edu/~eugeneng/papers/SOSP23.pdf)。

---

### 3.3 `ai_inference_pd` 抢占时序解剖与 55 秒相变曲线实跑

先通过图 3 的时空泳道图看清共置 GPU 内部「长 Prompt 插入如何冻结并发 Decode」的微观因果链：

![PD 共置模式下长 Prompt 非抢占 Prefill 阻断并发 Decode 的抢占时序](assets/15-ai-cluster-ettr-inference-des/fig-03.svg)

执行以下命令复现 55 秒完整压测并导出图 4：

```bash
python3 tools/sim.py ai_inference_pd --seed 42 --json
python3 tools/sim.py ai_inference_pd --seed 42 --export-plot figures/15-ai-cluster-ettr-inference-des/04.json
```

在 `seed=42` 下两项内置断言全部通过，图 4 为导出的 55 秒逐秒窗口 TPOT P99 实跑曲线：

![大模型推理长短 Prompt 混布：共置抢占 vs PD 分离 TPOT P99](assets/15-ai-cluster-ettr-inference-des/fig-04.svg)

下表汇集 `seed=42` 突增窗（`t=18..38s`）的分位全景、SLO 达标率、有效吐字与并发堆积真相：

| 核心指标（`seed=42`，`8 GPU`，`12.0 req/s`） | PD 共置（8 卡） | PD 分离（`4P+4D`，`12 ms` KV） | 对比与工程含义 |
|---|---|---|---|
| 突增窗 TPOT P50 / P90 / P95 | `39.20` / `165.20` / `220.40 ms` | `21.25` / `23.14` / `23.85 ms` | 共置 P50 制造假绿盲区，P90 已超红线 `3.3×` |
| 突增窗 TPOT P99 / P99.9 | `508.38` / `587.16 ms` | `25.21` / `26.56 ms` | 分离压降 P99 达 `95.0%`（相差 `20.2×`） |
| 突增窗 Token 达标率（`≤ 50 ms`） | `62.50%` | `100.00%` | 共置逾三分之一吐字违背流式阅读 SLO |
| 突增窗产出 Decode Token 数 | `4,981 tokens` | `6,213 tokens` | 分离消除阻塞，有效吞吐反增 `+24.7%` |
| 全周期 TTFT P50 / P95 / P99 | `206.49` / `482.99` / `583.35 ms` | `40.44` / `424.36` / `576.20 ms` | 分离短请求 TTFT P50 提速 `5.1×`，P95 优 `58.63 ms` |
| 活跃 Decode 峰值 / `t=38s` 积压 | `99` 条 / `70` 条 | `20` 条 / `6` 条 | 共置驻留拉长制造 `5×` 并发雪球 |
| 恢复窗（`t=41..55s`）P99 均值 / 峰值 | `499.70 ms` / `708.53 ms` | `23.61 ms` / `24.96 ms` | 突增结束 17 秒后共置仍深陷排空拖尾 |

三处反直觉现象值得深思：
1. **为什么 `4P + 4D` 的 TTFT 反而更低？** 共置模式下，8 张卡的 `gpu_busy_until` 同时被大量堆积的 Decode 步挤占，短 Prompt 也要苦等队列排空（TTFT P50 高达 `206.49 ms`）；而在 `4P + 4D` 下，4 张 P 卡摆脱了 Decode 干扰，利用率仅 `56.5%`，短请求连带 `12 ms` KV 传输总共才 `~40 ms`。
2. **「先潜伏、后爆发、久不散」的三段式拖尾**：图 4 中共置在 `t=15..30s` 仅蹦出两根孤立尖刺（`352.02 ms` / `409.96 ms`），从 `t=31s` 起才跨过排队临界点连续冲上 `587.16 ms`，并因 `t=38s` 时仍积压着 `70` 条活跃解码请求，把高延迟一路拖过恢复窗并在 `t=45s` 冲出 `708.53 ms` 峰值——这也说明 10 秒短压测极易漏检共置雪崩。
3. **有效吞吐与尾延迟双向胜出**：分离模式在 `100%` 守住 `50 ms` SLO 的同时，实际多吐出 `+24.7%` 的 token，印证了 DistServe 以 SLO Goodput 为核心目标的架构洞察[[14]](https://www.usenix.org/conference/osdi24/presentation/zhong-yinmin)。

### 3.4 推理侧四维敏感度扫参与 20 种子鲁棒性验证

#### 1. 8 卡全部 7 种 P/D 配比扫参

| 配比（8 GPU） | P 池突增利用率 $`\rho_P`$ | 突增 TPOT P99（`ms`） | 全周期 TTFT P95（`ms`） | 工程裁决 |
|---|---|---|---|---|
| `1P + 7D` | `226%`（发散） | `21.96` | `20,589.25` | 极端 Prefill 饥饿，首字超 20 秒 |
| `2P + 6D` | `113%`（发散） | `23.11` | `1,682.03` | P 池过载，TTFT 恶化至共置 `3.5×` |
| `3P + 5D` | `75.3%` | `23.96` | `476.34` | 临界安全，抗突发裕量偏紧 |
| `4P + 4D`（甜点） | `56.5%` | `25.21` | `424.36` | 双 SLO 协同最优 |
| `5P + 3D` | `45.2%` | `25.51` | `416.14` | 双指标健康，略偏重 P 池 |
| `6P + 2D` | `37.7%` | `27.95` | `403.53` | D 池单卡并发抬头 |
| `7P + 1D` | `32.3%` | `39.47` | `397.72` | 单 D 卡承压，TPOT 逼近 `50 ms` |

突增窗 P 池需求（含 `12 ms` KV 占槽）为 $`12.0 \times (0.45 \times 0.360 + 0.55 \times 0.026 + 0.012) = 2.26\text{ GPU-s/s}`$，因此 `n_p ≤ 2` 必然发散。真实场景中长输出（如思维链）需偏重 D 池，长输入摘要需偏重 P 池，切忌写死静态配比[[14]](https://www.usenix.org/conference/osdi24/presentation/zhong-yinmin)[[16]](https://arxiv.org/abs/2311.18677)。

#### 2. 长 Prompt 占比扫参（`5%` 到 `85%`）

| 长 Prompt 占比 | 共置 TPOT P99 / TTFT P95（`ms`） | `4P + 4D` TPOT P99 / TTFT P95（`ms`） | 架构分水岭 |
|---|---|---|---|
| `5%` | `67.34` / `325.29` | `24.28` / `356.53` | 短请求主导：共置 TTFT 更低 `31.2 ms` |
| `10%` | `69.73` / `354.82` | `24.38` / `388.07` | 轻度混布：共置加 Chunked Prefill 更轻量 |
| `25%` | `376.89` / `402.48` | `24.27` / `399.67` | 相变拐点：共置 TPOT 骤增 `5.4×`，分离双胜 |
| `45%`（基准） | `508.38` / `482.99` | `25.21` / `424.36` | 典型混布：分离压低 TPOT `20.2×` |
| `65%` | `625.50` / `635.88` | `24.21` / `576.86` | 重度长文：分离全面胜出，P 池达 `81%` |
| `85%` | `821.17` / `1,235.06` | `23.58` / `1,341.33` | 极端纯长文：`4P` 触 `99.8%` 饱和，须动态扩 P 池 |

#### 3. 跨机 KV 传输延迟与入口到达率扫参

| KV 传输（`4P+4D`） | 物理互联参照 | 突增 TPOT P99 | 全周期 TTFT P95 | 到达率（`req/s`） | 共置 TPOT99（达标）/ TTFT95 | `4P+4D` TPOT99（达标）/ TTFT95 |
|---|---|---|---|---|---|---|
| `5 ms` | NVLink / 400G IB | `24.28 ms` | `399.58 ms` | `8.0` | `39.20 ms` (`99.7%`) / `397.27 ms` | `23.42 ms` (`100%`) / `398.07 ms` |
| `12 ms` | 同架 RDMA/RoCEv2 | `25.21 ms` | `424.36 ms` | `10.0` | `61.20 ms` (`95.8%`) / `398.43 ms` | `24.31 ms` (`100%`) / `418.98 ms` |
| `30 ms` | 跨架无损 RoCEv2 | `24.11 ms` | `433.17 ms` | `12.0` | `508.38 ms` (`62.5%`) / `482.99 ms` | `25.21 ms` (`100%`) / `424.36 ms` |
| `80 ms` | 慢以太网/PFC 拥塞 | `23.89 ms` | `654.71 ms` | `14.0` | `917.66 ms` (`40.1%`) / `1369.0 ms` | `24.30 ms` (`100%`) / `466.36 ms` |
| `150 ms` | 无 RDMA 跨区 | `23.18 ms` | `828.81 ms` | `16.0` | `2056.9 ms` (`0.0%`) / `3206.9 ms` | `25.33 ms` (`100%`) / `563.18 ms` |
| — | — | — | — | `18.0` | `3115.3 ms` (`0.0%`) / `4416.5 ms` | `26.12 ms` (`100%`) / `847.05 ms` |

左右两半表合看结论无比锋利：一方面，跨机 KV 传输必须压在 `≤ 30 ms` 才能保证 TTFT 不反噬（`80–150 ms` 时 TTFT 相对共置基线恶化 `36%–72%`，相对 `12 ms` 档恶化 `54%–95%`），这正是 Splitwise 与 Mooncake 将 GPUDirect RDMA 列为前提的原因[[16]](https://arxiv.org/abs/2311.18677)[[17]](https://www.usenix.org/conference/fast25/presentation/qin)；另一方面，只要互联过关，PD 分离在 `16–18 req/s` 下仍保持 `100%` TPOT 达标，把同等 8 卡的 SLO 有效容量几乎翻倍。在 `seeds=42..61` 的 20 种子验证中，`ai_inference_pd` 达成 `20/20` 全绿：共置 TPOT P99 剧烈震荡于 `341.24–899.42 ms`（均 `481.21 ms`），而 PD 分离死锁在 `24.07–25.21 ms`（均 `24.30 ms`，全距仅 `1.14 ms`）。

### 3.5 双仿真统一消融与拐点矩阵

图 5 将 `VER-15A` 与 `VER-15B` 全部关键实跑工况汇总为一张对照矩阵：

![双仿真消融与敏感度对照：训练 ETTR 组合增益与推理 PD 配比甜点](assets/15-ai-cluster-ettr-inference-des/fig-05.svg)

跨训练与推理两条战线看，底层工程律高度统一：局部参数微调永远打破不了大粒度同步阻塞的物理上限；唯有以结构解耦切断阻塞，并用离散事件仿真把显式小税负（2% 热备算力 / 12 ms KV 传输与 P/D 切分）核算到拐点之内，系统才实现跨数量级的可靠性跃迁。

---

## 第 4 章 · 模型抽象边界与落到真实生产的护栏

确定性 DES 用几十行代码锁定一阶相变，但落地到生产集群前，必须明确模型主动省略的二阶、三阶复杂性，并逐项补齐经过工业验证的工程护栏。

### 4.1 双仿真模型的六条抽象边界

| 所属模型 | 模型刻意简化 | 真实生产偏差方向与工程风险 |
|---|---|---|
| `ai_training_ettr` | 独立指数故障到达 `Exp(1/240m)` | 真实机房存在共因故障（母线闪断、液冷 CDU 告警、ToR 固件缺陷同挂 8–72 卡）与早期浴缸效应，共因脉冲可瞬间抽干 2% 热备池退回冷重启 |
| `ai_training_ettr` | 故障即时可见，无慢节点与静默损坏 | 降频 Straggler 借同步屏障拖慢全群；静默数据损坏（SDC）导致 Loss 缓变，数小时后才暴露并迫使跨越多个 Checkpoint 回滚[[4]](https://inria.hal.science/hal-04767137) |
| `ai_training_ettr` | 停顿 `C` 与重启 `R` 为固定常量 | 万卡齐写或齐读数 TB Checkpoint 易引爆并行存储 I/O 恢复风暴，叠加 NCCL 建环与编译缓存重建令 `C`/`R` 呈重尾抖动[[11]](https://docs.nvidia.com/deeplearning/nccl/user-guide/docs/index.html) |
| `ai_inference_pd` | 固定 `24` Decode tokens，无显存上限 | 真实思维链输出呈极端重尾（至 8K+ tokens），KV Cache 撞穿 HBM 上限会触发 vLLM 换出 CPU 或驱逐重算，引发秒级尖刺[[13]](https://arxiv.org/abs/2309.06180) |
| `ai_inference_pd` | 未建模 Prefix Cache 与 Chunked Prefill | 开启 SGLang RadixAttention 前缀复用可砍掉大半重复长 Prefill[[18]](https://arxiv.org/abs/2312.07104)；Sarathi-Serve Chunked Prefill 可把 4K Prefill 拆块混批，显著压低共置抢占[[15]](https://www.usenix.org/conference/osdi24/presentation/agrawal) |
| `ai_inference_pd` | KV 传输为 `12 ms` 常量，无网络排队 | 70B/405B 模型高并发 32K 上下文推送数十 GB/s KV 流时，若缺乏拥塞隔离易触发 RoCEv2 PFC 反压，将传输拖入 `80–150 ms` 退化区[[17]](https://www.usenix.org/conference/fast25/presentation/qin) |

### 4.2 万卡训练侧的四道生产护栏

1. **两阶段异步分层 Checkpoint 取代同步刷盘**：训练步边界仅做 GPU HBM 到本机 Host DRAM 的秒级高速拷贝，随后立即恢复计算，后台线程再错峰刷入对象存储。成熟工业范式包括 FAST 2021 *CheckFreq*（`snapshot()` 与 `persist()` 流水线解耦加可恢复数据迭代器）[[7]](https://www.usenix.org/conference/fast21/presentation/mohan)、SOSP 2023 *GEMINI*（跨机 CPU 内存冗余与通信交错调度，恢复提速超 13 倍）[[8]](https://www.cs.rice.edu/~eugeneng/papers/SOSP23.pdf)、NSDI 2024 *MegaScale* 两阶段快照[[5]](https://www.usenix.org/conference/nsdi24/presentation/jiang-ziheng)以及 PyTorch 官方 `torch.distributed.checkpoint`（DCP）原生 `async_save`[[10]](https://pytorch.org/docs/stable/distributed.checkpoint.html)。
2. **定量热备池 + 持续健康预检 + 自动轨道对齐隔离**：按实测 `MTBF` 与 RMA 周期经 DES 核定 `1%–3%` 热备池（防 `≥5%` 过度扣损）；对闲置热备机周期性执行 GEMM、NVLink/RDMA 带宽与 ECC/Xid 预检，杜绝把带病备机拉入作业；配合秒级心跳定界、自动污点隔离与同轨道（Rail-Aligned）节点替换，把端到端重启锁定在 `5–8 min`[[1]](https://arxiv.org/abs/2407.21783)[[5]](https://www.usenix.org/conference/nsdi24/presentation/jiang-ziheng)。
3. **内存优先与树状广播恢复，消灭存储风暴**：9,992 张存活卡优先从本机 DRAM 重载一致快照，仅新补热备节点经 RDMA 从数据并行同组副本拉取分片或由少量代理树状广播，避免万卡齐轰远端对象存储。
4. **慢节点在线检出与多代不可变快照防 SDC**：实时采集步级集合通信尾延迟抓拍 Straggler；存储端保留多代不可变历史快照并配在线 Loss 尖刺监控与确定性 Golden Batch 校验，防静默损坏回滚无门。详见 [AI-05｜大规模分布式训练容错](https://zyaochen.github.io/sre-ai-infra/05-distributed-training-fault-tolerance/)、[AI-06｜掉队节点、降频与静默数据损坏](https://zyaochen.github.io/sre-ai-infra/06-stragglers-silent-corruption/)、[AI-07｜检查点编排与有效训练时间算术](https://zyaochen.github.io/sre-ai-infra/07-checkpoint-orchestration-ettr/) 与 [CTL-19｜训练作业控制与 Young/Daly 公式](https://zyaochen.github.io/sre-control/19-training-job-control/)。

### 4.3 在线推理侧的四道生产护栏与统一架构选型树

1. **划清 Chunked Prefill 与 PD 分离的适用分水岭**：短 Prompt 主导（长占比 `< 10%`）或缺乏低延迟 RDMA 时，优先采用 Sarathi-Serve 风格的 Chunked Prefill 无停顿混批[[15]](https://www.usenix.org/conference/osdi24/presentation/agrawal)，免除跨机 KV 传输与池化碎片；当长 Prompt 占比持续越过 `20%–25%`、TPOT SLO 刚性且互联能稳住 `≤ 30 ms` KV 传输时，切换至 DistServe / Splitwise / Mooncake / vLLM Disaggregated Prefilling 范式的 PD 分离，并在大规模集群进一步探索高算力卡做 Prefill、高带宽卡做 Decode 的异构分工[[14]](https://www.usenix.org/conference/osdi24/presentation/zhong-yinmin)[[16]](https://arxiv.org/abs/2311.18677)[[17]](https://www.usenix.org/conference/fast25/presentation/qin)[[19]](https://docs.vllm.ai/en/latest/features/disagg_prefill.html)。
2. **以 Prefix-Aware 路由与分布式 KV Cache 池源头减负**：入口网关按前缀哈希将共享系统提示词与多轮会话粘性路由至已缓存节点，单机配合 SGLang *RadixAttention*[[18]](https://arxiv.org/abs/2312.07104)，集群级引入 *Mooncake Store* 聚合 CPU DRAM/SSD/RDMA 以存储换算力[[17]](https://www.usenix.org/conference/fast25/presentation/qin)，并叠加模型侧 GQA / DeepSeek-V3 MLA 压缩大幅削减 KV 传输体积[[9]](https://arxiv.org/abs/2412.19437)。
3. **动态 P/D 配比与同构权重驻留角色切换**：控制面按滑动窗输入/输出长度分布与 P/D 队列深度分钟级调配实例配比；同构集群在权重常驻前提下排空在途请求即可秒级完成 P ↔ D 角色切换，避免冷拉权重镜像滞后。
4. **预测性早拒绝与显存/Token 双重背压**：借鉴 Mooncake *Conductor* 在准入前预测 TTFT/TBT 对越界请求执行早拒绝[[17]](https://www.usenix.org/conference/fast25/presentation/qin)，配合 D 池 KV 显存 `85%` 软水线拦截防驱逐重算，以及输入/输出加权 Token 级双桶限流防单租户打爆共享 P 池。

图 6 将训练与推理两条战线的全部仿真拐点与反模式收敛为一张架构评审选型树：

![AI 集群训练容错与在线推理调度架构选型决策树](assets/15-ai-cluster-ettr-inference-des/fig-06.svg)

跨代升级硬件或切换模型架构（如稠密模型转 MLA MoE、RoCEv2 转全机柜 NVLink72）时，切忌照搬旧常数，应将新基准参数回填进离散事件仿真器重跑扫参，上线前用机器画出新相变拐点。

### 4.4 延伸阅读与跨书索引

- **大规模训练容错、检查点存储与控制**：[AI-05｜大规模分布式训练容错](https://zyaochen.github.io/sre-ai-infra/05-distributed-training-fault-tolerance/)、[AI-06｜掉队节点、降频与静默数据损坏](https://zyaochen.github.io/sre-ai-infra/06-stragglers-silent-corruption/)、[AI-07｜检查点编排与有效训练时间算术](https://zyaochen.github.io/sre-ai-infra/07-checkpoint-orchestration-ettr/)、[SYS-19｜AI 存储与 Checkpoint 工程](https://zyaochen.github.io/sre-system/19-ai-storage-checkpoint/)、[CTL-19｜训练作业控制与 Young/Daly 公式](https://zyaochen.github.io/sre-control/19-training-job-control/)。
- **在线大模型推理排队、PD 分离与 KV 路由**：[AI-09｜推理服务的排队论与显存动力学](https://zyaochen.github.io/sre-ai-infra/09-inference-queueing-kv-memory/)、[AI-10｜Prefill 与 Decode 分离部署](https://zyaochen.github.io/sre-ai-infra/10-prefill-decode-disaggregation/)、[AI-11｜KV Cache 分级复用与 Prefix-Aware 路由](https://zyaochen.github.io/sre-ai-infra/11-kv-cache-prefix-routing/)。
- **硬件故障、高速互联、算法与白板推演**：[FAC-18｜GPU 机群硬件故障统计](https://zyaochen.github.io/sre-facility/18-gpu-fleet-hardware-failures/)、[NET-20｜万卡集群网络演进与 PD 分离 KV 网络](https://zyaochen.github.io/sre-network/20-gpu-fabric-sre/)、[DIST-24｜万卡 AI 集群的分布式算法](https://zyaochen.github.io/distributed-algorithms/24-ai-cluster-distributed-algorithms/)、[DRILL-10｜万卡训练 ETTR、推理显存与 Ops Agent 熔断五题推演](https://zyaochen.github.io/sre-review-drills/10-ai-training-inference-agents/)。

---

## 参考文献

[1] Llama Team, AI @ Meta. *The Llama 3 Herd of Models*. arXiv:2407.21783, 2024 (https://arxiv.org/abs/2407.21783)

[2] John T. Daly. *A Higher Order Estimate of the Optimum Checkpoint Interval for Restart Dumps*. Future Generation Computer Systems, 22(3):303–312, 2006 (https://doi.org/10.1016/j.future.2004.11.016)

[3] Anne Benoit, Yishu Du, Thomas Herault, Loris Marchal, Guillaume Pallez, Lucas Perotin, Yves Robert, Hongyang Sun, Frédéric Vivien. *Checkpointing à la Young/Daly: An Overview*. IC3 2022, INRIA HAL hal-03830322 (https://inria.hal.science/hal-03830322)

[4] Leonardo Bautista-Gomez, Anne Benoit, Sheng Di, Thomas Herault, Yves Robert, Hongyang Sun. *A Survey on Checkpointing Strategies: Should We Always Checkpoint à la Young/Daly?*. Future Generation Computer Systems, 161:315–328, 2024, INRIA HAL hal-04767137 (https://inria.hal.science/hal-04767137)

[5] Ziheng Jiang, Haibin Lin, Yinmin Zhong, Qi Huang, Yangrui Chen, Zhi Zhang, et al. *MegaScale: Scaling Large Language Model Training to More Than 10,000 GPUs*. USENIX NSDI 2024 (https://www.usenix.org/conference/nsdi24/presentation/jiang-ziheng)

[6] Qinghao Hu, Zhisheng Ye, Zerui Wang, Guoteng Wang, Meng Zhang, Qiaoling Chen, et al. *Characterization of Large Language Model Development in the Datacenter*. USENIX NSDI 2024 (https://www.usenix.org/conference/nsdi24/presentation/hu)

[7] Jayashree Mohan, Amar Phanishayee, Vijay Chidambaram. *CheckFreq: Frequent, Fine-Grained DNN Checkpointing*. USENIX FAST 2021 (https://www.usenix.org/conference/fast21/presentation/mohan)

[8] Zhuang Wang, Zhen Jia, Shuai Zheng, Zhen Zhang, Xinwei Fu, T. S. Eugene Ng, Yida Wang. *GEMINI: Fast Failure Recovery in Distributed Training with In-Memory Checkpoints*. ACM SOSP 2023 (https://www.cs.rice.edu/~eugeneng/papers/SOSP23.pdf)

[9] DeepSeek-AI. *DeepSeek-V3 Technical Report*. arXiv:2412.19437, 2024 (https://arxiv.org/abs/2412.19437)

[10] PyTorch Contributors. *Distributed Checkpoint (DCP) — torch.distributed.checkpoint*. PyTorch Official Documentation (https://pytorch.org/docs/stable/distributed.checkpoint.html)

[11] NVIDIA Corporation. *NVIDIA Collective Communications Library (NCCL) User Guide*. NVIDIA Official Documentation (https://docs.nvidia.com/deeplearning/nccl/user-guide/docs/index.html)

[12] Gyeong-In Yu, Joo Seong Jeong, Geon-Woo Kim, Soojeong Kim, Byung-Gon Chun. *Orca: A Distributed Serving System for Transformer-Based Generative Models*. USENIX OSDI 2022 (https://www.usenix.org/conference/osdi22/presentation/yu)

[13] Woosuk Kwon, Zhuohan Li, Siyuan Zhuang, Ying Sheng, Lianmin Zheng, Cody Hao Yu, Joseph E. Gonzalez, Hao Zhang, Ion Stoica. *Efficient Memory Management for Large Language Model Serving with PagedAttention*. ACM SOSP 2023, arXiv:2309.06180 (https://arxiv.org/abs/2309.06180)

[14] Yinmin Zhong, Shengyu Liu, Jianbo Hu, Xuanzhe Liu, Xin Jin, Junda Chen, Hao Zhang, Yibo Zhu. *DistServe: Disaggregating Prefill and Decoding for Goodput-optimized Large Language Model Serving*. USENIX OSDI 2024 (https://www.usenix.org/conference/osdi24/presentation/zhong-yinmin)

[15] Amey Agrawal, Nitin Kedia, Ashish Panwar, Jayashree Mohan, Nipun Kwatra, Bhargav S. Gulavani, Alexey Tumanov, Ramachandran Ramjee. *Taming Throughput-Latency Tradeoff in LLM Inference with Sarathi-Serve*. USENIX OSDI 2024 (https://www.usenix.org/conference/osdi24/presentation/agrawal)

[16] Pratyush Patel, Esha Choukse, Chaojie Zhang, Aashaka Shah, Íñigo Goiri, Saeed Maleki, Ricardo Bianchini. *Splitwise: Efficient Generative LLM Inference Using Phase Splitting*. ACM/IEEE ISCA 2024, arXiv:2311.18677 (https://arxiv.org/abs/2311.18677)

[17] Ruoyu Qin, Zheming Li, Weiran He, Jialei Cui, Feng Ren, Mingxing Zhang, Yongwei Wu, Weimin Zheng, Xinran Xu. *Mooncake: Trading More Storage for Less Computation — A KVCache-centric Architecture for Serving LLM Chatbot*. USENIX FAST 2025 (https://www.usenix.org/conference/fast25/presentation/qin)

[18] Lianmin Zheng, Liangsheng Yin, Zhiqiang Xie, Chuyue Sun, Jeff Huang, Cody Hao Yu, et al. *SGLang: Efficient Execution of Structured Language Model Programs*. NeurIPS 2024, arXiv:2312.07104 (https://arxiv.org/abs/2312.07104)

[19] vLLM Contributors. *Disaggregated Prefilling*. vLLM Official Documentation (https://docs.vllm.ai/en/latest/features/disagg_prefill.html)

---

上一篇：[VER-14](./14-cell-failover-shuffle-sharding.md) · [目录](./README.md) · 下一篇：[VER-16](./16-from-spec-to-dst-ci.md)
