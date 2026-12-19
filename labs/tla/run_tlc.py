#!/usr/bin/env python3
"""TLC model checker runner and output parser for labs/tla/.

Pure Python 3.9+ standard library wrapper that locates a working OpenJDK binary,
caches the official tla2tools.jar (v1.8.0) with SHA-256 verification, runs TLC
deterministically in isolated temporary metadir directories, and parses state
counts and shortest counterexample traces into structured Python dicts.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

TLA_DIR = Path(__file__).resolve().parent
TLA2TOOLS_VERSION = "v1.8.0"
TLA2TOOLS_URL = (
    f"https://github.com/tlaplus/tlaplus/releases/download/"
    f"{TLA2TOOLS_VERSION}/tla2tools.jar"
)
TLA2TOOLS_DEFAULT_SHA256 = (
    "b6cd3c359d6b9f5ee8af6699fb8e0e87606cbbff644954fbe79fd8f4b68da6f7"
)
DEFAULT_CACHE_JAR = (
    Path.home() / ".cache" / "tla" / f"tla2tools-{TLA2TOOLS_VERSION}.jar"
)


@dataclass(frozen=True)
class VerifyCase:
    """Declarative specification for one TLC verification target."""

    chapter: str
    spec: str
    config: str
    expect_violated: bool
    expected_invariant: str | None = None


VERIFY_CASES: tuple[VerifyCase, ...] = (
    VerifyCase(
        "VER-01",
        "SimpleFailover.tla",
        "SimpleFailoverBuggy.cfg",
        True,
        "SingleLeaderSafety",
    ),
    VerifyCase(
        "VER-01",
        "SimpleFailover.tla",
        "SimpleFailoverFixed.cfg",
        False,
        None,
    ),
    VerifyCase(
        "VER-02",
        "LeaseFencing.tla",
        "LeaseFencingBuggy.cfg",
        True,
        "NoStaleWrite",
    ),
    VerifyCase(
        "VER-02",
        "LeaseFencing.tla",
        "LeaseFencingFixed.cfg",
        False,
        None,
    ),
    VerifyCase(
        "VER-03",
        "RegionFailover.tla",
        "RegionFailoverBuggy.cfg",
        True,
        "SingleActiveRegion",
    ),
    VerifyCase(
        "VER-03",
        "RegionFailover.tla",
        "RegionFailoverFixed.cfg",
        False,
        None,
    ),
    VerifyCase(
        "VER-04",
        "DualWriteMigration.tla",
        "DualWriteMigrationBuggy.cfg",
        True,
        "NoDataRegression",
    ),
    VerifyCase(
        "VER-04",
        "DualWriteMigration.tla",
        "DualWriteMigrationFixed.cfg",
        False,
        None,
    ),
    VerifyCase(
        "VER-05",
        "SagaCompensation.tla",
        "SagaCompensationBuggy.cfg",
        True,
        "ConsistentOutcome",
    ),
    VerifyCase(
        "VER-05",
        "SagaCompensation.tla",
        "SagaCompensationFixed.cfg",
        False,
        None,
    ),
    VerifyCase(
        "VER-06",
        "ConfigRollout.tla",
        "ConfigRolloutBuggy.cfg",
        True,
        "NoGlobalOutage",
    ),
    VerifyCase(
        "VER-06",
        "ConfigRollout.tla",
        "ConfigRolloutFixed.cfg",
        False,
        None,
    ),
    VerifyCase(
        "VER-07",
        "CertRotationLock.tla",
        "CertRotationLockBuggy.cfg",
        True,
        "NoClusterLockout",
    ),
    VerifyCase(
        "VER-07",
        "CertRotationLock.tla",
        "CertRotationLockFixed.cfg",
        False,
        None,
    ),
    VerifyCase(
        "VER-14",
        "CellRouting.tla",
        "CellRoutingBuggy.cfg",
        True,
        "ExclusiveTenantRouting",
    ),
    VerifyCase(
        "VER-14",
        "CellRouting.tla",
        "CellRoutingFixed.cfg",
        False,
        None,
    ),
    VerifyCase(
        "VER-16",
        "CIWorkflow.tla",
        "CIWorkflowBuggy.cfg",
        True,
        "NoUnverifiedRelease",
    ),
    VerifyCase(
        "VER-16",
        "CIWorkflow.tla",
        "CIWorkflowFixed.cfg",
        False,
        None,
    ),
    VerifyCase(
        "VER-18",
        "AgentArbiter.tla",
        "AgentArbiterBuggy.cfg",
        True,
        "NoUnsafeDestructiveAction",
    ),
    VerifyCase(
        "VER-18",
        "AgentArbiter.tla",
        "AgentArbiterFixed.cfg",
        False,
        None,
    ),
)


@dataclass
class TLCResult:
    """Structured result parsed from a single TLC invocation."""

    spec: str
    config: str
    passed: bool
    violated: bool
    violated_invariant: str | None
    states_generated: int
    distinct_states: int
    depth: int
    states: list[dict[str, Any]]
    returncode: int
    elapsed_s: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _is_working_java(candidate: str) -> bool:
    """Return True if candidate is a real executable JVM (not macOS empty stub)."""
    path = Path(candidate)
    if not path.is_file() or not os.access(path, os.X_OK):
        return False
    try:
        proc = subprocess.run(
            [str(path), "-version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    combined = (proc.stdout + "\n" + proc.stderr).lower()
    if proc.returncode != 0:
        return False
    if "unable to locate a java runtime" in combined:
        return False
    return "version" in combined


def find_java() -> str:
    """Discover a working Java binary via JAVA_HOME, Homebrew OpenJDK, or PATH."""
    candidates: list[str] = []
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        candidates.append(str(Path(java_home) / "bin" / "java"))
    candidates.extend(
        [
            "/opt/homebrew/opt/openjdk/bin/java",
            "/usr/local/opt/openjdk/bin/java",
        ]
    )
    which_java = shutil.which("java")
    if which_java:
        candidates.append(which_java)

    seen: set[str] = set()
    for cand in candidates:
        resolved = str(Path(cand).expanduser())
        if resolved in seen:
            continue
        seen.add(resolved)
        if _is_working_java(resolved):
            return resolved

    raise RuntimeError(
        "No working Java runtime found. Install OpenJDK (e.g. `brew install openjdk`) "
        "or set JAVA_HOME to a valid JDK directory."
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_jar(path: Path) -> None:
    if not path.is_file() or path.stat().st_size == 0:
        raise RuntimeError(f"Invalid tla2tools.jar: missing or empty at {path}")
    try:
        with zipfile.ZipFile(path, "r") as zf:
            if "tlc2/TLC.class" not in zf.namelist():
                raise RuntimeError(f"Archive at {path} does not contain tlc2/TLC.class")
    except zipfile.BadZipFile as exc:
        raise RuntimeError(f"Corrupt JAR archive at {path}: {exc}") from exc


def _verify_sha256(path: Path, expected: str | None) -> str:
    actual = _sha256_file(path)
    if expected and actual.lower() != expected.strip().lower():
        raise RuntimeError(
            f"SHA256 mismatch for {path}: expected {expected.strip()}, got {actual}"
        )
    return actual


def ensure_tla2tools_jar() -> tuple[Path, str]:
    """Locate or download tla2tools.jar and return (jar_path, sha256)."""
    env_sha = os.environ.get("TLA2TOOLS_SHA256")
    env_jar = os.environ.get("TLA2TOOLS_JAR")
    if env_jar:
        jar_path = Path(env_jar).expanduser().resolve()
        _validate_jar(jar_path)
        return jar_path, _verify_sha256(jar_path, env_sha)

    jar_path = DEFAULT_CACHE_JAR
    sha_file = jar_path.with_suffix(".jar.sha256")
    expected_sha = env_sha or TLA2TOOLS_DEFAULT_SHA256
    if jar_path.is_file():
        _validate_jar(jar_path)
        recorded = (
            sha_file.read_text(encoding="utf-8").strip().split()[0]
            if sha_file.is_file()
            else None
        )
        sha = _verify_sha256(jar_path, env_sha or recorded or expected_sha)
        if not sha_file.is_file():
            sha_file.write_text(f"{sha}  {jar_path.name}\n", encoding="utf-8")
        return jar_path, sha

    jar_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix="tla2tools-", suffix=".jar.tmp", dir=str(jar_path.parent)
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        req = urllib.request.Request(
            TLA2TOOLS_URL,
            headers={"User-Agent": "reliability-verification-tla-runner/1.0"},
        )
        resp_ctx = urllib.request.urlopen(req, timeout=120)
        with resp_ctx as resp, tmp_path.open("wb") as out:
            shutil.copyfileobj(resp, out)
        _validate_jar(tmp_path)
        sha = _verify_sha256(tmp_path, expected_sha)
        tmp_path.replace(jar_path)
        sha_file.write_text(f"{sha}  {jar_path.name}\n", encoding="utf-8")
        return jar_path, sha
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


# -- Recursive-descent TLA+ value parser -------------------------------

_TOKEN_RE = re.compile(
    r"""
    \s*(?:
        (?P<STR>"(?:\\.|[^"\\])*")
        | (?P<ARROW>\|->|:>)
        | (?P<AT>@@)
        | (?P<LSEQ><<)
        | (?P<RSEQ>>>)
        | (?P<PUNCT>[\[\]{}(),])
        | (?P<INT>-?\d+)
        | (?P<IDENT>[A-Za-z_][A-Za-z0-9_]*)
    )
    """,
    re.VERBOSE,
)


def _tokenize_tla(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    length = len(text)
    while pos < length:
        match = _TOKEN_RE.match(text, pos)
        if not match:
            if text[pos].isspace():
                pos += 1
                continue
            raise ValueError(f"Unexpected TLA+ token near: {text[pos : pos + 24]!r}")
        kind = match.lastgroup
        if kind is None:
            raise ValueError(f"Unmatched TLA+ token near: {text[pos : pos + 24]!r}")
        tokens.append((kind, match.group(kind)))
        pos = match.end()
    return tokens


class _TLAParser:
    def __init__(self, tokens: list[tuple[str, str]]) -> None:
        self.tokens = tokens
        self.pos = 0

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def pop(self) -> tuple[str, str]:
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def parse(self) -> Any:
        tok = self.peek()
        if tok is None:
            return None
        kind, val = tok
        if kind == "STR":
            self.pop()
            return json.loads(val)
        if kind == "INT":
            self.pop()
            return int(val)
        if kind == "IDENT":
            self.pop()
            if val == "TRUE":
                return True
            if val == "FALSE":
                return False
            return val
        if kind == "PUNCT" and val == "[":
            return self._parse_record()
        if kind == "PUNCT" and val == "(":
            return self._parse_func_map()
        if kind == "PUNCT" and val == "{":
            return self._parse_list("PUNCT", "}")
        if kind == "LSEQ":
            return self._parse_list("RSEQ", ">>")
        raise ValueError(f"Cannot parse TLA+ token {tok!r}")

    def _parse_record(self) -> dict[str, Any]:
        self.pop()  # '['
        result: dict[str, Any] = {}
        while True:
            tok = self.peek()
            if tok is None:
                raise ValueError("Unterminated TLA+ record")
            if tok == ("PUNCT", "]"):
                self.pop()
                return result
            key_val = self.parse()
            arrow = self.pop()
            if arrow != ("ARROW", "|->"):
                raise ValueError(f"Expected |-> in record, got {arrow!r}")
            result[str(key_val)] = self.parse()
            if self.peek() == ("PUNCT", ","):
                self.pop()

    def _parse_func_map(self) -> dict[str, Any]:
        self.pop()  # '('
        result: dict[str, Any] = {}
        while True:
            tok = self.peek()
            if tok is None:
                raise ValueError("Unterminated TLA+ function map")
            if tok == ("PUNCT", ")"):
                self.pop()
                return result
            key_val = self.parse()
            arrow = self.pop()
            if arrow != ("ARROW", ":>"):
                raise ValueError(f"Expected :> in function map, got {arrow!r}")
            result[str(key_val)] = self.parse()
            if self.peek() == ("AT", "@@"):
                self.pop()

    def _parse_list(self, end_kind: str, end_val: str) -> list[Any]:
        self.pop()
        items: list[Any] = []
        while True:
            tok = self.peek()
            if tok is None:
                raise ValueError(f"Unterminated TLA+ sequence/set expecting {end_val}")
            if tok == (end_kind, end_val):
                self.pop()
                return items
            items.append(self.parse())
            if self.peek() == ("PUNCT", ","):
                self.pop()


def parse_tla_value(text: str) -> Any:
    """Parse a TLC-formatted TLA+ value into native Python types."""
    stripped = text.strip()
    if not stripped:
        return None
    tokens = _tokenize_tla(stripped)
    return _TLAParser(tokens).parse()


# -- TLC stdout parser -------------------------------------------------

_STATE_HEADER_RE = re.compile(r"^State\s+(\d+):\s+<(.+)>\s*$")
_ACTION_LOC_RE = re.compile(
    r"^(?P<action>.+?)\s+(?P<loc>line\s+\d+,\s+col\s+\d+\s+to\s+line\s+\d+,\s+col\s+\d+)\s+of\s+module\s+\w+$"
)
_STATS_RE = re.compile(r"(\d+)\s+states generated,\s+(\d+)\s+distinct states found")
_DEPTH_RE = re.compile(r"The depth of the complete state graph search is\s+(\d+)\.")
_INV_RE = re.compile(r"Error:\s+Invariant\s+(\w+)\s+is\s+violated\.")
_SINGLE_VAR_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)$")


def _parse_action_header(raw_header: str) -> tuple[str, str | None]:
    header = raw_header.strip()
    if header == "Initial predicate":
        return "Init", None
    match = _ACTION_LOC_RE.match(header)
    if match:
        return match.group("action").strip(), match.group("loc").strip()
    return header, None


def _parse_trace_states(lines: list[str]) -> list[dict[str, Any]]:
    states: list[dict[str, Any]] = []
    cur_state: dict[str, Any] | None = None
    cur_var: str | None = None
    cur_val_parts: list[str] = []

    def flush_var() -> None:
        nonlocal cur_var, cur_val_parts
        if cur_state is not None and cur_var is not None:
            cur_state["vars"][cur_var] = parse_tla_value(" ".join(cur_val_parts))
        cur_var = None
        cur_val_parts = []

    for line in lines:
        header_match = _STATE_HEADER_RE.match(line)
        if header_match:
            flush_var()
            if cur_state is not None:
                states.append(cur_state)
            action, location = _parse_action_header(header_match.group(2))
            cur_state = {
                "num": int(header_match.group(1)),
                "action": action,
                "location": location,
                "vars": {},
            }
            continue

        if cur_state is None:
            continue

        stripped = line.strip()
        if not stripped:
            flush_var()
            continue
        if stripped.startswith("/\\ "):
            flush_var()
            body = stripped[3:]
            name, sep, rhs = body.partition("=")
            if sep:
                cur_var = name.strip()
                cur_val_parts = [rhs.strip()]
            continue
        if cur_var is None and not line.startswith((" ", "\t")):
            single_match = _SINGLE_VAR_RE.match(stripped)
            if single_match:
                cur_var = single_match.group(1)
                cur_val_parts = [single_match.group(2).strip()]
                continue
        if cur_var is not None and line.startswith((" ", "\t")):
            cur_val_parts.append(stripped)
            continue
        flush_var()
        states.append(cur_state)
        cur_state = None

    flush_var()
    if cur_state is not None:
        states.append(cur_state)
    return states


def parse_tlc_output(
    spec: str,
    config: str,
    stdout: str,
    stderr: str,
    returncode: int,
    elapsed_s: float = 0.0,
) -> TLCResult:
    """Parse raw TLC stdout/stderr into a structured TLCResult."""
    combined = stdout + ("\n" + stderr if stderr else "")
    inv_match = _INV_RE.search(combined)
    violated_inv = inv_match.group(1) if inv_match else None
    violated = violated_inv is not None
    passed = (
        returncode == 0
        and not violated
        and "Model checking completed. No error has been found." in combined
    )

    states_generated = 0
    distinct_states = 0
    for match in _STATS_RE.finditer(combined):
        states_generated = int(match.group(1))
        distinct_states = int(match.group(2))

    depth_match = _DEPTH_RE.search(combined)
    depth = int(depth_match.group(1)) if depth_match else 0

    states = _parse_trace_states(combined.splitlines()) if violated else []
    return TLCResult(
        spec=spec,
        config=config,
        passed=passed,
        violated=violated,
        violated_invariant=violated_inv,
        states_generated=states_generated,
        distinct_states=distinct_states,
        depth=depth,
        states=states,
        returncode=returncode,
        elapsed_s=round(elapsed_s, 3),
    )


def _resolve_tla_file(name: str, tla_dir: Path) -> Path:
    candidate = Path(name)
    if candidate.is_file():
        return candidate.resolve()
    return (tla_dir / name).resolve()


def run_tlc(
    spec: str,
    config: str,
    *,
    tla_dir: Path = TLA_DIR,
    java_bin: str | None = None,
    jar_path: Path | None = None,
    workers: int = 1,
    timeout: int = 120,
) -> TLCResult:
    """Invoke TLC on a single (spec, config) pair inside an isolated temp metadir."""
    java = java_bin or find_java()
    jar = jar_path or ensure_tla2tools_jar()[0]
    spec_path = _resolve_tla_file(spec, tla_dir)
    cfg_path = _resolve_tla_file(config, tla_dir)
    if not spec_path.is_file():
        raise FileNotFoundError(f"TLA+ spec not found: {spec_path}")
    if not cfg_path.is_file():
        raise FileNotFoundError(f"TLC config not found: {cfg_path}")

    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="tlc-run-") as tmpdir:
        metadir = Path(tmpdir) / "meta"
        cmd = [
            java,
            "-XX:+UseParallelGC",
            "-cp",
            str(jar),
            "tlc2.TLC",
            "-workers",
            str(workers),
            "-cleanup",
            "-noGenerateSpecTE",
            "-metadir",
            str(metadir),
            "-config",
            str(cfg_path),
            str(spec_path),
        ]
        proc = subprocess.run(
            cmd,
            cwd=tmpdir,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    elapsed = time.monotonic() - started
    return parse_tlc_output(
        spec_path.name,
        cfg_path.name,
        proc.stdout,
        proc.stderr,
        proc.returncode,
        elapsed_s=elapsed,
    )


def _evaluate_case(
    case: VerifyCase,
    tla_dir: Path,
    java: str,
    jar: Path,
) -> dict[str, Any]:
    res = run_tlc(
        case.spec,
        case.config,
        tla_dir=tla_dir,
        java_bin=java,
        jar_path=jar,
    )
    if case.expect_violated:
        matched = (
            res.violated
            and res.violated_invariant == case.expected_invariant
            and 4 <= len(res.states) <= 10
        )
    else:
        matched = (
            res.passed and not res.violated and 100 <= res.distinct_states <= 30000
        )
    return {
        "chapter": case.chapter,
        "spec": case.spec,
        "config": case.config,
        "expect_violated": case.expect_violated,
        "expected_invariant": case.expected_invariant,
        "matched_expectation": matched,
        "result": res.to_dict(),
    }


def verify_all(
    tla_dir: Path = TLA_DIR,
    max_workers: int | None = None,
) -> tuple[bool, list[dict[str, Any]]]:
    """Run all 20 verification cases and check each against its expected outcome."""
    java = find_java()
    jar, _sha = ensure_tla2tools_jar()
    pool_size = max_workers or min(4, os.cpu_count() or 1)

    if pool_size <= 1:
        reports = [_evaluate_case(case, tla_dir, java, jar) for case in VERIFY_CASES]
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=pool_size) as pool:
            futures = [
                pool.submit(_evaluate_case, case, tla_dir, java, jar)
                for case in VERIFY_CASES
            ]
            reports = [fut.result() for fut in futures]

    all_ok = all(item["matched_expectation"] for item in reports)
    return all_ok, reports


def _print_single_result(res: TLCResult) -> None:
    if res.violated:
        outcome = f"VIOLATED({res.violated_invariant}, trace={len(res.states)} states)"
    elif res.passed:
        outcome = "PASS"
    else:
        outcome = f"ERROR(rc={res.returncode})"
    print(
        f"{res.spec} + {res.config}: {outcome} | "
        f"generated={res.states_generated} "
        f"distinct={res.distinct_states} depth={res.depth} "
        f"({res.elapsed_s:.2f}s)"
    )
    if res.violated:
        actions = " -> ".join(s["action"] for s in res.states)
        print(f"  trace: {actions}")


def _print_verify_summary(reports: list[dict[str, Any]], total_s: float) -> None:
    for item in reports:
        res = item["result"]
        ok_tag = "OK" if item["matched_expectation"] else "FAIL"
        if res["violated"]:
            outcome = (
                f"VIOLATED({res['violated_invariant']}, "
                f"trace={len(res['states'])} states)"
            )
        elif res["passed"]:
            outcome = "PASS"
        else:
            outcome = f"ERROR(rc={res['returncode']})"
        print(
            f"[{ok_tag}] {item['chapter']} {item['spec']} + {item['config']}: "
            f"{outcome} | generated={res['states_generated']} "
            f"distinct={res['distinct_states']} depth={res['depth']} "
            f"({res['elapsed_s']:.2f}s)"
        )
        if res["violated"]:
            actions = " -> ".join(s["action"] for s in res["states"])
            print(f"     trace: {actions}")
    passed_cnt = sum(1 for item in reports if item["matched_expectation"])
    print(
        f"Summary: {passed_cnt}/{len(reports)} matched expectations in {total_s:.2f}s"
    )


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run TLC model checker on labs/tla/ specifications."
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Run all 20 verification configurations and check expected outcomes.",
    )
    parser.add_argument(
        "--spec",
        type=str,
        help="Single TLA+ specification filename (or path) to run.",
    )
    parser.add_argument(
        "--config",
        type=str,
        help="TLC configuration filename (or path) paired with --spec.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.verify:
        started = time.monotonic()
        all_ok, reports = verify_all()
        total_s = round(time.monotonic() - started, 3)
        if args.json:
            print(
                json.dumps(
                    {
                        "all_ok": all_ok,
                        "total_cases": len(reports),
                        "elapsed_s": total_s,
                        "cases": reports,
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
        else:
            _print_verify_summary(reports, total_s)
        return 0 if all_ok else 1

    if args.spec and args.config:
        res = run_tlc(args.spec, args.config)
        if args.json:
            print(json.dumps(res.to_dict(), indent=2, sort_keys=True))
        else:
            _print_single_result(res)
        return 0 if res.passed else 1

    print(
        "Pass --verify to run all 20 configs, or --spec <Foo.tla> --config <Foo.cfg>.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
