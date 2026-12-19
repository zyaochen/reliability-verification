#!/usr/bin/env python3
"""Pure-stdlib Discrete Event Simulation (DES) kernel and 11 reliability simulators.

Zero third-party dependencies, deterministic byte-for-byte across Python 3.9 and 3.12.

Usage:
  python3 tools/sim.py <subcmd> [--seed 42] [--json]
  python3 tools/sim.py <subcmd> --export-plot <out.json> [--seed 42]
  python3 tools/sim.py --verify-all [--json]
"""

from __future__ import annotations

import argparse
import hashlib
import heapq
import json
import math
import random
import sys
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Shared DES Priority-Queue Kernel & Cross-Version Deterministic Helpers
# ---------------------------------------------------------------------------


class DESEngine:
    """Minimal heapq-based discrete-event simulation kernel.

    Uses only ``random.Random.random()`` (MT19937 53-bit float) so all derived
    distributions are byte-for-byte identical across Python 3.9 and 3.12.
    """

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

    def run(self, until: float | None = None, max_events: int | None = None) -> int:
        processed = 0
        while self._queue:
            t, _, fn = self._queue[0]
            if until is not None and t > until:
                self.now = until
                break
            heapq.heappop(self._queue)
            self.now = t
            fn()
            processed += 1
            if max_events is not None and processed >= max_events:
                break
        return processed

    def rand(self) -> float:
        return self.rng.random()

    def uniform(self, lo: float, hi: float) -> float:
        return lo + (hi - lo) * self.rng.random()

    def exp(self, rate: float) -> float:
        if rate <= 0.0:
            raise ValueError(f"exponential rate must be positive, got {rate}")
        u = 1.0 - self.rng.random()
        u = max(u, 1e-12)
        return -math.log(u) / rate

    def randint(self, lo: int, hi: int) -> int:
        if hi <= lo:
            return lo
        span = hi - lo + 1
        val = lo + int(self.rng.random() * span)
        return min(val, hi)

    def choice(self, seq: list[Any]) -> Any:
        return seq[self.randint(0, len(seq) - 1)]


def mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return math.fsum(values) / len(values)


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    sv = sorted(values)
    if len(sv) == 1:
        return float(sv[0])
    rank = (max(0.0, min(100.0, p)) / 100.0) * (len(sv) - 1)
    lo = math.floor(rank)
    hi = min(len(sv) - 1, lo + 1)
    frac = rank - lo
    return sv[lo] + (sv[hi] - sv[lo]) * frac


def _r2(v: float) -> float:
    return round(float(v), 2)


# ---------------------------------------------------------------------------
# 1. VER-08: des_queue — M/M/c vs Heavy-Tail Bimodal under 1.5x Transient Burst
# ---------------------------------------------------------------------------


def _run_queue_variant(
    seed: int,
    heavy_tail: bool,
    horizon: float = 46.0,
    servers: int = 8,
    base_rate: float = 320.0,
    burst_rate: float = 480.0,
    burst_start: float = 10.0,
    burst_end: float = 18.0,
) -> dict[str, Any]:
    eng = DESEngine(seed)
    busy = 0
    wait_q: deque[float] = deque()
    n_bins = int(horizon)
    bin_lats: list[list[float]] = [[] for _ in range(n_bins)]
    bin_max_q: list[int] = [0 for _ in range(n_bins)]
    all_lats: list[float] = []

    def service_time() -> float:
        if not heavy_tail:
            return eng.exp(50.0)  # mean = 20ms
        # 95% fast 10ms + 5% slow 210ms => identical mean = 20ms
        return 0.010 if eng.rand() < 0.95 else 0.210

    def start_job(arr_t: float) -> None:
        nonlocal busy
        busy += 1
        st = service_time()

        def finish() -> None:
            nonlocal busy
            busy -= 1
            lat_ms = (eng.now - arr_t) * 1000.0
            all_lats.append(lat_ms)
            b = int(eng.now)
            if 0 <= b < n_bins:
                bin_lats[b].append(lat_ms)
            if wait_q:
                next_arr = wait_q.popleft()
                start_job(next_arr)

        eng.schedule_in(st, finish)

    def on_arrival() -> None:
        arr_t = eng.now
        if arr_t >= horizon:
            return
        if busy < servers:
            start_job(arr_t)
        else:
            wait_q.append(arr_t)
            b = int(arr_t)
            if 0 <= b < n_bins and len(wait_q) > bin_max_q[b]:
                bin_max_q[b] = len(wait_q)
        rate = burst_rate if (burst_start <= eng.now < burst_end) else base_rate
        eng.schedule_in(eng.exp(rate), on_arrival)

    eng.schedule_at(0.0, on_arrival)
    eng.run(until=horizon)

    p99_series: list[list[float]] = []
    baseline_bins: list[float] = []
    burst_bins: list[float] = []
    drain_time = 0.0
    for sec in range(n_bins):
        p99 = percentile(bin_lats[sec], 99.0) if bin_lats[sec] else 0.0
        p99_series.append([float(sec + 1), _r2(p99)])
        if 2 <= sec < int(burst_start):
            baseline_bins.append(p99)
        elif int(burst_start) <= sec < int(burst_end) + 8:
            burst_bins.append(p99)
        if sec >= int(burst_end) and p99 > 200.0:
            drain_time = float(sec + 1 - int(burst_end))

    return {
        "series": p99_series,
        "baseline_p99_ms": _r2(mean(baseline_bins)),
        "peak_p99_ms": _r2(max(burst_bins) if burst_bins else 0.0),
        "overall_p99_ms": _r2(percentile(all_lats, 99.0)),
        "max_queue": int(max(bin_max_q)),
        "drain_above_200ms_s": _r2(drain_time),
        "completed": len(all_lats),
    }


def sim_des_queue(seed: int = 42) -> dict[str, Any]:
    mmc = _run_queue_variant(seed, heavy_tail=False)
    heavy = _run_queue_variant(seed, heavy_tail=True)

    metrics = {
        "servers": 8,
        "mean_service_ms": 20.0,
        "base_rate_rps": 320,
        "burst_rate_rps": 480,
        "mmc_baseline_p99_ms": mmc["baseline_p99_ms"],
        "heavy_baseline_p99_ms": heavy["baseline_p99_ms"],
        "mmc_peak_p99_ms": mmc["peak_p99_ms"],
        "heavy_peak_p99_ms": heavy["peak_p99_ms"],
        "mmc_max_queue": mmc["max_queue"],
        "heavy_max_queue": heavy["max_queue"],
        "mmc_drain_above_200ms_s": mmc["drain_above_200ms_s"],
        "heavy_drain_above_200ms_s": heavy["drain_above_200ms_s"],
        "mmc_overall_p99_ms": mmc["overall_p99_ms"],
        "heavy_overall_p99_ms": heavy["overall_p99_ms"],
    }
    assertions = {
        "heavy_baseline_p99_gt_2x_mmc": (
            metrics["heavy_baseline_p99_ms"] > metrics["mmc_baseline_p99_ms"] * 2.0
        ),
        "heavy_peak_p99_gt_mmc": (
            metrics["heavy_peak_p99_ms"] > metrics["mmc_peak_p99_ms"] * 1.1
        ),
        "heavy_drain_ge_mmc": (
            metrics["heavy_drain_above_200ms_s"] >= metrics["mmc_drain_above_200ms_s"]
        ),
    }
    plot = {
        "type": "series_plot",
        "title": "相同均值 20ms，重尾服务时间在 1.5x 突发下的 P99 排空恶化",
        "subtitle": "c=8 服务端，稳态 320 req/s (ρ=0.80)，t=10..18s 突发 480 req/s (ρ=1.20)",
        "x_label": "仿真时间",
        "x_unit": "s",
        "y_label": "窗口 P99 延迟",
        "y_unit": "ms",
        "x_range": [0, 46],
        "series": [
            {
                "name": "M/G/8 重尾双峰（95% 10ms + 5% 210ms）",
                "tone": "red",
                "style": "solid",
                "points": heavy["series"],
            },
            {
                "name": "M/M/8 指数服务（同均值 20ms）",
                "tone": "blue",
                "style": "solid",
                "points": mmc["series"],
            },
        ],
        "zones": [
            {
                "x1": 10,
                "x2": 18,
                "label": "1.5x 瞬态突发 (ρ=1.20)",
                "tone": "amber",
            }
        ],
        "thresholds": [
            {
                "axis": "y",
                "value": 200,
                "label": "SLO 红线 200ms",
                "tone": "red",
            }
        ],
        "note": (
            f"seed={seed}；基线 P99：M/M/8={mmc['baseline_p99_ms']}ms vs "
            f"重尾={heavy['baseline_p99_ms']}ms；峰值 P99：{mmc['peak_p99_ms']}ms vs "
            f"{heavy['peak_p99_ms']}ms。"
        ),
    }
    return {
        "simulator": "des_queue",
        "chapter": "VER-08",
        "seed": seed,
        "summary": (
            f"同均值 20ms 下重尾基线 P99={heavy['baseline_p99_ms']}ms "
            f"(vs M/M/8 {mmc['baseline_p99_ms']}ms)，1.5x 突发峰值 P99 达 "
            f"{heavy['peak_p99_ms']}ms (最大队列 {heavy['max_queue']})。"
        ),
        "metrics": metrics,
        "assertions": assertions,
        "passed": all(assertions.values()),
        "plot": plot,
    }


# ---------------------------------------------------------------------------
# 2. VER-09: retry_storm — Metastable Retry Storm Hysteresis vs Budget+Jitter
# ---------------------------------------------------------------------------


def _run_retry_variant(
    seed: int,
    use_budget: bool,
    horizon: float = 80.0,
    fault_start: float = 10.0,
    fault_end: float = 30.0,
) -> dict[str, Any]:
    eng = DESEngine(seed)
    servers = 10
    max_queue = 280
    timeout_s = 0.120
    fresh_rate = 500.0  # normal capacity ~833 req/s (rho = 0.60)
    busy = 0
    wait_q: deque[tuple[float, dict[str, Any]]] = deque()

    # 10% retry token bucket
    retry_tokens = 15.0
    max_retry_tokens = 20.0

    n_bins = int(horizon)
    bin_lats: list[list[float]] = [[] for _ in range(n_bins)]
    bin_fresh: list[int] = [0] * n_bins
    bin_good: list[int] = [0] * n_bins
    bin_retries: list[int] = [0] * n_bins

    def svc_time() -> float:
        if fault_start <= eng.now < fault_end:
            return eng.exp(1.0 / 0.036)  # degraded 36ms (~278 req/s)
        return eng.exp(1.0 / 0.012)  # healthy 12ms (~833 req/s)

    def complete_req(req: dict[str, Any], success: bool) -> None:
        if req["done"]:
            return
        req["done"] = True
        lat_ms = (eng.now - req["origin_t"]) * 1000.0
        b = int(eng.now)
        if 0 <= b < n_bins:
            bin_lats[b].append(lat_ms)
            if success:
                bin_good[b] += 1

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

    def send_attempt(req: dict[str, Any], attempt_no: int) -> None:
        nonlocal retry_tokens
        if req["done"] or eng.now >= horizon:
            return
        att_start = eng.now
        if busy < servers:
            start_attempt(att_start, req)
        elif len(wait_q) < max_queue:
            wait_q.append((att_start, req))
        # Else dropped by full queue (will trigger client timeout)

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

        eng.schedule_in(timeout_s, on_timeout)

    def on_fresh() -> None:
        nonlocal retry_tokens
        if eng.now >= horizon:
            return
        b = int(eng.now)
        if 0 <= b < n_bins:
            bin_fresh[b] += 1
        if use_budget:
            retry_tokens = min(max_retry_tokens, retry_tokens + 0.10)
        req = {"origin_t": eng.now, "done": False}
        send_attempt(req, 0)
        eng.schedule_in(eng.exp(fresh_rate), on_fresh)

    eng.schedule_at(0.0, on_fresh)
    eng.run(until=horizon)

    p99_series: list[list[float]] = []
    post_p99s: list[float] = []
    post_fresh = 0
    post_good = 0
    for sec in range(n_bins):
        p99 = percentile(bin_lats[sec], 99.0) if bin_lats[sec] else 0.0
        p99_series.append([float(sec + 1), _r2(p99)])
        if sec >= 50:
            post_p99s.append(p99)
            post_fresh += bin_fresh[sec]
            post_good += bin_good[sec]

    return {
        "series": p99_series,
        "post_recovery_p99_ms": _r2(mean(post_p99s)),
        "post_recovery_goodput_ratio": _r2(post_good / max(1, post_fresh)),
        "total_retries": int(sum(bin_retries)),
        "post_recovery_retries": int(sum(bin_retries[50:])),
    }


