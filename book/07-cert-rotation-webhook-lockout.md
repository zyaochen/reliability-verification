# VER-07｜形式化状态机｜短周期证书双信任窗、准入 Webhook 环路与防自锁证明

> 将集群 CA 轮换周期压缩到数天甚至数小时后，最致命的风险在于轮换动作把控制面锁死在自己的准入防线之外：当 API Server 先切换到单根新信任包、而准入 Webhook 与证书管理器仍持旧根证书时，连修复证书的写操作也会被准入链当场拒签。传统测试很少把根 CA 换代、强拦截 Webhook 与 Pod 重载放进同一条并发时间线；借助 TLA+/TLC 模型检验，仅生成 6 个状态（5 个唯一状态）便能在深度 5 定位最短反例，开启双根信任窗与系统命名空间豁免后则穷举 479 个生成状态（146 个唯一状态、深度 24）证明两轮连续轮换零违背。

## 核心结论

- **单根原地覆盖信任包在异步集群中天然不安全，TLC 仅需 5 步即可构造全集群自锁反例**：运行 `labs/tla/CertRotationLock.tla` 与 `CertRotationLockBuggy.cfg`（`EnableDualRootEscape = FALSE`，`MaxCA = 3`），TLC 仅生成 6 个状态、遍历 5 个唯一状态即在深度 5 捕获 `NoClusterLockout` 违背（退出码 12）。一旦 `ActivateTrustBundle` 将活跃信任包从 `{1}` 直接覆写为 `{2}`，仍持 `CA=1` 证书的 `cert_mgr`、`ingress`、`api_client`、`worker` 与准入 Webhook 在同一状态步内全部丧失校验交集，同时击穿工作负载认证（`ClientsCanAuth`）与控制面自愈通路（`CanSelfHeal`）。
- **防自锁必须同时具备「双根信任重叠窗」与「关键命名空间逃生豁免」两道独立保护机制**：仅启用双根并集 `trustBundle \cup {nextCA}` 只能保住证书验签交集；一旦 Webhook Pod 在重载新证书期间发生瞬时重启（`WebhookReloadStart` 使 `webhookUp = FALSE`），若缺少系统命名空间绕过机制（`systemExempt = TRUE`），`CanSelfHeal` 仍会在第 6 步被当场击穿。
- **双重保护齐备后，两轮跨世代 CA 轮换的全部并发交错均被穷举证明安全**：切换至 `CertRotationLockFixed.cfg`（`EnableDualRootEscape = TRUE`，`MaxCA = 3`），TLC 穷举全部 479 个生成状态与 146 个唯一状态（最大深度 24，耗时 0.389 秒），完整覆盖 `CA 1 → 2 → 3` 两轮世代迁移、4 个工作负载与 Webhook 证书的任意轮转顺序以及轮转期间的 Webhook 重载抖动，`TypeOK` 与 `NoClusterLockout` 全程 0 违背（退出码 0）。
- **消除 Webhook 自锁的第一优先级是架构破环，其次才是证书与豁免治理**：纯声明式校验规则应优先下沉至运行在 `kube-apiserver` 进程内的原生 CEL `ValidatingAdmissionPolicy`[[1]](https://kubernetes.io/docs/reference/access-authn-authz/validating-admission-policy/)，彻底消灭外部 HTTPS 证书链；必须保留外部 Webhook 时，须同步固化多根 Trust Bundle 并集分发[[2]](https://cert-manager.io/docs/trust/trust-manager/)、全量签发者核验门槛（`ReadyToPrune`）与控制面命名空间显式豁免[[3]](https://kubernetes.io/docs/reference/access-authn-authz/extensible-admission-controllers/)[[4]](https://open-policy-agent.github.io/gatekeeper/website/docs/exempt-namespaces/)。
- **模型证明之外，生产落地还须封闭长连接假绿、投射卷延迟与时钟偏置三道缝隙**：TLS 1.3 长连接复用会让信任失步在旧连接断开前潜伏数小时[[5]](https://datatracker.ietf.org/doc/html/rfc8446)，kubelet 投射卷同步与进程内存缓存会拉长收敛窗，短周期证书对节点时钟偏置极为敏感[[6]](https://datatracker.ietf.org/doc/html/rfc5280)；因此 `PruneOldRoot` 必须受控于全量端点签发者指纹归零遥测，并配套零同船依赖的带外 Break-Glass 通道。

### 本章验证档案卡

| 维度 | 本章实跑证据与工程口径 |
|---|---|
| 验证方法 | 显式状态模型检验（TLA+ / TLC 广度优先全状态空间搜索）[[7]](https://lamport.azurewebsites.net/tla/book.html)[[8]](https://lamport.azurewebsites.net/tla/tools.html) |
| 可执行规约与配置 | `labs/tla/CertRotationLock.tla`、`labs/tla/CertRotationLockBuggy.cfg`、`labs/tla/CertRotationLockFixed.cfg` |
| 复现命令（Buggy） | `python3 labs/tla/run_tlc.py --spec CertRotationLock.tla --config CertRotationLockBuggy.cfg` |
| 复现命令（Fixed） | `python3 labs/tla/run_tlc.py --spec CertRotationLock.tla --config CertRotationLockFixed.cfg` |
| Buggy 实跑结果 | 违背 `NoClusterLockout`（`returncode=12`）；`states_generated=6`，`distinct_states=5`，`depth=5`，耗时 1.439s，最短反例 5 步 |
| Fixed 实跑结果 | 全部通过 PASS（`returncode=0`）；`states_generated=479`，`distinct_states=146`，`depth=24`，耗时 0.389s，0 违背 |
| 核心安全不变量 | `TypeOK`、`ClientsCanAuth`（$`\forall w \in \text{Workloads}: \text{workloadCA}[w] \in \text{trustBundle}`$）、`CanSelfHeal`（$`(\text{webhookUp} \land \text{webhookCA} \in \text{trustBundle}) \lor \text{systemExempt}`$）及合取 `NoClusterLockout` |
| 适用工程边界 | 适用于共享集群 PKI 根 CA 轮换、Kubernetes 动态准入 Webhook 及 SPIFFE/SPIRE Trust Bundle 生命周期治理；进程内 CEL 校验无外部 TLS 依赖，但仍需防策略逻辑误拦截控制面对象 |

---

## 第 1 章 · 问题背景与传统测试的盲区

过去十年，基础设施安全工程最清晰的一条主线，是把 X.509 证书与私钥的有效期一再压缩。早期静态基础设施普遍签发 3–10 年期的根 CA 与服务端证书，运维团队依赖人工停窗替换，结果把私钥泄露半径按年放大，更因为长期不做日常演练而在临近 `notAfter` 时触发集体雪崩。

今天，行业标准与零信任体系已彻底终结长周期静态证书时代。在公网侧，IETF 通过 ACME 协议（RFC 8555）将证书申请、校验与续期标准化为机器完整链路[[9]](https://datatracker.ietf.org/doc/html/rfc8555)；2025 年 4 月，CA/Browser Forum 正式通过 Ballot SC-081v3，确立公共 TLS 证书最大有效期分阶段缩减至 2029 年的 47 天（域名验证复用周期压缩至 10 天）[[10]](https://cabforum.org/2025/04/11/ballot-sc081v3-introduce-schedule-of-reducing-validity-and-data-reuse-periods/)。在数据中心与云原生集群内部，SPIFFE 与 SPIRE 默认签发小时级短周期 X.509-SVID 并高频轮换根/中间 CA[[11]](https://spiffe.io/docs/latest/spiffe-about/spiffe-concepts/)[[12]](https://spiffe.io/docs/latest/spire-about/spire-concepts/)，HashiCorp Vault PKI 引擎也以秒级动态签发短生命周期叶证书来替代沉重的 CRL/OCSP 吊销链路[[13]](https://developer.hashicorp.com/vault/docs/secrets/pki)。

然而，高频自动化治好「遗忘过期」之后，在共享 PKI 与动态准入控制交织的集群里催生出烈度更高的并发故障：证书轮换期间的信任撕裂与准入 Webhook 环路自锁。自动化续期水线与历史过期事故复盘可对照 [SEC-04｜全自动证书生命周期](https://zyaochen.github.io/sre-security/04-cert-rotation-outages/)；本章重点把这一自锁机理抽炼为可执行状态机，用模型检验锁定永不自锁的充要条件。

### 1.1 X.509 信任锚交集与分布式轮换的异步时间窗

回到 RFC 5280 的 X.509 路径验证模型[[6]](https://datatracker.ietf.org/doc/html/rfc5280) 与 RFC 8446 的 TLS 1.3 握手语义[[5]](https://datatracker.ietf.org/doc/html/rfc8446)：证明方出示由根 CA 世代 $`g_w = \text{root}(C_w)`$ 签发的证书链 $`C_w`$，验证方持有活跃信任锚集合 $`T \subseteq \mathbb{N}^+`$。忽略时钟偏置与吊销检查，握手通过验签的充要条件是 $`g_w \in T`$；双向 mTLS 则要求对称交集成立：

$$
g_A \in T_B \quad \land \quad g_B \in T_A
$$

在拥有数百节点、数千工作负载 Pod 与多副本 API Server 的 Kubernetes 集群里，验证方信任包（`--client-ca-file`、聚合层 ConfigMap、Webhook `caBundle`、工作负载根 CA 卷）与证明方叶证书（准入 Webhook、`cert-manager`、Ingress、API 客户端与业务 Pod）物理上分布在完全异步的同步周期中[[14]](https://kubernetes.io/docs/setup/best-practices/certificates/)。设 Trust Bundle 写入 ConfigMap 经 kubelet 投射卷传播至全部验证方的最坏收敛时间为 $`\Delta_{\text{trust}}`$（常见 90–180 秒），全量工作负载与 Webhook 完成 CSR 签发及重载新叶证书的最坏收敛时间为 $`\Delta_{\text{leaf}}`$（常见 5–30 分钟）。物理世界不存在让 $`\Delta_{\text{trust}} = 0`$ 且 $`\Delta_{\text{leaf}} = 0`$ 的原子切换。

如果轮换脚本在 $`t_0`$ 时刻执行单根原地替换 $`T: \{k\} \to \{k+1\}`$，那么在长达 $`\Delta_{\text{leaf}}`$ 的收敛期内，所有未重签节点均落入 $`g_w = k \notin \{k+1\}`$ 的非法区间，新建握手失败率瞬间打满；反之，先签发 $`k+1`$ 叶证书再换信任包，则会立刻击穿先换证节点（$`k+1 \notin \{k\}`$）。因此，从世代 $`k`$ 平滑过渡到 $`k+1`$，拓扑上必须经过双根并集重叠窗 $`T_{\text{overlap}} = \{k, k+1\}`$，且窗口持续时间 $`W_{\text{overlap}}`$ 必须满足：

$$
W_{\text{overlap}} > \Delta_{\text{trust}} + \Delta_{\text{leaf}} + \Delta_{\text{conn}} + 2\epsilon_{\text{clock}}
$$

其中 $`\Delta_{\text{conn}}`$ 是既有 TLS 长连接的最大存活排空时间，$`\epsilon_{\text{clock}}`$ 是节点间最大物理时钟偏斜上界。

### 1.2 准入 Webhook 环路：单点失步如何演变为控制面死锁

若信任失步只发生在普通业务微服务之间，SRE 仍可登录控制面修复配置。但当集群启用动态准入控制[[3]](https://kubernetes.io/docs/reference/access-authn-authz/extensible-admission-controllers/) 且外部 Webhook 与控制面共享同一套集群 CA 时，故障会瞬间质变为不可自愈的环形自锁：

1. **修复动作必须走 API 写通道**：`cert-manager` 写入新证书 Secret、`cainjector` 回写 Webhook `caBundle`[[15]](https://cert-manager.io/docs/concepts/ca-injector/)、Deployment 控制器重建故障 Webhook Pod，全都是发往 `kube-apiserver` 的写请求。
2. **API 写通道被 Webhook 同步拦截**：在安全合规集群中，核心 `ValidatingWebhookConfiguration` 与 `MutatingWebhookConfiguration` 常设 `failurePolicy: Fail`；若 `namespaceSelector` 未排除 `kube-system` 与 `cert-manager`，上述自愈写请求都会被同步转发给 Webhook 审批。
3. **Webhook 审批反过来依赖集群信任包与自身存活**：一旦 API Server 将信任包单根切为 `{2}` 而 Webhook 仍持 `webhookCA = 1`，或 Webhook 正在重载新证书重启（`webhookUp = FALSE`），`kube-apiserver` 调用 Webhook 即因 TLS 验签失败或连接拒绝而硬性拦断所有写请求。

这种「恢复基础设施的工具卡在已失灵的同一层基础设施上」的 Tier-0 依赖循环，与网络骨干层的经典物理自锁——[PM-01｜Meta 2021 全球断联：骨干命令、BGP 撤回与物理自锁](https://zyaochen.github.io/outage-anatomy/01-meta-2021-bgp-lockout/)——在控制论拓扑上完全同构；云原生准入自锁的真实复盘与 `failurePolicy` 权衡详见 [SEC-15｜准入控制保护机制与防死锁设计](https://zyaochen.github.io/sre-security/15-admission-webhook-resilience/)。

![从长周期静态证书到双根重叠与逃生门：三代集群 CA 轮换防自锁演进](assets/07-cert-rotation-webhook-lockout/fig-01.svg)

如上图所示，第一代长周期静态根把风险攒到数年后爆发；第二代实现了自动化短周期签发，却因沿用单根覆写而在 Webhook 环路下 5 步自锁；唯有第三代把双根重叠窗与关键命名空间逃生豁免同时写进轮换约定，才闭合了认证与自愈两道防线。

### 1.3 传统测试、预发回归为何抓不住这 5 步自锁

许多团队上线自动化换证前跑过大量单元测试与 E2E 回归，仍在首次生产根 CA 轮换时自锁，根源在于传统测试的四重盲区：

- **只换叶证书、不换根 CA**：集成测试常把叶证书 `duration` 调成 10 分钟验收自动续签，但根 CA 固定在世代 1，从未触达 `StageTrustBundle` 与 `ActivateTrustBundle` 的换根路径。
- **预发集群削弱了准入链路**：预发环境常跳过重型策略引擎或把 `failurePolicy` 降级为 `Ignore`，即便短暂发生 Webhook 验签失败也会静默放行，掩盖了生产 `Fail` 模式下的硬死锁。
- **串行脚本掩盖了 Webhook 重载交错**：即便测试了双根合并，演练时 Webhook Pod 往往稳态在线，从未在 `RotateCerts` 半途注入 `webhookUp = FALSE` 的并发重启窗口，放过了「有双根却无豁免」的半成品架构。
- **TLS 长连接复用制造假绿窗口**：HTTP/2 与 gRPC Informer Watch 连接仅在初建时验签[[5]](https://datatracker.ietf.org/doc/html/rfc8446)，单根错切后既有连接可存活数十分钟，冒烟测试返回假绿，待连接重建时已全线锁死。

---

## 第 2 章 · 数学建模与形式化规约

在 TLA+ 中，分布式协议被抽象为初始状态谓词 `Init`、下一步转移关系 `Next` 与安全不变量 `INVARIANT`[[7]](https://lamport.azurewebsites.net/tla/book.html)。本节拆解仓库中的可执行规约 `labs/tla/CertRotationLock.tla`（174 行）及其双配置检验文件 `CertRotationLockBuggy.cfg` 与 `CertRotationLockFixed.cfg`。规约剥离 PEM 编码与密码套件细节，保留决定认证与自愈生死的 10 个状态变量、10 个原子动作、2 个常量与 1 个开关 `EnableDualRootEscape`。

### 2.1 常量、工作负载集合与 10 个状态变量

打开 `labs/tla/CertRotationLock.tla`（L13–L60），规约引入 `Naturals` 与 `FiniteSets` 模块，定义 4 个代表性工作负载与 10 个全局状态变量：

```tla
EXTENDS Naturals, FiniteSets

CONSTANTS
    MaxCA,                  \* Maximum CA generation modeled
    EnableDualRootEscape    \* Guard: dual-root trust window + system escape hatch

Workloads == {"cert_mgr", "ingress", "api_client", "worker"}

VARIABLES
    activeCA, nextCA, caIssued, trustBundle, stagedBundle,
    webhookCA, webhookUp, systemExempt, workloadCA, phase

Init ==
    /\ activeCA = 1 /\ nextCA = 1 /\ caIssued = {1}
    /\ trustBundle = {1} /\ stagedBundle = {1}
    /\ webhookCA = 1 /\ webhookUp = TRUE
    /\ systemExempt = EnableDualRootEscape
    /\ workloadCA = [w \in Workloads |-> 1]
    /\ phase = "Steady"
```

10 个状态变量的类型域（`TypeOK`）、初始值与生产物理载体映射如下：

| 状态变量 | 所属角色 | 类型域（`TypeOK`） | 初始值 | 生产物理对象映射 |
|---|---|---|---|---|
| `activeCA` | PKI 控制面 | $`1..\text{MaxCA}`$ | 1 | 当前稳态生效的主根 CA 世代编号 |
| `nextCA` | PKI 控制面 | $`1..\text{MaxCA}`$ | 1 | 轮换启动后锁定的目标新根 CA 世代 |
| `caIssued` | PKI 密钥库 | $`\text{SUBSET}(1..\text{MaxCA})`$ | `{1}` | PKI 已生成公私钥对并可签发的根 CA 集合 |
| `trustBundle` | API Server | $`\text{SUBSET}(1..\text{MaxCA})`$ | `{1}` | API Server 与验证方当前活跃加载的信任锚集合（`client-ca-file` / Webhook `caBundle`） |
| `stagedBundle` | 配置存储 | $`\text{SUBSET}(1..\text{MaxCA})`$ | `{1}` | 暂存在 ConfigMap 中、待重载生效的新版信任包 |
| `webhookCA` | 准入 Webhook | $`1..\text{MaxCA}`$ | 1 | 签发准入 Webhook HTTPS 服务端证书的根 CA 世代 |
| `webhookUp` | 准入 Webhook | `BOOLEAN` | `TRUE` | Webhook Pod 存活就绪态（`FALSE` 为换证重载重启窗） |
| `systemExempt` | 准入策略 | `BOOLEAN` | `EnableDualRootEscape` | `kube-system`/`cert-manager` 等控制面命名空间是否绕过 Webhook |
| `workloadCA` | 工作负载 | `[Workloads -> 1..MaxCA]` | 全 1 | `cert_mgr`、`ingress`、`api_client`、`worker` 各自持有的叶证书签发根 |
| `phase` | 轮换编排器 | `{"Steady","GenCA","StageTrust","RotateCerts","Prune"}` | `"Steady"` | 五阶段 CA 轮换控制器状态机指针 |

这组建模有三个关键取舍：第一，用有限集合 `SUBSET(1..MaxCA)` 直接表达 X.509 Trust Bundle，把单根覆写 `{nextCA}` 与双根并集 `trustBundle \cup {nextCA}` 的差异压缩到一行集合表达式；第二，拆分 `stagedBundle` 与 `trustBundle`，忠实还原「写 ConfigMap 时监控全绿、API Server 重载生效瞬间才炸毁」的两段式配置传播；第三，将 `cert_mgr` 纳入 `Workloads` 且独立拆分 `webhookCA` 与 `webhookUp`，使模型能同时捕捉「证书不认」与「重启失联」两类自锁源。

### 2.2 五阶段状态机与 10 个原子动作逐行拆解

`CertRotationLock.tla` 按 `Steady → GenCA → StageTrust → RotateCerts → Prune → Steady` 驱动轮换，核心动作片段如下（L63–L146）：

```tla
StartRotation ==
    /\ phase = "Steady" /\ activeCA < MaxCA
    /\ nextCA' = activeCA + 1 /\ phase' = "GenCA"
    /\ UNCHANGED <<activeCA, caIssued, trustBundle, stagedBundle,
                   webhookCA, webhookUp, systemExempt, workloadCA>>

GenerateNewCA ==
    /\ phase = "GenCA"
    /\ caIssued' = caIssued \cup {nextCA} /\ phase' = "StageTrust"
    /\ UNCHANGED <<activeCA, nextCA, trustBundle, stagedBundle,
                   webhookCA, webhookUp, systemExempt, workloadCA>>

StageTrustBundle ==
    /\ phase = "StageTrust"
    /\ stagedBundle' = IF EnableDualRootEscape
                       THEN trustBundle \cup {nextCA}
                       ELSE {nextCA}
    /\ UNCHANGED <<activeCA, nextCA, caIssued, trustBundle,
                   webhookCA, webhookUp, systemExempt, workloadCA, phase>>

ActivateTrustBundle ==
    /\ phase = "StageTrust" /\ stagedBundle # trustBundle
    /\ trustBundle' = stagedBundle /\ phase' = "RotateCerts"
    /\ UNCHANGED <<activeCA, nextCA, caIssued, stagedBundle,
                   webhookCA, webhookUp, systemExempt, workloadCA>>
```

在进入 `RotateCerts` 后，五个证书实体（Webhook 与 4 个工作负载）与 Webhook 重载事件以完全非确定性方式并发交错，直至满足全量就绪校验机制 `ReadyToPrune` 后由 `PruneOldRoot` 安全裁剪旧根：

```tla
RotateWebhookCert ==
    /\ phase = "RotateCerts" /\ webhookCA # nextCA /\ nextCA \in trustBundle
    /\ webhookCA' = nextCA
    /\ UNCHANGED <<activeCA, nextCA, caIssued, trustBundle, stagedBundle,
                   webhookUp, systemExempt, workloadCA, phase>>

RotateWorkloadCert(w) ==
    /\ phase = "RotateCerts" /\ workloadCA[w] # nextCA /\ nextCA \in trustBundle
    /\ workloadCA' = [workloadCA EXCEPT ![w] = nextCA]
    /\ UNCHANGED <<activeCA, nextCA, caIssued, trustBundle, stagedBundle,
                   webhookCA, webhookUp, systemExempt, phase>>

WebhookReloadStart ==
    /\ phase = "RotateCerts" /\ webhookUp /\ webhookUp' = FALSE
    /\ UNCHANGED <<activeCA, nextCA, caIssued, trustBundle, stagedBundle,
                   webhookCA, systemExempt, workloadCA, phase>>

WebhookReloadDone ==
    /\ ~webhookUp /\ webhookUp' = TRUE
    /\ UNCHANGED <<activeCA, nextCA, caIssued, trustBundle, stagedBundle,
                   webhookCA, systemExempt, workloadCA, phase>>

ReadyToPrune ==
    /\ phase = "RotateCerts" /\ webhookCA = nextCA
    /\ \A w \in Workloads : workloadCA[w] = nextCA
    /\ phase' = "Prune"
    /\ UNCHANGED <<activeCA, nextCA, caIssued, trustBundle, stagedBundle,
                   webhookCA, webhookUp, systemExempt, workloadCA>>

PruneOldRoot ==
    /\ phase = "Prune"
    /\ trustBundle' = {nextCA} /\ stagedBundle' = {nextCA}
    /\ activeCA' = nextCA /\ phase' = "Steady"
    /\ UNCHANGED <<nextCA, caIssued, webhookCA, webhookUp, systemExempt, workloadCA>>
```

三处核心语义值得重点咀嚼：
- **`StageTrustBundle` 的幂等性与单一分叉**：保持 `phase = "StageTrust"` 不变，允许控制器在生效前幂等重入；当 `EnableDualRootEscape = FALSE` 时用 `{nextCA}` 覆写旧根，为 `TRUE` 时则用 `trustBundle \cup {nextCA}` 形成双根并集。`ActivateTrustBundle` 以 `stagedBundle # trustBundle` 守卫重载时机。
- **`RotateCerts` 的无序并发与重载注入**：`RotateWebhookCert` 与 4 个 `RotateWorkloadCert(w)` 无固定顺序，TLC 自动穷举全部 $`5! = 120`$ 种重签排列，且两者均校验 `nextCA \in trustBundle`；与此同时 `WebhookReloadStart` 可在 `RotateCerts` 任意时刻将 `webhookUp` 置 `FALSE`，模拟换证滚动重启或探针失活，`WebhookReloadDone` 则不限定 `phase`，允许 Webhook 异步恢复。
- **`ReadyToPrune` 的全称屏障**：强制要求 `webhookCA = nextCA` 且 `\A w \in Workloads : workloadCA[w] = nextCA`，杜绝在任一工作负载或 Webhook 仍持旧根时提前裁剪；随后 `PruneOldRoot` 同步重置 `trustBundle`、`stagedBundle` 与 `activeCA` 并归稳，保证多轮轮换状态洁净。

![CertRotationLock.tla 五阶段轮换状态机：10 个动作与 EnableDualRootEscape 保护机制](assets/07-cert-rotation-webhook-lockout/fig-02.svg)

### 2.3 安全不变量与「双重保护缺一不可」真值分析

规约第 162–172 行用两个正交子不变量的合取定义防自锁安全边界：

```tla
ClientsCanAuth ==
    \A w \in Workloads : workloadCA[w] \in trustBundle

CanSelfHeal ==
    (webhookUp /\ webhookCA \in trustBundle) \/ systemExempt

NoClusterLockout ==
    ClientsCanAuth /\ CanSelfHeal
```

`ClientsCanAuth` 保证全量工作负载认证永不断链，`CanSelfHeal` 保证控制面写入与续签自愈路径永不被准入 Webhook 堵死。将「双根重叠窗」与「系统命名空间豁免」两个维度展开为 $`2 \times 2`$ 真值矩阵，立即暴露出工程界最常见的两种半成品幻想：

| 保护机制组合 | `StageTrustBundle` | `systemExempt` | `ClientsCanAuth` | `CanSelfHeal` | 最终判定与失效机理 |
|---|---|---|---|---|---|
| 组合 A：无双根 + 无豁免（`Buggy.cfg`） | 覆写 `{nextCA}` | `FALSE` | S5 失败（全员 `1 ∉ {2}`） | S5 失败（`webhookCA=1 ∉ {2}`） | 失败：第 5 步认证与自愈双断 |
| 组合 B：仅双根 + 无豁免（半成品 1） | 并集 `{old,next}` | `FALSE` | 全程通过 | `RotateCerts` 触发 `WebhookReloadStart` 即失败 | 失败：第 6 步 Webhook 重载即锁死控制面 |
| 组合 C：无双根 + 仅豁免（半成品 2） | 覆写 `{nextCA}` | `TRUE` | S5 失败（全员 `1 ∉ {2}`） | 靠豁免勉强保持系统旁路 | 失败：第 5 步业务与 `cert_mgr` 全员拒签 |
| 组合 D：双根 + 豁免（`Fixed.cfg`） | 并集 `{old,next}` | `TRUE` | 全程通过（0 违背） | 全程通过（0 违背） | 通过：479 生成 / 146 唯一状态全绿 |

组合 B 的教训尤为关键：即便已经上线 `trust-manager` 双根合并，只要外部策略 Webhook 仍以 `failurePolicy: Fail` 覆盖 `kube-system` 或 `cert-manager` 命名空间，Webhook 在 `RotateCerts` 阶段加载新证书重启的短短十几秒（`webhookUp = FALSE`）就足以把控制面自愈写通道彻底锁死。唯有双管齐下的组合 D 才构成防自锁充要条件。

### 2.4 双配置模型文件与 `MaxCA = 3` 的完整链路校验

两个配置文件除开关 `EnableDualRootEscape` 取值相反外其余完全一致：

```text
# CertRotationLockBuggy.cfg: EnableDualRootEscape = FALSE
# CertRotationLockFixed.cfg: EnableDualRootEscape = TRUE
SPECIFICATION Spec
CONSTANTS
    MaxCA = 3
    EnableDualRootEscape = FALSE   # Fixed.cfg 中设为 TRUE
INVARIANTS
    TypeOK
    NoClusterLockout
CHECK_DEADLOCK FALSE
```

将 `MaxCA` 设为 3（而非 2）是为了强制验证首尾相接的两轮轮换（`1 → 2` 归稳后再跑 `2 → 3`），确保第一轮 `PruneOldRoot` 裁剪旧根并重置 `stagedBundle` 后不会把脏状态带入下一轮；同时因 `activeCA = MaxCA` 回归 `"Steady"` 是有界验证的正常终点，配置显式声明 `CHECK_DEADLOCK FALSE`。

---

## 第 3 章 · 机器实跑证据：5 步反例 Trace 解剖与 146 唯一状态穷举证明

借助 TLC 广度优先搜索（BFS）[[8]](https://lamport.azurewebsites.net/tla/tools.html)，一旦存在违背不变量的执行路径，检验器必然返回全局最短反例；若全图遍历无违背，则给出有界空间内的确定性安全证明。

### 3.1 一键复现命令与双配置实跑总表

在仓库根目录执行以下两条命令即可复现全部 TLC 实跑证据：

```bash
python3 labs/tla/run_tlc.py --spec CertRotationLock.tla --config CertRotationLockBuggy.cfg
python3 labs/tla/run_tlc.py --spec CertRotationLock.tla --config CertRotationLockFixed.cfg
```

两套配置的实跑结果逐字汇总如下：

| 配置文件 | `EnableDualRootEscape` | `MaxCA` | 退出码 | 结论 | 违背不变量 | 生成状态 (`states_generated`) | 唯一状态 (`distinct_states`) | 深度 (`depth`) | 耗时 (`elapsed_s`) |
|---|---|---|---|---|---|---|---|---|---|
| `CertRotationLockBuggy.cfg` | `FALSE` | 3 | 12 | FAIL | `NoClusterLockout` | 6 | 5 | 5 | 1.439s |
| `CertRotationLockFixed.cfg` | `TRUE` | 3 | 0 | PASS | 无（0 违背） | 479 | 146 | 24 | 0.389s |

### 3.2 逐状态步解剖 5 步最短反例 Trace（State 1–State 5）

对照 `CertRotationLockBuggy.cfg` 的真实 TLC 反例输出，5 个状态步精准勾勒出单根覆盖如何把健康集群一步步推入死锁：

1. **State 1 — `Init`（L50–L60，健康单根稳态）**：`activeCA = 1`，`nextCA = 1`，`caIssued = {1}`，`trustBundle = {1}`，`stagedBundle = {1}`，`webhookCA = 1`，`webhookUp = TRUE`，`systemExempt = FALSE`，4 个 `workloadCA`（`api_client`、`cert_mgr`、`ingress`、`worker`）全为 1，`phase = "Steady"`。此时 `ClientsCanAuth` 与 `CanSelfHeal` 均为 `TRUE`，但 `systemExempt = FALSE` 已埋下全局准入拦截隐患。
2. **State 2 — `StartRotation`（`line 64, col 5 to line 69, col 67`）**：运维或定时器启动轮换，`nextCA: 1 → 2`，`phase: "Steady" → "GenCA"`，其余 8 个变量不变，不变量保持 `TRUE`。
3. **State 3 — `GenerateNewCA`（`line 73, col 5 to line 77, col 67`）**：PKI 生成世代 2 根密钥对，`caIssued: {1} → {1, 2}`，`phase: "GenCA" → "StageTrust"`，活跃信任包未动，握手一切正常。
4. **State 4 — `StageTrustBundle`（`line 82, col 5 to line 87, col 74`，潜伏埋雷点）**：因 `EnableDualRootEscape = FALSE`，暂存 ConfigMap 被覆写为 `stagedBundle: {1} → {2}`，直接丢弃旧根 1。但 `phase` 仍停留在 `"StageTrust"` 且 `trustBundle` 仍是 `{1}`，因此此刻两项不变量依然为 `TRUE`——对应生产中「写坏 ConfigMap 后监控全绿」的虚假安全窗口。此外，因 `StageTrustBundle` 仍使能，BFS 会生成 1 条幂等自环边（累计 `states_generated = 6`，去重后 `distinct_states = 5`）。
5. **State 5 — `ActivateTrustBundle`（`line 91, col 5 to line 96, col 67`，双重引爆点）**：满足 `{2} # {1}`，API Server 重载生效：`trustBundle: {1} → {2}`，`phase: "StageTrust" → "RotateCerts"`。而此刻 `webhookCA = 1`、4 个 `workloadCA` 全为 1、`systemExempt = FALSE`。立即清算不变量：
   - `ClientsCanAuth`：所有 4 个负载均落入 $`1 \notin \{2\}`$，求值为 `FALSE`。
   - `CanSelfHeal`：尽管 `webhookUp = TRUE`（Pod 探针全绿），但 `webhookCA = 1 \notin {2}` 且 `systemExempt = FALSE`，求值为 `FALSE`。
   - `NoClusterLockout` 在深度 5 宣告违背，TLC 立即终止并返回 `returncode = 12`。

![TLC 实跑 5 步最短反例：单根覆盖激活瞬间击穿 ClientsCanAuth 与 CanSelfHeal](assets/07-cert-rotation-webhook-lockout/fig-03.svg)

这一现场极具警示意义：State 5 中 Webhook Pod 并未崩溃，PKI 里也备好了 CA 2 密钥，但所有想把证书升级到 CA 2 的 API 写请求却被 API Server 自身验签与准入 Webhook 堵死在门外，系统永远迈不出 `RotateWebhookCert` 或 `RotateWorkloadCert` 的第一步。

### 3.3 Fixed 配置 146 唯一状态与深度 24 的组合结构核对

开启 `EnableDualRootEscape = TRUE` 后，State 4 产出 `stagedBundle = {1, 2}`，State 5 激活双根重叠窗 `trustBundle = {1, 2}`，使 5 个证书实体在 `RotateCerts` 阶段得以按任意顺序迁往 `CA=2`，同时由 `systemExempt = TRUE` 托住 `WebhookReloadStart` 带来的 `webhookUp = FALSE` 重载抖动；全量就绪后经 `ReadyToPrune` 与 `PruneOldRoot` 安全收敛回 `{2}`，并顺畅完成第二轮 `2 → 3` 轮换。

TLC 实跑报告的 `distinct_states = 146` 与 `depth = 24` 可以用组合计数精确还原：
- **146 个唯一状态的构成**：初始稳态 `Init` 占 1 个状态。第一轮 `1 → 2` 中，`GenCA` 占 1 个（此时 `webhookUp` 恒为 `TRUE`）、`StageTrust` 占 2 个（`stagedBundle` 为 `{1}` 或 `{1, 2}`）、`RotateCerts` 占 $`2^5 \times 2 = 64`$ 个（5 个证书实体的 $`2^5 = 32`$ 种轮转位图 × `webhookUp` 的 2 种布尔态）、`Prune` 占 2 个、归稳 `activeCA = 2` 占 2 个，小计 $`1 + 2 + 64 + 2 + 2 = 71`$ 个。第二轮 `2 → 3` 启动时因 `webhookUp` 可承接第一轮延迟恢复的 `FALSE` 态，`GenCA` 变为 2 个、`StageTrust` 变为 $`2 \times 2 = 4`$ 个，加上后续 `64 + 2 + 2` 共 74 个。三者相加 $`1 + 71 + 74 = 146`$，与 TLC 实跑输出分毫不差。
- **最大搜索深度 24 的构成**：无重载抖动时，单轮完整轮换需 11 条动作（Start + Gen + Stage + Activate + 5 次 Rotate + Ready + Prune），两轮共 22 条动作、经过 23 个状态（含 `Init`）抵达 `(activeCA=3, Steady, webhookUp=TRUE)`；而抵达最后一个未访问状态 `(activeCA=3, Steady, webhookUp=FALSE)` 需在路径上额外执行 1 次 `WebhookReloadStart`，使 BFS 最短路径深度恰好落在 24。

![Buggy 单根覆盖与 Fixed 双根重叠窗状态纸带对照：从 5 步死锁到 24 步两轮零违背](assets/07-cert-rotation-webhook-lockout/fig-04.svg)

对比上下两条状态纸带，分水岭清晰可见：Buggy 模式在 S5 让信任锚出现空交集（$`\{1\} \cap \{2\} = \emptyset`$），Fixed 模式则保证相邻阶段交集恒非空（$`\{1\} \cap \{1, 2\} = \{1\}`$ 与 $`\{1, 2\} \cap \{2\} = \{2\}`$），并由控制面豁免备用保护重载停摆窗。

### 3.4 从有界验证升格为任意规模的数学归纳证明

为消除有限界（$`|W| = 4`$、$`\text{MaxCA} = 3`$）的规模疑虑，我们对任意有限工作负载集 $`W`$（$`|W| \ge 1`$）与任意无界世代上限 $`\text{MaxCA} \in \mathbb{N}^+`$ 构造强化归纳不变量：

$$
I_{\text{strong}} \triangleq I_{\text{exempt}} \land I_{\text{dom}} \land I_{\text{pre}} \land I_{\text{rot}} \land I_{\text{prn}}
$$

其中：
- $`I_{\text{exempt}} \triangleq (\text{systemExempt} = \text{TRUE})`$，$`I_{\text{dom}} \triangleq (\text{activeCA}, \text{nextCA} \in 1..\text{MaxCA})`$；
- $`I_{\text{pre}} \triangleq (\text{phase} \in \{\text{"Steady"}, \text{"GenCA"}, \text{"StageTrust"}\}) \implies (\text{trustBundle} = \{\text{activeCA}\} \land \text{webhookCA} = \text{activeCA} \land (\forall w \in W: \text{workloadCA}[w] = \text{activeCA}) \land \text{stagedBundle} \in \{\{\text{activeCA}\}, \{\text{activeCA}, \text{nextCA}\}\})`$；
- $`I_{\text{rot}} \triangleq (\text{phase} = \text{"RotateCerts"}) \implies (\text{trustBundle} = \{\text{activeCA}, \text{nextCA}\} \land \text{webhookCA} \in \{\text{activeCA}, \text{nextCA}\} \land (\forall w \in W: \text{workloadCA}[w] \in \{\text{activeCA}, \text{nextCA}\}))`$；
- $`I_{\text{prn}} \triangleq (\text{phase} = \text{"Prune"}) \implies (\text{trustBundle} = \{\text{activeCA}, \text{nextCA}\} \land \text{webhookCA} = \text{nextCA} \land (\forall w \in W: \text{workloadCA}[w] = \text{nextCA}))`$。

三步闭合证明：
1. **强度蕴含**：任意合法 `phase` 下，$`I_{\text{pre}}, I_{\text{rot}}, I_{\text{prn}}`$ 均直接导出 `\A w \in W : workloadCA[w] \in trustBundle`（`ClientsCanAuth` 恒真）；$`I_{\text{exempt}}`$ 直接导出 `CanSelfHeal` 恒真，故 $`I_{\text{strong}} \implies \text{NoClusterLockout}`$。
2. **归纳基**：`EnableDualRootEscape = TRUE` 下，`Init` 置 `activeCA = nextCA = 1`、`trustBundle = stagedBundle = {1}`、`webhookCA = 1`、全量 `workloadCA[w] = 1`、`systemExempt = TRUE`、`phase = "Steady"`，直接满足 $`I_{\text{strong}}`$。
3. **归纳步**：假设当前态满足 $`I_{\text{strong}}`$，逐动作核验：全部 10 个动作均保持 `systemExempt = TRUE`；`StartRotation`、`GenerateNewCA` 与 Fixed 下的 `StageTrustBundle`（产出 `{activeCA, nextCA}`）均封闭保持 $`I_{\text{pre}}'`$；`ActivateTrustBundle` 凭守卫 `stagedBundle # trustBundle` 与 $`I_{\text{pre}}`$ 唯一锁死 `stagedBundle = {activeCA, nextCA}`，迁入 `"RotateCerts"` 后精准建立 $`I_{\text{rot}}'`$；`RotateWebhookCert`、`RotateWorkloadCert(w)` 与 `WebhookReloadStart/Done` 均封闭保持 $`I_{\text{rot}}'`$；`ReadyToPrune` 以全量迁至 `nextCA` 为前置建立 $`I_{\text{prn}}'`$；`PruneOldRoot` 将 `trustBundle`、`stagedBundle` 同步收敛至 `{nextCA}` 并令 `activeCA' = nextCA`，完整重建 $`I_{\text{pre}}'`$。

这段归纳证明同时标出了一个隐蔽的代码实现红线：若在 `PruneOldRoot` 中漏写 `stagedBundle' = {nextCA}`，下一轮 `StartRotation` 便会破坏 $`I_{\text{pre}}`$，使已过期的旧根残留在暂存 ConfigMap 中被重新激活。

---

## 第 4 章 · 模型抽象边界与落到真实生产的保护机制

TLC 返回 PASS 证明的是模型抽象世界内的安全性；真实生产事故往往沿着模型刻意省略的物理假设渗透进来。下面逐项清点 `CertRotationLock.tla` 的六道抽象边界，对照六类云原生工业实现，将安全不变量固化为声明式配置与遥测校验机制。

### 4.1 诚实拆解 `CertRotationLock.tla` 的六道抽象边界

1. **瞬时生效假设 vs 投射卷同步延迟与进程僵尸缓存**：规约将配置激活与证书轮换建模为单步原子动作，但真实 Kubernetes Secret/ConfigMap 投射卷存在 60–120 秒的 kubelet 同步滞后；更隐蔽的是只在进程启动时读取一次 `ca.crt` 到内存、不监听文件变更的老旧服务——API 视角下 Secret 已迁至 `CA=2`，进程内存里仍握着 `CA=1`，提前执行 `PruneOldRoot` 会在下次建连时集中爆发验签失败。
2. **每步即时验签 vs TLS 1.3 长连接复用的假绿盲区**：HTTP/2、gRPC 与数据库连接池只在初建握手时校验 X.509 证书链[[5]](https://datatracker.ietf.org/doc/html/rfc8446)。哪怕遗漏慢收敛客户端就提前删旧根，只要长连接未断，监控可在数小时内维持假绿，待早高峰扩容或 LB 排空连接时才集中引爆。
3. **离散世代编号 vs 物理时钟偏置与 `notBefore` 拒签**：规约省去了 RFC 5280 的 `notBefore`/`notAfter` 墙钟校验[[6]](https://datatracker.ietf.org/doc/html/rfc5280)。在小时级 SVID 或 6 天短周期证书下，节点 NTP 偏慢几分钟就会把新签发的 `nextCA` 叶证书判为尚未生效。签发器必须对 `notBefore` 回拨宽限（如 `now - 5m`），配合全节点时钟偏移治理，参见 [SEC-04｜全自动证书生命周期](https://zyaochen.github.io/sre-security/04-cert-rotation-outages/)。
4. **静态布尔 `systemExempt` vs 安全合规与逃生范围张力**：生产中豁免范围过窄（漏掉 `cert-manager`、CNI 网络插件或 DNS 命名空间）仍会掐断自愈链路；过宽（豁免业务命名空间或全局 `failurePolicy: Ignore`）则会洞穿安全准入防线[[3]](https://kubernetes.io/docs/reference/access-authn-authz/extensible-admission-controllers/)。豁免必须收口在 Tier-0 控制面命名空间并配以严格 RBAC。
5. **单一根 CA 树 vs 多条独立 PKI 信任链隐式交叉**：真实集群并行存在 `etcd` CA、API Server 客户端 CA、`front-proxy-ca`、Webhook 内部 CA 与 Service Mesh CA[[14]](https://kubernetes.io/docs/setup/best-practices/certificates/)。若只对主 CA 做双根却忽略 `cainjector` 向 Webhook 单根覆盖写入[[15]](https://cert-manager.io/docs/concepts/ca-injector/)，或忽略内部中间 CA 的 CRL/OCSP 吊销硬失败雪崩，轮换仍会在跨树边界锁死，详见 [SEC-03｜内部 PKI 与吊销雪崩](https://zyaochen.github.io/sre-security/03-pki-ca-revocation/)。
6. **仅证安全性、未证活性（Liveness）与僵尸节点阻塞**：规约未建模离线边缘节点或 `CrashLoopBackOff` 孤儿 Pod 永不完成 `RotateWorkloadCert(w)` 的情形。若控制器死等 100% 就绪才触发 `ReadyToPrune`，整个集群会卡死在 `RotateCerts` 直至旧根自然过期。生产编排器必须在旧根剩余寿命 25%/10% 处设置告警与强制驱逐掉队节点的水线，保全整体活性。

### 4.2 主流工业组件对照：双根窗与逃生门如何落在云原生生态

以 `CertRotationLock.tla` 的双重保护为标尺横评六类主流组件，可以迅速识别各自的原生能力边界与高频盲区：

![主流云原生证书与准入控制组件的双根信任窗与防自锁逃生机制对照矩阵](assets/07-cert-rotation-webhook-lockout/fig-05.svg)

- **Kubernetes 原生 CA 轮换**：官方《Manual Rotation of CA Certificates》明确要求先拼接新旧 CA 写入信任包并滚动重启 API Server，再全量重签控制面、kubelet 与工作负载，核验完毕后再删旧根做第二轮重启[[16]](https://kubernetes.io/docs/tasks/tls/manual-rotation-of-ca-certificates/)——这正是 `CertRotationLockFixed.cfg` 的人工版，且宿主机静态 Pod 天然具备不经动态 Webhook 的带外逃生属性。
- **cert-manager + trust-manager**：单独使用 `cert-manager` 的 `cainjector` 监听单根 CA 注入 Webhook `caBundle` 时会触发单根覆写[[15]](https://cert-manager.io/docs/concepts/ca-injector/)；必须叠加 `trust-manager` 的 `Bundle` CRD 声明式合并 `{oldCA, nextCA}` 双根包分发全集群[[2]](https://cert-manager.io/docs/trust/trust-manager/)，并按最佳实践为 cert-manager Webhook 部署多副本、PDB 及控制面命名空间排除规则[[17]](https://cert-manager.io/docs/installation/best-practice/)。
- **SPIFFE / SPIRE**：SPIRE 原生内置 `Prepare → Activate → Prune` 三阶段 CA 轮换——在 `1/2 TTL` 生成新根并通过 Workload API 流式推送双根 Trust Bundle，`5/6 TTL` 切换新根签发短周期 X.509-SVID，待旧 SVID 全部自然过期后自动裁剪旧根[[11]](https://spiffe.io/docs/latest/spiffe-about/spiffe-concepts/)[[12]](https://spiffe.io/docs/latest/spire-about/spire-concepts/)，进程零重启热更，工程细节见 [SEC-07｜零信任网络与工作负载身份](https://zyaochen.github.io/sre-security/07-spiffe-zero-trust/)。
- **Envoy SDS 与服务网格**：Envoy 经由 SDS 动态推送 `TlsCertificate` 与多根 `CertificateValidationContext`[[18]](https://www.envoyproxy.io/docs/envoy/latest/configuration/security/secret)，在内存中实现双根验签与连接无缝排空；网格场景需严防 Sidecar 注入 Webhook 拦截控制面自身命名空间（如 `istio-system`）。
- **HashiCorp Vault PKI**：支持单挂载点 Multi-Issuer 多代根共存与旧根对新中间 CA 的交叉签名（Cross-Signing）[[13]](https://developer.hashicorp.com/vault/docs/secrets/pki)，把双根重叠窗平滑延伸到难以批量刷新信任包的遗留边缘节点。
- **OPA Gatekeeper / Kyverno 与原生 CEL 准入**：外部策略引擎是 `CanSelfHeal = FALSE` 的首要诱因，OPA Gatekeeper 明确要求通过 `exempt-namespaces` 与 Webhook `namespaceSelector` 排除 `kube-system` 等系统空间[[4]](https://open-policy-agent.github.io/gatekeeper/website/docs/exempt-namespaces/)；而 Kubernetes GA 的 `ValidatingAdmissionPolicy` 直接在 `kube-apiserver` 进程内执行 CEL 求值[[1]](https://kubernetes.io/docs/reference/access-authn-authz/validating-admission-policy/)，从拓扑上彻底消除了外部 Webhook 的网络与 TLS 证书依赖。

### 4.3 把 `EnableDualRootEscape = TRUE` 翻译成声明式生产约定

将 TLA+ 保护机制落为生产 YAML 时，应同步固化「双根并集」「逃生豁免」与「进程内 CEL 替代」三份声明式约定。

第一，用 `trust-manager` `Bundle` 把双根并集写死为多源合并，严禁脚本原地覆写单根 PEM[[2]](https://cert-manager.io/docs/trust/trust-manager/)：

```yaml
apiVersion: trust.cert-manager.io/v1alpha1
kind: Bundle
metadata:
  name: cluster-internal-trust-bundle
spec:
  sources:
    - secret: { name: "internal-root-ca-gen-1", key: "ca.crt" }
    - secret: { name: "internal-root-ca-gen-2", key: "ca.crt" }
  target:
    configMap: { key: "trust-bundle.pem" }
    namespaceSelector: { matchLabels: { trust-bundle-sync: "enabled" } }
```

第二，必须保留的外部 Webhook 须以不可伪造的 `kubernetes.io/metadata.name` 排除全部 Tier-0 控制面命名空间，辅以 CEL `matchConditions` 放行选主租约与端点自愈写请求，并把 `timeoutSeconds` 压至 3 秒内[[3]](https://kubernetes.io/docs/reference/access-authn-authz/extensible-admission-controllers/)：

```yaml
apiVersion: admissionregistration.k8s.io/v1
kind: ValidatingWebhookConfiguration
metadata:
  name: workload-security-guard
webhooks:
  - name: guard.security.example.org
    admissionReviewVersions: ["v1"]
    sideEffects: None
    failurePolicy: Fail
    timeoutSeconds: 3
    namespaceSelector:
      matchExpressions:
        - key: kubernetes.io/metadata.name
          operator: NotIn
          values: [kube-system, kube-public, kube-node-lease, cert-manager, trust-manager, cilium-system, policy-system]
    matchConditions:
      - name: "exclude-self-heal-objects"
        expression: "!(request.resource.resource in ['leases', 'endpoints', 'endpointslices'])"
    rules:
      - apiGroups: [""]
        apiVersions: ["v1"]
        operations: ["CREATE", "UPDATE"]
        resources: ["pods"]
    clientConfig:
      service: { namespace: policy-system, name: security-guard-webhook, path: /validate }
      caBundle: "<BASE64_DUAL_ROOT_BUNDLE_PEM>"
```

第三，凡不依赖外部查表的声明式规则（如禁特权容器、镜像源校验），直接迁入进程内 `ValidatingAdmissionPolicy`（CEL），从架构上永久消灭外部 Webhook 自锁环路[[1]](https://kubernetes.io/docs/reference/access-authn-authz/validating-admission-policy/)：

```yaml
apiVersion: admissionregistration.k8s.io/v1
kind: ValidatingAdmissionPolicy
metadata:
  name: require-non-privileged-workloads
spec:
  failurePolicy: Fail
  matchConstraints:
    namespaceSelector:
      matchExpressions:
        - key: kubernetes.io/metadata.name
          operator: NotIn
          values: ["kube-system", "cert-manager", "trust-manager"]
    resourceRules:
      - apiGroups: [""]
        apiVersions: ["v1"]
        operations: ["CREATE", "UPDATE"]
        resources: ["pods"]
  validations:
    - expression: "object.spec.containers.all(c, !has(c.securityContext) || !has(c.securityContext.privileged) || !c.securityContext.privileged)"
      message: "Privileged containers are prohibited outside exempted system namespaces."
```

![短周期 CA 轮换与准入 Webhook 防自锁架构决策树：从双根重叠到进程内 CEL](assets/07-cert-rotation-webhook-lockout/fig-06.svg)

### 4.4 防止「规约已证明、线上仍自锁」的四道生产保护机制与应急破环

为防止后续 Helm Chart 升级或紧急变更引发规约—实现漂移，生产流水线必须固化四道可机械校验的保护机制：

- **CI 静态准入清单校验机制（锁死 `systemExempt`）**：在 GitOps 仓库 PR 必检中离线校验所有 `Validating/MutatingWebhookConfiguration`——凡 `failurePolicy: Fail` 却未排除 `kube-system`/`cert-manager`/`trust-manager`/自身命名空间，或无豁免拦截通配符 `resources: ["*"]` 与 `leases`/`secrets` 者一律阻断。
- **把 `ReadyToPrune` 编译成基于签发者指纹的 PromQL 校验机制**：不用固定延时代替就绪校验，而是汇总受管 Secret 与 TLS 探针的 `issuer_sha256` 标签，确认旧根签发的活跃端点连续归零超过「投射卷同步窗 + 长连接排空窗」后才放行 `PruneOldRoot`：

```promql
sum(cert_active_endpoint_info{issuer_sha256="$OLD_CA_SHA256"}) == 0
and
min_over_time((sum(cert_active_endpoint_info{issuer_sha256="$OLD_CA_SHA256"}) == bool 0)[2h:1m]) == 1
```

- **建设零集群内依赖的带外 Break-Glass 通道**：应急通道绝不能依赖集群内 ArgoCD、经 Webhook 校验的工单系统或已失步业务 CA，而应在双人审批的离线保险库中托管独立静态根签发的应急凭证（或宿主机 `super-admin.conf`），配合定期演练的离线摘除故障 Webhook 脚本在 5 分钟内破环，详见 [PLT-08｜应急变更通道与 Break-Glass 工程](https://zyaochen.github.io/sre-platform/08-break-glass-emergency-delivery/) 与 [PLT-20｜区域级冷启动与零依赖 Bootstrap](https://zyaochen.github.io/sre-platform/20-regional-cold-start-bootstrap/)。
- **将 5 步反例与 Webhook 重载固化为季度演练**：每季度在演练集群跑完两轮短周期 CA 换根（`1 → 2 → 3`），并在 `RotateCerts` 半途删除全部策略 Webhook Pod 验收续签与逃生时效；白板推演可配套练习 [DRILL-08｜证书轮换自锁、洁净室恢复与观测失明五题推演](https://zyaochen.github.io/sre-review-drills/08-security-lockout-obs-blind/)。

至此，本书第一条验证轴「形式化状态机（VER-01 至 VER-07）」收官。即便协议状态机 100% 严密，突发流量、重试正反馈、连接池耗尽、缓存惊群与扩缩滞后依然会把系统拖入亚稳态雪崩。下一篇 [VER-08](./08-des-engine-tail-latency.md) 将切换至第二条验证轴「离散事件仿真（DES）」，拆解纯标准库优先队列内核与瞬态尾延迟相变曲线。

---

## 参考文献

[1] Kubernetes Documentation, Validating Admission Policy [https://kubernetes.io/docs/reference/access-authn-authz/validating-admission-policy/](https://kubernetes.io/docs/reference/access-authn-authz/validating-admission-policy/)

[2] cert-manager Documentation, trust-manager [https://cert-manager.io/docs/trust/trust-manager/](https://cert-manager.io/docs/trust/trust-manager/)

[3] Kubernetes Documentation, Dynamic Admission Control [https://kubernetes.io/docs/reference/access-authn-authz/extensible-admission-controllers/](https://kubernetes.io/docs/reference/access-authn-authz/extensible-admission-controllers/)

[4] OPA Gatekeeper Documentation, Exempting Namespaces from Gatekeeper [https://open-policy-agent.github.io/gatekeeper/website/docs/exempt-namespaces/](https://open-policy-agent.github.io/gatekeeper/website/docs/exempt-namespaces/)

[5] E. Rescorla (IETF RFC 8446, 2018), The Transport Layer Security (TLS) Protocol Version 1.3 [https://datatracker.ietf.org/doc/html/rfc8446](https://datatracker.ietf.org/doc/html/rfc8446)

[6] D. Cooper, S. Santesson, S. Farrell, S. Boeyen, R. Housley & W. Polk (IETF RFC 5280, 2008), Internet X.509 Public Key Infrastructure Certificate and CRL Profile [https://datatracker.ietf.org/doc/html/rfc5280](https://datatracker.ietf.org/doc/html/rfc5280)

[7] Leslie Lamport (2002), Specifying Systems: The TLA+ Language and Tools for Hardware and Software Engineers [https://lamport.azurewebsites.net/tla/book.html](https://lamport.azurewebsites.net/tla/book.html)

[8] Leslie Lamport & Yuan Yu, TLA+ Tools (The TLC Model Checker) [https://lamport.azurewebsites.net/tla/tools.html](https://lamport.azurewebsites.net/tla/tools.html)

[9] R. Barnes, J. Hoffman-Andrews, D. McCarney & J. Kasten (IETF RFC 8555, 2019), Automatic Certificate Management Environment (ACME) [https://datatracker.ietf.org/doc/html/rfc8555](https://datatracker.ietf.org/doc/html/rfc8555)

[10] CA/Browser Forum (2025), Ballot SC-081v3: Introduce Schedule of Reducing Validity and Data Reuse Periods [https://cabforum.org/2025/04/11/ballot-sc081v3-introduce-schedule-of-reducing-validity-and-data-reuse-periods/](https://cabforum.org/2025/04/11/ballot-sc081v3-introduce-schedule-of-reducing-validity-and-data-reuse-periods/)

[11] SPIFFE Documentation, SPIFFE Concepts [https://spiffe.io/docs/latest/spiffe-about/spiffe-concepts/](https://spiffe.io/docs/latest/spiffe-about/spiffe-concepts/)

[12] SPIRE Documentation, SPIRE Concepts [https://spiffe.io/docs/latest/spire-about/spire-concepts/](https://spiffe.io/docs/latest/spire-about/spire-concepts/)

[13] HashiCorp Vault Documentation, PKI Secrets Engine [https://developer.hashicorp.com/vault/docs/secrets/pki](https://developer.hashicorp.com/vault/docs/secrets/pki)

[14] Kubernetes Documentation, PKI Certificates and Requirements [https://kubernetes.io/docs/setup/best-practices/certificates/](https://kubernetes.io/docs/setup/best-practices/certificates/)

[15] cert-manager Documentation, CA Injector [https://cert-manager.io/docs/concepts/ca-injector/](https://cert-manager.io/docs/concepts/ca-injector/)

[16] Kubernetes Documentation, Manual Rotation of CA Certificates [https://kubernetes.io/docs/tasks/tls/manual-rotation-of-ca-certificates/](https://kubernetes.io/docs/tasks/tls/manual-rotation-of-ca-certificates/)

[17] cert-manager Documentation, Best Practices [https://cert-manager.io/docs/installation/best-practice/](https://cert-manager.io/docs/installation/best-practice/)

[18] Envoy Proxy Documentation, Secret Discovery Service (SDS) [https://www.envoyproxy.io/docs/envoy/latest/configuration/security/secret](https://www.envoyproxy.io/docs/envoy/latest/configuration/security/secret)

---

上一篇：[VER-06](./06-config-rollout-poison-pill.md) · [目录](./README.md) · 下一篇：[VER-08](./08-des-engine-tail-latency.md)
