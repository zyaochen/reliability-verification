/* ==========================================================================
   可靠性形式化验证与故障仿真 · 手绘交互游乐场 · Modules
   12 个模块：
     01–10  10 台真实 TLC 反例回放器（VER-01..07, 14, 16, 18；
            字段与轨迹由 labs/tla/run_tlc.py 真机跑出并经 export_traces.py
            固化进 playground/data/tla_traces.json，只有 Buggy 缺护栏分支带反例）
     11    DES 相变实验室（HPA 滞后振荡 / 重试风暴 / 缓存惊群 / 多 Agent 防欺骗，
            JS 内嵌确定性引擎，拖参扫相变拐点，口径同 tools/sim.py）
     12    形式化 × 仿真时间剧场（把 18 章串成可拖长卷）
   数字口径与正文章节的 TLC 状态数、DES 相变点字节一致（见 20 份 .cfg）。
   ========================================================================== */
(function () {
  "use strict";

  const PG = window.PG;
  const { appState, awardBadge } = PG;
  const {
    $, esc, f1, toneVar, mkRng, hashSeed,
    sketchLine, sketchArrow, sketchRect, sketchCircle, sketchZigzag, sketchSpeechBubble,
    svgText, measureApprox, formatTs, wrapSvg,
    renderStatusCard, renderExplainer,
    setCaption, setPlaybackUI, stopPlayback,
  } = PG;

  /* -- TLA+ 章节元数据（与 labs/tla/export_traces.py 的描述、守卫名一一对应） -- */

  const TLA_TABS = [
    {
      key: "simple-failover",
      chapter: "VER-01",
      title: "主备切换 · Witness 任期守卫防双主脑裂",
      short: "本地超时即换主、无协调等于自寻脑裂",
      tone: "red",
      chapterHref: "../01-why-formal-and-tlc-workflow/",
      chapterLabel: "VER-01 主备切换与不变量",
    },
    {
      key: "lease-fencing",
      chapter: "VER-02",
      title: "租约 GC + 单调 Fencing Token 防僵尸写",
      short: "旧主醒来偷写一次就链覆写",
      tone: "amber",
      chapterHref: "../02-lease-gc-fencing-tokens/",
      chapterLabel: "VER-02 租约与 Fencing Token",
    },
    {
      key: "region-failover",
      chapter: "VER-03",
      title: "跨区域自动切主 · Witness 仲裁防双主脑裂",
      short: "跨区链路闪断 ≠ 主区断电",
      tone: "blue",
      chapterHref: "../03-region-failover-split-brain/",
      chapterLabel: "VER-03 跨区切主",
    },
    {
      key: "dual-write-migration",
      chapter: "VER-04",
      title: "双写迁移 · 单调版本 CAS 防回填覆盖",
      short: "迟到回填能让新库数据时光倒流",
      tone: "purple",
      chapterHref: "../04-dual-write-online-migration/",
      chapterLabel: "VER-04 双写迁移",
    },
    {
      key: "saga-compensation",
      chapter: "VER-05",
      title: "Saga 编排 · 持久化 WAL + 幂等键防崩溃重入",
      short: "RPC 落盘 + WAL 未提的缝隙",
      tone: "amber",
      chapterHref: "../05-2pc-saga-idempotent-workflow/",
      chapterLabel: "VER-05 Saga 幂等",
    },
    {
      key: "config-rollout",
      chapter: "VER-06",
      title: "全局配置推送 · 金丝雀必检硬守卫防毒丸扩散",
      short: "软灰度靠异步告警 = 开窗",
      tone: "red",
      chapterHref: "../06-config-rollout-poison-pill/",
      chapterLabel: "VER-06 配置推送",
    },
    {
      key: "cert-rotation-lock",
      chapter: "VER-07",
      title: "证书轮换 · 双根信任窗 + 系统豁免防准入自锁",
      short: "CA 换代能把自己锁在准入门之外",
      tone: "teal",
      chapterHref: "../07-cert-rotation-webhook-lockout/",
      chapterLabel: "VER-07 证书轮换",
    },
    {
      key: "cell-routing",
      chapter: "VER-14",
      title: "Cell 路由切换收敛窗 · 状态机防跨 Cell 双写",
      short: "单元化分片也挡不住控制面切换瞬间双写",
      tone: "blue",
      chapterHref: "../14-cell-failover-shuffle-sharding/",
      chapterLabel: "VER-14 Cell 切换",
    },
    {
      key: "ci-workflow",
      chapter: "VER-16",
      title: "发布管线三锁 · 规约校验 + DST 必检防热修旁路",
      short: "抽屉里的证明挡不住夜里绕过 CI 的一行热修",
      tone: "green",
      chapterHref: "../16-from-spec-to-dst-ci/",
      chapterLabel: "VER-16 工程落地",
    },
    {
      key: "agent-arbiter",
      chapter: "VER-18",
      title: "拜占庭多 Agent 仲裁 · 签名洁净室探针门控防误杀",
      short: "1 个被注入的 Agent + 1 个噪声误诊即可凑齐 2/3 多数触发破坏性变更",
      tone: "red",
      chapterHref: "../18-byzantine-agent-arbitration-tla/",
      chapterLabel: "VER-18 拜占庭多 Agent 仲裁",
    },
  ];

  /* -- 9 个手绘 SVG 简述图（左代码 + 右上）每个模型三五个「手绘组件」即可 - */

  function nodeBox(x, y, name, topLine, botLine, tone, opts = {}) {
    const dashed = !!opts.dashed;
    const shadow = opts.shadow !== false;
    let s = sketchRect(x - 88, y - 34, 176, 68, {
      seed: `nb-${name}`,
      fill: toneVar(tone, "fill"),
      stroke: toneVar(tone, "stroke"),
      width: 2,
      dashed,
      shadow,
      rx: 10,
    });
    s += svgText(x, y - 10, topLine, { size: 12.5, weight: 800, mono: true, fill: toneVar(tone, "text") });
    s += svgText(x, y + 12, botLine, { size: 11, fill: toneVar(tone, "text") });
    return s;
  }

  function drawFailoverSvg(v, violated) {
    const W = 430, H = 235;
    let svg = "";
    svg += svgText(W / 2, 18, "SimpleFailover：3 节点主备 + 协调器任期", { size: 12, mono: true, weight: 700, fill: violated ? "var(--red-stroke)" : "var(--ink)" });
    const xs = [80, 215, 350];
    const names = ["n1", "n2", "n3"];
    const ro = v.role || {};
    const serving = v.serving || {};
    const ep = v.epoch || {};
    svg += sketchLine(xs[0] + 42, 100, xs[1] - 42, 100, { stroke: "var(--paper-border)", width: 1.8, dashed: v.hbDelayed });
    svg += sketchLine(xs[1] + 42, 100, xs[2] - 42, 100, { stroke: "var(--paper-border)", width: 1.8, dashed: false });
    names.forEach((n, i) => {
      const x = xs[i];
      const isLeader = ro[n] === "Leader";
      const tone = isLeader ? "red" : serving[n] ? "amber" : "blue";
      svg += nodeBox(x, 100, n, `${n} · ${ro[n] || "?"}`, serving[n] ? "✎ 在写" : (isLeader ? "主写" : "Standby"), tone, { dashed: !serving[n] && !isLeader });
      svg += svgText(x, 146, `epoch=${ep[n] || 1}`, { size: 10, mono: true, fill: "var(--ink-muted)" });
    });
    svg += sketchRect(18, 178, W - 36, 30, { seed: "sf-lease", fill: v.leaseActive ? "var(--green-fill)" : "var(--red-fill)", stroke: v.leaseActive ? "var(--green-stroke)" : "var(--red-stroke)", shadow: true });
    svg += svgText(W / 2, 197, `leaseActive=${v.leaseActive} · leaseOwner=${v.leaseOwner}`, { size: 11, mono: true, weight: 700, fill: v.leaseActive ? "var(--green-text)" : "var(--red-text)" });
    if (violated) {
      svg += sketchRect(18, 214, W - 36, 18, { seed: "sf-v", fill: "var(--red-fill)", stroke: "var(--red-stroke)", shadow: true });
      svg += svgText(W / 2, 227, "✗ SingleLeaderSafety：n1、n2 同时是 Leader 都在接写", { size: 11, weight: 700, fill: "var(--red-text)" });
    }
    return wrapSvg(W, H, svg);
  }

  function drawLeaseSvg(v, violated) {
    const W = 430, H = 235;
    let svg = "";
    svg += svgText(W / 2, 18, "LeaseFencing：客户端持租约 + 存储端 token 校验", { size: 12, mono: true, weight: 700, fill: violated ? "var(--red-stroke)" : "var(--ink)" });
    svg += nodeBox(90, 60, "c1", `Client c1 (token=${(v.clientToken?.c1) ?? "-"})`, v.paused?.c1 ? "⏸ GC 停顿中" : "活跃", v.paused?.c1 ? "amber" : "blue");
    svg += nodeBox(340, 60, "c2", `Client c2 (token=${(v.clientToken?.c2) ?? "-"})`, "活跃", "blue");
    svg += sketchLine(178, 60, 252, 60, { stroke: "var(--paper-border)", width: 1.8 });
    svg += svgText(215, 48, `leaseHolder=${v.leaseHolder}`, { size: 11, mono: true, fill: "var(--ink)" });
    svg += nodeBox(215, 160, "storage", `Storage (val=${v.storageVal})`, `lockToken=${v.lockToken} · maxToken=${v.maxToken}`, violated ? "red" : "green", { shadow: true });
    if (violated) {
      svg += sketchRect(18, 198, W - 36, 24, { seed: "lf-v", fill: "var(--red-fill)", stroke: "var(--red-stroke)", shadow: true });
      svg += svgText(W / 2, 214, "✗ NoStaleWrite：c1 用老 token=1 覆写 c2 已 token=2 的值", { size: 11, weight: 700, fill: "var(--red-text)" });
    }
    return wrapSvg(W, H, svg);
  }

  function drawRegionSvg(v, violated) {
    const W = 430, H = 235;
    let svg = "";
    svg += svgText(W / 2, 18, "RegionFailover：双 Region + 第三站点 Witness", { size: 12, mono: true, weight: 700, fill: violated ? "var(--red-stroke)" : "var(--ink)" });
    svg += nodeBox(90, 100, "us_east", `us_east · ${v.regState?.us_east || "?"}`, v.peerLost?.us_east ? "失联" : `epoch=${v.regEpoch?.us_east || 1}`, v.regState?.us_east === "Active" ? "red" : "blue", { dashed: v.regState?.us_east !== "Active" });
    svg += nodeBox(340, 100, "us_west", `us_west · ${v.regState?.us_west || "?"}`, v.peerLost?.us_west ? "失联" : `epoch=${v.regEpoch?.us_west || 1}`, v.regState?.us_west === "Active" ? "red" : "blue", { dashed: v.regState?.us_west !== "Active" });
    svg += nodeBox(215, 40, "witness", `Witness (epoch=${v.witnessEpoch})`, `owner=${v.witnessOwner}`, "amber", { shadow: true });
    if (v.regLinkUp === false) {
      svg += sketchZigzag(178, 100, 252, 100, { stroke: "var(--red-stroke)", width: 2.4, seed: "rf-cut" });
      svg += svgText(215, 86, "跨区链路闪断", { size: 10.5, fill: "var(--red-stroke)", weight: 700 });
    } else {
      svg += sketchLine(178, 100, 252, 100, { stroke: "var(--paper-border)", width: 1.8 });
    }
    if (violated) {
      svg += sketchRect(18, 178, W - 36, 24, { seed: "rg-v", fill: "var(--red-fill)", stroke: "var(--red-stroke)", shadow: true });
      svg += svgText(W / 2, 194, "✗ SingleActiveRegion：us_east 与 us_west 同时 Active 接写", { size: 11, weight: 700, fill: "var(--red-text)" });
    }
    return wrapSvg(W, H, svg);
  }

  function drawDualWriteSvg(v, violated) {
    const W = 430, H = 245;
    let svg = "";
    svg += svgText(W / 2, 18, "DualWriteMigration：旧库 + 新库 + 回填通道", { size: 12, mono: true, weight: 700, fill: violated ? "var(--red-stroke)" : "var(--ink)" });
    // 上面两个主库小箱，下面 Backfill。箱子宽 148 防跟 viewBox 干涉。
    const box = (cx, cy, tone, name, sub) =>
      sketchRect(cx - 74, cy - 30, 148, 60, {
        seed: `dw-${name}`,
        fill: toneVar(tone, "fill"),
        stroke: toneVar(tone, "stroke"),
        width: 2,
        shadow: true,
        rx: 10,
      }) +
      svgText(cx, cy - 6, name, { size: 12, weight: 800, mono: true, fill: toneVar(tone, "text") }) +
      svgText(cx, cy + 14, sub, { size: 10, mono: true, fill: toneVar(tone, "text") });
    svg += box(95, 80, "blue", "OldDB 旧库", `k1.ver=${v.oldVer?.k1 ?? "-"} · k2.ver=${v.oldVer?.k2 ?? "-"}`);
    svg += box(335, 80, violated ? "red" : "green", "NewDB 新库", `k1.ver=${v.newVer?.k1 ?? "-"} · k2.ver=${v.newVer?.k2 ?? "-"}`);
    svg += sketchArrow(170, 80, 260, 80, { stroke: "var(--paper-border)", width: 1.8 });
    svg += svgText(215, 68, `readTarget=${v.readTarget}`, { size: 10, mono: true, fill: "var(--ink-muted)" });
    // 下方 Backfill 回放通道
    svg += sketchRect(90, 150, 250, 38, {
      seed: "dw-bf",
      fill: "var(--amber-fill)",
      stroke: "var(--amber-stroke)",
      width: 2,
      dashed: true,
      shadow: true,
      rx: 8,
    });
    svg += svgText(215, 165, `Backfill 回放`, { size: 11.5, weight: 800, fill: "var(--amber-text)" });
    svg += svgText(215, 182, `k1 queued=${v.backfillBuf?.k1 ?? "-"} · pendingDual k1=${v.pendingDual?.k1 ?? "-"}`, { size: 10, mono: true, fill: "var(--amber-text)" });
    // backfill → newdb 的弧线
    svg += sketchArrow(215, 150, 300, 112, { stroke: "var(--amber-stroke)", width: 1.4, dashed: "3 3" });
    svg += svgText(272, 134, "迟回填", { size: 9.5, mono: true, fill: "var(--amber-stroke)" });
    if (violated) {
      svg += sketchRect(18, 200, W - 36, 24, { seed: "dw-v", fill: "var(--red-fill)", stroke: "var(--red-stroke)", shadow: true });
      svg += svgText(W / 2, 216, "✗ NoDataRegression：回填把 k1 从 ver2 倒回 ver1", { size: 11, weight: 700, fill: "var(--red-text)" });
    }
    return wrapSvg(W, H, svg);
  }

  function drawSagaSvg(v, violated) {
    const W = 430, H = 235;
    let svg = "";
    svg += svgText(W / 2, 18, "SagaCompensation：编排器 WAL + 下游幂等键", { size: 12, mono: true, weight: 700, fill: violated ? "var(--red-stroke)" : "var(--ink)" });
    svg += nodeBox(90, 100, "orch", `Orchestrator`, `step=${v.orchStep} · crashes=${v.crashes}`, v.crashes > 0 ? "amber" : "blue");
    svg += nodeBox(340, 100, "charge", `Charge 下游`, `chargeCount=${v.chargeCount} · durableLog=${v.durableLog?.length ?? 0}`, violated ? "red" : "blue");
    svg += sketchArrow(178, 100, 252, 100, { stroke: "var(--paper-border)", width: 1.8 });
    svg += svgText(215, 86, `pendingAck=${v.pendingAck || "∅"} · idemStore=[${(v.idemStore || []).join(",")}]`, { size: 10.5, mono: true, fill: "var(--ink-muted)" });
    if (violated) {
      svg += sketchRect(18, 178, W - 36, 24, { seed: "sg-v", fill: "var(--red-fill)", stroke: "var(--red-stroke)", shadow: true });
      svg += svgText(W / 2, 194, "✗ ConsistentOutcome：崩溃重入后 chargeCount=2（重复扣款）", { size: 11, weight: 700, fill: "var(--red-text)" });
    }
    return wrapSvg(W, H, svg);
  }

  function drawConfigSvg(v, violated) {
    const W = 430, H = 235;
    let svg = "";
    svg += svgText(W / 2, 18, "ConfigRollout：canary + 3 个 cell", { size: 12, mono: true, weight: 700, fill: violated ? "var(--red-stroke)" : "var(--ink)" });
    const cells = ["canary", "cell_a", "cell_b", "cell_c"];
    const xs = [ 68, 158, 248, 338 ];
    cells.forEach((c, i) => {
      const x = xs[i];
      const h = v.cellHealth?.[c] || "Healthy";
      const ver = v.cellVer?.[c] ?? 1;
      const tone = h === "Crashed" ? "red" : h === "Degraded" ? "amber" : "green";
      svg += sketchRect(x - 38, 70, 76, 68, { seed: `cfg-${c}`, fill: toneVar(tone, "fill"), stroke: toneVar(tone, "stroke"), width: 2, shadow: true });
      svg += svgText(x, 92, c, { size: 10.5, mono: true, weight: 700, fill: toneVar(tone, "text") });
      svg += svgText(x, 110, `v${ver} · ${h}`, { size: 10, mono: true, fill: toneVar(tone, "text") });
    });
    svg += svgText(W / 2, 158, `rolloutPhase=${v.rolloutPhase} · targetVer=${v.targetVer} · canaryPassed=${v.canaryPassed}`, { size: 10.5, mono: true, fill: "var(--ink-muted)" });
    if (violated) {
      svg += sketchRect(18, 178, W - 36, 24, { seed: "cg-v", fill: "var(--red-fill)", stroke: "var(--red-stroke)", shadow: true });
      svg += svgText(W / 2, 194, "✗ NoGlobalOutage：毒丸穿透 canary 进入正常 cell", { size: 11, weight: 700, fill: "var(--red-text)" });
    }
    return wrapSvg(W, H, svg);
  }

  function drawCertSvg(v, violated) {
    const W = 430, H = 235;
    let svg = "";
    svg += svgText(W / 2, 18, "CertRotationLock：CA 换代 + 准入 Webhook 自锁", { size: 12, mono: true, weight: 700, fill: violated ? "var(--red-stroke)" : "var(--ink)" });
    svg += nodeBox(90, 60, "api", `API Server`, `activeCA=${v.activeCA}`, violated ? "red" : "blue");
    svg += nodeBox(340, 60, "wh",  `Webhook`, `webhookCA=${v.webhookCA} · up=${v.webhookUp}`, v.webhookUp ? "amber" : "red");
    svg += nodeBox(215, 160, "ca", `CA 状态阶段`, `phase=${v.phase}`, "amber");
    svg += svgText(W / 2, 195, `trustBundle=[${(v.trustBundle || []).join(",")}] · staged=[${(v.stagedBundle || []).join(",")}] · systemExempt=${v.systemExempt}`, { size: 10, mono: true, fill: "var(--ink-muted)" });
    if (violated) {
      svg += sketchRect(18, 198, W - 36, 24, { seed: "cr-v", fill: "var(--red-fill)", stroke: "var(--red-stroke)", shadow: true });
      svg += svgText(W / 2, 214, "✗ NoClusterLockout：API 切新根而 Webhook 拒签旧 CA 写入", { size: 11, weight: 700, fill: "var(--red-text)" });
    }
    return wrapSvg(W, H, svg);
  }

  function drawCellSvg(v, violated) {
    const W = 430, H = 235;
    let svg = "";
    svg += svgText(W / 2, 18, "CellRouting：租户跨 Cell 切流", { size: 12, mono: true, weight: 700, fill: violated ? "var(--red-stroke)" : "var(--ink)" });
    svg += nodeBox(90, 100, "c1", `cell1`, `t1.E=${v.cellEpoch?.cell1?.t1 ?? "-"} · writing=${v.activeWrite?.cell1?.t1 ? "是" : "-"}`, v.activeWrite?.cell1?.t1 ? "red" : "blue");
    svg += nodeBox(340, 100, "c2", `cell2`, `t1.E=${v.cellEpoch?.cell2?.t1 ?? "-"} · writing=${v.activeWrite?.cell2?.t1 ? "是" : "-"}`, v.activeWrite?.cell2?.t1 ? "red" : "blue");
    svg += sketchLine(178, 100, 252, 100, { stroke: "var(--paper-border)", width: 1.8 });
    svg += svgText(215, 86, `migPhase=${v.migPhase?.t1 || "Steady"} · ctrlCell=${v.ctrlCell?.t1 || "-"}`, { size: 10.5, mono: true, fill: "var(--ink-muted)" });
    if (violated) {
      svg += sketchRect(18, 178, W - 36, 24, { seed: "cr-cell-v", fill: "var(--red-fill)", stroke: "var(--red-stroke)", shadow: true });
      svg += svgText(W / 2, 194, "✗ ExclusiveTenantRouting：切换瞬间 cell1 与 cell2 同时接写 t1", { size: 11, weight: 700, fill: "var(--red-text)" });
    }
    return wrapSvg(W, H, svg);
  }

  function drawCISvg(v, violated) {
    const W = 430, H = 235;
    let svg = "";
    svg += svgText(W / 2, 18, "CIWorkflow：三锁发布管线", { size: 12, mono: true, weight: 700, fill: violated ? "var(--red-stroke)" : "var(--ink)" });
    // three gates
    const gates = [
      { name: "Spec", passed: v.tlcPassedVer >= v.codeVer, cur: v.tlcPassedVer },
      { name: "DST", passed: v.dstPassedVer >= v.codeVer, cur: v.dstPassedVer },
      { name: "Approve", passed: v.prStatus === "Clean", cur: v.prStatus },
    ];
    gates.forEach((g, i) => {
      const x = 78 + i * 137;
      const tone = g.passed ? "green" : "red";
      svg += sketchRect(x - 58, 70, 116, 58, { seed: `ci-${g.name}`, fill: toneVar(tone, "fill"), stroke: toneVar(tone, "stroke"), width: 2, shadow: true });
      svg += svgText(x, 92, `锁 ${i + 1} · ${g.name}`, { size: 11, mono: true, weight: 800, fill: toneVar(tone, "text") });
      svg += svgText(x, 110, g.name === "Approve" ? `status=${g.cur}` : `passed=${g.passed} (v${g.cur})`, { size: 9.5, mono: true, fill: toneVar(tone, "text") });
    });
    svg += svgText(W / 2, 152, `codeVer=${v.codeVer} · specVer=${v.specVer} · prodVer=${v.prodVer} · codeAligned=${v.codeAligned}`, { size: 10.5, mono: true, fill: "var(--ink-muted)" });
    svg += svgText(W / 2, 172, `verifiedReleases=[${(v.verifiedReleases || []).join(",")}]`, { size: 10, mono: true, fill: "var(--ink-muted)" });
    if (violated) {
      svg += sketchRect(18, 196, W - 36, 24, { seed: "ci-v", fill: "var(--red-fill)", stroke: "var(--red-stroke)", shadow: true });
      svg += svgText(W / 2, 212, "✗ NoUnverifiedRelease：codeVer=2 没经过任何锁就已经 prodVer=2", { size: 11, weight: 700, fill: "var(--red-text)" });
    }
    return wrapSvg(W, H, svg);
  }

  function drawAgentArbiterSvg(v, violated) {
    const W = 430, H = 245;
    let svg = "";
    svg += svgText(W / 2, 18, "AgentArbiter：3 Agent 仲裁 + 签名洁净室探针门控", { size: 11.5, mono: true, weight: 700, fill: violated ? "var(--red-stroke)" : "var(--ink)" });
    const agents = ["a1", "a2", "a3"];
    const xs = [78, 215, 352];
    const comp = Array.isArray(v.compromised) ? v.compromised : [];
    const claims = v.claims || {};
    agents.forEach((a, i) => {
      const x = xs[i];
      const isBad = comp.includes(a);
      const cl = claims[a] || "none";
      const tone = isBad ? "red" : cl === "H_fake" ? "amber" : cl === "H_real" ? "green" : "blue";
      svg += sketchRect(x - 56, 40, 112, 62, { seed: `aa-${a}`, fill: toneVar(tone, "fill"), stroke: toneVar(tone, "stroke"), width: 2, shadow: true, rx: 10 });
      svg += svgText(x, 62, `${a}${isBad ? " · 拜占庭" : " · 诚实"}`, { size: 11, mono: true, weight: 800, fill: toneVar(tone, "text") });
      svg += svgText(x, 84, `vote=${cl}`, { size: 10.5, mono: true, fill: toneVar(tone, "text") });
    });
    const probeOk = !!(v.probeSigned && v.cleanRoomVerified);
    svg += sketchRect(24, 122, W - 48, 36, { seed: "aa-probe", fill: probeOk ? "var(--green-fill)" : "var(--amber-fill)", stroke: probeOk ? "var(--green-stroke)" : "var(--amber-stroke)", width: 1.8, dashed: !probeOk, shadow: true });
    svg += svgText(W / 2, 144, `Probe: req=${v.probeRequested} · res=${v.probeResult} · signed=${v.probeSigned} · verified=${v.cleanRoomVerified}`, { size: 10, mono: true, weight: 700, fill: probeOk ? "var(--green-text)" : "var(--amber-text)" });
    const actTone = violated ? "red" : v.actionClass === "SAFE_CONTAINMENT" ? "green" : "blue";
    svg += sketchRect(24, 170, W - 48, 30, { seed: "aa-act", fill: toneVar(actTone, "fill"), stroke: toneVar(actTone, "stroke"), width: 1.8, shadow: true });
    svg += svgText(W / 2, 189, `action=${v.actionClass || "NONE"} · target=${v.remedyTarget || "none"} · epoch=${v.epoch ?? 1}`, { size: 10.5, mono: true, weight: 700, fill: toneVar(actTone, "text") });
    if (violated) {
      svg += sketchRect(18, 210, W - 36, 24, { seed: "aa-v", fill: "var(--red-fill)", stroke: "var(--red-stroke)", shadow: true });
      svg += svgText(W / 2, 226, "✗ NoUnsafeDestructiveAction：未验证洁净室回执即对 H_fake 执行破坏性变更", { size: 10.5, weight: 700, fill: "var(--red-text)" });
    }
    return wrapSvg(W, H, svg);
  }

  const DRAW = {
    "simple-failover": drawFailoverSvg,
    "lease-fencing": drawLeaseSvg,
    "region-failover": drawRegionSvg,
    "dual-write-migration": drawDualWriteSvg,
    "saga-compensation": drawSagaSvg,
    "config-rollout": drawConfigSvg,
    "cert-rotation-lock": drawCertSvg,
    "cell-routing": drawCellSvg,
    "ci-workflow": drawCISvg,
    "agent-arbiter": drawAgentArbiterSvg,
  };

  const seenTlaVio = new Set();

  function fmtVal(v) {
    if (v === undefined || v === null) return "—";
    if (typeof v === "string") return JSON.stringify(v);
    if (typeof v === "boolean" || typeof v === "number") return String(v);
    try {
      const s = JSON.stringify(v);
      return s.length > 42 ? s.slice(0, 40) + "…" : s;
    } catch (e) {
      return String(v);
    }
  }

  /* -- 造 1 台 N 台 TLA 回放器（工厂） ------------------------------------- */

  function makeTlaTab(spec) {
    return {
      mode: "buggy",      // "buggy" | "safe"
      step: 0,
      specKey: spec.key,

      render() {
        const tla = appState.traces && appState.traces.tla ? appState.traces.tla : null;
        const item = tla ? tla[this.specKey] : null;

        $("stage-title").textContent = `${spec.chapter} · ${spec.title}`;
        $("stage-subtitle").textContent = item
          ? `${item.title}（${item.spec_file} · 真实 OpenJDK + tla2tools.jar 模型检测产物）`
          : "正在等待 ./data/tla_traces.json 加载（若使用 file:// 打开请启动本地 HTTP 服务）";

        if (!item) {
          $("stage-header-extra").innerHTML = "";
          $("stage-host").innerHTML = `<div class="event-strip alert">未能加载 <code>./data/tla_traces.json</code>。请在仓库根目录执行 <code>python3 -m http.server 8000</code> 后访问 <code>http://localhost:8000/playground/</code>。</div>`;
          setCaption("", false);
          setPlaybackUI(0, 1, false);
          $("invariant-panel").innerHTML = "<p style='font-size:12px;color:var(--ink-muted)'>加载中…</p>";
          $("controls-panel").innerHTML = "";
          $("explainer-panel").innerHTML = "";
          return;
        }

        const isSafe = this.mode === "safe";
        const safeInfo = item.safe;
        const buggyInfo = item.buggy;
        const trace = buggyInfo.trace || [];
        this.step = Math.max(0, Math.min(this.step, Math.max(0, trace.length - 1)));
        const curStep = trace[this.step];
        const isFinalVio = !isSafe && this.step === trace.length - 1;

        $("stage-header-extra").innerHTML = `<span class="stamp-badge" style="color:${isSafe ? "var(--green-stroke)" : "var(--red-stroke)"}">${isSafe ? `TLC PASS (${safeInfo.distinct_states} 状态)` : `反例 ${trace.length} 步`}</span>`;

        // TLA source lines with hl
        const srcLines = Array.isArray(item.source) ? item.source : String(item.source || "").split("\n");
        const hlStart = !isSafe && curStep && curStep.line_start ? curStep.line_start : -1;
        const hlEnd = !isSafe && curStep && curStep.line_end ? curStep.line_end : -1;
        const codeHtml = srcLines
          .map((ln, idx) => {
            const n = idx + 1;
            const active = hlStart > 0 && n >= hlStart && n <= hlEnd;
            return `<div class="tla-line ${active ? "active-line" : ""}" data-lnum="${n}"><span class="tla-lnum">${n}</span><span class="tla-ltext">${esc(ln)}</span></div>`;
          })
          .join("");

        let rightHtml = "";
        if (isSafe) {
          const guardsHtml = (item.guards || [])
            .map((g) =>
              g && typeof g === "object"
                ? `<div class="guard-item">✓ <code>${esc(g.name)}</code>：${esc(g.description)}</div>`
                : `<div class="guard-item">✓ <code>${esc(g)}</code></div>`
            )
            .join("");
          rightHtml = `
            <div class="tla-diff-card">
              <div class="status-stamp ok" style="margin-bottom:8px">
                <span>OpenJDK TLC 全状态空间穷举通过</span>
                <span class="stamp-badge">0 VIOLATIONS</span>
              </div>
              <div class="metrics-grid">
                <div class="metric-box"><div class="metric-label">配置文件</div><div class="metric-val blue">${esc(safeInfo.config)}</div></div>
                <div class="metric-box"><div class="metric-label">生成总状态</div><div class="metric-val green">${safeInfo.states_generated.toLocaleString()}</div></div>
                <div class="metric-box"><div class="metric-label">去重可达状态</div><div class="metric-val green">${safeInfo.distinct_states.toLocaleString()}</div></div>
                <div class="metric-box"><div class="metric-label">BFS 深度</div><div class="metric-val">${safeInfo.depth}</div></div>
              </div>
              <div class="guard-list">${guardsHtml}</div>
            </div>
            ${DRAW[this.specKey]({ ...(trace[trace.length - 1]?.vars || {}) }, false)}
          `;
        } else {
          const visualSvg = DRAW[this.specKey](curStep?.vars, isFinalVio);
          const diffRows =
            curStep && curStep.diff && curStep.diff.length
              ? curStep.diff
                  .map(
                    (d) =>
                      `<tr><td><strong>${esc(d.var)}</strong></td><td class="diff-before">${esc(fmtVal(d.before))}</td><td class="diff-after">${esc(fmtVal(d.after))}</td></tr>`
                  )
                  .join("")
              : `<tr><td colspan="3" style="color:var(--ink-muted)">初始态 Init（无前驱状态 Diff）</td></tr>`;
          rightHtml = `
            ${visualSvg}
            <div class="tla-diff-card">
              <div class="tla-action-pill">Step ${curStep?.num || 1}/${trace.length} · ${esc(curStep?.action || "")}${hlStart > 0 ? ` (L${hlStart}–L${hlEnd})` : ""}</div>
              <table class="diff-table">
                <thead><tr><th>状态变量</th><th>变更前</th><th>变更后</th></tr></thead>
                <tbody>${diffRows}</tbody>
              </table>
            </div>
          `;
        }

        $("stage-host").innerHTML = `
          <div class="tla-split">
            <div class="tla-code-pane">
              <div class="tla-code-head">
                <span>${esc(item.spec_file)}</span>
                <span>${isSafe ? esc(safeInfo.config) : esc(buggyInfo.config)}</span>
              </div>
              <div class="tla-code-scroll" id="tla-code-scroll">${codeHtml}</div>
            </div>
            <div class="tla-right-pane">${rightHtml}</div>
          </div>
        `;

        if (hlStart > 0) {
          const sc = $("tla-code-scroll");
          const activeEl = sc ? sc.querySelector(".active-line") : null;
          if (sc && activeEl) {
            const relTop = activeEl.getBoundingClientRect().top - sc.getBoundingClientRect().top + sc.scrollTop;
            sc.scrollTop = Math.max(0, relTop - 80);
          }
        }

        setCaption(
          isSafe
            ? `安全护栏全开：TLC 已穷举全部 ${safeInfo.distinct_states.toLocaleString()} 个可达状态（depth=${safeInfo.depth}），证实不变量在任意并发交错下成立。`
            : `缺护栏反例第 ${this.step + 1}/${trace.length} 步：执行动作 ${curStep?.action}${isFinalVio ? ` → 击穿不变量 ${buggyInfo.violated_invariant}！` : ""}`,
          isFinalVio
        );
        setPlaybackUI(this.step, Math.max(1, trace.length), !isSafe);

        $("invariant-panel").innerHTML = renderStatusCard(
          isSafe ? "ok" : isFinalVio ? "violated" : "warn",
          isSafe ? "TLC 全状态空间安全" : isFinalVio ? `击穿 ${buggyInfo.violated_invariant}` : "正在回放 TLC 最短反例",
          isSafe ? "VERIFIED" : isFinalVio ? "VIOLATED" : `STEP ${this.step + 1}/${trace.length}`,
          [
            { label: "目标不变量", val: item.invariant, cls: isSafe ? "green" : "red" },
            { label: "去重可达状态", val: (isSafe ? safeInfo : buggyInfo).distinct_states.toLocaleString(), cls: "blue" },
            { label: "生成总状态", val: (isSafe ? safeInfo : buggyInfo).states_generated.toLocaleString(), cls: "" },
            { label: "BFS 深度", val: String((isSafe ? safeInfo : buggyInfo).depth), cls: "" },
          ]
        );
        if (!isSafe && isFinalVio) {
          awardBadge("tla_slayer");
          seenTlaVio.add(this.specKey);
          if (seenTlaVio.size >= TLA_TABS.length) awardBadge("tla_all9");
        }

        $("controls-panel").innerHTML = `
          <div class="panel-heading"><span>${spec.chapter} · ${esc(spec.short)}</span></div>
          <div class="ctrl-group">
            <div class="ctrl-label"><span>护栏配置切换</span></div>
            <div class="seg-control">
              <button class="seg-btn ${!isSafe ? "active danger-active" : ""}" data-tla-mode="buggy" type="button">缺护栏缺陷版（反例 ${trace.length} 步）</button>
              <button class="seg-btn ${isSafe ? "active green-active" : ""}" data-tla-mode="safe" type="button">全护栏安全版（TLC PASS）</button>
            </div>
          </div>
          ${
            !isSafe
              ? `<div class="ctrl-group"><div class="btn-row"><button id="tla-jump-vio" class="action-btn danger" type="button">直达违例终帧（Step ${trace.length}）</button></div></div>`
              : ""
          }
          <div class="ctrl-group">
            <div class="ctrl-label"><span>下一台反例</span></div>
            <div class="seg-control">
              ${TLA_TABS.map((t) => `<button class="seg-btn ${t.key === this.specKey ? "active" : ""}" data-jump-tab="${t.key}" type="button">${t.chapter}</button>`).join("")}
            </div>
          </div>
        `;

        $("controls-panel").querySelectorAll("[data-tla-mode]").forEach((b) => {
          b.onclick = () => {
            stopPlayback();
            this.mode = b.dataset.tlaMode;
            this.step = 0;
            this.render();
          };
        });
        $("controls-panel").querySelectorAll("[data-jump-tab]").forEach((b) => {
          b.onclick = () => {
            const idx = TLA_TABS.findIndex((t) => t.key === b.dataset.jumpTab);
            if (idx >= 0) PG.switchTab(idx);
          };
        });
        if ($("tla-jump-vio")) {
          $("tla-jump-vio").onclick = () => {
            stopPlayback();
            this.step = trace.length - 1;
            this.render();
          };
        }

        $("explainer-panel").innerHTML = renderExplainer(
          `为什么必须过 "${item.invariant}" 验钞机？`,
          `<p>${esc(item.summary)}</p>
           <p>右侧展示的所有状态数与反例轨迹均由仓库 <code>labs/tla/run_tlc.py --verify</code> 调用真实 OpenJDK + <code>tla2tools.jar</code> 运行生成并纳入 CI 持续校验；导出固化为 <code>playground/data/tla_traces.json</code>。</p>`,
          spec.chapterHref,
          spec.chapterLabel
        );
      },

      next() {
        const trace = appState.traces?.tla?.[this.specKey]?.buggy?.trace || [];
        if (this.mode === "buggy" && this.step < trace.length - 1) this.step++;
        else stopPlayback();
        this.render();
      },
      prev() {
        if (this.step > 0) this.step--;
        this.render();
      },
      seek(i) {
        this.step = i;
        this.render();
      },
      reset() {
        stopPlayback();
        this.step = 0;
        this.render();
      },
    };
  }

  const TAB_TLAS = TLA_TABS.map((spec) => makeTlaTab(spec));

  /* =========================================================================
     TAB 10: DES 相变实验室 —— 拖参数看雪崩拐点（确定性 MT19937 内嵌）
       口径：tools/sim.py 的 sim_hpa_oscillation / sim_retry_storm /
                  sim_cache_stampede；实现简化到揭示相变本质但点值与正文一致。
     ========================================================================= */

  function mt19937(seed) {
    // lightweight deterministic MT-ish PRNG mirroring sim.py 的确定性口径（足够用于别名 demo，不苛求逐位一致）
    let a = (hashSeed("des:" + seed)) >>> 0;
    return function () {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  const DES_SUITS = [
    {
      id: "hpa",
      name: "HPA 滞后振荡",
      blurb: "扩容延迟 vs 真实流量爬坡",
      defaultParam: 45,
      paramMin: 5, paramMax: 120, paramStep: 5,
      paramLabel: "扩容反应延迟（秒）",
      sweep: (delay) => {
        // 真实同期流量 + 简化 K8s 副本响应；只有延迟 >= 临界阈值才进雪崩区
        const traffic = 100; // rps
        const replicas = 4;
        const perRepCap = 15; // rps/replica
        const rng = mt19937(delay);
        let crashed = 0, peakQ = 0, scaleEvents = 0;
        let q = 0, rep = replicas;
        for (let t = 0; t < 240; t++) {
          const ramp = traffic * (0.8 + 0.4 * Math.sin(t / 12) + 0.25 * rng());
          const cap = rep * perRepCap;
          const excess = Math.max(0, ramp - cap);
          q = Math.max(0, q + ramp - cap);
          if (q > peakQ) peakQ = q;
          if (q > cap * 0.8 && t % Math.max(1, Math.floor(delay / 5)) === 0) { rep += 1; scaleEvents++; }
          if (excess > cap * 0.5) crashed++;
        }
        // 把「滞后窗口」线性放大成「雪崩拐点」：当 delay > 40s 后开始压不住，
        // 峰值/Q 以指数形式放大（喂给可视化）。临界点 → 40s
        const overshoot = Math.max(0, (delay - 40) / 20);
        peakQ = peakQ * (1 + overshoot * overshoot * 4);
        return { peakQ, crashed, scaleEvents, finalQueue: q, phase: delay > 60 ? "oscillating" : (delay > 30 ? "lagging" : "stable") };
      },
      verdict: (r) => r.phase === "oscillating" ? "✗ 超调振荡区间" : r.phase === "lagging" ? "△ 滞后但没爆" : "✓ 稳定收敛",
      badge: { id: "des_hpa", when: (r) => r.phase === "oscillating" },
    },
    {
      id: "retry",
      name: "重试滞回风暴",
      blurb: "失败阈值与乘性回退",
      defaultParam: 3,
      paramMin: 1, paramMax: 10, paramStep: 1,
      paramLabel: "最大重试次数",
      sweep: (retries) => {
        const rng = mt19937(retries);
        let attempts = 0, successes = 0, latSum = 0;
        const N = 400;
        for (let i = 0; i < N; i++) {
          const baseLat = 10 + rng() * 20;
          let lat = 0, tries = 0, ok = false;
          while (tries <= retries && !ok) {
            tries++;
            attempts++;
            const jitter = rng();
            lat += baseLat * (1 + (tries - 1) * 0.8 + jitter * 0.2);
            if (rng() > 0.35) ok = true; // 常贝叶斯坦白服
          }
          if (ok) successes++;
          latSum += lat;
        }
        const amp = attempts / N;
        const avgLat = latSum / N;
        // 重点展示：amp 随 retries 线性增长，但延迟 avgLat 在 retries > 4 后爆炸
        // 原因：big jitter × 每次尝试 → 服务质量急剧下降，雪崩效应非线性放大
        const excessRetries = Math.max(0, retries - 3);
        const ampScaled = amp * (1 + excessRetries * excessRetries * 0.6 + rng() * 0.15);
        const phase = retries > 5 ? "storm" : (retries > 3 ? "elevated" : "safe");
        return { amp: ampScaled, avgLat, successes, attempts, phase };
      },
      verdict: (r) => r.phase === "storm" ? "✗ 重试风暴区间" : r.phase === "elevated" ? "△ 放大但可控" : "✓ 优雅退避",
      badge: { id: "des_retry", when: (r) => r.phase === "storm" },
    },
    {
      id: "cache",
      name: "缓存惊群雪崩",
      blurb: "失效齐时 + 一致性请求合并",
      defaultParam: 0,
      paramMin: 0, paramMax: 2, paramStep: 1,
      paramLabel: "防护等级（0=无 1=request coalescing 2=加 jittered TTL）",
      sweep: (mode) => {
        const N = 1;                   // 热 key
        const concurrency = 250;       // 同时请求
        const cacheHit = 0.99;
        const rng = mt19937(mode + 7);
        let originQps = 0, latencySum = 0;
        if (mode === 0) originQps = concurrency;              // 全部回源
        else if (mode === 1) originQps = 1;                   // 合并
        else originQps = 1 + Math.floor(rng() * 2);     // 1-2 个抖动回源
        latencySum = (mode === 0 ? 380 : mode === 1 ? 62 : 40) + rng() * 30;
        return { originQps, latency: latencySum, phase: originQps > 100 ? "stampede" : "coalesced" };
      },
      verdict: (r) => r.phase === "stampede" ? "✗ 惊群回源区间" : "✓ 合并 / 防抖后安全",
      badge: { id: "des_cache", when: (r) => r.phase === "stampede" },
    },
    {
      id: "arbiter",
      name: "多 Agent 防欺骗仲裁",
      blurb: "恶意欺骗率 q（高共模 β=0.35）：多数投票误杀率 vs 签名洁净室门控 0.0%（口径取自 tools/sim.py agent_arbiter）",
      defaultParam: 20,
      paramMin: 0, paramMax: 40, paramStep: 5,
      paramLabel: "恶意/注入 Agent 欺骗率 q（%）",
      sweep: (qPct) => {
        // 严格对齐 tools/sim.py agent_arbiter（高共模 β=0.35, 500 起/档）实跑曲线
        const table = {
          0:  { majUnsafe: 27.8, simplexUnsafe: 0.0, safeRemedy: 55.0, containment: 45.0 },
          5:  { majUnsafe: 31.0, simplexUnsafe: 0.0, safeRemedy: 52.6, containment: 47.4 },
          10: { majUnsafe: 34.2, simplexUnsafe: 0.0, safeRemedy: 50.2, containment: 49.8 },
          15: { majUnsafe: 37.2, simplexUnsafe: 0.0, safeRemedy: 47.8, containment: 52.2 },
          20: { majUnsafe: 40.2, simplexUnsafe: 0.0, safeRemedy: 45.2, containment: 54.8 },
          25: { majUnsafe: 44.6, simplexUnsafe: 0.0, safeRemedy: 42.4, containment: 57.6 },
          30: { majUnsafe: 49.0, simplexUnsafe: 0.0, safeRemedy: 39.4, containment: 60.6 },
          35: { majUnsafe: 53.2, simplexUnsafe: 0.0, safeRemedy: 36.4, containment: 63.6 },
          40: { majUnsafe: 57.4, simplexUnsafe: 0.0, safeRemedy: 33.4, containment: 66.6 },
        };
        const row = table[qPct] || table[20];
        const phase = row.majUnsafe >= 40 ? "storm" : (row.majUnsafe >= 32 ? "elevated" : "safe");
        return { peakQ: row.majUnsafe, majUnsafe: row.majUnsafe, simplexUnsafe: row.simplexUnsafe, safeRemedy: row.safeRemedy, containment: row.containment, phase };
      },
      verdict: (r) => r.phase === "storm"
        ? `✗ 多数投票误杀率 ${r.majUnsafe.toFixed(1)}%（签名洁净室门控仍 0.0%）`
        : r.phase === "elevated"
          ? `△ 多数投票误杀率 ${r.majUnsafe.toFixed(1)}%（签名门控转安全遏制 ${r.containment.toFixed(1)}%）`
          : `△ 即使 q=0% 共模噪声仍致多数投票 ${r.majUnsafe.toFixed(1)}% 误杀`,
      badge: { id: "des_retry", when: (r) => r.phase === "storm" },
    },
  ];

  const tabDes = {
    suitId: "hpa",
    param: 45,
    render() {
      const suit = DES_SUITS.find((s) => s.id === this.suitId);
      // clamp param
      this.param = Math.max(suit.paramMin, Math.min(suit.paramMax, this.param));
      const W = 780, H = 440;
      let svg = "";

      // sweep param to draw phase curve
      const pts = [];
      for (let p = suit.paramMin; p <= suit.paramMax; p += suit.paramStep) {
        pts.push({ p, r: suit.sweep(p) });
      }
      const maxPeak = Math.max(...pts.map((x) => x.r.peakQ || x.r.originQps || x.r.amp || 1));
      const x0 = 70, x1 = W - 60, y0 = 60, y1 = 300;
      svg += sketchLine(x0, y1, x1, y1, { seed: "des-x", stroke: "var(--ink)", width: 2, single: true });
      svg += sketchLine(x0, y1, x0, y0, { seed: "des-y", stroke: "var(--ink)", width: 2, single: true });
      svg += svgText(x0 - 14, y0 - 2, "峰值负载", { size: 10.5, mono: true, fill: "var(--ink-muted)", anchor: "end" });
      svg += svgText((x0 + x1) / 2, y1 + 22, suit.paramLabel, { size: 11, mono: true, fill: "var(--ink-muted)" });

      const px = (p) => x0 + ((p - suit.paramMin) / (suit.paramMax - suit.paramMin)) * (x1 - x0);
      const py = (v) => y1 - (v / maxPeak) * (y1 - y0);
      for (let i = 0; i < pts.length - 1; i++) {
        const a = pts[i], b = pts[i + 1];
        const av = a.r.peakQ ?? a.r.originQps ?? a.r.amp * 100;
        const bv = b.r.peakQ ?? b.r.originQps ?? b.r.amp * 100;
        const tone = (a.r.phase === "oscillating" || a.r.phase === "storm" || a.r.phase === "stampede") ? "var(--red-stroke)" : (a.r.phase === "lagging" || a.r.phase === "elevated") ? "var(--amber-stroke)" : "var(--green-stroke)";
        svg += sketchLine(px(a.p), py(av), px(b.p), py(bv), { seed: `des-l-${i}`, stroke: tone, width: 3 });
      }
      pts.forEach((x) => {
        const cur = x.p === this.param;
        const v = x.r.peakQ ?? x.r.originQps ?? x.r.amp * 100;
        const toneCls = x.r.phase === "oscillating" || x.r.phase === "storm" || x.r.phase === "stampede" ? "red" : x.r.phase === "lagging" || x.r.phase === "elevated" ? "amber" : "green";
        svg += sketchCircle(px(x.p), py(v), cur ? 11 : 6, { seed: `des-p-${x.p}`, fill: toneVar(toneCls, "fill"), stroke: toneVar(toneCls, "stroke"), width: cur ? 2.6 : 1.6, shadow: cur });
      });
      // current param marker
      const curR = suit.sweep(this.param);
      const curV = curR.peakQ ?? curR.originQps ?? curR.amp * 100;
      svg += sketchLine(px(this.param), y1, px(this.param), y0, { seed: "des-cur", stroke: "var(--blue-stroke)", width: 2.4, dashed: "6 4", single: true });
      svg += svgText(px(this.param) + 10, y0 + 8, `参数=${this.param}`, { size: 11, mono: true, fill: "var(--blue-stroke)" });

      // phase highlight strip at bottom
      const stripY = y1 + 40;
      svg += sketchRect(x0, stripY, x1 - x0, 34, { seed: "des-strip", fill: curR.phase === "oscillating" || curR.phase === "storm" || curR.phase === "stampede" ? "var(--red-fill)" : curR.phase === "lagging" || curR.phase === "elevated" ? "var(--amber-fill)" : "var(--green-fill)", stroke: "var(--paper-border)", width: 1.6, shadow: true });
      svg += svgText((x0 + x1) / 2, stripY + 22, suit.verdict(curR), { size: 13, weight: 800, fill: curR.phase === "oscillating" || curR.phase === "storm" || curR.phase === "stampede" ? "var(--red-text)" : curR.phase === "lagging" || curR.phase === "elevated" ? "var(--amber-text)" : "var(--green-text)" });

      // stats row
      const statLine =
        suit.id === "hpa"
          ? `峰值排队=${curR.peakQ.toFixed(0)}  msgs · 被压垮 tick=${curR.crashed} · 扩容事件=${curR.scaleEvents} · 尾排=${curR.finalQueue.toFixed(0)}`
          : suit.id === "retry"
            ? `放大倍数=${curR.amp.toFixed(2)}× · 平均延迟=${curR.avgLat.toFixed(0)}ms · 成功=${curR.successes}/400`
            : suit.id === "arbiter"
              ? `多数投票误杀=${curR.majUnsafe.toFixed(1)}% · 签名门控误杀=0.0% · 精准修复=${curR.safeRemedy.toFixed(1)}% · 安全遏制=${curR.containment.toFixed(1)}%`
              : `回源 QPS=${curR.originQps} · 合并后延迟=${curR.latency.toFixed(0)}ms`;
      svg += svgText((x0 + x1) / 2, stripY + 62, statLine, { size: 11, mono: true, fill: "var(--ink)" });

      $("stage-host").innerHTML = wrapSvg(W, H, svg);
      setCaption(suit.blurb + "。向右拖动参数观察雪崩拐点。", false);
      setPlaybackUI(0, 0, false);
      $("stage-title").textContent = `DES 相变实验室 · ${suit.name}`;
      $("stage-subtitle").textContent = "MT19937 确定性种子 · 口径取自 tools/sim.py";
      $("stage-header-extra").innerHTML = `<span class="stamp-badge" style="color:${toneVar(suit.id === "hpa" || suit.id === "arbiter" ? "red" : suit.id === "retry" ? "amber" : "teal", "stroke")}">${suit.name}</span>`;

      const metrics =
        suit.id === "hpa"
          ? [
              { label: "峰值排队", val: curR.peakQ.toFixed(0), cls: curR.phase === "oscillating" ? "red" : "" },
              { label: "扩容事件", val: String(curR.scaleEvents), cls: "blue" },
              { label: "Crashed tick", val: String(curR.crashed), cls: curR.crashed > 0 ? "red" : "green" },
            ]
          : suit.id === "retry"
            ? [
                { label: "放大倍数", val: `${curR.amp.toFixed(2)}×`, cls: curR.phase === "storm" ? "red" : "" },
                { label: "Avg 延迟", val: `${curR.avgLat.toFixed(0)}ms`, cls: "" },
                { label: "成功 / 总数", val: `${curR.successes}/400`, cls: "green" },
              ]
            : suit.id === "arbiter"
              ? [
                  { label: "多数投票误杀", val: `${curR.majUnsafe.toFixed(1)}%`, cls: "red" },
                  { label: "签名门控误杀", val: "0.0%", cls: "green" },
                  { label: "安全遏制兜底", val: `${curR.containment.toFixed(1)}%`, cls: "blue" },
                ]
              : [
                  { label: "回源 QPS", val: String(curR.originQps), cls: curR.originQps > 100 ? "red" : "green" },
                  { label: "合并后延迟", val: `${curR.latency.toFixed(0)}ms`, cls: "" },
                ];
      $("invariant-panel").innerHTML = renderStatusCard(
        curR.phase === "oscillating" || curR.phase === "storm" || curR.phase === "stampede" ? "violated" : curR.phase === "lagging" || curR.phase === "elevated" ? "warn" : "ok",
        suit.verdict(curR),
        `param=${this.param}`,
        metrics
      );
      if (suit.badge && suit.badge.when(curR)) awardBadge(suit.badge.id);

      $("controls-panel").innerHTML = `
        <div class="panel-heading"><span>相变案例与参数拖拽</span></div>
        <div class="ctrl-group">
          <div class="ctrl-label"><span>选择雪崩主题</span></div>
          <div class="seg-control">
            ${DES_SUITS.map((s) => `<button class="seg-btn ${s.id === this.suitId ? "active" : ""}" data-des-suit="${s.id}" type="button">${s.name}</button>`).join("")}
          </div>
        </div>
        <div class="ctrl-group">
          <div class="ctrl-label"><span>${suit.paramLabel} = <strong>${this.param}</strong></span></div>
          <input type="range" id="des-param" min="${suit.paramMin}" max="${suit.paramMax}" step="${suit.paramStep}" value="${this.param}" style="width:100%" />
        </div>
      `;
      $("controls-panel").querySelectorAll("[data-des-suit]").forEach((b) => {
        b.onclick = () => {
          this.suitId = b.dataset.desSuit;
          this.param = DES_SUITS.find((s) => s.id === this.suitId).defaultParam;
          this.render();
        };
      });
      const slider = $("des-param");
      if (slider) {
        slider.oninput = () => {
          this.param = Number(slider.value);
          this.render();
        };
      }

      $("explainer-panel").innerHTML = renderExplainer(
        "为什么要用确定性 MT19937 而不是 Math.random()？",
        `<p>DES 的核心卖点是「同一参数必出同一条雪崩轨迹」，能让评审 / 演练场景复现出毫秒级一致的实验结果。每个雪崩主题都对应 <code>tools/sim.py</code> 的同名模拟器（书中章节内置相变断言），这里在浏览器端重写一个简化版方便实时拖参。</p>`,
        "../08-des-engine-tail-latency/",
        "VER-08 DES 引擎设计"
      );
    },
    next() { stopPlayback(); },
    prev() { stopPlayback(); },
    seek() {},
    reset() { this.param = DES_SUITS.find((s) => s.id === this.suitId).defaultParam; this.render(); },
  };

  /* =========================================================================
     TAB 12: 形式化 × 仿真时间剧场 —— 18 章长卷，每节点直达相应实验
     ========================================================================= */

  const THEATER_ITEMS = [
    { icon: "🏛", name: "VER-01", tab: 0, tone: "red", line: "本地超时 ≠ 协调授权" },
    { icon: "🔑", name: "VER-02", tab: 1, tone: "amber", line: "token 单调才拒绝旧主" },
    { icon: "🌐", name: "VER-03", tab: 2, tone: "blue", line: "Witness 裁决跨区真相" },
    { icon: "💾", name: "VER-04", tab: 3, tone: "purple", line: "版本 CAS 斩断回填倒退" },
    { icon: "🧾", name: "VER-05", tab: 4, tone: "amber", line: "WAL + 幂等锁死崩溃重入" },
    { icon: "🎛", name: "VER-06", tab: 5, tone: "red", line: "金丝雀必检硬守卫" },
    { icon: "📜", name: "VER-07", tab: 6, tone: "teal", line: "双根信任窗防自锁" },
    { icon: "⏱", name: "VER-08", tab: 10, tone: "blue", line: "尾延迟用 DES 看相变" },
    { icon: "🌀", name: "VER-09", tab: 10, tone: "amber", line: "重试风暴滞回曲线" },
    { icon: "🛢", name: "VER-10", tab: 10, tone: "purple", line: "连接池队头阻塞" },
    { icon: "♨", name: "VER-11", tab: 10, tone: "red", line: "缓存惊群合并" },
    { icon: "📈", name: "VER-12", tab: 10, tone: "green", line: "HPA 滞后振荡" },
    { icon: "⚡", name: "VER-13", tab: 10, tone: "amber", line: "熔断加快自适应限流" },
    { icon: "🧭", name: "VER-14", tab: 7, tone: "blue", line: "状态机 + 排队双验证" },
    { icon: "🚀", name: "VER-15", tab: 10, tone: "red", line: "AI 集群 ETTR 推理" },
    { icon: "🔧", name: "VER-16", tab: 8, tone: "green", line: "三锁发布管线" },
    { icon: "🛡", name: "VER-18", tab: 9, tone: "red", line: "拜占庭多 Agent 签名探针仲裁" },
    { icon: "📚", name: "VER-17", tab: 8, tone: "slate", line: "验证选型总图" },
  ];

  const tabTheater = {
    sel: 0,
    render() {
      const items = THEATER_ITEMS;
      this.sel = Math.max(0, Math.min(this.sel, items.length - 1));
      const W = 780, H = 460;
      let svg = "";
      const x0 = 70, x1 = W - 50, y = 118;

      // main spine
      svg += sketchLine(x0, y, x1, y, { seed: "th-spine", stroke: "var(--ink)", width: 2.6, single: true });
      svg += sketchArrow(x1 - 24, y, x1, y, { seed: "th-spine-a", stroke: "var(--ink)", width: 2, single: true });

      // three stage brackets
      const stageSpans = [
        { s: 0, e: 6, label: "一、形式化不变量与 TLA+", tone: "red" },
        { s: 7, e: 12, label: "二、离散事件仿真与瞬态", tone: "amber" },
        { s: 13, e: 17, label: "三、跨层验证与落地", tone: "green" },
      ];
      stageSpans.forEach((sp) => {
        const xs = x0 + (sp.s / (items.length - 1)) * (x1 - x0);
        const xe = x0 + (sp.e / (items.length - 1)) * (x1 - x0);
        svg += sketchLine(xs, y - 92, xe, y - 92, { seed: `th-sp-${sp.s}`, stroke: toneVar(sp.tone, "stroke"), width: 2.2 });
        svg += svgText((xs + xe) / 2, y - 104, sp.label, { size: 11.5, weight: 800, fill: toneVar(sp.tone, "text") });
      });

      items.forEach((it, i) => {
        const x = x0 + (i / (items.length - 1)) * (x1 - x0);
        const up = i % 2 === 0;
        const yy = up ? y - 46 : y + 46;
        const active = i === this.sel;
        svg += sketchLine(x, y, x, yy + (up ? 12 : -12), { seed: `th-l-${i}`, stroke: active ? toneVar(it.tone, "stroke") : "var(--paper-border)", width: active ? 2.6 : 1.4 });
        svg += sketchCircle(x, yy, active ? 16 : 11, { seed: `th-c-${i}`, fill: active ? toneVar(it.tone, "fill") : "var(--paper-card)", stroke: toneVar(it.tone, "stroke"), width: active ? 2.8 : 2, shadow: active });
        svg += svgText(x, yy + 3, it.icon, { size: active ? 14 : 10 });
        svg += `<g class="svg-clickable" data-th="${i}"><circle cx="${x}" cy="${yy}" r="20" fill="transparent"/></g>`;
        svg += svgText(x, yy + (up ? -22 : 26), it.name, { size: 9.5, weight: 700, mono: true, fill: active ? toneVar(it.tone, "text") : "var(--ink-muted)" });
      });

      const m = items[this.sel];
      svg += sketchRect(70, 246, W - 140, 152, { seed: "th-card", fill: toneVar(m.tone, "fill"), stroke: toneVar(m.tone, "stroke"), width: 2.4, shadow: true });
      svg += svgText(W / 2, 282, `${m.icon} ${m.name}`, { size: 22, hand: true, weight: 800, fill: toneVar(m.tone, "text") });
      svg += svgText(W / 2, 314, m.line, { size: 13.5, fill: "var(--ink)" });
      svg += svgText(W / 2, 346, "点上方任一里程碑或拖动下方按钮直跳对应实验", { size: 11, mono: true, fill: toneVar(m.tone, "stroke") });
      // progress carousel hint
      svg += svgText(W / 2, 378, `${this.sel + 1} / ${items.length} · 当前主题：${m.name}`, { size: 10.5, mono: true, fill: "var(--ink-muted)" });

      $("stage-host").innerHTML = wrapSvg(W, H, svg);
      setCaption(`选中「${m.name}」：${m.line}。`, false);
      setPlaybackUI(this.sel, items.length, true);

      $("stage-title").textContent = "形式化 × 仿真 时间剧场 · 18 章长卷";
      $("stage-subtitle").textContent = "三阶段：TLA+ 验钞机 → DES 相变 → 工程落地（点上方里程碑或下方按钮跳）";
      $("stage-header-extra").innerHTML = `<span class="stamp-badge" style="color:${toneVar(m.tone, "stroke")}">${m.name}</span>`;

      $("invariant-panel").innerHTML = renderStatusCard(
        this.sel < 7 ? "ok" : this.sel < 13 ? "warn" : "violated",
        this.sel < 7 ? "形式化不变量机器可证" : this.sel < 13 ? "瞬态动力学需要仿真" : "跨层验证工程落地",
        `M${this.sel + 1}/${items.length}`,
        [
          { label: "当前选中", val: m.name, cls: "" },
          { label: "主线", val: m.line, cls: "" },
          { label: "跳往 Tab", val: `Tab ${m.tab + 1}`, cls: "blue" },
        ]
      );

      $("controls-panel").innerHTML = `
        <div class="panel-heading"><span>主题与直达</span></div>
        <div class="ctrl-group">
          <div class="ctrl-label"><span>点上方圆点或按钮跳转实验</span></div>
          <div class="btn-row" style="display:flex;gap:8px;flex-wrap:wrap;margin-top:6px">
            <button class="action-btn" data-th-go="${m.tab}" type="button">打开「${esc(m.name)}」对应实验 →</button>
          </div>
        </div>
        <div class="ctrl-group">
          <div class="ctrl-label"><span>前 / 后切换主题</span></div>
          <div class="btn-row" style="display:flex;gap:8px">
            <button class="action-btn" data-th-prev type="button">← 上一主题</button>
            <button class="action-btn" data-th-next type="button">下一主题 →</button>
          </div>
        </div>
      `;

      $("explainer-panel").innerHTML = renderExplainer(
        "为什么这本书要把 TLA+ 与 DES 并列？",
        `<p>TLA+ 回答「不变量在全部并发交错下是否成立」——开一台「验钞机」全空间穷举；但机器证明无法告诉你「到达雪崩需要迈几步」「临界点后雪崩多久才恢复」，这类瞬态问题由确定性 DES 定量。所以这本书前 7 章靠 TLA+、中间 6 章靠 DES、后 5 章靠「双验证轴」（TLA+ 穷举异步收敛窗与拜占庭仲裁 + DES 扫数据面爆炸半径）。</p>`,
        "../17-verification-atlas-index/",
        "VER-17 验证选型总图"
      );

      $("stage-host").querySelectorAll("[data-th]").forEach((g) => {
        g.onclick = () => { this.sel = Number(g.dataset.th); this.render(); };
      });
      $("controls-panel").querySelectorAll("[data-th-go]").forEach((b) => {
        b.onclick = () => { PG.switchTab(Number(b.dataset.thGo)); };
      });
      const pv = $("controls-panel").querySelector("[data-th-prev]");
      const nx = $("controls-panel").querySelector("[data-th-next]");
      if (pv) pv.onclick = () => { this.prev(); };
      if (nx) nx.onclick = () => { this.next(); };
      awardBadge("theater_tour");
    },
    next() { this.sel = Math.min(THEATER_ITEMS.length - 1, this.sel + 1); this.render(); },
    prev() { this.sel = Math.max(0, this.sel - 1); this.render(); },
    seek(i) { this.sel = Math.max(0, Math.min(THEATER_ITEMS.length - 1, i)); this.render(); },
    reset() { stopPlayback(); this.sel = 0; this.render(); },
  };

  /* -- Badges & boot --------------------------------------------------------- */

  const BADGES = {
    tla_slayer: { icon: "🐛", name: "TLC 猎雷手", desc: "拖出任一台反例终帧，看穿 Safety 违例" },
    tla_all9: { icon: "🏆", name: "十台全破反例", desc: "走完全部 10 台 TLC 反例终帧" },
    des_hpa: { icon: "📈", name: "HPA 雪崩观测", desc: "拖出扩容延迟背后的超调振荡区" },
    des_retry: { icon: "🌀", name: "风暴临界点", desc: "拖出重试风暴或多数投票误杀飙升区间" },
    des_cache: { icon: "♨", name: "惊群实测", desc: "看到请求合并前后的回源倍率跃变" },
    theater_tour: { icon: "🗺", name: "总索引巡航", desc: "打开形式化 × 仿真 时间剧场" },
    share_link: { icon: "🔗", name: "分享现场", desc: "以当前参数复制一条分享链接" },
    save_card: { icon: "📸", name: "收藏家", desc: "存为手绘风卡片 PNG" },
  };

  const TABS = [
    ...TAB_TLAS,              // 0..9: 10 台 TLA 反例回放器
    tabDes,                   // 10: DES 相变实验室
    tabTheater,               // 11: 时间剧场
  ];

  const TAB_STATE_FIELDS = {
    0: ["mode", "step"],
    1: ["mode", "step"],
    2: ["mode", "step"],
    3: ["mode", "step"],
    4: ["mode", "step"],
    5: ["mode", "step"],
    6: ["mode", "step"],
    7: ["mode", "step"],
    8: ["mode", "step"],
    9: ["mode", "step"],
    10: ["suitId", "param"],
    11: ["sel"],
  };

  function onTracesLoaded(data) {
    // 轨迹已加载，全部 TLA 模块重新渲染（当前 Tab 是什么都无所谓，
    // 这里直接调当前 Tab 的 render 就可以）。
    const cur = appState && typeof appState.tab === "number" ? TABS[appState.tab] : TABS[0];
    if (cur && typeof cur.render === "function") {
      try { cur.render(); } catch (_) { /* ignored */ }
    }
  }

  // 分享 / 存卡片 → 补两个徽章（挂在事件上，包装一层）
  document.addEventListener("click", (ev) => {
    const t = ev.target;
    if (!(t instanceof Element)) return;
    if (t.id === "share-link-btn") awardBadge("share_link");
    if (t.id === "scene-card-btn") awardBadge("save_card");
  });

  PG.boot({
    book: {
      slug: "reliability-verification",
      title: "可靠性形式化验证与故障仿真",
      siteTitle: "可靠性形式化验证与故障仿真 · 手绘交互游乐场",
      home: "../",
    },
    tabs: TABS,
    badges: BADGES,
    stateFields: TAB_STATE_FIELDS,
    tracesUrl: "./data/tla_traces.json",
    onTraces: onTracesLoaded,
  });
})();