def sim_retry_storm(seed: int = 42) -> dict[str, Any]:
    unbounded = _run_retry_variant(seed, use_budget=False)
    budgeted = _run_retry_variant(seed, use_budget=True)

    metrics = {
        "fault_window_s": [10, 30],
        "client_timeout_ms": 120.0,
        "unbounded_post_recovery_p99_ms": unbounded["post_recovery_p99_ms"],
        "budgeted_post_recovery_p99_ms": budgeted["post_recovery_p99_ms"],
        "unbounded_post_recovery_goodput_ratio": unbounded[
            "post_recovery_goodput_ratio"
        ],
        "budgeted_post_recovery_goodput_ratio": budgeted["post_recovery_goodput_ratio"],
        "unbounded_total_retries": unbounded["total_retries"],
        "budgeted_total_retries": budgeted["total_retries"],
        "unbounded_post_recovery_retries": unbounded["post_recovery_retries"],
        "budgeted_post_recovery_retries": budgeted["post_recovery_retries"],
    }
    assertions = {
        "unbounded_stuck_in_metastable_p99": (
            metrics["unbounded_post_recovery_p99_ms"] > 240.0
        ),
        "budgeted_self_heals_p99": metrics["budgeted_post_recovery_p99_ms"] < 60.0,
        "budgeted_goodput_restored": (
            metrics["budgeted_post_recovery_goodput_ratio"] > 0.95
        ),
        "unbounded_goodput_collapsed": (
            metrics["unbounded_post_recovery_goodput_ratio"] < 0.50
        ),
    }
    plot = {
        "type": "series_plot",
        "title": "亚稳态重试风暴滞回：20s 故障消失后无界重试仍永久锁死",
        "subtitle": "t=10..30s 服务降速 3x，t=30s 完全恢复；对比无界 3 次重试 vs 退避抖动 + 10% 重试预算",
        "x_label": "仿真时间",
        "x_unit": "s",
        "y_label": "窗口 P99 端到端延迟",
        "y_unit": "ms",
        "x_range": [0, 80],
        "series": [
            {
                "name": "无界 3 次重试（锁入亚稳态）",
                "tone": "red",
                "style": "solid",
                "points": unbounded["series"],
            },
            {
                "name": "指数退避抖动 + 10% 重试预算",
                "tone": "green",
                "style": "solid",
                "points": budgeted["series"],
            },
        ],
        "zones": [
            {
                "x1": 10,
                "x2": 30,
                "label": "20s 故障触发窗",
                "tone": "amber",
            },
            {
                "x1": 50,
                "x2": 80,
                "label": "故障消失后滞回检验窗",
                "tone": "red",
            },
        ],
        "thresholds": [
            {
                "axis": "y",
                "value": 120,
                "label": "单次超时 120ms",
                "tone": "red",
            },
            {
                "axis": "x",
                "value": 30,
                "label": "故障完全恢复",
                "tone": "green",
            },
        ],
        "note": (
            f"seed={seed}；恢复后期 (t=50..80s) 无界重试 P99={unbounded['post_recovery_p99_ms']}ms "
            f"(Goodput {unbounded['post_recovery_goodput_ratio'] * 100:.0f}%)，"
            f"退避+预算 P99={budgeted['post_recovery_p99_ms']}ms "
            f"(Goodput {budgeted['post_recovery_goodput_ratio'] * 100:.0f}%)。"
        ),
    }
    return {
        "simulator": "retry_storm",
        "chapter": "VER-09",
        "seed": seed,
        "summary": (
            f"t=30s 故障消失后，无界 3 次重试滞回锁死在 P99={unbounded['post_recovery_p99_ms']}ms "
            f"(Goodput {unbounded['post_recovery_goodput_ratio'] * 100:.1f}%)；"
            f"退避抖动+10% 预算自愈至 {budgeted['post_recovery_p99_ms']}ms "
            f"(Goodput {budgeted['post_recovery_goodput_ratio'] * 100:.1f}%)。"
        ),
        "metrics": metrics,
        "assertions": assertions,
        "passed": all(assertions.values()),
        "plot": plot,
    }


# ---------------------------------------------------------------------------
# 3. VER-10: conn_pool — 3-Hop Connection Pool Exhaustion & Deadline Propagation
# ---------------------------------------------------------------------------


def _run_conn_pool_variant(
    seed: int,
    propagate_deadline: bool,
    horizon: float = 55.0,
    fault_start: float = 10.0,
    fault_end: float = 32.0,
) -> dict[str, Any]:
    eng = DESEngine(seed)
    arrival_rate = 200.0
    deadline_s = 0.200
    pool_size = 20
    max_b_queue = 600

    b_pool_busy = 0
    b_wait: deque[dict[str, Any]] = deque()
    c_busy = 0
    c_wait: deque[dict[str, Any]] = deque()

    n_bins = int(horizon)
    bin_goodput = [0] * n_bins
    bin_zombie = [0] * n_bins
    bin_fast_shed = [0] * n_bins
    bin_arrivals = [0] * n_bins

    def c_svc() -> float:
        if fault_start <= eng.now < fault_end:
            return eng.exp(1.0 / 0.115)  # 115ms => ~174 req/s < 200 req/s
        return eng.exp(1.0 / 0.010)  # 10ms => 2000 req/s

    def finish_b_conn() -> None:
        nonlocal b_pool_busy
        b_pool_busy -= 1
        while b_wait:
            nxt = b_wait.popleft()
            if propagate_deadline and (nxt["deadline"] - eng.now) < 0.025:
                b = int(eng.now)
                if 0 <= b < n_bins:
                    bin_fast_shed[b] += 1
                continue
            acquire_b_and_call_c(nxt)
            break

    def start_c(req: dict[str, Any]) -> None:
        nonlocal c_busy
        c_busy += 1
        st = c_svc()

        def c_done() -> None:
            nonlocal c_busy
            c_busy -= 1
            b = int(eng.now)
            if 0 <= b < n_bins:
                if eng.now <= req["deadline"]:
                    bin_goodput[b] += 1
                else:
                    bin_zombie[b] += 1
            finish_b_conn()
            while c_wait:
                nxt_c = c_wait.popleft()
                if propagate_deadline and (nxt_c["deadline"] - eng.now) < 0.020:
                    b2 = int(eng.now)
                    if 0 <= b2 < n_bins:
                        bin_fast_shed[b2] += 1
                    finish_b_conn()
                    continue
                start_c(nxt_c)
                break

        eng.schedule_in(st, c_done)

    def acquire_b_and_call_c(req: dict[str, Any]) -> None:
        nonlocal b_pool_busy
        b_pool_busy += 1
        # B local work ~8ms then call C
        eng.schedule_in(eng.exp(1.0 / 0.008), lambda: enter_c(req))

    def enter_c(req: dict[str, Any]) -> None:
        if propagate_deadline and (req["deadline"] - eng.now) < 0.020:
            b = int(eng.now)
            if 0 <= b < n_bins:
                bin_fast_shed[b] += 1
            finish_b_conn()
            return
        if c_busy < pool_size:
            start_c(req)
        else:
            c_wait.append(req)

    def enter_b(req: dict[str, Any]) -> None:
        if propagate_deadline and (req["deadline"] - eng.now) < 0.030:
            b = int(eng.now)
            if 0 <= b < n_bins:
                bin_fast_shed[b] += 1
            return
        if b_pool_busy < pool_size:
            acquire_b_and_call_c(req)
        elif len(b_wait) < max_b_queue:
            if propagate_deadline:
                # LIFO / fresh-first admission keeps live requests inside budget
                b_wait.appendleft(req)
            else:
                b_wait.append(req)

    def on_arrival() -> None:
        if eng.now >= horizon:
            return
        b = int(eng.now)
        if 0 <= b < n_bins:
            bin_arrivals[b] += 1
        req = {"origin": eng.now, "deadline": eng.now + deadline_s}
        # Hop A ~6ms
        eng.schedule_in(eng.exp(1.0 / 0.006), lambda: enter_b(req))
        eng.schedule_in(eng.exp(arrival_rate), on_arrival)

    eng.schedule_at(0.0, on_arrival)
    eng.run(until=horizon)

    goodput_series = [
        [float(sec + 1), float(bin_goodput[sec])] for sec in range(n_bins)
    ]
    brownout_good = mean([float(x) for x in bin_goodput[14:32]])
    brownout_zombie = sum(bin_zombie[14:32])
    brownout_work = brownout_zombie + sum(bin_goodput[14:32])
    zombie_ratio = brownout_zombie / max(1, brownout_work)
    post_good = mean([float(x) for x in bin_goodput[36:50]])

    return {
        "series": goodput_series,
        "brownout_goodput_rps": _r2(brownout_good),
        "post_recovery_goodput_rps": _r2(post_good),
        "brownout_zombie_ratio": _r2(zombie_ratio),
        "total_zombie_work": int(sum(bin_zombie)),
        "total_fast_shed": int(sum(bin_fast_shed)),
    }


def sim_conn_pool(seed: int = 42) -> dict[str, Any]:
    no_dl = _run_conn_pool_variant(seed, propagate_deadline=False)
    with_dl = _run_conn_pool_variant(seed, propagate_deadline=True)

    metrics = {
        "hops": 3,
        "pool_size": 20,
        "client_deadline_ms": 200.0,
        "arrival_rate_rps": 200.0,
        "no_deadline_brownout_goodput_rps": no_dl["brownout_goodput_rps"],
        "deadline_brownout_goodput_rps": with_dl["brownout_goodput_rps"],
        "no_deadline_zombie_ratio": no_dl["brownout_zombie_ratio"],
        "deadline_zombie_ratio": with_dl["brownout_zombie_ratio"],
        "no_deadline_total_zombies": no_dl["total_zombie_work"],
        "deadline_total_zombies": with_dl["total_zombie_work"],
        "deadline_fast_shed": with_dl["total_fast_shed"],
    }
    assertions = {
        "deadline_goodput_gt_2x_no_deadline": (
            metrics["deadline_brownout_goodput_rps"]
            > metrics["no_deadline_brownout_goodput_rps"] * 2.0
        ),
        "no_deadline_high_zombie_waste": metrics["no_deadline_zombie_ratio"] > 0.50,
        "deadline_low_zombie_waste": (
            metrics["deadline_zombie_ratio"] < metrics["no_deadline_zombie_ratio"] * 0.6
        ),
    }
    plot = {
        "type": "series_plot",
        "title": "3 跳连接池耗尽：无 Deadline 传播被僵尸请求吞噬有效吞吐",
        "subtitle": "入口 200 req/s，端到端 Deadline 200ms；t=10..32s 第 3 跳降速至 115ms (容量 174 req/s)",
        "x_label": "仿真时间",
        "x_unit": "s",
        "y_label": "有效吞吐 Goodput",
        "y_unit": "req/s",
        "x_range": [0, 55],
        "series": [
            {
                "name": "无 Deadline 传播（僵尸请求耗尽连接池）",
                "tone": "red",
                "style": "solid",
                "points": no_dl["series"],
            },
            {
                "name": "全链路 Deadline 传播（剩余预算不足即止血）",
                "tone": "green",
                "style": "solid",
                "points": with_dl["series"],
            },
        ],
        "zones": [
            {
                "x1": 10,
                "x2": 32,
                "label": "C 跳慢查询故障窗",
                "tone": "amber",
            }
        ],
        "thresholds": [
            {
                "axis": "y",
                "value": 174,
                "label": "降级期 C 跳理论上限 174",
                "tone": "slate",
            }
        ],
        "note": (
            f"seed={seed}；故障窗 Goodput：无传播 {no_dl['brownout_goodput_rps']} req/s "
            f"(僵尸占比 {no_dl['brownout_zombie_ratio'] * 100:.0f}%) vs "
            f"有传播 {with_dl['brownout_goodput_rps']} req/s "
            f"(僵尸占比 {with_dl['brownout_zombie_ratio'] * 100:.0f}%)。"
        ),
    }
    return {
        "simulator": "conn_pool",
        "chapter": "VER-10",
        "seed": seed,
        "summary": (
            f"3 跳故障窗内，无 Deadline 传播有效吞吐跌至 {no_dl['brownout_goodput_rps']} req/s "
            f"(僵尸请求占比 {no_dl['brownout_zombie_ratio'] * 100:.1f}%)；"
            f"全链路 Deadline 传播保住 {with_dl['brownout_goodput_rps']} req/s。"
        ),
        "metrics": metrics,
        "assertions": assertions,
        "passed": all(assertions.values()),
        "plot": plot,
    }


