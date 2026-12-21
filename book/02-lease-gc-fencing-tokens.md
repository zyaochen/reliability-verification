# VER-02｜形式化状态机｜租约、GC 停顿与单调 Fencing Token 防僵尸写证明

> 在分布式系统里，一份在客户端看来仍然有效的租约，完全可能在进程进入一次垃圾回收停顿或内核调度饥饿期间悄然易主；传统单元测试与压测环境几乎永远凑不出「旧主持锁封装写请求 → 停顿超租期 → 新主获租并落盘 → 旧主苏醒后迟到写报文覆写存储」的精确并发交错。通过把租约协议与存储校验抽象为可执行的 TLA+ 状态机，TLC 模型检验器无需依赖概率运气与真实墙钟，仅生成 218 个状态便能确定性打印出 9 步最短反例 Trace，并在开启存储端单调 Fencing Token 校验后穷举 803 个生成状态（421 个唯一状态）给出零违背的机器证明。

## 核心结论

- **租约只解决崩溃后的活性（Liveness），不构成异步网络下的互斥安全性（Safety）**：Gray 与 Cheriton 在 1989 年提出带 TTL 的租约机制时，明确把安全性建立在有界时钟漂移与有界处理延迟之上[[1]](https://web.eecs.umich.edu/~mosharaf/Readings/Leases.pdf)。一旦运行时遭遇 JVM Full GC、Linux 页回收阻塞或网络队列滞留，本地自查与存储落盘之间便裂开无法缝合的 TOCTOU 窗口[[2]](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)。
- **无存储端校验时，TLC 仅需 9 步即确定性构造出僵尸写反例**：运行 `labs/tla/LeaseFencing.tla` 与 `LeaseFencingBuggy.cfg`（`EnableFencing = FALSE`，`MaxToken = 3`），TLC 仅生成 218 个状态、遍历 167 个唯一状态即在深度 9 捕获 `NoStaleWrite`（$`\text{storageVal} \ge \text{maxToken}`$）违背（退出码 12）；旧主 `c1` 在第 5 步便已从 GC 恢复（早于第 6 步新主 `c2` 获租），仅凭调度与网络延迟排到第 9 步落盘即可击穿数据一致性。
- **单调 Fencing Token 必须下沉到存储原子提交点才能闭合状态空间**：开启 `EnableFencing = TRUE`（`LeaseFencingFixed.cfg`），由存储节点维护高水位 `maxToken` 并拒收 $`\text{tok} < \text{maxToken}`$ 后，TLC 穷举全部 803 个生成状态、421 个唯一状态（深度 13），`TypeOK` 与 `NoStaleWrite` 全程 0 违背（退出码 0）。
- **锁服务的核心职责是颁发跨崩溃严格单调递增的逻辑代际，防线终点在数据面**：无论 Google Chubby 的 Sequencer[[3]](https://static.googleusercontent.com/media/research.google.com/en//archive/chubby-osdi06.pdf)、ZooKeeper 的 `zxid`[[4]](https://www.usenix.org/legacy/event/atc10/tech/full_papers/Hunt.pdf) 还是 etcd v3 的 `CreateRevision`[[5]](https://etcd.io/docs/v3.5/learning/data_model/)，若只在选主层发号而不在下游 SQL、对象存储或代理层比对水位，模型上依然等价于 `EnableFencing = FALSE`。
- **有限界检验须配合数学归纳与边界审计落地生产**：TLC 在 $`|\text{Clients}| = 2`$、$`\text{MaxToken} = 3`$ 下的穷举证明覆盖了核心交错，但生产落地还须封闭模型省略的假设——包括锁服务重启持久单调性、多存储分片水位对齐、异步主从切换丢水位，以及外部不可幂等副作用的隔离边界。

### 本章验证档案卡

| 维度 | 本章实跑证据与工程口径 |
|---|---|
| 验证方法 | 显式状态模型检验（TLA+ / TLC 广度优先全状态空间搜索）[[6]](https://lamport.azurewebsites.net/tla/book.html)[[7]](https://lamport.azurewebsites.net/tla/tools.html) |
| 可执行规约与配置 | `labs/tla/LeaseFencing.tla`、`labs/tla/LeaseFencingBuggy.cfg`、`labs/tla/LeaseFencingFixed.cfg` |
| 复现命令（Buggy） | `python3 labs/tla/run_tlc.py --spec LeaseFencing.tla --config LeaseFencingBuggy.cfg` |
| 复现命令（Fixed） | `python3 labs/tla/run_tlc.py --spec LeaseFencing.tla --config LeaseFencingFixed.cfg` |
| Buggy 实跑结果 | 违背 `NoStaleWrite`（`returncode=12`）；`states_generated=218`，`distinct_states=167`，`depth=9`，最短反例 9 步 |
| Fixed 实跑结果 | 全部通过 PASS（`returncode=0`）；`states_generated=803`，`distinct_states=421`，`depth=13`，0 违背 |
| 核心安全不变量 | `TypeOK`（变量值域约束）与 `NoStaleWrite`（$`\text{storageVal} \ge \text{maxToken}`$） |
| 适用工程边界 | 适用于独占写资源（主节点状态机、元数据协调、账务批处理、分布式调度器）；若底层存储不支持条件写且无法部署前置栅栏代理，须改用物理级隔离（STONITH）或 TrueTime 有界时钟方案[[8]](https://static.googleusercontent.com/media/research.google.com/en//archive/spanner-osdi2012.pdf) |

---

## 第 1 章 · 问题背景与传统测试的盲区

分布式系统工程师最早接触并发控制时，直觉往往来自单机多线程编程里的互斥锁（Mutex）。在单机内核态与用户态共享同一块内存、同一颗调度器的前提下，只要一个线程通过原子指令拿到了互斥锁，在它主动释放锁之前，其他线程绝不可能进入临界区。这种直觉被平移到跨机器的分布式环境后，立刻撞上了第一堵墙：节点崩溃（Crash Failure）。如果一个持有分布式互斥锁的工作节点突然断电或内核恐慌，它永远不会发出解锁请求，整个集群的临界资源将陷入永久死锁，丧失最基本的活性（Liveness）。

为了打破崩溃死锁，Cary Gray 与 David Cheriton 在 1989 年的 SOSP 论文中提出了租约（Lease）原语[[1]](https://web.eecs.umich.edu/~mosharaf/Readings/Leases.pdf)。租约本质上是一张带有过期时间戳（TTL）的限时排他通行证：锁服务将锁授予客户端 $`c_1`$，并承诺在持续时长 $`T_{\text{lease}}`$ 内不再把同一把锁授予其他客户端；客户端如果想继续持有资源，就必须在到期前不断向锁服务续约（Renew / KeepAlive）。一旦 $`c_1`$ 崩溃失联，锁服务只需安静地等到 $`T_{\text{lease}}`$ 耗尽，就能安全回收租约并重新分配给 $`c_2`$，从而同时兼顾正常路径的互斥与崩溃路径的活性。

### 1.1 租约的隐含物理假设：进程停顿为何等价于「活着却失联」

租约机制之所以在工程界反复引发静默数据损坏，根源在于它的安全性偷偷依赖了一个在通用数据中心里并不成立的强假设：时钟与执行进度有界。具体来说，Gray 与 Cheriton 证明租约互斥性的必要前提是，在客户端自认为租约仍有效的任意瞬间 $`t_{\text{client}}`$，以及该写请求最终在存储节点生效的瞬间 $`t_{\text{commit}}`$，必须满足：

$$
t_{\text{commit}} + \epsilon_{\text{clock}} < t_{\text{grant}} + T_{\text{lease}}
$$

其中 $`t_{\text{grant}}`$ 是锁服务签发租约的时刻，$`\epsilon_{\text{clock}}`$ 是锁服务、客户端与存储节点之间的时钟偏斜上界（包含漂移率与 NTP 步进跳变）。只要写请求在途经历的总耗时 $`\Delta_{\text{total}} = t_{\text{commit}} - t_{\text{grant}}`$ 突破了 $`T_{\text{lease}} - \epsilon_{\text{clock}}`$，锁服务就会判定旧主已经死亡并签发新租约，而旧主实际上并未死亡，只是被临时冻结了。

Martin Kleppmann 在 2016 年那篇引发分布式领域持久论战的文章中，将这种由异步停顿撕裂租约的失效路径剖析得极为透彻[[2]](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)。在真实生产服务器上，能够把一个健康进程冻结数秒乃至数十秒的停顿源绝不止一种，而且几乎全部发生在用户态业务代码完全无从感知的底层：

- **语言运行时 Stop-the-World（STW）垃圾回收**：以 JVM G1 收集器为例，一旦堆碎片化引发晋升失败（Evacuation Failure）或巨型对象连续分配失败，G1 会退化为串行 Full GC，在数十 GB 堆上停顿 15–60 秒[[9]](https://docs.oracle.com/en/java/javase/21/gctuning/garbage-first-g1-garbage-collector1.html)。即便升级至 JDK 21 分代 ZGC（JEP 439），当分配速率超过并发回收吞吐时仍会触发分配停滞（Allocation Stall），阻塞业务线程数秒[[10]](https://openjdk.org/jeps/439)。
- **操作系统内存回收与磁盘 I/O 阻塞**：在容器混部宿主机上，内存触及 `memory.high` 触发 Linux Direct Reclaim，或持锁期间发生缺页中断等待慢盘换入，都会把进程挂起在不可中断状态，既无法续租也无法感知墙钟越界。
- **虚拟化层与调度器抖动**：虚拟机热迁移的内存静默拷贝窗、宿主机 CPU 超卖引发的 `steal time` 飙升，或容器 CPU quota 耗尽后的 `cfs_period` 节流，都会把毫秒级临界区拉长数倍。
- **网络排队与 TCP 重传滞留**：即便进程零停顿，写请求数据包仍可能在内核发送缓冲、拥塞交换机浅缓冲或跨可用区丢包重传中滞留数秒，抵达存储节点时新主已完成接管并提交更新版本。

### 1.2 为什么「写前自检 TTL」是一场注定失败的 TOCTOU 幻觉

面对上述停顿，常见直觉是在发写前用本地单调时钟（`CLOCK_MONOTONIC`）核对「距租约到期是否至少剩余 5 秒」，甚至再加一次发往锁服务的 RPC 二次确认。但从并发理论看，这两道自检等价于经典的检查时与使用时竞态（TOCTOU）。在检查返回 `true` 的那条指令与数据最终在存储磁盘原子提交之间，始终隔着线程抢占、安全点 STW 停顿、内核协议栈排队、网络传输与存储接收队列五层异步边界；只要任意一环延迟超过安全余量，旧主写包依然会覆写新数据。

更危险的是，客户端自检容易制造虚假安全感。Kleppmann 与 Salvatore Sanfilippo（antirez）关于 Redis Redlock 的论战清晰划出了两条用途边界[[2]](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)[[11]](https://antirez.com/news/101)：若锁只作「效率锁」（重复执行一次计算只多花算力、不坏状态），租约加本地余量足够；若锁承载「正确性锁」（旧主覆写即导致数据回退或元数据损坏），停留在客户端侧的任何检查都不构成安全证明。

![从纯互斥锁到存储端单调 Fencing Token：三代防僵尸写方案的演进与代价](assets/02-lease-gc-fencing-tokens/fig-01.svg)

三代方案的演进本质上是信任边界不断下移的过程：第一代用 TTL 换取崩溃活性却把正确性押给物理时钟；第二代在客户端加自查却绕不开 TOCTOU 异步鸿沟；直到第三代，系统借用 Lamport 在 1978 年提出的逻辑单调序思想[[12]](https://lamport.azurewebsites.net/pubs/time-clocks.pdf)，由锁服务颁发全局单调递增 Fencing Token，并由存储节点在落盘原子提交点核验水位。

### 1.3 传统测试、压测与随机混沌为什么抓不住这 9 步交错

许多核心系统历经上千单元测试与压测，仍在上线数月后爆发僵尸写覆写，根源在于传统验证的采样盲区。第一，单元测试只覆盖孤立单步逻辑（获租能写、过期抛错），不会把「过检封装写包 → 停顿超租期 → 竞争者抢租落盘 → 旧包迟到覆盖」的 9 步并发事件拼到同一条时间线上。第二，预发与压测环境堆内存充裕、同机房 RTT 稳定在亚毫秒级，即便用 `kill -STOP` 随机注入暂停，同时命中「卡在发写后落盘前」「时长超 TTL」「竞争者恰巧完成写入」「旧包恰巧晚到」四个独立条件的联合概率极低。第三，覆写瞬间双方客户端均收到 `200 OK`，无报错堆栈也无 5xx 告警，故障往往拖到次日对账才暴露。AWS 总结其 TLA+ 实践时指出，此类多步精巧交错靠黑盒测试极难稳定复现，而模型检验器能在数秒内直接定位[[13]](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)。

---

## 第 2 章 · 数学建模与形式化规约

要让机器帮我们搜遍所有人类直觉遗漏的并发交错，第一步必须把模糊的架构白板图翻译成精确的数学状态机。在 TLA+（Temporal Logic of Actions）中，一个分布式协议不需要依赖线程库、套接字或系统时钟，而是完全由两部分构成：初始状态谓词 `Init` 与下一步状态转移关系 `Next`[[6]](https://lamport.azurewebsites.net/tla/book.html)。系统的全部合法执行历史就是一个无限（或有界）状态序列 $`s_1 \to s_2 \to s_3 \to \dots`$，其中 $`s_1`$ 满足 `Init`，且每一步转移 $`(s_i, s_{i+1})`$ 满足 `Next` 或保持所有变量不变（Stuttering Step）。

本节逐行拆解本书配套的可执行规约 `labs/tla/LeaseFencing.tla`（完整代码共 127 行），并对照它的双配置验证文件 `LeaseFencingBuggy.cfg` 与 `LeaseFencingFixed.cfg`。整套规约的设计严格遵循「最小足够模型」（Minimal Faithful Model）原则：砍掉心跳报文字节格式、TCP 握手与具体业务载荷等无关细节，仅保留足以决定僵尸写生死的 7 个状态变量、6 个原子动作与 1 个核心开关 `EnableFencing`。

### 2.1 模型常量、参与者集合与 7 个状态变量

打开 `labs/tla/LeaseFencing.tla` 的声明区，可以看到规约仅引入两个外部配置常量和一个由两台竞争客户端组成的有限集合 `Clients`：

```tla
EXTENDS Naturals

CONSTANTS
    MaxToken,           \* Maximum monotonic fencing token issued by lock service
    EnableFencing       \* Guard: storage rejects writes with token < maxToken

Clients == {"c1", "c2"}

VARIABLES
    lockToken,          \* 0..MaxToken (monotonic token counter on lock service)
    leaseHolder,        \* Clients \cup {"none"}
    clientToken,        \* [Clients -> 0..MaxToken] (token held by each client)
    pendingWrite,       \* [Clients -> 0..MaxToken] (in-flight write token; 0 = none)
    paused,             \* [Clients -> BOOLEAN] (client stalled in GC pause)
    storageVal,         \* 0..MaxToken (token of the most recent write applied)
    maxToken            \* 0..MaxToken (highest token ever applied to storage)
```

这 7 个状态变量共同刻画了「锁服务—客户端—存储节点」三方在任意离散时刻的全局快照，且每一个变量的语义都直接对应真实分布式系统里的物理状态：

| 状态变量 | 所属角色 | 类型域（`TypeOK`） | 初始值（`Init`） | 工程语义映射 |
|---|---|---|---|---|
| `lockToken` | 锁服务 | $`0..\text{MaxToken}`$ | 0 | 锁服务持久维护的全局单调递增发号器（对应 Chubby `generation` / etcd `CreateRevision`） |
| `leaseHolder` | 锁服务 | `Clients \cup {"none"}` | `"none"` | 锁服务当前认可的唯一租约持有者；`"none"` 表示锁空闲或已被超时回收 |
| `clientToken` | 客户端集合 | `[Clients -> 0..MaxToken]` | 全 0 | 每个客户端本地内存里最近一次获租时收到的 Fencing Token |
| `pendingWrite` | 客户端/网络通道 | `[Clients -> 0..MaxToken]` | 全 0 | 每个客户端已通过本地检查、准备落盘或在网络中排队的写请求所携带的令牌；0 表示无在途写 |
| `paused` | 客户端运行时 | `[Clients -> BOOLEAN]` | 全 `FALSE` | 布尔标志，标识客户端当前是否正处于超过租约 TTL 的 STW GC 停顿或内核挂起状态 |
| `storageVal` | 存储节点 | $`0..\text{MaxToken}`$ | 0 | 存储节点当前最新生效的数据版本（用写入者的令牌号代表数据代际，便于直接判别是否发生历史倒退） |
| `maxToken` | 存储节点 | $`0..\text{MaxToken}`$ | 0 | 存储节点自启动以来曾成功接受过的最高 Fencing Token 水位（高水位栅栏） |

这里有两处建模取舍决定了规约的紧凑度与完备性：第一，规约未声明持续递增的物理时钟 `clock`，而是用非确定性动作 `GCPauseExceedsLease(c)` 直接刻画「停顿越过租约 TTL 且锁服务回收租约」的结构性事件——既避免连续时钟带来的状态空间爆炸，又等价覆盖了任意停顿时长与时钟偏斜的最坏情形；第二，`storageVal` 用写入者携带的令牌号代表数据代际，使「存储数据永不回退到更早任期」可直接写成简洁不等式 `storageVal >= maxToken`。

### 2.2 6 个原子动作与非确定性交错语义

在 TLA+ 规约里，`Next` 将所有客户端的 6 个原子动作以析取（`\/`）形式组合起来，意味着在任意时刻，只要某个客户端的某个动作的前置条件（Enabling Condition）为真，系统就可以非确定性地选择执行该动作。这正是 TLC 能够模拟任意线程调度、任意 GC 停顿时机与任意网络包乱序送达的数学基础。

```tla
\* 动作 1：空闲且未停顿、无在途写的客户端获取排他租约并领取单调递增令牌
AcquireLease(c) ==
    /\ leaseHolder = "none"
    /\ ~paused[c]
    /\ pendingWrite[c] = 0
    /\ lockToken < MaxToken
    /\ lockToken' = lockToken + 1
    /\ leaseHolder' = c
    /\ clientToken' = [clientToken EXCEPT ![c] = lockToken + 1]
    /\ UNCHANGED <<pendingWrite, paused, storageVal, maxToken>>

\* 动作 2：当前合法持租者在本地构造写请求，将自身令牌绑定至 pendingWrite[c]
PrepareWrite(c) ==
    /\ leaseHolder = c
    /\ ~paused[c]
    /\ clientToken[c] > 0
    /\ pendingWrite[c] = 0
    /\ pendingWrite' = [pendingWrite EXCEPT ![c] = clientToken[c]]
    /\ UNCHANGED <<lockToken, leaseHolder, clientToken, paused, storageVal, maxToken>>

\* 动作 3：客户端在封装写请求后突发超过租约 TTL 的 GC 停顿，锁服务自动回收租约
GCPauseExceedsLease(c) ==
    /\ leaseHolder = c
    /\ ~paused[c]
    /\ pendingWrite[c] > 0
    /\ paused' = [paused EXCEPT ![c] = TRUE]
    /\ leaseHolder' = "none"
    /\ UNCHANGED <<lockToken, clientToken, pendingWrite, storageVal, maxToken>>

\* 动作 4：客户端从 GC 停顿中苏醒（依然不知道自己已经丢了租约）
GCResume(c) ==
    /\ paused[c]
    /\ paused' = [paused EXCEPT ![c] = FALSE]
    /\ UNCHANGED <<lockToken, leaseHolder, clientToken, pendingWrite, storageVal, maxToken>>

\* 动作 5：客户端在完成所有在途写后主动释放租约
ReleaseLease(c) ==
    /\ leaseHolder = c
    /\ ~paused[c]
    /\ pendingWrite[c] = 0
    /\ leaseHolder' = "none"
    /\ UNCHANGED <<lockToken, clientToken, pendingWrite, paused, storageVal, maxToken>>
```

逐条审视这 5 个客户端与锁服务侧动作的前置条件，可以发现规约对「正常业务行为」给予了相当善意的约束——它甚至没有引入恶意客户端或代码 Bug：

1. 在 `AcquireLease(c)` 中，锁服务严格保证了互斥性：只有当 `leaseHolder = "none"` 时才允许发放新租约，且每次发租都会把 `lockToken` 严格递增 1 并同步写入 `clientToken[c]`。也就是说，锁服务自身在任意时刻绝不会把租约同时签发给两个客户端。
2. 在 `PrepareWrite(c)` 中，客户端严格遵守了「发写前检查租约」的最佳实践：`leaseHolder = c` 与 `~paused[c]` 同时为真时，客户端才封装写请求并把自己的令牌写入 `pendingWrite[c]`。换句话说，这个客户端已经做完了我们在第 1.2 节讨论过的「写前二次确认」——它在 `PrepareWrite` 瞬间确确实实是全集群唯一的合法主节点。
3. 在 `GCPauseExceedsLease(c)` 中，停顿精准地发生在 `pendingWrite[c] > 0` 之后：客户端刚刚通过所有本地与远程检查并封装好写请求，还没来得及把写请求落盘，JVM 便进入了超长 GC 停顿。由于停顿时间超过了租约 TTL，锁服务依据超时约定将 `leaseHolder'` 重置为 `"none"`，但客户端进程冻结在停顿瞬间，其内存或网卡发送队列里的 `pendingWrite[c]` 原封不动地保留着旧令牌。
4. 在 `GCResume(c)` 中，停顿结束，`paused'[c]` 恢复为 `FALSE`。此时请注意 `UNCHANGED <<lockToken, leaseHolder, clientToken, pendingWrite, storageVal, maxToken>>`：恢复运行的客户端既不知道锁服务已经把 `leaseHolder` 清空（甚至可能已经把租约发给了别人），也没有办法把已经封装好的 `pendingWrite[c]` 凭空撤销。它由此进入了一种在分布式系统中最具破坏力的角色——僵尸主节点（Zombie Leader）。

现在来看整个规约最核心的第 6 个动作 `StorageProcessWrite(c)`，这也是区分 Buggy 与 Fixed 两种架构的唯一代码分水岭：

```tla
\* 动作 6：存储节点接收并处理来自未停顿客户端的在途写请求
\* EnableFencing = TRUE 时，存储节点原子拒收一切 token < maxToken 的陈旧写入
StorageProcessWrite(c) ==
    /\ ~paused[c]
    /\ pendingWrite[c] > 0
    /\ LET tok == pendingWrite[c]
       IN  IF EnableFencing /\ tok < maxToken
           THEN \* 存储节点触发 Fencing 栅栏，丢弃僵尸写并保持存储状态不变
                /\ pendingWrite' = [pendingWrite EXCEPT ![c] = 0]
                /\ UNCHANGED <<storageVal, maxToken>>
           ELSE \* 存储节点直接落盘应用该写入，并更新见过的最高令牌水位
                /\ storageVal' = tok
                /\ maxToken' = IF tok > maxToken THEN tok ELSE maxToken
                /\ pendingWrite' = [pendingWrite EXCEPT ![c] = 0]
    /\ UNCHANGED <<lockToken, leaseHolder, clientToken, paused>>
```

请注意 `StorageProcessWrite(c)` 的前置条件仅包含 `~paused[c]` 与 `pendingWrite[c] > 0`，而不包含 `leaseHolder = c`。因为在真实架构中，存储节点与锁服务独立部署，写请求抵达磁盘提交路径时，存储节点只能看见报文里自带的令牌 `tok`，无法超光速确认全网实时持租状态。因此，当 `EnableFencing = FALSE` 时，存储节点直接落入 `ELSE` 分支覆写 `storageVal' = tok`；当 `EnableFencing = TRUE` 且 `tok < maxToken` 时，存储节点在原子提交点拒绝该陈旧写（仅清零 `pendingWrite[c]` 表示返回 `StaleTokenError` / `412 Precondition Failed`，保持 `storageVal` 与 `maxToken` 不变）。

![LeaseFencing.tla 的客户端与存储联合状态机：6 个动作如何驱动 7 个状态变量](assets/02-lease-gc-fencing-tokens/fig-02.svg)

从上图展示的联合状态机拓扑可以一目了然地看出，安全隐患之所以存在，是因为客户端生命周期在 `Prepared 待写态` 处出现了一条通往 `Paused GC 停顿` 再流向 `Zombie 僵尸态` 的旁路。在没有存储端栅栏的情况下，正常路径（`Prepared -> Storage`）与僵尸路径（`Zombie -> Storage`）在存储节点入口处毫无区别地汇合，最终酿成覆盖灾难；而 `EnableFencing = TRUE` 正是在两条路径汇合的咽喉要道——`Storage 水位闸`——装上了一道单向止回阀。

### 2.3 安全不变量 `NoStaleWrite` 与双配置对照设计

`labs/tla/LeaseFencing.tla` 定义了两条需要在每一个可达状态上都成立的不变量（Invariants）：

```tla
TypeOK ==
    /\ lockToken \in 0..MaxToken
    /\ leaseHolder \in Clients \cup {"none"}
    /\ clientToken \in [Clients -> 0..MaxToken]
    /\ pendingWrite \in [Clients -> 0..MaxToken]
    /\ paused \in [Clients -> BOOLEAN]
    /\ storageVal \in 0..MaxToken
    /\ maxToken \in 0..MaxToken

NoStaleWrite ==
    storageVal >= maxToken
```

其中 `TypeOK` 是类型安全不变量，用来防止规约自身写出数组越界、集合类型错配或数值溢出等低级建模错误；`NoStaleWrite` 则是业务核心安全不变量：在任意时刻，存储节点当前保存的数据代际 `storageVal` 必须大于等于存储节点历史上曾接受过的最高令牌 `maxToken`。由于 `maxToken` 在 `StorageProcessWrite` 中只增不减（$`\text{maxToken}' = \max(\text{tok}, \text{maxToken})$`），$`\text{storageVal} \ge \text{maxToken}`$ 实际上等价于要求存储节点的数据状态永不回退到某个更早代际的写入——一旦发生僵尸写覆盖，新主写入后 `maxToken` 已升至 2，旧主把 `storageVal` 改写为 1，不等式 $`1 \ge 2`$ 立即为假，TLC 就会在第一时间亮起红灯并吐出导致该违背的最短状态轨迹。

为了让「有缺陷设计」与「修复后设计」在同一套状态机上形成严格受控实验，仓库配备了两份只有一行常量取值不同的 `.cfg` 配置文件：

```cfg
\* labs/tla/LeaseFencingBuggy.cfg
SPECIFICATION Spec

CONSTANTS
    MaxToken = 3
    EnableFencing = FALSE

INVARIANTS
    TypeOK
    NoStaleWrite

CHECK_DEADLOCK FALSE
```

```cfg
\* labs/tla/LeaseFencingFixed.cfg
SPECIFICATION Spec

CONSTANTS
    MaxToken = 3
    EnableFencing = TRUE

INVARIANTS
    TypeOK
    NoStaleWrite

CHECK_DEADLOCK FALSE
```

这里有两个配置细节值得特别说明：

- **为何设置 `MaxToken = 3`**：在 `Clients = {"c1", "c2"}` 的场景下，触发一次经典的僵尸写覆盖只需要 2 个令牌（令牌 1 给 `c1`，令牌 2 给 `c2`）。将 `MaxToken` 设为 3 而非 2，是为了在 Fixed 配置验证中额外覆盖「连续多轮租约轮转、客户端 `c1` 在第 1 轮发生停顿后又在第 3 轮重新获租、或者两台客户端交替发生停顿」等更深层的复合交错，同时又把全状态空间控制在数百个状态，保证在 CI 流水线中不到 2 秒即可跑完。
- **为何设置 `CHECK_DEADLOCK FALSE`**：TLC 默认会开启死锁检测（检查是否存在没有任何后继动作可执行的终止状态）。但在有界模型检验中，为了防止状态空间无限扩张，我们在 `AcquireLease(c)` 里人为添加了有界守卫 `lockToken < MaxToken`。当系统正常运转完 3 轮租约发放后，`lockToken` 达到上限 3，此时如果所有在途写均已落盘且租约已释放，便不再有任何动作满足前置条件——这是「模型有限界截断」导致的预期终态，而非真实分布式协议的死锁。因此双配置均显式关闭了 `CHECK_DEADLOCK`，聚焦于验证 `TypeOK` 与 `NoStaleWrite` 两条安全不变量。

---

## 第 3 章 · 机器实跑证据：9 步反例 Trace 解剖与全状态空间证明

写完形式化规约只是起点，真正把架构争论从「我觉得应该不会出事」推进到「机器实证」的关键一步，是把规约交给 TLC 模型检验器实跑。本书仓库在 `labs/tla/run_tlc.py` 中封装了纯 Python 标准库驱动器（自动校验并缓存官方 `tla2tools.jar v1.8.0`），任何读者都可以在仓库根目录下用两行命令一字不差地复现本节的全部数据。

### 3.1 两条可复现命令与真实 TLC 实跑输出

在仓库根目录执行以下两条命令，分别检验 `LeaseFencingBuggy.cfg` 与 `LeaseFencingFixed.cfg`：

```bash
python3 labs/tla/run_tlc.py --spec LeaseFencing.tla --config LeaseFencingBuggy.cfg
python3 labs/tla/run_tlc.py --spec LeaseFencing.tla --config LeaseFencingFixed.cfg
```

以下是本仓库在 `tla2tools.jar v1.8.0` 上实跑得到的真实终端输出（由 `python3 labs/tla/run_tlc.py --verify` 实跑验证）：

```text
LeaseFencing.tla + LeaseFencingBuggy.cfg: VIOLATED(NoStaleWrite, trace=9 states) | generated=218 distinct=167 depth=9 (0.39s)
  trace: Init -> AcquireLease("c1") -> PrepareWrite("c1") -> GCPauseExceedsLease("c1") -> GCResume("c1") -> AcquireLease("c2") -> PrepareWrite("c2") -> StorageProcessWrite("c2") -> StorageProcessWrite("c1")

LeaseFencing.tla + LeaseFencingFixed.cfg: PASS | generated=803 distinct=421 depth=13 (1.99s)
```

把两次实跑的核心量化指标并排放在一起，反差极具说服力：

| 配置名称 | `EnableFencing` | `MaxToken` | 检验结论 | 退出码（`returncode`） | 违背不变量 | 生成状态数（`states_generated`） | 唯一状态数（`distinct_states`） | 搜索深度（`depth`） |
|---|---|---|---|---|---|---|---|---|
| `LeaseFencingBuggy.cfg` | `FALSE` | 3 | `VIOLATED`（9 步反例） | 12 | `NoStaleWrite` | 218 | 167 | 9 |
| `LeaseFencingFixed.cfg` | `TRUE` | 3 | PASS（全图 0 违背） | 0 | 无 | 803 | 421 | 13 |

初次接触 TLC 的工程师常常会问一个很尖锐的问题：为什么加了防御限制的 `LeaseFencingFixed.cfg` 生成状态数（803）和唯一状态数（421）反而比有 Bug 的 `LeaseFencingBuggy.cfg`（218 / 167）更多，搜索深度也更深（13 对比 9）？

答案在于 TLC 的广度优先搜索（BFS）提前终止策略[[7]](https://lamport.azurewebsites.net/tla/tools.html)。当 `EnableFencing = FALSE` 时，TLC 从初始状态 `Init` 出发，一层一层向外展开可达状态图；一旦在第 9 层发现了第一条违背 `NoStaleWrite` 的状态，TLC 会立刻中止后续更深层级的探索，只消耗 218 个生成状态（167 个去重状态）就打印出这条全局最短反例并带着退出码 12 退出。反观 `LeaseFencingFixed.cfg`，因为没有任何一条路径能击穿 `NoStaleWrite`，TLC 必须老老实实地把整个有界可达状态图穷举到最后一个叶子节点（直到深度 13、全部 803 个生成状态与 421 个唯一状态检查完毕），才能签发 `Model checking completed. No error has been found.` 的通行证。这恰好揭示了形式化检验与黑盒测试的根本区别：证明「存在漏洞」只需一条 9 步反例，而证明「不存在漏洞」必须穷尽全部 421 个唯一可达状态。

### 3.2 9 步最短反例 Trace 逐状态解剖

以下逐行剖析 TLC 在 `LeaseFencingBuggy.cfg` 中捕获的完整 9 步最短反例 Trace。下表完整列出了 State 1 到 State 9 每一步触发的精确 TLA+ 动作名、规约源码行号区间以及全部 7 个状态变量的真实取值：

| 状态步 | 触发动作与规约源码位置 | `lockToken` | `leaseHolder` | `clientToken` (`c1`,`c2`) | `pendingWrite` (`c1`,`c2`) | `paused` (`c1`,`c2`) | `storageVal` | `maxToken` | 关键状态含义 |
|---|---|---|---|---|---|---|---|---|---|
| State 1 | `Init`（初始谓词） | 0 | `"none"` | `(0, 0)` | `(0, 0)` | `(F, F)` | 0 | 0 | 系统冷启动，锁空闲，存储为空 |
| State 2 | `AcquireLease("c1")`（L55–L62） | 1 | `"c1"` | `(1, 0)` | `(0, 0)` | `(F, F)` | 0 | 0 | `c1` 拿到首轮租约，获颁令牌 1 |
| State 3 | `PrepareWrite("c1")`（L66–L71） | 1 | `"c1"` | `(1, 0)` | `(1, 0)` | `(F, F)` | 0 | 0 | `c1` 验证持租合法，封装令牌 1 写请求 |
| State 4 | `GCPauseExceedsLease("c1")`（L75–L80） | 1 | `"none"` | `(1, 0)` | `(1, 0)` | `(T, F)` | 0 | 0 | `c1` 进入超租期 GC 停顿，锁服务收回租约 |
| State 5 | `GCResume("c1")`（L84–L86） | 1 | `"none"` | `(1, 0)` | `(1, 0)` | `(F, F)` | 0 | 0 | `c1` 苏醒，未察觉租约过期，仍怀揣 `pendingWrite=1` |
| State 6 | `AcquireLease("c2")`（L55–L62） | 2 | `"c2"` | `(1, 2)` | `(1, 0)` | `(F, F)` | 0 | 0 | `c2` 合法拿到新租约，获颁更高令牌 2 |
| State 7 | `PrepareWrite("c2")`（L66–L71） | 2 | `"c2"` | `(1, 2)` | `(1, 2)` | `(F, F)` | 0 | 0 | `c2` 封装令牌 2 写请求，双在途写共存 |
| State 8 | `StorageProcessWrite("c2")`（L99–L110） | 2 | `"c2"` | `(1, 2)` | `(1, 0)` | `(F, F)` | 2 | 2 | 存储先收到 `c2` 写入，更新 `val=2, max=2` |
| State 9 | `StorageProcessWrite("c1")`（L99–L110） | 2 | `"c2"` | `(1, 2)` | `(0, 0)` | `(F, F)` | 1 | 2 | 无栅栏拦截，`c1` 僵尸写把 `val` 覆写回 `1 < 2` |

把这张状态迁移表投影到客户端、锁服务与存储节点四条泳道上，就得到了如下完整的 9 步反例时空图：

![TLC 实跑 9 步最短反例：EnableFencing = FALSE 下 c1 僵尸写击穿 NoStaleWrite](assets/02-lease-gc-fencing-tokens/fig-03.svg)

仔细阅读 State 1 到 State 9 的演进细节，有一个反直觉的现象需要重点关注：在常见口头讲解里，人们习惯把僵尸写说成「`c1` 一直睡到 `c2` 写完后才醒来覆盖」，但 TLC 实跑给出的最短反例却把 `GCResume("c1")` 排在了 State 5——甚至比 State 6 的 `AcquireLease("c2")` 还要早。

原因在于 BFS 视角的并发等价类：State 5 到 State 8 之间，`GCResume("c1")` 与 `c2` 的三个动作（`AcquireLease`、`PrepareWrite`、`StorageProcessWrite`）完全并发独立，它们共同组成多条长度同为 9 步的最短反例，TLC 枚举出的首条路径恰好让 `c1` 在 State 5 便已苏醒。这揭示了三个比「超长 GC 一直睡到新主写完」更严峻的现实结论：

1. **停顿不必覆盖整个新主写入周期**：哪怕 `c1` 的 GC 停顿只刚刚越过租约 TTL（足以让锁服务在 State 4 宣布租约过期）便在 State 5 苏醒，只要 `c1` 的写报文在内核缓冲、网络链路或存储端 RPC 队列中比 `c2` 晚到几十毫秒，僵尸写覆盖依然确定性发生。
2. **State 7 是双在途写临界点**：此时 `pendingWrite = ("c1" :> 1 @@ "c2" :> 2)`，锁服务完全合法（`leaseHolder = "c2"`），双方均未停顿（`paused = (FALSE, FALSE)`），决定数据生死的纯粹是两份写包谁先落盘——若 `c1` 先到则灾难被掩盖，若 `c2` 先到则数据静默回退。
3. **State 9 击穿不变量时零报错**：在 `EnableFencing = FALSE` 下，`StorageProcessWrite("c1")` 进入 `ELSE` 分支，将 `storageVal'` 覆写为 1（而 `maxToken'` 保持 2）并清零 `pendingWrite'["c1"]` 返回成功 `ACK`。双方客户端均收到 `200 OK`，选主监控一切正常，最新提交的数据却已静默倒退。

### 3.3 `EnableFencing = TRUE` 的状态纸带分叉与归纳法推广

现在把同一个 9 步交错序列喂给开启了单调栅栏的 `LeaseFencingFixed.cfg`（`EnableFencing = TRUE`）。前 8 个状态的演进与 Buggy 配置完全一模一样：State 8 结束时，存储节点落盘了 `c2` 的写请求，当前状态为 `storageVal = 2`、`maxToken = 2`，而 `c1` 的旧写请求 `pendingWrite["c1"] = 1` 依然在途。

真正的命运分叉发生在 State 9。当存储节点执行 `StorageProcessWrite("c1")` 时，局部绑定 `tok == pendingWrite["c1"] == 1`，守卫条件 `EnableFencing /\ tok < maxToken` 求值为 `TRUE /\ 1 < 2`，即 `TRUE`。于是状态机进入 `THEN` 拦截分支：

- `pendingWrite'["c1"]` 置为 0（存储节点拒绝该陈旧写入并向 `c1` 返回明确错误，如 `FencingTokenExpired`）；
- `UNCHANGED <<storageVal, maxToken>>`，存储节点保持 `storageVal = 2` 且 `maxToken = 2`；
- 检验不变量 `NoStaleWrite`：$`2 \ge 2`$ 依然成立。

![同一 9 步交错序列在存储端的状态纸带对照：盲目覆盖与单调水位拒写](assets/02-lease-gc-fencing-tokens/fig-04.svg)

对比上下两条存储状态纸带，可以清晰地看到栅栏机制的本质：它并不试图阻止 `c1` 发生 GC 停顿，也不试图阻止网络把旧包迟送到 State 9，而是让存储节点具备了「仅凭本地持久化的单一标量 `maxToken` 就能在 $`O(1)`$ 时间内识别历史倒流」的能力。

更进一步，进一步的问题在于：TLC 只检验了 $`|\text{Clients}| = 2`$、$`\text{MaxToken} = 3`$ 这 421 个唯一状态，凭什么相信在生产环境里有 1000 个客户端、发号器跑到 $`10^{12}`$ 时，`NoStaleWrite` 依然牢不可破？这里我们可以把有限界模型检验自然地升格为一段严密的数学归纳证明（Inductive Proof），验证 `NoStaleWrite` 对任意规模 $`|\text{Clients}| \ge 1`$ 与无界 $`\text{MaxToken} \in \mathbb{N}`$ 均成立：

- **归纳基（Base Case）**：在 `Init` 状态下，$`\text{storageVal} = 0`$ 且 $`\text{maxToken} = 0`$，显然满足 $`\text{storageVal} \ge \text{maxToken}`$。同时成立辅助强化不变量 $`I_{\text{eq}} \triangleq (\text{storageVal} = \text{maxToken})`$。
- **归纳步（Inductive Step）**：假设在任意可达状态 $`s`$ 中，$`I_{\text{eq}}`$（进而 `NoStaleWrite`）成立，即 $`\text{storageVal} = \text{maxToken}`$。考察 `Next` 中的全部 6 个动作：
  1. `AcquireLease`、`PrepareWrite`、`GCPauseExceedsLease`、`GCResume`、`ReleaseLease` 五个动作均显式声明 `UNCHANGED <<..., storageVal, maxToken>>`，因此 $`\text{storageVal}' = \text{storageVal} = \text{maxToken} = \text{maxToken}'`$，不变量自动保持。
  2. 对于 `StorageProcessWrite(c)`，在 `EnableFencing = TRUE` 下按 `tok` 与 `maxToken` 的大小关系做完备分情况讨论：
     - 情况 A（$`\text{tok} < \text{maxToken}`$）：命中 `THEN` 分支，执行 `UNCHANGED <<storageVal, maxToken>>`，故 $`\text{storageVal}' = \text{maxToken}'`$ 保持成立。
     - 情况 B（$`\text{tok} \ge \text{maxToken}`$）：命中 `ELSE` 分支，执行 $`\text{storageVal}' = \text{tok}`$ 且 $`\text{maxToken}' = \max(\text{tok}, \text{maxToken}) = \text{tok}`$，故 $`\text{storageVal}' = \text{tok} = \text{maxToken}'`$，依然满足 $`\text{storageVal}' \ge \text{maxToken}'`$。

注意看这个归纳证明暴露出的一个极深层细节：在 `LeaseFencing.tla` 里，其实只需证明 `StorageProcessWrite` 的单调比较就能守住 `storageVal >= maxToken`，那为什么我们还需要锁服务保证令牌「严格递增且不重复」（而不是两个客户端偶尔拿到相同的 `tok`）？请看情况 B 的等号边界 $`\text{tok} = \text{maxToken}`$：

如果锁服务允许 `c1` 和 `c2` 拿到完全相同的令牌号（例如两个并发主节点都携带 `tok = 2`），或者同一个客户端允许在不递增令牌的情况下并发发出多条非幂等修改，那么当 `tok == maxToken` 时，条件 `tok < maxToken` 为假，两条写请求都会通过存储栅栏并相互覆盖。在本规约中，因为 `AcquireLease(c)` 每次发租都会将 `lockToken` 严格加 1，任何两个不同的租约任期必然持有严格不同的令牌 $`\text{tok}_1 \ne \text{tok}_2`$；而且同一客户端每次仅允许存在一条在途写（`pendingWrite[c] = 0`），因此一旦新主（$`\text{tok}_2 > \text{tok}_1`$）在存储端留下足迹，旧主（$`\text{tok}_1`$）便必然落入严格小于分支 $`\text{tok}_1 < \text{maxToken}`$ 被彻底封杀。在真实生产系统中，如果允许同一任期内的合法主节点发出多条连续写入，则存储端必须采用 `tok >= maxToken` 允许同代际合法写入通过（并靠单主内部串行化或业务版本列保序），而对严格更小的旧代际 `tok < maxToken` 一律硬拒绝。

---

## 第 4 章 · 模型抽象边界与落到真实生产的保护机制

形式化模型检验最忌讳的误区，是把「TLC 返回 PASS」当成「生产系统绝对不会出故障」的免死金牌。TLC 证明的永远是「在模型所刻画的抽象世界里，指定不变量成立」；模型之外的每一条被简化的物理假设，都可能成为真实生产环境里的逃逸缝隙。本章把 `LeaseFencing.tla` 的全部抽象边界摊在桌面上逐项拆解，并对照 Chubby、ZooKeeper、etcd、Kubernetes、Redis 与对象存储/关系型数据库的真实工业实现，给出可落地的工程保护机制。

### 4.1 诚实拆解 `LeaseFencing.tla` 的五道抽象边界

1. **有限界与同客户端并发写假设**：规约将客户端限定在 `{"c1", "c2"}`，并用 `pendingWrite[c] = 0` 约束每客户端同时至多一条在途写。真实主节点往往是多协程并发写入，若任期内部不串行化，两条携带相同令牌的写请求仍会在存储端乱序覆盖。因此 Fencing Token 只解决「跨任期僵尸写隔离」，任期内部并发写仍需主节点串行队列或行级乐观锁（`version = old_version + 1`）保序。
2. **锁服务跨崩溃单调持久化假设**：`lockToken' = lockToken + 1` 假定发号器永不回卷。若用单机内存 Redis 发号且重启丢 AOF，`lockToken` 倒退回低于存储端 `maxToken` 会导致新主合法写入被误杀；异步主从切换丢锁键甚至可能重发相同号[[14]](https://redis.io/docs/latest/develop/clients/patterns/distributed-locks/)。因此发号器必须建在 Raft/Paxos/ZAB 多数派复制状态机上并使用 64 位无符号整数空间。
3. **单一原子存储节点的假设**：规约把存储抽象为单一原子变量对 `(storageVal, maxToken)`，生产中常在三处被打破：
   - **主从异步切换丢水位**：MySQL 主库刚写 `maxToken = 105` 便宕机、异步 binlog 未到从库，升主后水位退回 104，迟到的 104 僵尸写将穿透栅栏。水位元数据表须开启 Raft 或半同步 `AFTER_SYNC` 无损切换，参见 [DATA-10｜主从复制与高可用切换](https://zyaochen.github.io/sre-data/10-mysql-pg-replication-ha/) 与 [PM-11｜GitHub 2018 43 秒闪断与 MySQL 脑裂](https://zyaochen.github.io/outage-anatomy/11-github-2018-split-brain/)。
   - **多存储分片 / 跨异构存储写**：临界区涉及多个分片或先写库再写对象存储时，每一个写入目标都必须独立持久校验 `maxToken`，不能留下无栅栏旁门。
   - **内存级非持久水位**：若 `maxToken` 只放内存不随数据同事务落盘，存储进程重启即清空水位，放行在途旧包。
4. **活性（Liveness）与无活锁假设**：双配置仅检验安全性，未验证活性。若 TTL 设得过短导致续约频繁超时，集群会陷入「抢租 → 超时 → 被 Fencing 拒写」的活锁风暴——零数据损坏但吞吐归零。工程上通常要求续约周期 $`T_{\text{renew}} \le T_{\text{lease}} / 3`$ 且 GC P99.9 远小于 $`T_{\text{lease}}`$，运行时停顿治理参见 [RT-01｜JVM 内存模型与 GC 停顿 SRE](https://zyaochen.github.io/sre-runtime/01-jvm-memory-gc-sre/)。
5. **外部不可撤销副作用边界**：若临界区直接调用不支持 Fencing 参数的外部银行扣款、短信网关或云 API，存储端栅栏无从介入，必须改用业务全局幂等键与 Transactional Outbox 将外部调用收口到受保护的本地状态机内，参见 [RT-14｜异步任务队列、分布式定时与幂等工程](https://zyaochen.github.io/sre-runtime/14-job-queues-cron-idempotency/)。

### 4.2 主流工业系统对照：发号器与存储闸门各自落在了哪里

理解了 `LeaseFencing.tla` 的两段式约定（「共识锁服务发单调号」+「存储数据面原子验水位」），再去审视工业界最常用的六类协调与存储组件，就能立刻看清它们的真实能力边界与最容易踩空的生产陷阱。

![主流协调与存储系统的租约发号与存储端 Fencing 落地对照矩阵](assets/02-lease-gc-fencing-tokens/fig-05.svg)

对照上图矩阵，五类典型工程实现的核心机理与避坑要点如下：

- **Google Chubby（Sequencer 标杆）**：Burrows 在 OSDI 2006 论文中明确把 Chubby 锁定位为「建议性锁」[[3]](https://static.googleusercontent.com/media/research.google.com/en//archive/chubby-osdi06.pdf)。持锁客户端可申请包含锁路径、模式与 64 位单调 generation 的 Sequencer 附带给下游文件服务器校验；对于无法改协议的遗留服务虽提供最长 1 分钟的 `lock-delay` 延迟放锁，但作者明确警告那只是降概率权宜之计，唯独存储端验 Sequencer 才保证安全不变量。
- **Apache ZooKeeper（临时顺序节点与 `zxid`）**：ZooKeeper 通过 ZAB 维持全局 64 位单调 `zxid`，临时顺序节点也具严格单调序号[[4]](https://www.usenix.org/legacy/event/atc10/tech/full_papers/Hunt.pdf)。最常见的生产误用是仅靠 Watcher 监听会话断开便直写外部数据库——Full GC 同样会冻结 Watcher 回调，架构上退化为 `LeaseFencingBuggy.cfg`。
- **etcd v3（`CreateRevision` 与 `Txn`）**：etcd v3 由 Raft MVCC 为每次写分配全局单调 64 位 `Revision`[[5]](https://etcd.io/docs/v3.5/learning/data_model/)，客户端经 `LeaseGrant`/`KeepAlive` 竞得锁键后获得唯一 `CreateRevision`[[15]](https://etcd.io/docs/v3.5/learning/api/)。同集群写可用 `Txn If(CreateRevision(lockKey) == myToken)` 在单条 Raft 日志内完成验号落盘；跨到外部数据库时必须透传该版本号，元数据控制面陷阱详见 [DATA-08｜元数据控制面高可用](https://zyaochen.github.io/sre-data/08-etcd-zk-controlplane/)。
- **Kubernetes Lease 与控制器选主**：`coordination.k8s.io/v1` 的 `Lease` 对象与 `client-go leaderelection` 通过 `renewTime` 续约并在切主时递增 `leaseTransitions`[[16]](https://kubernetes.io/docs/concepts/architecture/leases/)。修改 K8s 资源可借 `resourceVersion` 乐观锁，但调用外部云 API 时若缺代际校验，旧主滞后指令仍会与新主冲突；AWS Builders' Library 同样强调选主租约只降并发频率，护数据必须靠单调令牌或条件写[[17]](https://aws.amazon.com/builders-library/leader-election-in-distributed-systems/)，详见 [CTL-12｜协调循环与自动化爆炸半径](https://zyaochen.github.io/sre-control/12-reconcile-automation-blast-radius/)。
- **Redis Redlock 论战与真实定位**：Redis 官方文档已将 Redlock 与 Kleppmann 质疑并列呈现[[14]](https://redis.io/docs/latest/develop/clients/patterns/distributed-locks/)。Redlock 依赖多台独立实例的物理时钟 TTL 与随机 `nonce`，既无共识状态机也无法颁发全局单调令牌[[2]](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)[[11]](https://antirez.com/news/101)，应严格定位为「效率锁」；完整演进史与时钟防线可回链 [DIST-14｜分布式锁、租约与防脑裂：从 Chubby 到 Redlock 论战](https://zyaochen.github.io/distributed-algorithms/14-locks-leases-fencing/) 与 [DATA-07｜物理时钟、租约与脑裂防护](https://zyaochen.github.io/sre-data/07-clock-lease-fencing/)。

### 4.3 存储端落地的三种标准代码约定与无条件写逃生方案

把 `LeaseFencingFixed.cfg` 里那行 `IF EnableFencing /\ tok < maxToken` 翻译到真实生产存储数据面，并不需要昂贵的自定义存储引擎。市面上绝大多数主流关系型数据库、键值存储与云对象存储都已经原生具备把栅栏压进原子提交点的能力：

1. **关系型数据库（MySQL / PostgreSQL）单调水位条件更新**：在被保护的业务表或专属元数据表上增加一列持久化的 64 位无符号整数 `fencing_token`（初始为 0），所有主节点写入都必须走如下原子 `UPDATE` 语句，并严格检查受影响行数（`rows_affected`）：

```sql
UPDATE resource_state
SET payload = :new_payload,
    fencing_token = :tok,
    updated_at = NOW()
WHERE resource_id = :rid
  AND fencing_token <= :tok;
```

若 `rows_affected == 0`（且记录存在），说明数据库内已存在严格大于 `:tok` 的更高水位，当前客户端已沦为僵尸主节点，必须立刻中止后续写入并主动退位（Step Down）释放本地状态，绝不允许自动重试。若是首次插入新行，则配合 `INSERT ... ON CONFLICT (resource_id) DO UPDATE ... WHERE resource_state.fencing_token <= EXCLUDED.fencing_token` 在单条语句内闭合冷启动与并发覆盖。

2. **云对象存储（Amazon S3 / 兼容对象存储）条件写**：从 2024 年底起，Amazon S3 已全面支持基于 `If-Match`（比对对象当前 `ETag`）与 `If-None-Match: *`（仅对象不存在时写入）的强一致原子条件写[[18]](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html)。以基于对象存储构建无盘状态机或元数据清单（如 Lakehouse 表元数据、分布式任务检查点）为例，主节点写入新状态前先读取当前清单对象及其 `ETag` 与内置 `epoch` 字段，要求新写入的 `epoch` 严格大于已读 `epoch`，并在 `PutObject` 时携带 `If-Match: <old_etag>`。若旧主在 GC 停顿期间新主已抢先更新了清单，对象 `ETag` 必然改变，旧主迟到的 `PutObject` 会被 S3 服务端原子拒绝并返回 `412 Precondition Failed`，实现零额外数据库依赖的端到端 Fencing。

3. **遗留存储不支持条件写时的逃生路线**：在面对不支持版本比较的遗留文件系统、裸块设备（如共享 SAN / NFS）或老旧第三方硬件存储时，研发团队有两条现实路线可选：
   - **前置单调栅栏代理（Fencing Proxy）**：在网络拓扑与 IAM 权限上收回所有工作节点直连存储的权限，强制全部写入流量经过一个维护持久 `maxToken` 的轻量化代理层（或存储接入网关），由代理在转发前执行 `tok < maxToken` 截断。注意代理层自身必须高可用且把 `maxToken` 同步落盘，不能沦为新的丢水位单点。
   - **物理级隔离（STONITH，Shoot The Other Node In The Head）或有界物理时钟**：在存储集群（如 Pacemaker、共享块存储高可用）中，仲裁层在将新租约授予备节点之前，先通过带外管理口（IPMI / Redfish / 智能 PDU）或交换机 ACL 彻底切断旧主的电源或存储网络端口，确保旧主在物理上再无发出任何报文的可能。另一条极限路线则是 Google Spanner 依托机房级 GPS 接收机与原子钟构建的 TrueTime API[[8]](https://static.googleusercontent.com/media/research.google.com/en//archive/spanner-osdi2012.pdf)：Spanner 通过硬件保证全球物理时钟误差被严格压在几毫秒的有界区间 $`[-\varepsilon, +\varepsilon]`$ 内，使不同任期的 Leader 租约在绝对物理时间轴上严格不相交；但这需要极高的基础设施定制投入，对于运行在通用 NTP 环境下的绝大多数业务团队而言，把单调 Fencing Token 压进存储提交点才是性价比高出数个数量级的首选正道。

![分布式独占资源写入的防僵尸写架构决策树：何时必须把栅栏压进存储层](assets/02-lease-gc-fencing-tokens/fig-06.svg)

### 4.4 防止「规约已证明、代码却漂移」的四条生产保护机制

在把 `LeaseFencing.tla` 的证明结论交付到真实代码库之后，最后一个常见失守环节是规约与实现之间的漂移（Spec-to-Code Drift）：设计评审时大家都认可 Fencing 方案，但半年后某个新需求绕开统一存储 DAO 层加了一条直写 SQL，或者某次故障急救时运维手工把元数据表里的 `fencing_token` 改回了 0，整个安全不变量就在悄无声息中失效了。将形式化验证成果真正固化到研发与运维流水线，需要四道可机械校验的保护机制：

- **接口签名强制透传而非隐式上下文**：在存储客户端 SDK 与 RPC 协议（Protobuf / Thrift）中，将 `fencing_token` 设为必填字段（`required` 或服务端强校验 > 0），拒绝任何未携带或携带 0 令牌的写入请求进入受保护表。这样任何新增业务路径如果忘记传递令牌，会在单元测试与编译期直接报错，而不是退化成无保护盲写。
- **把 `fencing_token` 单调约束写进数据库触发器或存储中间件断言**：不要把 `WHERE fencing_token <= :tok` 的约束仅仅寄托在每个研发人员自觉写对 SQL 上；在核心元数据表上可以通过数据库 `BEFORE UPDATE` 触发器或统一的存储访问拦截器强制断言 `NEW.fencing_token >= OLD.fencing_token`，一旦出现逆向写入直接抛出异常并打点告警，把 TLA+ 里的 `NoStaleWrite` 不变量直接编译成生产运行时的实时保护机制。
- **在 CI 与混沌演练中固化「9 步反例回归用例」**：直接把第 3.2 节 TLC 发现的 9 步反例翻译成一个确定性集成测试或确定性仿真用例（在 `PrepareWrite` 后用测试钩子挂起 `c1` 的写协程、让 `c2` 完成续租落盘、再放行 `c1` 的旧写包并断言其必须收到明确拒绝且存储数据仍为 `c2` 的值）。这套「先让 TLC 找最短反例，再把反例固化为代码级回归测试与确定性仿真种子」的完整链路流水线，将在 [VER-16](./16-from-spec-to-dst-ci.md) 中进一步展开。
- **在架构评审与故障推演中前置核验「租约过期窗」**：每次评审带主从选主、定时调度或双写迁移的方案时，直接抛出「如果当前主节点在检查完租约后的下一微秒进入 30 秒 Full GC，存储层凭什么拒收它的迟到写入」这一必答题，对照本文决策树逐项确认发号器单调性与存储端校验点。关于数据库高可用与在线切换中的白板推演方法，可配合练习 [DRILL-03｜数据库高可用、在线迁移与冷备 RTO 五题推演](https://zyaochen.github.io/sre-review-drills/03-database-ha-online-migration/)；而在下一篇 [VER-03](./03-region-failover-split-brain.md) 中，我们将把单节点租约与僵尸写问题进一步放大到跨地域（Multi-Region）网络分区场景，用 TLC 验证当两个区域互相失联时，为什么缺乏外部仲裁任期必然触发双活脑裂。

---

## 参考文献

[1] Cary G. Gray & David R. Cheriton (SOSP 1989), Leases: An Efficient Fault-Tolerant Mechanism for Distributed File Cache Consistency [https://web.eecs.umich.edu/~mosharaf/Readings/Leases.pdf](https://web.eecs.umich.edu/~mosharaf/Readings/Leases.pdf)

[2] Martin Kleppmann (2016), How to do distributed locking [https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)

[3] Mike Burrows (OSDI 2006), The Chubby lock service for loosely-coupled distributed systems [https://static.googleusercontent.com/media/research.google.com/en//archive/chubby-osdi06.pdf](https://static.googleusercontent.com/media/research.google.com/en//archive/chubby-osdi06.pdf)

[4] Patrick Hunt, Mahadev Konar, Flavio P. Junqueira & Benjamin Reed (USENIX ATC 2010), ZooKeeper: Wait-free coordination for Internet-scale systems [https://www.usenix.org/legacy/event/atc10/tech/full_papers/Hunt.pdf](https://www.usenix.org/legacy/event/atc10/tech/full_papers/Hunt.pdf)

[5] etcd Documentation (v3.5), Data Model — MVCC & Monotonic Revisions [https://etcd.io/docs/v3.5/learning/data_model/](https://etcd.io/docs/v3.5/learning/data_model/)

[6] Leslie Lamport (2002), Specifying Systems: The TLA+ Language and Tools for Hardware and Software Engineers [https://lamport.azurewebsites.net/tla/book.html](https://lamport.azurewebsites.net/tla/book.html)

[7] Leslie Lamport & Yuan Yu, TLA+ Tools (The TLC Model Checker) [https://lamport.azurewebsites.net/tla/tools.html](https://lamport.azurewebsites.net/tla/tools.html)

[8] James C. Corbett et al. (OSDI 2012), Spanner: Google's Globally-Distributed Database [https://static.googleusercontent.com/media/research.google.com/en//archive/spanner-osdi2012.pdf](https://static.googleusercontent.com/media/research.google.com/en//archive/spanner-osdi2012.pdf)

[9] Oracle / OpenJDK Java 21 Documentation, Garbage-First (G1) Garbage Collector Tuning Guide [https://docs.oracle.com/en/java/javase/21/gctuning/garbage-first-g1-garbage-collector1.html](https://docs.oracle.com/en/java/javase/21/gctuning/garbage-first-g1-garbage-collector1.html)

[10] OpenJDK JEP 439, Generational ZGC [https://openjdk.org/jeps/439](https://openjdk.org/jeps/439)

[11] Salvatore Sanfilippo (2016), Is Redlock safe? [https://antirez.com/news/101](https://antirez.com/news/101)

[12] Leslie Lamport (CACM 1978), Time, Clocks, and the Ordering of Events in a Distributed System [https://lamport.azurewebsites.net/pubs/time-clocks.pdf](https://lamport.azurewebsites.net/pubs/time-clocks.pdf)

[13] Chris Newcombe, Tim Rath, Fan Zhang, Bogdan Munteanu, Marc Brooker & Michael Deardeuff (CACM 2015), How Amazon Web Services Uses Formal Methods [https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods](https://www.amazon.science/publications/how-amazon-web-services-uses-formal-methods)

[14] Redis Documentation, Distributed Locks with Redis [https://redis.io/docs/latest/develop/clients/patterns/distributed-locks/](https://redis.io/docs/latest/develop/clients/patterns/distributed-locks/)

[15] etcd Documentation (v3.5), Learning API — Leases, KeepAlive & Transactions [https://etcd.io/docs/v3.5/learning/api/](https://etcd.io/docs/v3.5/learning/api/)

[16] Kubernetes Documentation, Leases Architecture [https://kubernetes.io/docs/concepts/architecture/leases/](https://kubernetes.io/docs/concepts/architecture/leases/)

[17] Marc Brooker (AWS Builders' Library), Leader election in distributed systems [https://aws.amazon.com/builders-library/leader-election-in-distributed-systems/](https://aws.amazon.com/builders-library/leader-election-in-distributed-systems/)

[18] Amazon Web Services Documentation, Amazon S3 Conditional Writes [https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html)

---

上一篇：[VER-01](./01-why-formal-and-tlc-workflow.md) · [目录](./README.md) · 下一篇：[VER-03](./03-region-failover-split-brain.md)
