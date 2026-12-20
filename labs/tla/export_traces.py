#!/usr/bin/env python3
"""Export real TLC counterexamples to playground/data/tla_traces.json.

Runs all 10 dual-configuration TLA+ models (20 runs total) via run_tlc.py and
produces a deterministic, path-free, timestamp-free JSON bundle for the
browser playground. The field layout mirrors the `tla` section of the
distributed-algorithms playground bundle so the trace-player UI can be shared
across books.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

TLA_DIR = Path(__file__).resolve().parent
REPO_ROOT = TLA_DIR.parent.parent
DEFAULT_OUT = REPO_ROOT / "playground" / "data" / "tla_traces.json"

if str(TLA_DIR) not in sys.path:
    sys.path.insert(0, str(TLA_DIR))

import run_tlc

_CONST_ASSIGN_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+?)\s*$")
_LINE_RANGE_RE = re.compile(r"line\s+(\d+),\s+col\s+\d+\s+to\s+line\s+(\d+)")

TLA_MODEL_META: tuple[dict[str, Any], ...] = (
    {
        "id": "simple-failover",
        "module": "SimpleFailover",
        "chapter": "VER-01",
        "title": "主备切换：仲裁任期守卫防双主脑裂",
        "summary": (
            "3 节点主备协议在心跳抖动下仅凭本地超时切换即成双主；验证协调器任期"
            "（UseQuorumEpoch）这一道仲裁守卫能同时挡住旧主续写与 Standby 抢先升主。"
        ),
        "spec": "SimpleFailover.tla",
        "safe_cfg": "SimpleFailoverFixed.cfg",
        "buggy_cfg": "SimpleFailoverBuggy.cfg",
        "invariant": "SingleLeaderSafety",
        "guards": [
            {
                "name": "UseQuorumEpoch",
                "description": "升主与继续服务都必须经过携带单调任期的协调器授权，本地超时不可自立为主",
            },
        ],
    },
    {
        "id": "lease-fencing",
        "module": "LeaseFencing",
        "chapter": "VER-02",
        "title": "租约 + GC 停顿：单调 Fencing Token 防僵尸写",
        "summary": (
            "旧主持租约时进入 GC 停顿，期间新主获租落盘；验证存储端必须校验单调递增的"
            " Fencing Token（EnableFencing），否则旧主苏醒后的迟到写会覆写新主数据。"
        ),
        "spec": "LeaseFencing.tla",
        "safe_cfg": "LeaseFencingFixed.cfg",
        "buggy_cfg": "LeaseFencingBuggy.cfg",
        "invariant": "NoStaleWrite",
        "guards": [
            {
                "name": "EnableFencing",
                "description": "存储端拒绝 token 小于等于当前最大值的写请求，使迟到写被幂等拦截",
            },
        ],
    },
    {
        "id": "region-failover",
        "module": "RegionFailover",
        "chapter": "VER-03",
        "title": "跨区域自动切主：Witness 仲裁防双主脑裂",
        "summary": (
            "跨区链路闪断与「主区断电」在备区探测眼里信号完全相同；验证第三站点 Witness"
            " 仲裁与旧主自隔离（UseWitnessQuorum）能在分区期间保证至多一个 Active 区域。"
        ),
        "spec": "RegionFailover.tla",
        "safe_cfg": "RegionFailoverFixed.cfg",
        "buggy_cfg": "RegionFailoverBuggy.cfg",
        "invariant": "SingleActiveRegion",
        "guards": [
            {
                "name": "UseWitnessQuorum",
                "description": "升主必须拿到 Witness 仲裁票与单调任期；被分区的一侧自动降级隔离",
            },
        ],
    },
    {
        "id": "dual-write-migration",
        "module": "DualWriteMigration",
        "chapter": "VER-04",
        "title": "在线双写迁移：单调版本 CAS 防回填覆盖",
        "summary": (
            "先双写、再回填、后切读的在线迁移里，迟到的历史回填写可静默覆盖线上更高版本；"
            "验证新库存储端必须执行单调版本 CAS（EnableVersionCAS）保持零数据回退。"
        ),
        "spec": "DualWriteMigration.tla",
        "safe_cfg": "DualWriteMigrationFixed.cfg",
        "buggy_cfg": "DualWriteMigrationBuggy.cfg",
        "invariant": "NoDataRegression",
        "guards": [
            {
                "name": "EnableVersionCAS",
                "description": "写入仅当携带版本大于现存版本时生效，迟到回填与乱序双写被同一条防线拦下",
            },
        ],
    },
    {
        "id": "saga-compensation",
        "module": "SagaCompensation",
        "chapter": "VER-05",
        "title": "Saga 编排：持久化 WAL + 幂等键防崩溃重入重复扣款",
        "summary": (
            "下游已在远端落盘而编排器 WAL 尚未提交的崩溃缝隙，会使恢复后的重试把同一操作"
            "再执行一次；验证编排器持久化 WAL 与下游原子幂等键（EnableIdempotentLog）双边缺一不可。"
        ),
        "spec": "SagaCompensation.tla",
        "safe_cfg": "SagaCompensationFixed.cfg",
        "buggy_cfg": "SagaCompensationBuggy.cfg",
        "invariant": "ConsistentOutcome",
        "guards": [
            {
                "name": "EnableIdempotentLog",
                "description": "编排器先落 WAL 再发 RPC，且下游按幂等键去重，崩溃重入至多生效一次",
            },
        ],
    },
    {
        "id": "config-rollout",
        "module": "ConfigRollout",
        "chapter": "VER-06",
        "title": "全局配置推送：金丝雀必检硬守卫防毒丸扩散",
        "summary": (
            "语法合法的配置也能在数秒内经配置总线摧毁全球单元；验证控制面「金丝雀全绿前不得"
            "扩大推送」的同步硬守卫（EnableCanaryGate），而非靠异步告警软止损。"
        ),
        "spec": "ConfigRollout.tla",
        "safe_cfg": "ConfigRolloutFixed.cfg",
        "buggy_cfg": "ConfigRolloutBuggy.cfg",
        "invariant": "NoGlobalOutage",
        "guards": [
            {
                "name": "EnableCanaryGate",
                "description": "推送状态机在金丝雀健康确认前不允许推进到下一批次，并支持即时回滚",
            },
        ],
    },
    {
        "id": "cert-rotation-lock",
        "module": "CertRotationLock",
        "chapter": "VER-07",
        "title": "证书轮换：双根信任窗 + 系统豁免防准入自锁",
        "summary": (
            "CA 换代时若准入 Webhook 仍持旧根，连修复证书的写操作也会被拒签形成自锁；验证"
            "双根信任窗重叠与系统命名空间豁免（EnableDualRootEscape）两轮轮换零锁死。"
        ),
        "spec": "CertRotationLock.tla",
        "safe_cfg": "CertRotationLockFixed.cfg",
        "buggy_cfg": "CertRotationLockBuggy.cfg",
        "invariant": "NoClusterLockout",
        "guards": [
            {
                "name": "EnableDualRootEscape",
                "description": "新旧根 CA 重叠窗口内双侧都被信任，且修复通道所在的系统命名空间免于拦截",
            },
        ],
    },
    {
        "id": "cell-routing",
        "module": "CellRouting",
        "chapter": "VER-14",
        "title": "单元化路由收敛窗：状态机切流防跨 Cell 双写",
        "summary": (
            "租户跨 Cell 切换的瞬间，旧 Cell 未停写而新 Cell 已接写即爆炸；验证路由状态机"
            "先排空旧 Cell 队列再放行新 Cell（EnableEpochDrain）收敛窗内独占归属。"
        ),
        "spec": "CellRouting.tla",
        "safe_cfg": "CellRoutingFixed.cfg",
        "buggy_cfg": "CellRoutingBuggy.cfg",
        "invariant": "ExclusiveTenantRouting",
        "guards": [
            {
                "name": "EnableEpochDrain",
                "description": "切换状态机强制旧 Cell 排空确认后新 Cell 才允许接写，重叠窗口被判违规",
            },
        ],
    },
    {
        "id": "ci-workflow",
        "module": "CIWorkflow",
        "chapter": "VER-16",
        "title": "发布管线三锁：规约校验 + DST 必检防热修旁路",
        "summary": (
            "事故夜里绕过规约校验的紧急热修会让抽屉里的证明作废；验证「SPEC 比对 + DST 回归"
            " + 评审锁」三锁链路（EnforceSpecAndDSTGate）不允许未经守门验证的变更进入发布。"
        ),
        "spec": "CIWorkflow.tla",
        "safe_cfg": "CIWorkflowFixed.cfg",
        "buggy_cfg": "CIWorkflowBuggy.cfg",
        "invariant": "NoUnverifiedRelease",
        "guards": [
            {
                "name": "EnforceSpecAndDSTGate",
                "description": "发布前必须完成规约一致性比对与确定性仿真回归，热修路径不可旁路任一把锁",
            },
        ],
    },
    {
        "id": "agent-arbiter",
        "module": "AgentArbiter",
        "chapter": "VER-18",
        "title": "拜占庭多 Agent 告警仲裁：签名洁净室探针门控防误杀",
        "summary": (
            "3 个运维 Agent 投票诊断故障时，1 个遭提示词注入的拜占庭 Agent 叠加 1 个噪声误诊的诚实"
            " Agent 即可凑齐 2/3 多数并解锁破坏性变更；验证签名判别探针与纪元绑定门控"
            "（UseSignedProbeGate）可彻底阻断误杀并退回无根因依赖的安全遏制。"
        ),
        "spec": "AgentArbiter.tla",
        "safe_cfg": "AgentArbiterFixed.cfg",
        "buggy_cfg": "AgentArbiterBuggy.cfg",
        "invariant": "NoUnsafeDestructiveAction",
        "guards": [
            {
                "name": "UseSignedProbeGate",
                "description": "破坏性修复必须同时满足 2/3 仲裁票与独立遥测代理签发的当期洁净室探针回执，争议场景一律降级为安全遏制",
            },
        ],
    },
)


def _parse_cfg_constants(cfg_path: Path) -> dict[str, Any]:
    constants: dict[str, Any] = {}
    in_constants = False
    for raw_line in cfg_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.split("\\*")[0].strip()
        if not line:
            continue
        if line in ("CONSTANTS", "CONSTANT"):
            in_constants = True
            continue
        if line.startswith(
            (
                "SPECIFICATION",
                "INIT",
                "NEXT",
                "INVARIANTS",
                "INVARIANT",
                "CHECK_DEADLOCK",
            )
        ):
            in_constants = False
            continue
        if in_constants:
            match = _CONST_ASSIGN_RE.match(line)
            if match:
                constants[match.group(1)] = run_tlc.parse_tla_value(match.group(2))
    return constants


def _compute_state_diff(
    prev_vars: dict[str, Any] | None, cur_vars: dict[str, Any]
) -> list[dict[str, Any]]:
    if prev_vars is None:
        return []
    diffs: list[dict[str, Any]] = []
    for var_name in sorted(cur_vars):
        before = prev_vars.get(var_name)
        after = cur_vars[var_name]
        if before != after:
            diffs.append({"var": var_name, "before": before, "after": after})
    return diffs


def _annotate_trace(states: list[dict[str, Any]]) -> list[dict[str, Any]]:
    annotated: list[dict[str, Any]] = []
    prev_vars: dict[str, Any] | None = None
    for state in states:
        loc = state.get("location")
        line_start: int | None = None
        line_end: int | None = None
        if isinstance(loc, str):
            match = _LINE_RANGE_RE.search(loc)
            if match:
                line_start = int(match.group(1))
                line_end = int(match.group(2))
        cur_vars = state["vars"]
        annotated.append(
            {
                "num": state["num"],
                "action": state["action"],
                "location": loc,
                "line_start": line_start,
                "line_end": line_end,
                "vars": cur_vars,
                "diff": _compute_state_diff(prev_vars, cur_vars),
            }
        )
        prev_vars = cur_vars
    return annotated


def _export_tla_models(tla_dir: Path = TLA_DIR) -> dict[str, Any]:
    java = run_tlc.find_java()
    jar, _sha = run_tlc.ensure_tla2tools_jar()
    models: dict[str, Any] = {}

    for meta in TLA_MODEL_META:
        spec_path = tla_dir / meta["spec"]
        source_lines = spec_path.read_text(encoding="utf-8").splitlines()
        safe_res = run_tlc.run_tlc(
            meta["spec"],
            meta["safe_cfg"],
            tla_dir=tla_dir,
            java_bin=java,
            jar_path=jar,
        )
        buggy_res = run_tlc.run_tlc(
            meta["spec"],
            meta["buggy_cfg"],
            tla_dir=tla_dir,
            java_bin=java,
            jar_path=jar,
        )
        if not safe_res.passed or safe_res.violated:
            raise RuntimeError(
                f"Expected safe config {meta['safe_cfg']} to pass, got {safe_res}"
            )
        if not buggy_res.violated or len(buggy_res.states) < 3:
            raise RuntimeError(
                f"Expected buggy config {meta['buggy_cfg']} to violate invariant, got {buggy_res}"
            )
        if buggy_res.violated_invariant != meta["invariant"]:
            raise RuntimeError(
                f"Expected invariant {meta['invariant']} for {meta['buggy_cfg']}, "
                f"got {buggy_res.violated_invariant}"
            )

        models[meta["id"]] = {
            "id": meta["id"],
            "module": meta["module"],
            "chapter": meta["chapter"],
            "title": meta["title"],
            "summary": meta["summary"],
            "spec_file": meta["spec"],
            "invariant": meta["invariant"],
            "guards": meta["guards"],
            "source": source_lines,
            "safe": {
                "config": meta["safe_cfg"],
                "constants": _parse_cfg_constants(tla_dir / meta["safe_cfg"]),
                "passed": safe_res.passed,
                "violated": safe_res.violated,
                "states_generated": safe_res.states_generated,
                "distinct_states": safe_res.distinct_states,
                "depth": safe_res.depth,
            },
            "buggy": {
                "config": meta["buggy_cfg"],
                "constants": _parse_cfg_constants(tla_dir / meta["buggy_cfg"]),
                "passed": buggy_res.passed,
                "violated": buggy_res.violated,
                "violated_invariant": buggy_res.violated_invariant,
                "states_generated": buggy_res.states_generated,
                "distinct_states": buggy_res.distinct_states,
                "depth": buggy_res.depth,
                "trace": _annotate_trace(buggy_res.states),
            },
        }
    return models


def build_traces_bundle(tla_dir: Path = TLA_DIR) -> dict[str, Any]:
    """Build the complete deterministic tla_traces.json dictionary."""
    return {
        "schema_version": "1.0",
        "tla": _export_tla_models(tla_dir=tla_dir),
    }


def write_traces_bundle(out_path: Path = DEFAULT_OUT) -> dict[str, Any]:
    """Generate and write tla_traces.json deterministically to out_path."""
    bundle = build_traces_bundle()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(bundle, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    out_path.write_text(payload, encoding="utf-8")
    return bundle


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export real TLC traces to playground/data/tla_traces.json."
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help="Output path for tla_traces.json (default: playground/data/).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    bundle = write_traces_bundle(args.out)
    for model_id, model in sorted(bundle["tla"].items()):
        safe = model["safe"]
        buggy = model["buggy"]
        print(
            f"{model_id}: safe passed={safe['passed']} "
            f"states={safe['states_generated']}/{safe['distinct_states']} | "
            f"buggy violated={buggy['violated_invariant']} "
            f"trace={len(buggy['trace'])} steps"
        )
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