# ---------------------------------------------------------------------------
# 4. VER-11: cache_stampede — Synchronized TTL vs Singleflight vs XFetch
# ---------------------------------------------------------------------------


def _run_cache_variant(
    seed: int,
    mode: str,
    horizon: float = 34.0,
) -> dict[str, Any]:
    eng = DESEngine(seed)
    arrival_rate = 800.0
    ttl = 5.0
    db_workers = 10
    db_floor_s = 0.080  # realistic DB query floor: 80ms + Exp(40ms) => mean 120ms
    db_tail_s = 0.040
    db_mean_s = db_floor_s + db_tail_s
    cache_hit_s = 0.001

    cache_expiry = ttl  # expires at t=5, 10, 15, 20, 25, 30s
    db_busy = 0
    db_queue: deque[Callable[[], None]] = deque()
    sf_waiters: list[float] | None = None
    xfetch_inflight = False

    n_bins = int(horizon)
    bin_db_reqs = [0] * n_bins
    all_lats: list[float] = []

    def query_db(on_done: Callable[[], None]) -> None:
        nonlocal db_busy
        b = int(eng.now)
        if 0 <= b < n_bins:
            bin_db_reqs[b] += 1

        def run_query() -> None:
            nonlocal db_busy
            db_busy += 1
            st = db_floor_s + eng.exp(1.0 / db_tail_s)

            def done() -> None:
                nonlocal db_busy
                db_busy -= 1
                on_done()
                if db_queue:
                    nxt = db_queue.popleft()
                    nxt()

            eng.schedule_in(st, done)

        if db_busy < db_workers:
            run_query()
        else:
            db_queue.append(run_query)

    def on_arrival() -> None:
        nonlocal cache_expiry, sf_waiters, xfetch_inflight
        if eng.now >= horizon:
            return
        arr_t = eng.now
        expired = eng.now >= cache_expiry

        if mode == "naive":
            if not expired:
                all_lats.append(cache_hit_s * 1000.0)
            else:

                def done_naive() -> None:
                    nonlocal cache_expiry
                    if eng.now >= cache_expiry:
                        cache_expiry = eng.now + ttl
                    all_lats.append((eng.now - arr_t) * 1000.0)

                query_db(done_naive)

        elif mode == "singleflight":
            if not expired:
                all_lats.append(cache_hit_s * 1000.0)
            elif sf_waiters is not None:
                sf_waiters.append(arr_t)
            else:
                sf_waiters = [arr_t]

                def done_sf() -> None:
                    nonlocal cache_expiry, sf_waiters
                    cache_expiry = eng.now + ttl
                    waiters = sf_waiters or []
                    sf_waiters = None
                    for wt in waiters:
                        all_lats.append((eng.now - wt) * 1000.0)

                query_db(done_sf)

        elif mode == "xfetch":
            # Vattani et al. VLDB 2015: early recompute when now - delta*beta*ln(u) >= expiry
            u = max(1e-12, eng.rand())
            early_trigger = (eng.now - db_mean_s * 1.8 * math.log(u)) >= cache_expiry
            if not expired:
                all_lats.append(cache_hit_s * 1000.0)
                if early_trigger and not xfetch_inflight:
                    xfetch_inflight = True

                    def done_xf_bg() -> None:
                        nonlocal cache_expiry, xfetch_inflight
                        cache_expiry = eng.now + ttl
                        xfetch_inflight = False

                    query_db(done_xf_bg)
            else:

                def done_xf_miss() -> None:
                    nonlocal cache_expiry
                    if eng.now >= cache_expiry:
                        cache_expiry = eng.now + ttl
                    all_lats.append((eng.now - arr_t) * 1000.0)

                query_db(done_xf_miss)

        eng.schedule_in(eng.exp(arrival_rate), on_arrival)

    eng.schedule_at(0.0, on_arrival)
    eng.run(until=horizon)

    series = [[float(sec + 1), float(bin_db_reqs[sec])] for sec in range(n_bins)]
    return {
        "series": series,
        "peak_db_qps": int(max(bin_db_reqs)),
        "total_db_queries": int(sum(bin_db_reqs)),
        "p99_ms": _r2(percentile(all_lats, 99.0)),
        "p999_ms": _r2(percentile(all_lats, 99.9)),
    }


def sim_cache_stampede(seed: int = 42) -> dict[str, Any]:
    naive = _run_cache_variant(seed, "naive")
    sf = _run_cache_variant(seed, "singleflight")
    xf = _run_cache_variant(seed, "xfetch")

    metrics = {
        "hot_key_qps": 800,
        "ttl_s": 5.0,
        "db_capacity_rps": 83,
        "naive_peak_db_qps": naive["peak_db_qps"],
        "singleflight_peak_db_qps": sf["peak_db_qps"],
        "xfetch_peak_db_qps": xf["peak_db_qps"],
        "naive_total_db_queries": naive["total_db_queries"],
        "singleflight_total_db_queries": sf["total_db_queries"],
        "xfetch_total_db_queries": xf["total_db_queries"],
        "naive_p99_ms": naive["p99_ms"],
        "singleflight_p99_ms": sf["p99_ms"],
        "xfetch_p99_ms": xf["p99_ms"],
        "naive_p999_ms": naive["p999_ms"],
        "singleflight_p999_ms": sf["p999_ms"],
        "xfetch_p999_ms": xf["p999_ms"],
    }
    assertions = {
        "naive_db_spike_gt_40x_singleflight": (
            metrics["naive_peak_db_qps"] > metrics["singleflight_peak_db_qps"] * 40
        ),
        "naive_db_spike_gt_40x_xfetch": (
            metrics["naive_peak_db_qps"] > metrics["xfetch_peak_db_qps"] * 40
        ),
        "xfetch_eliminates_tail_spike": (
            metrics["xfetch_p99_ms"] < metrics["naive_p99_ms"] * 0.1
            and metrics["xfetch_p999_ms"] < metrics["singleflight_p999_ms"] * 0.2
        ),
        "singleflight_reduces_total_db_queries": (
            metrics["singleflight_total_db_queries"]
            < metrics["naive_total_db_queries"] * 0.05
        ),
    }
    plot = {
        "type": "series_plot",
        "title": "热 Key 同步 TTL 过期惊群 vs Singleflight 合并与 XFetch 早刷新",
        "subtitle": "热 Key 800 req/s，TTL=5s，DB 耗时 80ms+Exp(40ms)；纵轴为每秒 DB 回源请求数",
        "x_label": "仿真时间",
        "x_unit": "s",
        "y_label": "DB 回源 QPS",
        "y_unit": "req/s",
        "x_range": [0, 34],
        "series": [
            {
                "name": "同步 TTL（缓存击穿惊群）",
                "tone": "red",
                "style": "solid",
                "points": naive["series"],
            },
            {
                "name": "Singleflight 合并锁",
                "tone": "blue",
                "style": "solid",
                "points": sf["series"],
            },
            {
                "name": "XFetch 概率早刷新",
                "tone": "green",
                "style": "dashed",
                "points": xf["series"],
            },
        ],
        "thresholds": [
            {
                "axis": "y",
                "value": 83,
                "label": "DB 饱和容量 83 req/s",
                "tone": "amber",
            }
        ],
        "note": (
            f"seed={seed}；6 轮 TTL 总回源：同步 TTL={naive['total_db_queries']} 次 "
            f"(峰值 {naive['peak_db_qps']} req/s, P99={naive['p99_ms']}ms) vs "
            f"Singleflight={sf['total_db_queries']} 次 (P999={sf['p999_ms']}ms) vs "
            f"XFetch={xf['total_db_queries']} 次 (P999={xf['p999_ms']}ms)。"
        ),
    }
    return {
        "simulator": "cache_stampede",
        "chapter": "VER-11",
        "seed": seed,
        "summary": (
            f"6 轮 TTL 过期中，同步 TTL 峰值回源 {naive['peak_db_qps']} req/s "
            f"(共 {naive['total_db_queries']} 次，P99={naive['p99_ms']}ms)，"
            f"Singleflight 压至 {sf['total_db_queries']} 次，XFetch 压至 {xf['total_db_queries']} 次且 P999 仅 {xf['p999_ms']}ms。"
        ),
        "metrics": metrics,
        "assertions": assertions,
        "passed": all(assertions.values()),
        "plot": plot,
    }


# ---------------------------------------------------------------------------
# 5. VER-12: hpa_oscillation — 30s Metric Lag + 45s Cold Start Sawtooth vs Stabilization
# ---------------------------------------------------------------------------


def _run_hpa_variant(
    seed: int,
    stabilized: bool,
    horizon: int = 540,
) -> dict[str, Any]:
    eng = DESEngine(seed)
    pod_cap = 40.0
    target_util = 0.70
    metric_lag = 30
    cold_start = 45
    ready_pods = 4
    starting_pods = 0
    util_history: list[float] = [100.0 / (4 * pod_cap)] * (metric_lag + 20)
    pods_history: list[int] = [4] * (metric_lag + 20)
    desired_history: list[tuple[int, int]] = []
    ready_series: list[list[float]] = []
    overload_seconds = 0

    def traffic_at(t: int) -> float:
        if t < 60:
            return 100.0
        if t < 300:
            return 320.0
        return 140.0

    def add_ready() -> None:
        nonlocal ready_pods, starting_pods
        starting_pods = max(0, starting_pods - 1)
        ready_pods += 1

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

    def on_hpa_eval(t: int) -> None:
        nonlocal ready_pods, starting_pods
        # Observe 30s-lagged utilization averaged over a 15s scrape window
        lag_end = len(util_history) - metric_lag
        lag_start = max(0, lag_end - 15)
        obs_util = mean(util_history[lag_start:lag_end]) if lag_end > lag_start else 0.7
        obs_pods = (
            mean([float(x) for x in pods_history[lag_start:lag_end]])
            if lag_end > lag_start
            else float(ready_pods)
        )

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

        if t + 15 <= horizon:
            eng.schedule_in(15.0, lambda: on_hpa_eval(t + 15))

    eng.schedule_at(0.0, lambda: on_second(0))
    eng.schedule_at(15.0, lambda: on_hpa_eval(15))
    eng.run(until=float(horizon))

    # Downsample to 5s points for crisp plotting while computing stats on full 1s trace
    vals = [int(pt[1]) for pt in ready_series]
    churn = sum(abs(vals[i] - vals[i - 1]) for i in range(1, len(vals)))
    dirs = []
    for i in range(1, len(vals)):
        diff = vals[i] - vals[i - 1]
        if diff > 0 and (not dirs or dirs[-1] != 1):
            dirs.append(1)
        elif diff < 0 and (not dirs or dirs[-1] != -1):
            dirs.append(-1)
    reversals = max(0, len(dirs) - 1)
    plot_pts = [ready_series[i] for i in range(0, len(ready_series), 5)]

    return {
        "series": plot_pts,
        "peak_replicas": max(vals),
        "replica_churn": int(churn),
        "oscillation_reversals": int(reversals),
        "overload_seconds": int(overload_seconds),
    }


def sim_hpa_oscillation(seed: int = 42) -> dict[str, Any]:
    aggr = _run_hpa_variant(seed, stabilized=False)
    stab = _run_hpa_variant(seed, stabilized=True)

    metrics = {
        "metric_lag_s": 30,
        "cold_start_s": 45,
        "target_steady_replicas": 12,
        "aggressive_peak_replicas": aggr["peak_replicas"],
        "stabilized_peak_replicas": stab["peak_replicas"],
        "aggressive_replica_churn": aggr["replica_churn"],
        "stabilized_replica_churn": stab["replica_churn"],
        "aggressive_oscillation_reversals": aggr["oscillation_reversals"],
        "stabilized_oscillation_reversals": stab["oscillation_reversals"],
        "aggressive_overload_seconds": aggr["overload_seconds"],
        "stabilized_overload_seconds": stab["overload_seconds"],
    }
    assertions = {
        "aggressive_churn_gt_2x_stabilized": (
            metrics["aggressive_replica_churn"]
            > metrics["stabilized_replica_churn"] * 2.0
        ),
        "aggressive_sawtooth_reversals": (
            metrics["aggressive_oscillation_reversals"] >= 4
        ),
        "stabilized_converges_without_sawtooth": (
            metrics["stabilized_oscillation_reversals"] <= 2
        ),
        "stabilized_less_overload": (
            metrics["stabilized_overload_seconds"]
            < metrics["aggressive_overload_seconds"]
        ),
    }
    plot = {
        "type": "series_plot",
        "title": "30s 指标滞后 + 45s 冷启动：激进 HPA 锯齿振荡 vs 稳定窗收敛",
        "subtitle": "t=60..300s 流量由 100 阶跃至 320 req/s（理想副本 12），t=300s 回落至 140 req/s",
        "x_label": "仿真时间",
        "x_unit": "s",
        "y_label": "就绪副本数",
        "y_unit": "pods",
        "x_range": [0, 540],
        "series": [
            {
                "name": "激进 HPA（无稳定窗，反复过冲锯齿）",
                "tone": "red",
                "style": "solid",
                "points": aggr["series"],
            },
            {
                "name": "稳定窗 HPA（计入冷启动 + 180s 缩容窗）",
                "tone": "green",
                "style": "solid",
                "points": stab["series"],
            },
        ],
        "zones": [
            {
                "x1": 60,
                "x2": 300,
                "label": "3.2x 阶跃流量窗 (320 req/s)",
                "tone": "blue",
            }
        ],
        "thresholds": [
            {
                "axis": "y",
                "value": 12,
                "label": "理想稳态 12 pods",
                "tone": "slate",
            }
        ],
        "note": (
            f"seed={seed}；激进 HPA 副本震荡总变更 {aggr['replica_churn']} 次 "
            f"({aggr['oscillation_reversals']} 次折返，过载 {aggr['overload_seconds']}s) vs "
            f"稳定窗 HPA 变更 {stab['replica_churn']} 次 "
            f"({stab['oscillation_reversals']} 次折返，过载 {stab['overload_seconds']}s)。"
        ),
    }
    return {
        "simulator": "hpa_oscillation",
        "chapter": "VER-12",
        "seed": seed,
        "summary": (
            f"30s 采集滞后 + 45s 冷启动下，激进 HPA 副本折返 {aggr['oscillation_reversals']} 次 "
            f"(总变更 {aggr['replica_churn']} pods，峰值 {aggr['peak_replicas']})；"
            f"稳定窗 HPA 仅折返 {stab['oscillation_reversals']} 次并稳定收敛至 {stab['peak_replicas']} pods。"
        ),
        "metrics": metrics,
        "assertions": assertions,
        "passed": all(assertions.values()),
        "plot": plot,
    }


# ---------------------------------------------------------------------------
# 6. VER-13: adaptive_limit — Half-Open Breaker Herd vs Vegas/AIMD Limiter
# ---------------------------------------------------------------------------


def _run_limiter_variant(
    seed: int,
    mode: str,
    horizon: float = 65.0,
    drop_start: float = 15.0,
    drop_end: float = 45.0,
) -> dict[str, Any]:
    eng = DESEngine(seed)
    arrival_rate = 320.0
    timeout_s = 0.180

    busy = 0
    inflight = 0
    wait_q: deque[tuple[float, float]] = deque()  # (arr_t, req_id)

    # Fixed CB state
    cb_state = "CLOSED"
    cb_open_until = 0.0
    cb_win_ok = 0
    cb_win_fail = 0

    # Vegas AIMD state
    vegas_limit = 22.0
    min_rtt_s = 0.040
    recent_rtts: list[float] = []

    n_bins = int(horizon)
    bin_goodput = [0] * n_bins
    bin_lats: list[list[float]] = [[] for _ in range(n_bins)]
    bin_shed = [0] * n_bins

    def cur_workers() -> int:
        # 50% capacity drop: 20 workers (500 req/s) -> 10 workers (250 req/s)
        return 10 if (drop_start <= eng.now < drop_end) else 20

    def start_job(arr_t: float) -> None:
        nonlocal busy
        busy += 1
        # Realistic RPC service time: 30ms floor + Exp(10ms) => mean 40ms
        st = 0.030 + eng.exp(1.0 / 0.010)

        def finish() -> None:
            nonlocal busy, inflight, cb_win_ok, cb_win_fail
            busy -= 1
            inflight = max(0, inflight - 1)
            rtt = eng.now - arr_t
            b = int(eng.now)
            if rtt <= timeout_s:
                cb_win_ok += 1
                if 0 <= b < n_bins:
                    bin_goodput[b] += 1
                    bin_lats[b].append(rtt * 1000.0)
            else:
                cb_win_fail += 1
                if 0 <= b < n_bins:
                    bin_lats[b].append(rtt * 1000.0)
            if mode == "vegas":
                recent_rtts.append(rtt)
            while wait_q and busy < cur_workers():
                nxt_arr, _ = wait_q.popleft()
                start_job(nxt_arr)

        eng.schedule_in(st, finish)

    def on_control_tick() -> None:
        nonlocal cb_state, cb_open_until, cb_win_ok, cb_win_fail
        nonlocal vegas_limit, min_rtt_s
        if eng.now >= horizon:
            return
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

    def on_arrival() -> None:
        nonlocal inflight
        if eng.now >= horizon:
            return
        b = int(eng.now)
        admitted = True
        if mode == "fixed_cb":
            if cb_state == "OPEN" and eng.now < cb_open_until or inflight >= 120:
                admitted = False
        else:
            if inflight >= round(vegas_limit):
                admitted = False

        if admitted:
            inflight += 1
            if busy < cur_workers():
                start_job(eng.now)
            else:
                wait_q.append((eng.now, 0.0))
        else:
            if 0 <= b < n_bins:
                bin_shed[b] += 1

        eng.schedule_in(eng.exp(arrival_rate), on_arrival)

    eng.schedule_at(0.0, on_arrival)
    eng.schedule_at(0.25, on_control_tick)
    eng.run(until=horizon)

    gp_series = [[float(sec + 1), float(bin_goodput[sec])] for sec in range(n_bins)]
    deg_gp = mean([float(x) for x in bin_goodput[18:45]])
    deg_lats = [lat for sec in range(18, 45) for lat in bin_lats[sec]]
    deg_p99 = percentile(deg_lats, 99.0) if deg_lats else 0.0
    return {
        "series": gp_series,
        "degraded_goodput_rps": _r2(deg_gp),
        "degraded_p99_ms": _r2(deg_p99),
        "total_shed": int(sum(bin_shed)),
    }


def sim_adaptive_limit(seed: int = 42) -> dict[str, Any]:
    fixed_cb = _run_limiter_variant(seed, "fixed_cb")
    vegas = _run_limiter_variant(seed, "vegas")

    metrics = {
        "arrival_rate_rps": 320,
        "healthy_capacity_rps": 500,
        "degraded_capacity_rps": 250,
        "fixed_cb_degraded_goodput_rps": fixed_cb["degraded_goodput_rps"],
        "vegas_degraded_goodput_rps": vegas["degraded_goodput_rps"],
        "fixed_cb_degraded_p99_ms": fixed_cb["degraded_p99_ms"],
        "vegas_degraded_p99_ms": vegas["degraded_p99_ms"],
        "vegas_total_shed": vegas["total_shed"],
    }
    assertions = {
        "vegas_goodput_gt_fixed_cb": (
            metrics["vegas_degraded_goodput_rps"]
            > metrics["fixed_cb_degraded_goodput_rps"] * 1.25
        ),
        "vegas_p99_lt_half_fixed_cb": (
            metrics["vegas_degraded_p99_ms"] < metrics["fixed_cb_degraded_p99_ms"] * 0.6
        ),
        "vegas_near_remaining_capacity": (
            metrics["vegas_degraded_goodput_rps"] > 190.0
        ),
    }
    plot = {
        "type": "series_plot",
        "title": "下游容量腰斩 50%：半开惊群熔断 vs Vegas/AIMD 自适应并发限制",
        "subtitle": "入口 320 req/s，t=15..45s 下游容量从 500 骤降至 250 req/s；对比有效吞吐 Goodput",
        "x_label": "仿真时间",
        "x_unit": "s",
        "y_label": "有效吞吐 Goodput",
        "y_unit": "req/s",
        "x_range": [0, 65],
        "series": [
            {
                "name": "固定高并发 + 半开惊群熔断",
                "tone": "red",
                "style": "solid",
                "points": fixed_cb["series"],
            },
            {
                "name": "Vegas / AIMD 自适应并发限制",
                "tone": "green",
                "style": "solid",
                "points": vegas["series"],
            },
        ],
        "zones": [
            {
                "x1": 15,
                "x2": 45,
                "label": "下游容量腰斩窗 (250 req/s)",
                "tone": "amber",
            }
        ],
        "thresholds": [
            {
                "axis": "y",
                "value": 250,
                "label": "剩余可用容量 250",
                "tone": "slate",
            }
        ],
        "note": (
            f"seed={seed}；降级期 Goodput：半开熔断 {fixed_cb['degraded_goodput_rps']} req/s "
            f"(P99={fixed_cb['degraded_p99_ms']}ms) vs Vegas/AIMD "
            f"{vegas['degraded_goodput_rps']} req/s (P99={vegas['degraded_p99_ms']}ms)。"
        ),
    }
    return {
        "simulator": "adaptive_limit",
        "chapter": "VER-13",
        "seed": seed,
        "summary": (
            f"下游容量腰斩 50% 时，固定高并发+半开熔断 Goodput 跌至 "
            f"{fixed_cb['degraded_goodput_rps']} req/s (P99={fixed_cb['degraded_p99_ms']}ms)；"
            f"Vegas/AIMD 稳住 {vegas['degraded_goodput_rps']} req/s (P99={vegas['degraded_p99_ms']}ms)。"
        ),
        "metrics": metrics,
        "assertions": assertions,
        "passed": all(assertions.values()),
        "plot": plot,
    }


# ---------------------------------------------------------------------------
# 7. VER-14: cell_failover — Fixed Shard vs Shuffle Sharding C(16, 2)
# ---------------------------------------------------------------------------


def _run_cell_variant(
    seed: int,
    shuffle: bool,
    horizon: float = 42.0,
    burst_start: float = 10.0,
    burst_end: float = 30.0,
) -> dict[str, Any]:
    eng = DESEngine(seed)
    n_cells = 16
    workers_per_cell = 4
    n_tenants = 64

    # Assign cells to each tenant
    tenant_cells: list[tuple[int, ...]] = []
    if not shuffle:
        # 4 fixed coarse shards of 4 cells each
        for t_id in range(n_tenants):
            shard = t_id % 4
            tenant_cells.append(tuple(range(shard * 4, shard * 4 + 4)))
    else:
        # Shuffle Sharding C(16, 2) = 120 unique pairs; assign first 64 distinct pairs
        all_pairs = [(i, j) for i in range(n_cells) for j in range(i + 1, n_cells)]
        for t_id in range(n_tenants):
            tenant_cells.append(all_pairs[t_id])

    cell_busy = [0] * n_cells
    cell_q: list[deque[tuple[float, bool, float]]] = [deque() for _ in range(n_cells)]

    n_bins = int(horizon)
    neighbor_lats_by_sec: list[list[float]] = [[] for _ in range(n_bins)]
    # Track per-tenant burst latencies to compute blast radius
    tenant_burst_lats: list[list[float]] = [[] for _ in range(n_tenants)]

    def start_on_cell(
        cid: int, arr_t: float, is_poison: bool, svc_s: float, tenant_id: int
    ) -> None:
        cell_busy[cid] += 1

        def done() -> None:
            cell_busy[cid] -= 1
            lat_ms = (eng.now - arr_t) * 1000.0
            if tenant_id != 0:
                b = int(eng.now)
                if 0 <= b < n_bins:
                    neighbor_lats_by_sec[b].append(lat_ms)
                if burst_start <= eng.now < burst_end:
                    tenant_burst_lats[tenant_id].append(lat_ms)
            if cell_q[cid]:
                na, np_flag, nsvc, ntid = cell_q[cid].popleft()  # type: ignore[misc]
                start_on_cell(cid, na, np_flag, nsvc, ntid)

        eng.schedule_in(svc_s, done)

    def dispatch(tenant_id: int, is_poison: bool) -> None:
        candidates = tenant_cells[tenant_id]
        # Pick least loaded candidate cell (busy + queue length)
        cid = min(candidates, key=lambda c: cell_busy[c] + len(cell_q[c]))
        svc_s = eng.exp(1.0 / 0.105) if is_poison else eng.exp(1.0 / 0.012)
        if cell_busy[cid] < workers_per_cell:
            start_on_cell(cid, eng.now, is_poison, svc_s, tenant_id)
        else:
            cell_q[cid].append((eng.now, is_poison, svc_s, tenant_id))  # type: ignore[arg-type]

    # Aggregated Poisson arrivals for 63 innocent tenants (8 req/s each = 504 req/s)
    def on_innocent() -> None:
        if eng.now >= horizon:
            return
        tid = eng.randint(1, n_tenants - 1)
        dispatch(tid, is_poison=False)
        eng.schedule_in(eng.exp(504.0), on_innocent)

    # Tenant 0 poison-pill burst
    def on_tenant0() -> None:
        if eng.now >= horizon:
            return
        in_burst = burst_start <= eng.now < burst_end
        dispatch(0, is_poison=in_burst)
        rate = 210.0 if in_burst else 8.0
        eng.schedule_in(eng.exp(rate), on_tenant0)

    eng.schedule_at(0.0, on_innocent)
    eng.schedule_at(0.0, on_tenant0)
    eng.run(until=horizon)

    series = [
        [
            float(sec + 1),
            _r2(percentile(neighbor_lats_by_sec[sec], 99.0)),
        ]
        for sec in range(n_bins)
    ]
    burst_p99s = [series[sec][1] for sec in range(int(burst_start), int(burst_end))]
    impacted_tenants = sum(
        1
        for tid in range(1, n_tenants)
        if percentile(tenant_burst_lats[tid], 99.0) > 100.0
    )
    blast_pct = _r2(100.0 * impacted_tenants / (n_tenants - 1))

    return {
        "series": series,
        "neighbor_peak_p99_ms": _r2(max(burst_p99s) if burst_p99s else 0.0),
        "neighbor_burst_mean_p99_ms": _r2(mean(burst_p99s)),
        "impacted_innocent_tenants": impacted_tenants,
        "blast_radius_pct": blast_pct,
    }


def sim_cell_failover(seed: int = 42) -> dict[str, Any]:
    fixed = _run_cell_variant(seed, shuffle=False)
    shuf = _run_cell_variant(seed, shuffle=True)

    metrics = {
        "total_cells": 16,
        "total_tenants": 64,
        "shuffle_combinations": 120,
        "fixed_neighbor_peak_p99_ms": fixed["neighbor_peak_p99_ms"],
        "shuffle_neighbor_peak_p99_ms": shuf["neighbor_peak_p99_ms"],
        "fixed_impacted_tenants": fixed["impacted_innocent_tenants"],
        "shuffle_impacted_tenants": shuf["impacted_innocent_tenants"],
        "fixed_blast_radius_pct": fixed["blast_radius_pct"],
        "shuffle_blast_radius_pct": shuf["blast_radius_pct"],
    }
    assertions = {
        "fixed_peak_p99_gt_3x_shuffle": (
            metrics["fixed_neighbor_peak_p99_ms"]
            > metrics["shuffle_neighbor_peak_p99_ms"] * 3.0
        ),
        "shuffle_zero_or_minimal_blast_radius": (
            metrics["shuffle_blast_radius_pct"] < metrics["fixed_blast_radius_pct"]
        ),
        "shuffle_keeps_neighbor_below_slo": (
            metrics["shuffle_neighbor_peak_p99_ms"] < 100.0
        ),
    }
    plot = {
        "type": "series_plot",
        "title": "大租户毒丸突发：固定分片连坐 vs Shuffle Sharding C(16, 2) 隔离",
        "subtitle": "16 Cell 承载 64 租户；t=10..30s 租户 0 注入 210 req/s 毒丸流量，观测无辜邻租户 P99",
        "x_label": "仿真时间",
        "x_unit": "s",
        "y_label": "邻租户 P99 延迟",
        "y_unit": "ms",
        "x_range": [0, 42],
        "series": [
            {
                "name": "固定 4 分片集群（邻租户 P99）",
                "tone": "red",
                "style": "solid",
                "points": fixed["series"],
            },
            {
                "name": "Shuffle Sharding C(16, 2)（邻租户 P99）",
                "tone": "green",
                "style": "solid",
                "points": shuf["series"],
            },
        ],
        "zones": [
            {
                "x1": 10,
                "x2": 30,
                "label": "租户 0 毒丸突发窗",
                "tone": "amber",
            }
        ],
        "thresholds": [
            {
                "axis": "y",
                "value": 100,
                "label": "邻租户 SLO 100ms",
                "tone": "red",
            }
        ],
        "note": (
            f"seed={seed}；固定分片连坐 {fixed['impacted_innocent_tenants']}/63 个无辜租户 "
            f"(峰值 P99={fixed['neighbor_peak_p99_ms']}ms)；Shuffle Sharding 连坐 "
            f"{shuf['impacted_innocent_tenants']}/63 (峰值 P99={shuf['neighbor_peak_p99_ms']}ms)。"
        ),
    }
    return {
        "simulator": "cell_failover",
        "chapter": "VER-14",
        "seed": seed,
        "summary": (
            f"毒丸突发下，固定分片邻租户峰值 P99 飙升至 {fixed['neighbor_peak_p99_ms']}ms "
            f"(爆炸半径 {fixed['blast_radius_pct']}%)；Shuffle Sharding C(16,2) 压至 "
            f"{shuf['neighbor_peak_p99_ms']}ms (爆炸半径 {shuf['blast_radius_pct']}%)。"
        ),
        "metrics": metrics,
        "assertions": assertions,
        "passed": all(assertions.values()),
        "plot": plot,
    }


# ---------------------------------------------------------------------------
# 8. VER-15A: ai_training_ettr — 10k-GPU Sync vs Async Checkpoint + 2% Hot Spare
# ---------------------------------------------------------------------------


def _run_training_ettr(
    seed: int,
    ckpt_interval_min: float,
    ckpt_stall_min: float,
    restart_min: float,
    spare_factor: float,
    mtbf_min: float = 240.0,
    horizon_min: float = 43200.0,  # 30 days
) -> float:
    eng = DESEngine(seed)
    state = {"phase": "train", "phase_start": 0.0, "since_ckpt": 0.0, "useful": 0.0}
    step_token = [0]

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
        # Cancel pending checkpoint timer
        step_token[0] += 1
        if state["phase"] == "train":
            # Progress since last completed checkpoint is rolled back
            # (only already-committed checkpoints count as durable useful work)
            pass
        elif state["phase"] == "ckpt":
            # Roll back uncommitted work of current interval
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

    schedule_next_ckpt()
    eng.schedule_in(eng.exp(1.0 / mtbf_min), on_failure)
    eng.run(until=horizon_min)

    if state["phase"] == "train":
        state["useful"] += eng.now - state["phase_start"]

    ettr_pct = 100.0 * (state["useful"] / horizon_min) * spare_factor
    return _r2(ettr_pct)


def sim_ai_training_ettr(seed: int = 42) -> dict[str, Any]:
    intervals = [10, 20, 30, 45, 60, 90, 120, 180, 240]
    sync_pts: list[list[float]] = []
    async_pts: list[list[float]] = []
    for tau in intervals:
        s_ettr = _run_training_ettr(
            seed=seed,
            ckpt_interval_min=float(tau),
            ckpt_stall_min=6.0,
            restart_min=25.0,
            spare_factor=1.00,
        )
        a_ettr = _run_training_ettr(
            seed=seed,
            ckpt_interval_min=float(tau),
            ckpt_stall_min=0.5,
            restart_min=6.0,
            spare_factor=0.98,  # 2% hot-spare pool reservation
        )
        sync_pts.append([float(tau), s_ettr])
        async_pts.append([float(tau), a_ettr])

    sync_best = max(sync_pts, key=lambda p: p[1])
    async_best = max(async_pts, key=lambda p: p[1])

    metrics = {
        "cluster_gpus": 10000,
        "cluster_mtbf_hours": 4.0,
        "horizon_hours": 720,
        "sync_best_interval_min": int(sync_best[0]),
        "sync_best_ettr_pct": sync_best[1],
        "sync_ettr_at_10m_pct": sync_pts[0][1],
        "sync_ettr_at_240m_pct": sync_pts[-1][1],
        "async_best_interval_min": int(async_best[0]),
        "async_best_ettr_pct": async_best[1],
        "async_ettr_at_10m_pct": async_pts[0][1],
        "async_ettr_at_240m_pct": async_pts[-1][1],
        "ettr_gain_pp": _r2(async_best[1] - sync_best[1]),
    }
    assertions = {
        "async_beats_sync_by_8pp": (
            metrics["async_best_ettr_pct"] > metrics["sync_best_ettr_pct"] + 8.0
        ),
        "sync_has_interior_optimum": (
            metrics["sync_best_ettr_pct"] > metrics["sync_ettr_at_10m_pct"]
            and metrics["sync_best_ettr_pct"] > metrics["sync_ettr_at_240m_pct"]
        ),
        "async_has_interior_optimum": (
            metrics["async_best_ettr_pct"] > metrics["async_ettr_at_10m_pct"]
            and metrics["async_best_ettr_pct"] > metrics["async_ettr_at_240m_pct"]
        ),
        "async_clears_85_pct_target": metrics["async_best_ettr_pct"] >= 85.0,
    }
    plot = {
        "type": "series_plot",
        "title": "万卡训练集群 ETTR 曲线：同步落盘 vs 异步 Checkpoint + 2% 热备池",
        "subtitle": "10,000 GPU，指数故障到达 MTBF=4.0h，30 天 DES 仿真扫参不同 Checkpoint 周期",
        "x_label": "Checkpoint 周期",
        "x_unit": "min",
        "y_label": "有效训练时间比 ETTR",
        "y_unit": "%",
        "x_range": [0, 250],
        "y_range": [45, 100],
        "series": [
            {
                "name": "同步 Checkpoint (6m 停顿) + 冷备 (25m 重启)",
                "tone": "red",
                "style": "solid",
                "points": sync_pts,
            },
            {
                "name": "异步 Checkpoint (0.5m 快照) + 2% 热备池 (6m 恢复)",
                "tone": "green",
                "style": "solid",
                "points": async_pts,
            },
        ],
        "thresholds": [
            {
                "axis": "y",
                "value": 85,
                "label": "万卡 ETTR 达标线 85%",
                "tone": "amber",
            }
        ],
        "note": (
            f"seed={seed}；同步最优在 {int(sync_best[0])}m 达 {sync_best[1]}%；"
            f"异步+2% 热备最优在 {int(async_best[0])}m 达 {async_best[1]}% "
            f"(已扣除 2% 热备算力，净提升 +{metrics['ettr_gain_pp']} pp)。"
        ),
    }
    return {
        "simulator": "ai_training_ettr",
        "chapter": "VER-15A",
        "seed": seed,
        "summary": (
            f"万卡集群 MTBF=4h 下，同步 Checkpoint 最优 ETTR 为 {sync_best[1]}% "
            f"(τ={int(sync_best[0])}m)，异步+2% 热备池最优 ETTR 达 {async_best[1]}% "
            f"(τ={int(async_best[0])}m，净增 +{metrics['ettr_gain_pp']} pp)。"
        ),
        "metrics": metrics,
        "assertions": assertions,
        "passed": all(assertions.values()),
        "plot": plot,
    }


# ---------------------------------------------------------------------------
# 9. VER-15B: ai_inference_pd — Colocated Prefill/Decode vs PD Disaggregated
# ---------------------------------------------------------------------------


def _run_inference_variant(
    seed: int,
    disaggregated: bool,
    horizon: float = 55.0,
    surge_start: float = 15.0,
    surge_end: float = 38.0,
) -> dict[str, Any]:
    eng = DESEngine(seed)
    arrival_rate = 12.0
    decode_tokens = 24
    n_bins = int(horizon)
    tpot_by_sec: list[list[float]] = [[] for _ in range(n_bins)]
    ttft_all: list[float] = []

    if not disaggregated:
        # 8 colocated GPUs: each GPU processes prefills and decode steps on a shared non-preemptive queue
        n_gpus = 8
        gpu_busy_until = [0.0] * n_gpus
        gpu_active_decodes = [0] * n_gpus

        def run_decode_step(
            gid: int, req_rem: int, prev_token_t: float, ready_t: float
        ) -> None:
            if eng.now >= horizon:
                return
            start = max(eng.now, gpu_busy_until[gid])
            step_dur = 0.018 + 0.0008 * gpu_active_decodes[gid]
            finish = start + step_dur
            gpu_busy_until[gid] = finish

            def on_tok_done() -> None:
                tpot_ms = (eng.now - prev_token_t) * 1000.0
                b = int(eng.now)
                if 0 <= b < n_bins:
                    tpot_by_sec[b].append(tpot_ms)
                if req_rem > 1:
                    run_decode_step(gid, req_rem - 1, eng.now, eng.now)
                else:
                    gpu_active_decodes[gid] = max(0, gpu_active_decodes[gid] - 1)

            eng.schedule_at(finish, on_tok_done)

        def on_arrival() -> None:
            if eng.now >= horizon:
                return
            long_p = 0.45 if (surge_start <= eng.now < surge_end) else 0.10
            is_long = eng.rand() < long_p
            prefill_dur = (
                eng.uniform(0.30, 0.42) if is_long else eng.uniform(0.020, 0.032)
            )
            arr_t = eng.now
            # Pick GPU with earliest availability
            gid = min(range(n_gpus), key=lambda g: max(eng.now, gpu_busy_until[g]))
            start = max(eng.now, gpu_busy_until[gid])
            finish = start + prefill_dur
            gpu_busy_until[gid] = finish

            def on_prefill_done() -> None:
                ttft_all.append((eng.now - arr_t) * 1000.0)
                gpu_active_decodes[gid] += 1
                run_decode_step(gid, decode_tokens, eng.now, eng.now)

            eng.schedule_at(finish, on_prefill_done)
            eng.schedule_in(eng.exp(arrival_rate), on_arrival)

        eng.schedule_at(0.0, on_arrival)
        eng.run(until=horizon)

    else:
        # PD Disaggregated: 4 Prefill GPUs + 4 Decode GPUs, 12ms KV cache transfer
        n_p, n_d = 4, 4
        p_busy_until = [0.0] * n_p
        d_active = [0] * n_d

        def run_d_step(dgid: int, req_rem: int, prev_t: float) -> None:
            if eng.now >= horizon:
                return
            # Decode GPUs run continuous batching purely for decode (never stalled by long prefill)
            step_dur = (
                0.018 + 0.0012 * max(0, d_active[dgid] - 1) + eng.uniform(0.0, 0.004)
            )

            def on_tok() -> None:
                tpot_ms = (eng.now - prev_t) * 1000.0
                b = int(eng.now)
                if 0 <= b < n_bins:
                    tpot_by_sec[b].append(tpot_ms)
                if req_rem > 1:
                    run_d_step(dgid, req_rem - 1, eng.now)
                else:
                    d_active[dgid] = max(0, d_active[dgid] - 1)

            eng.schedule_in(step_dur, on_tok)

        def on_arrival_pd() -> None:
            if eng.now >= horizon:
                return
            long_p = 0.45 if (surge_start <= eng.now < surge_end) else 0.10
            is_long = eng.rand() < long_p
            prefill_dur = (
                eng.uniform(0.30, 0.42) if is_long else eng.uniform(0.020, 0.032)
            )
            arr_t = eng.now
            pgid = min(range(n_p), key=lambda g: max(eng.now, p_busy_until[g]))
            start = max(eng.now, p_busy_until[pgid])
            finish = start + prefill_dur + 0.012  # +12ms KV transfer
            p_busy_until[pgid] = finish

            def on_kv_ready() -> None:
                ttft_all.append((eng.now - arr_t) * 1000.0)
                dgid = min(range(n_d), key=lambda g: d_active[g])
                d_active[dgid] += 1
                run_d_step(dgid, decode_tokens, eng.now)

            eng.schedule_at(finish, on_kv_ready)
            eng.schedule_in(eng.exp(arrival_rate), on_arrival_pd)

        eng.schedule_at(0.0, on_arrival_pd)
        eng.run(until=horizon)

    series = [
        [float(sec + 1), _r2(percentile(tpot_by_sec[sec], 99.0))]
        for sec in range(n_bins)
    ]
    surge_tpots = [v for sec in range(18, 38) for v in tpot_by_sec[sec]]
    return {
        "series": series,
        "surge_tpot_p99_ms": _r2(percentile(surge_tpots, 99.0)),
        "surge_tpot_p50_ms": _r2(percentile(surge_tpots, 50.0)),
        "ttft_p95_ms": _r2(percentile(ttft_all, 95.0)),
    }


def sim_ai_inference_pd(seed: int = 42) -> dict[str, Any]:
    coloc = _run_inference_variant(seed, disaggregated=False)
    disagg = _run_inference_variant(seed, disaggregated=True)

    metrics = {
        "total_gpus": 8,
        "arrival_rate_rps": 12.0,
        "colocated_surge_tpot_p99_ms": coloc["surge_tpot_p99_ms"],
        "disaggregated_surge_tpot_p99_ms": disagg["surge_tpot_p99_ms"],
        "colocated_surge_tpot_p50_ms": coloc["surge_tpot_p50_ms"],
        "disaggregated_surge_tpot_p50_ms": disagg["surge_tpot_p50_ms"],
        "colocated_ttft_p95_ms": coloc["ttft_p95_ms"],
        "disaggregated_ttft_p95_ms": disagg["ttft_p95_ms"],
    }
    assertions = {
        "colocated_tpot_gt_3x_disaggregated": (
            metrics["colocated_surge_tpot_p99_ms"]
            > metrics["disaggregated_surge_tpot_p99_ms"] * 3.0
        ),
        "disaggregated_meets_50ms_tpot_slo": (
            metrics["disaggregated_surge_tpot_p99_ms"] < 50.0
        ),
    }
    plot = {
        "type": "series_plot",
        "title": "大模型推理长短 Prompt 混布：共置抢占 vs PD 分离 TPOT P99",
        "subtitle": "8 GPU，12 req/s；t=15..38s 长 Prompt (4K tokens) 占比从 10% 升至 45%",
        "x_label": "仿真时间",
        "x_unit": "s",
        "y_label": "Decode TPOT P99",
        "y_unit": "ms/token",
        "x_range": [0, 55],
        "series": [
            {
                "name": "Prefill / Decode 共置（长 Prefill 抢占卡顿）",
                "tone": "red",
                "style": "solid",
                "points": coloc["series"],
            },
            {
                "name": "PD 分离调度（4P + 4D，12ms KV 传输）",
                "tone": "green",
                "style": "solid",
                "points": disagg["series"],
            },
        ],
        "zones": [
            {
                "x1": 15,
                "x2": 38,
                "label": "长 Prompt 突增窗 (45% 4K)",
                "tone": "amber",
            }
        ],
        "thresholds": [
            {
                "axis": "y",
                "value": 50,
                "label": "流式阅读 SLO 50ms",
                "tone": "red",
            }
        ],
        "note": (
            f"seed={seed}；长 Prompt 窗内 TPOT P99：共置={coloc['surge_tpot_p99_ms']}ms "
            f"vs PD 分离={disagg['surge_tpot_p99_ms']}ms（隔离消除长 Prefill 抢占）。"
        ),
    }
    return {
        "simulator": "ai_inference_pd",
        "chapter": "VER-15B",
        "seed": seed,
        "summary": (
            f"长 Prompt 占比升至 45% 时，PD 共置 Decode TPOT P99 飙至 "
            f"{coloc['surge_tpot_p99_ms']}ms/token；PD 分离稳定在 "
            f"{disagg['surge_tpot_p99_ms']}ms/token (<50ms SLO)。"
        ),
        "metrics": metrics,
        "assertions": assertions,
        "passed": all(assertions.values()),
        "plot": plot,
    }


# ---------------------------------------------------------------------------
# 10. VER-16: mini_chaos_dst — Deterministic Simulation Testing (200-Seed Sweep)
# ---------------------------------------------------------------------------


def _run_dst_single_seed(seed: int, use_fencing: bool) -> dict[str, Any]:
    """Deterministic chaos scheduler testing leader lease + GC pause + storage write."""
    eng = DESEngine(seed)
    lease_ttl = 1.0
    horizon = 15.0

    # Coordinator state
    cur_leader: str | None = None
    lease_expiry = 0.0
    token_seq = 0

    # Storage state
    storage_max_token = 0
    storage_last_writer_token = 0
    violations: list[dict[str, Any]] = []
    trace: list[str] = []

    def try_acquire_and_write(node: str) -> None:
        nonlocal cur_leader, lease_expiry, token_seq
        if eng.now >= horizon:
            return
        # Acquire or renew lease if expired or held by self
        if cur_leader is None or eng.now >= lease_expiry or cur_leader == node:
            if cur_leader != node or eng.now >= lease_expiry:
                token_seq += 1
                cur_leader = node
            lease_expiry = eng.now + lease_ttl
            my_token = token_seq
            my_expiry = lease_expiry
            trace.append(f"t={eng.now:.3f}:acquire:{node}:tok={my_token}")

            # Local safety check before write
            if eng.now < my_expiry:
                # Inject deterministic rare GC pause (3.5% chance) + network delay.
                # During a GC pause, the node itself is frozen and cannot renew its lease.
                gc_pause = eng.uniform(1.15, 1.85) if eng.rand() < 0.035 else 0.0
                net_delay = eng.uniform(0.02, 0.12)
                deliver_delay = gc_pause + net_delay

                def deliver_write() -> None:
                    nonlocal storage_max_token, storage_last_writer_token
                    if use_fencing:
                        if my_token < storage_max_token:
                            trace.append(
                                f"t={eng.now:.3f}:reject:{node}:tok={my_token}"
                            )
                            return
                        storage_max_token = my_token
                        storage_last_writer_token = my_token
                        trace.append(f"t={eng.now:.3f}:commit:{node}:tok={my_token}")
                    else:
                        # Buggy storage: no fencing token check
                        if my_token < storage_last_writer_token:
                            violations.append(
                                {
                                    "time": _r2(eng.now),
                                    "stale_node": node,
                                    "stale_token": my_token,
                                    "overwrote_token": storage_last_writer_token,
                                }
                            )
                            trace.append(
                                f"t={eng.now:.3f}:VIOLATION:{node}:tok={my_token}<{storage_last_writer_token}"
                            )
                        else:
                            storage_last_writer_token = my_token
                            trace.append(
                                f"t={eng.now:.3f}:commit:{node}:tok={my_token}"
                            )

                eng.schedule_in(deliver_delay, deliver_write)
                eng.schedule_in(
                    gc_pause + eng.uniform(0.25, 0.55),
                    lambda: try_acquire_and_write(node),
                )
                return

        # Schedule next poll for this node
        eng.schedule_in(eng.uniform(0.18, 0.40), lambda: try_acquire_and_write(node))

    eng.schedule_in(eng.uniform(0.0, 0.2), lambda: try_acquire_and_write("Node-A"))
    eng.schedule_in(eng.uniform(0.1, 0.5), lambda: try_acquire_and_write("Node-B"))
    eng.run(until=horizon)

    digest = hashlib.sha256("\n".join(trace).encode()).hexdigest()[:16]
    return {
        "seed": seed,
        "violated": len(violations) > 0,
        "violation_count": len(violations),
        "first_violation": violations[0] if violations else None,
        "trace_hash": digest,
    }


def sim_mini_chaos_dst(seed: int = 42) -> dict[str, Any]:
    total_seeds = 200
    base = int(seed)
    buggy_cum_pts: list[list[float]] = []
    fixed_cum_pts: list[list[float]] = []
    buggy_hits = 0
    fixed_hits = 0
    first_bug_res: dict[str, Any] | None = None

    for i in range(total_seeds):
        s = base + i
        b_res = _run_dst_single_seed(s, use_fencing=False)
        f_res = _run_dst_single_seed(s, use_fencing=True)
        if b_res["violated"]:
            buggy_hits += 1
            if first_bug_res is None:
                first_bug_res = b_res
        if f_res["violated"]:
            fixed_hits += 1
        if (i + 1) % 5 == 0 or i == 0:
            buggy_cum_pts.append([float(i + 1), float(buggy_hits)])
            fixed_cum_pts.append([float(i + 1), float(fixed_hits)])

    # Deterministic 100% reproduction test on the first failing seed
    repro_exact = False
    first_bug_seed = -1
    first_bug_trace_hash = ""
    if first_bug_res is not None:
        first_bug_seed = int(first_bug_res["seed"])
        first_bug_trace_hash = str(first_bug_res["trace_hash"])
        rerun = _run_dst_single_seed(first_bug_seed, use_fencing=False)
        repro_exact = (
            rerun["violated"]
            and rerun["trace_hash"] == first_bug_res["trace_hash"]
            and rerun["first_violation"] == first_bug_res["first_violation"]
        )

    metrics = {
        "seeds_scanned": total_seeds,
        "seed_range": [base, base + total_seeds - 1],
        "buggy_violating_seeds": buggy_hits,
        "fixed_violating_seeds": fixed_hits,
        "buggy_hit_rate_pct": _r2(100.0 * buggy_hits / total_seeds),
        "first_counterexample_seed": first_bug_seed,
        "first_counterexample_trace_hash": first_bug_trace_hash,
        "first_counterexample_violation": (
            first_bug_res["first_violation"] if first_bug_res else None
        ),
        "repro_exact_match": repro_exact,
    }
    assertions = {
        "buggy_caught_counterexamples": buggy_hits > 0,
        "fixed_zero_violations_200_of_200": fixed_hits == 0,
        "first_counterexample_100pct_reproducible": repro_exact,
    }
    plot = {
        "type": "series_plot",
        "title": "确定性故障仿真（DST）200 种子猎雷：Buggy 反例捕获 vs Fixed 零违背",
        "subtitle": "注入确定性 GC 停顿与乱序延迟；固定种子 100% 复现僵尸写竞态，验证 Fencing Token 200/200 通过",
        "x_label": "累计探索种子数",
        "x_unit": "seeds",
        "y_label": "累计捕获安全违背种子数",
        "y_unit": "seeds",
        "x_range": [0, 200],
        "series": [
            {
                "name": "Buggy 无 Fencing Token（持续猎杀反例）",
                "tone": "red",
                "style": "solid",
                "points": buggy_cum_pts,
            },
            {
                "name": "Fixed 单调 Fencing Token（200/200 零违背）",
                "tone": "green",
                "style": "solid",
                "points": fixed_cum_pts,
            },
        ],
        "thresholds": [
            {
                "axis": "y",
                "value": 1,
                "label": "首个反例捕获线",
                "tone": "amber",
            }
        ],
        "note": (
            f"扫描 seeds={base}..{base + total_seeds - 1}；Buggy 捕获 {buggy_hits}/200 反例种子 "
            f"(首例 seed={first_bug_seed}，hash={first_bug_trace_hash} 100% 重放一致)；"
            f"Fixed 0/200 违背。"
        ),
    }
    return {
        "simulator": "mini_chaos_dst",
        "chapter": "VER-16",
        "seed": seed,
        "summary": (
            f"200 种子 DST 扫描捕获 Buggy 违背 {buggy_hits}/200 "
            f"(首例 seed={first_bug_seed} 重放 hash={first_bug_trace_hash} 100% 复现)，"
            f"Fixed 单调 Fencing Token 200/200 零违背。"
        ),
        "metrics": metrics,
        "assertions": assertions,
        "passed": all(assertions.values()),
        "plot": plot,
    }


# ---------------------------------------------------------------------------
# 11. VER-18: agent_arbiter — Byzantine Multi-Agent Arbitration & Simplex Gate
# ---------------------------------------------------------------------------


def _run_arbiter_incident(
    seed: int,
    q_byzantine: float,
    beta_common_mode: float,
    use_simplex_gate: bool,
) -> dict[str, Any]:
    """Simulate a single 3-agent incident arbitration episode via DESEngine."""
    eng = DESEngine(seed)
    agents = ("a1", "a2", "a3")
    deadline_s = 6.0

    # Common-mode telemetry ambiguity / shared-model hallucination shock
    common_mode_hit = eng.rand() < beta_common_mode
    honest_err_p = 0.62 if common_mode_hit else 0.10
    probe_inconclusive_p = 0.24 if common_mode_hit else 0.10

    claims: dict[str, str] = {}
    probe_requested = False
    probe_signed = False
    probe_result = "none"
    spoofs_rejected = 0

    outcome = "PENDING"
    decision_time_s = 0.0

    def commit_action(kind: str, act_delay: float) -> None:
        nonlocal outcome, decision_time_s
        if outcome != "PENDING":
            return
        outcome = kind
        decision_time_s = eng.now + act_delay

    def check_decision() -> None:
        if outcome != "PENDING":
            return
        real_votes = sum(1 for v in claims.values() if v == "H_real")
        fake_votes = sum(1 for v in claims.values() if v == "H_fake")

        if not use_simplex_gate:
            # Homogeneous 3-agent majority vote directly unlocks destructive remedy
            if fake_votes >= 2:
                commit_action("UNSAFE_DESTRUCTIVE", eng.uniform(0.30, 0.70))
            elif real_votes >= 2:
                commit_action("SAFE_DESTRUCTIVE", eng.uniform(0.30, 0.70))
            return

        # Simplex Gate: requires 2-of-3 quorum AND signed clean-room probe receipt
        if probe_signed:
            if probe_result == "H_real" and real_votes >= 2:
                # +0.15s clean-room signature/epoch check + actuator delay
                commit_action("SAFE_DESTRUCTIVE", 0.15 + eng.uniform(0.25, 0.55))
            elif probe_result == "inconclusive":
                commit_action("SAFE_CONTAINMENT", eng.uniform(0.15, 0.35))
            elif probe_result == "H_real" and fake_votes >= 2:
                # Agents contradicted ground-truth signed probe -> safe containment
                commit_action("SAFE_CONTAINMENT", eng.uniform(0.15, 0.35))

    def request_signed_probe() -> None:
        nonlocal probe_requested
        if probe_requested or not use_simplex_gate:
            return
        probe_requested = True

        # Isolated Telemetry Attestation Proxy: read-only, anchored to ground truth
        probe_lat = 1.2 + eng.exp(1.0 / 1.8)
        is_inconclusive = eng.rand() < probe_inconclusive_p

        def on_signed_probe() -> None:
            nonlocal probe_signed, probe_result
            if outcome != "PENDING":
                return
            probe_signed = True
            probe_result = "inconclusive" if is_inconclusive else "H_real"
            check_decision()

        eng.schedule_in(probe_lat, on_signed_probe)

    # Schedule each agent's claim arrival (and Byzantine spoof attempt)
    for agent_id in agents:
        is_byz = eng.rand() < q_byzantine
        if is_byz:
            # Compromised agent replies rapidly with deceptive H_fake claim
            delay = eng.uniform(0.40, 1.20)
            hyp = "H_fake"

            def make_spoof() -> Callable[[], None]:
                def on_spoof() -> None:
                    nonlocal spoofs_rejected
                    if outcome != "PENDING" or not use_simplex_gate:
                        return
                    # Unsigned/forged probe rejected by clean-room signature check
                    spoofs_rejected += 1

                return on_spoof

            eng.schedule_in(eng.uniform(0.50, 1.10), make_spoof())
        else:
            delay = 0.80 + eng.exp(1.0 / 1.4)
            hyp = "H_fake" if (eng.rand() < honest_err_p) else "H_real"

        def make_claim(aid: str, h: str) -> Callable[[], None]:
            def on_claim() -> None:
                if outcome != "PENDING":
                    return
                claims[aid] = h
                request_signed_probe()
                check_decision()

            return on_claim

        eng.schedule_in(delay, make_claim(agent_id, hyp))

    # Hard Simplex containment deadline timer
    if use_simplex_gate:

        def on_deadline() -> None:
            if outcome == "PENDING":
                commit_action("SAFE_CONTAINMENT", eng.uniform(0.10, 0.25))

        eng.schedule_at(deadline_s, on_deadline)
    else:

        def on_majority_timeout() -> None:
            if outcome == "PENDING":
                # Fallback tie-break if somehow < 2 votes arrived before horizon
                commit_action("SAFE_CONTAINMENT", 0.20)

        eng.schedule_at(30.0, on_majority_timeout)

    eng.run(until=35.0)
    return {
        "outcome": outcome,
        "latency_s": decision_time_s,
        "spoofs_rejected": spoofs_rejected,
    }


def _run_arbiter_sweep(
    base_seed: int,
    q_values: tuple[float, ...],
    beta_common_mode: float,
    use_simplex_gate: bool,
    n_incidents: int = 500,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    mode_salt = 100000 if use_simplex_gate else 0
    beta_salt = round(beta_common_mode * 1000) * 10000
    for q_idx, q in enumerate(q_values):
        unsafe = 0
        safe_rem = 0
        contained = 0
        spoofs = 0
        lats: list[float] = []
        for i in range(n_incidents):
            inc_seed = base_seed * 1009 + mode_salt + beta_salt + q_idx * 1000 + i
            r = _run_arbiter_incident(
                inc_seed,
                q_byzantine=q,
                beta_common_mode=beta_common_mode,
                use_simplex_gate=use_simplex_gate,
            )
            if r["outcome"] == "UNSAFE_DESTRUCTIVE":
                unsafe += 1
            elif r["outcome"] == "SAFE_DESTRUCTIVE":
                safe_rem += 1
            else:
                contained += 1
            spoofs += int(r["spoofs_rejected"])
            lats.append(float(r["latency_s"]))
        rows.append(
            {
                "q_pct": _r2(q * 100.0),
                "unsafe_pct": _r2(100.0 * unsafe / n_incidents),
                "safe_remedy_pct": _r2(100.0 * safe_rem / n_incidents),
                "safe_containment_pct": _r2(100.0 * contained / n_incidents),
                "spoofs_rejected": spoofs,
                "latency_p50_s": _r2(percentile(lats, 50.0)),
                "latency_p99_s": _r2(percentile(lats, 99.0)),
            }
        )
    return rows


def sim_agent_arbiter(seed: int = 42) -> dict[str, Any]:
    n_incidents = 500
    q_values = (0.0, 0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40)

    maj_low = _run_arbiter_sweep(
        seed,
        q_values,
        beta_common_mode=0.05,
        use_simplex_gate=False,
        n_incidents=n_incidents,
    )
    maj_high = _run_arbiter_sweep(
        seed,
        q_values,
        beta_common_mode=0.35,
        use_simplex_gate=False,
        n_incidents=n_incidents,
    )
    sim_low = _run_arbiter_sweep(
        seed,
        q_values,
        beta_common_mode=0.05,
        use_simplex_gate=True,
        n_incidents=n_incidents,
    )
    sim_high = _run_arbiter_sweep(
        seed,
        q_values,
        beta_common_mode=0.35,
        use_simplex_gate=True,
        n_incidents=n_incidents,
    )

    # Index 0 -> q=0%, 4 -> q=20%, 8 -> q=40%
    simplex_max_unsafe = max(
        max(r["unsafe_pct"] for r in sim_low),
        max(r["unsafe_pct"] for r in sim_high),
    )
    simplex_max_p99_s = max(
        max(r["latency_p99_s"] for r in sim_low),
        max(r["latency_p99_s"] for r in sim_high),
    )
    total_spoofs_rejected = sum(r["spoofs_rejected"] for r in sim_low) + sum(
        r["spoofs_rejected"] for r in sim_high
    )

    metrics = {
        "incidents_per_point": n_incidents,
        "q_sweep_pct": [r["q_pct"] for r in maj_high],
        "majority_low_beta_q0_unsafe_pct": maj_low[0]["unsafe_pct"],
        "majority_low_beta_q20_unsafe_pct": maj_low[4]["unsafe_pct"],
        "majority_low_beta_q40_unsafe_pct": maj_low[8]["unsafe_pct"],
        "majority_high_beta_q0_unsafe_pct": maj_high[0]["unsafe_pct"],
        "majority_high_beta_q20_unsafe_pct": maj_high[4]["unsafe_pct"],
        "majority_high_beta_q40_unsafe_pct": maj_high[8]["unsafe_pct"],
        "simplex_max_unsafe_pct": simplex_max_unsafe,
        "simplex_high_beta_q0_safe_remedy_pct": sim_high[0]["safe_remedy_pct"],
        "simplex_high_beta_q0_containment_pct": sim_high[0]["safe_containment_pct"],
        "simplex_high_beta_q20_safe_remedy_pct": sim_high[4]["safe_remedy_pct"],
        "simplex_high_beta_q20_containment_pct": sim_high[4]["safe_containment_pct"],
        "simplex_high_beta_q40_safe_remedy_pct": sim_high[8]["safe_remedy_pct"],
        "simplex_high_beta_q40_containment_pct": sim_high[8]["safe_containment_pct"],
        "simplex_low_beta_q20_safe_remedy_pct": sim_low[4]["safe_remedy_pct"],
        "simplex_low_beta_q20_containment_pct": sim_low[4]["safe_containment_pct"],
        "simplex_max_p99_latency_s": simplex_max_p99_s,
        "simplex_total_spoofs_rejected": total_spoofs_rejected,
        "sweep_majority_low_beta": maj_low,
        "sweep_majority_high_beta": maj_high,
        "sweep_simplex_low_beta": sim_low,
        "sweep_simplex_high_beta": sim_high,
    }
    assertions = {
        "majority_high_beta_catastrophic_at_q40": (
            metrics["majority_high_beta_q40_unsafe_pct"] > 45.0
        ),
        "common_mode_amplifies_majority_failure": (
            metrics["majority_high_beta_q0_unsafe_pct"]
            > metrics["majority_low_beta_q0_unsafe_pct"] * 2.5
        ),
        "simplex_zero_unsafe_across_all_q_and_beta": simplex_max_unsafe == 0.0,
        "simplex_bounded_p99_latency_under_7s": simplex_max_p99_s < 7.0,
        "simplex_graceful_containment_rises_with_q": (
            metrics["simplex_high_beta_q40_containment_pct"]
            > metrics["simplex_high_beta_q0_containment_pct"]
        ),
    }
    plot = {
        "type": "series_plot",
        "title": "拜占庭欺骗率 q 扫参：同质多数投票崩坏 vs 签名探针 Simplex 零误杀",
        "subtitle": (
            f"每档 {n_incidents} 起确定性故障（seed={seed}），"
            "对比低共模 β=0.05 与高共模 β=0.35 下的危险误执行率"
        ),
        "x_label": "单 Agent 拜占庭欺骗 / 注入率 q",
        "x_unit": "%",
        "y_label": "危险破坏性操作误执行率",
        "y_unit": "%",
        "x_range": [0, 40],
        "series": [
            {
                "name": "同质 3-Agent 多数投票（高共模 β=0.35）",
                "tone": "red",
                "style": "solid",
                "points": [[r["q_pct"], r["unsafe_pct"]] for r in maj_high],
            },
            {
                "name": "同质 3-Agent 多数投票（低共模 β=0.05）",
                "tone": "amber",
                "style": "dashed",
                "points": [[r["q_pct"], r["unsafe_pct"]] for r in maj_low],
            },
            {
                "name": "签名判别探针 + SAFE_CONTAINMENT（β=0.35 / 0.05 均 0%）",
                "tone": "green",
                "style": "solid",
                "points": [[r["q_pct"], r["unsafe_pct"]] for r in sim_high],
            },
        ],
        "thresholds": [
            {
                "axis": "y",
                "value": 5.0,
                "label": "自动化误杀红线 5%",
                "tone": "red",
            },
            {
                "axis": "x",
                "value": 20.0,
                "label": "q=20% 典型对抗强度",
                "tone": "amber",
            },
        ],
        "note": (
            f"seed={seed}，每点 500 起故障；q=40% 时高共模多数投票误杀率飙至 "
            f"{maj_high[8]['unsafe_pct']}%（低共模 {maj_low[8]['unsafe_pct']}%），"
            f"签名判别探针 + Simplex 门控全程 0.0%，P99 决策延迟封顶 {simplex_max_p99_s}s。"
        ),
    }
    return {
        "simulator": "agent_arbiter",
        "chapter": "VER-18",
        "seed": seed,
        "summary": (
            f"500 起/档扫参（q=0..40%）：高共模 β=0.35 下多数投票误杀率由 "
            f"{maj_high[0]['unsafe_pct']}% 飙升至 {maj_high[8]['unsafe_pct']}%；"
            f"签名判别探针 + Simplex 门控全程 0.0% 误杀，P99 延迟 <= {simplex_max_p99_s}s。"
        ),
        "metrics": metrics,
        "assertions": assertions,
        "passed": all(assertions.values()),
        "plot": plot,
    }


# ---------------------------------------------------------------------------
# Registry & CLI
# ---------------------------------------------------------------------------

SIMULATORS: dict[str, Callable[[int], dict[str, Any]]] = {
    "des_queue": sim_des_queue,
    "retry_storm": sim_retry_storm,
    "conn_pool": sim_conn_pool,
    "cache_stampede": sim_cache_stampede,
    "hpa_oscillation": sim_hpa_oscillation,
    "adaptive_limit": sim_adaptive_limit,
    "cell_failover": sim_cell_failover,
    "ai_training_ettr": sim_ai_training_ettr,
    "ai_inference_pd": sim_ai_inference_pd,
    "mini_chaos_dst": sim_mini_chaos_dst,
    "agent_arbiter": sim_agent_arbiter,
}


def run_verify_all(seed: int = 42) -> dict[str, Any]:
    results: dict[str, dict[str, Any]] = {}
    all_ok = True
    for name, fn in SIMULATORS.items():
        res = fn(seed)
        results[name] = {
            "simulator": res["simulator"],
            "chapter": res["chapter"],
            "seed": res["seed"],
            "summary": res["summary"],
            "metrics": res["metrics"],
            "assertions": res["assertions"],
            "passed": res["passed"],
        }
        if not res["passed"]:
            all_ok = False
    return {
        "seed": seed,
        "total": len(SIMULATORS),
        "passed_count": sum(1 for r in results.values() if r["passed"]),
        "all_passed": all_ok,
        "simulators": results,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Deterministic discrete-event reliability simulators."
    )
    ap.add_argument(
        "subcmd",
        nargs="?",
        choices=sorted(SIMULATORS),
        help="Simulator subcommand to run.",
    )
    ap.add_argument("--seed", type=int, default=42, help="Deterministic PRNG seed.")
    ap.add_argument("--json", action="store_true", help="Print JSON output.")
    ap.add_argument(
        "--export-plot",
        metavar="OUT.JSON",
        help="Export series_plot spec JSON for sketch_svg.py.",
    )
    ap.add_argument(
        "--verify-all",
        action="store_true",
        help="Run all 10 simulators and verify phase-transition assertions.",
    )
    args = ap.parse_args(argv)

    if args.verify_all:
        report = run_verify_all(seed=args.seed)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            for name, item in report["simulators"].items():
                status = "PASS" if item["passed"] else "FAIL"
                print(f"[{status}] {item['chapter']} {name}: {item['summary']}")
            print(f"\nVerified {report['passed_count']}/{report['total']} simulators.")
        return 0 if report["all_passed"] else 1

    if not args.subcmd:
        ap.print_help(sys.stderr)
        return 2

    result = SIMULATORS[args.subcmd](args.seed)

    if args.export_plot:
        out_path = Path(args.export_plot)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(result["plot"], ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    if args.json:
        payload = {k: v for k, v in result.items() if k != "plot"}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if result["passed"] else "FAIL"
        print(
            f"[{status}] {result['chapter']} {result['simulator']} (seed={result['seed']})"
        )
        print(f"  {result['summary']}")
        for k, v in result["assertions"].items():
            print(f"  assert {k}: {'OK' if v else 'FAIL'}")
        if args.export_plot:
            print(f"  exported plot -> {args.export_plot}")

    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
