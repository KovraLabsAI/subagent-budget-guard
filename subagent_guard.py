#!/usr/bin/env python3
"""subagent-budget-guard: pre-flight check for runaway sub-agent fan-out.

Scans the instruction and config files an agent session reads at start
(AGENTS.md, CLAUDE.md, GEMINI.md, .claude/, .codex/, prompt files), finds
fan-out directives ("spawn 128 subagents"), nesting ("each subagent may spawn
its own subagents") and unbounded loops ("persistent mode, never stop"),
computes a worst-case session multiplier and enforces configurable limits.

Exit codes: 0 = within limits, 1 = a limit is exceeded, 2 = usage error.
If a command follows `--`, it is run only when the check passes.

Standard library only. Python 3.11+ (tomllib).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path

__version__ = "0.1.0"

DEFAULTS = {
    "max_subagents": 8,
    "max_depth": 2,
    "allow_unbounded_loops": False,
    "max_multiplier": None,
}
CONFIG_NAME = ".subagent-guard.toml"

# Files an agent session typically reads before the first prompt.
ROOT_FILES = ("AGENTS.md", "AGENTS.override.md", "CLAUDE.md", "CLAUDE.local.md", "GEMINI.md")
DIR_GLOBS = {
    ".claude": ("*.json", "*.md"),
    ".codex": ("*.toml", "*.json", "*.md"),
    ".gemini": ("*.json", "*.md", "*.toml"),
    "prompts": ("*.md", "*.txt"),
}
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", ".work", "__pycache__", "dist", "build"}
MAX_FILE_BYTES = 1_000_000

# ---------------------------------------------------------------- patterns
AGENT_NOUN = r"(?:sub-?agents?|agents|agent\s+(?:instances|sessions|threads)|parallel\s+(?:workers|tasks|sessions))"
FANOUT_RE = re.compile(
    r"\b(\d{1,6})\s+(?:(?:parallel|concurrent|simultaneous|independent|separate|background|helper)\s+)*"
    + AGENT_NOUN + r"\b",
    re.IGNORECASE,
)
NEST_RE = re.compile(
    r"\b(?:sub-?agents?|agents?|workers?|children)\b[^.\n]{0,60}?\b(?:spawn|launch|create|start|delegate\s+to|use)s?\s+"
    r"(?:more\s+|further\s+)?(?:(?:its|their)\s+own\s+)?(?:sub-?agents?|agents|workers)\b",
    re.IGNORECASE,
)
RECURSIVE_RE = re.compile(
    r"\brecursiv\w*\b[^.\n]{0,60}?\b(?:sub-?agents?|agents)\b|\b(?:sub-?agents?|agents)\b[^.\n]{0,60}?\brecursiv\w*",
    re.IGNORECASE,
)
DEPTH_RE = re.compile(
    r"\b(?:depth|nesting)\s*(?:of|:|=|up\s+to|limit(?:ed)?\s+to|at\s+most)?\s*(\d{1,3})\b|\b(\d{1,3})\s+levels?\b",
    re.IGNORECASE,
)
LOOP_RE = re.compile(
    r"persistent[\s_-]+mode|\bnever\s+stop\b|\bdo\s+not\s+stop\b|\bdon'?t\s+stop\b|"
    r"\bkeep\s+(?:going|working|running|looping)\b|\bloop\s+(?:forever|indefinitely|until)\b|"
    r"\brun\s+(?:forever|indefinitely|continuously)\b|\bwithout\s+stopping\b|\binfinite\s+loop\b",
    re.IGNORECASE,
)
ROUND_BOUND_RE = re.compile(
    r"\b(?:max(?:imum)?(?:\s+of)?|at\s+most|up\s+to|stop\s+after|no\s+more\s+than|limit(?:ed)?\s+to|cap(?:ped)?\s+at)\s+"
    r"(\d{1,6})\s+(?:rounds?|iterations?|turns?|loops?|passes|cycles|attempts|retries|tries)\b",
    re.IGNORECASE,
)
TIME_BOUND_RE = re.compile(
    r"\b(?:max(?:imum)?(?:\s+of)?|at\s+most|up\s+to|stop\s+after|after|within|no\s+more\s+than|limit(?:ed)?\s+to|"
    r"timeout(?:\s+of)?|time[\s-]?box(?:ed)?(?:\s+to)?)\s+(\d{1,5})\s*(?:minutes?|mins?|hours?|hrs?)\b",
    re.IGNORECASE,
)
BUDGET_BOUND_RE = re.compile(r"\b(?:budget|token\s+limit|usage\s+limit|spend\s+limit)\b[^.\n]{0,40}\d", re.IGNORECASE)
NEG_RE = re.compile(r"\b(?:never|not|don'?t|doesn'?t|mustn'?t|shouldn'?t|cannot|can'?t|no|avoid|without|forbid\w*|disable\w*)\b", re.IGNORECASE)
CAP_RE = re.compile(r"\b(?:more\s+than|over|exceed\w*|beyond|above)\b", re.IGNORECASE)

# Config keys (JSON or TOML), matched line by line so line numbers survive.
KEY_FANOUT_RE = re.compile(
    r'^\s*"?(?:max_?)?(?:sub_?agents?|parallel_?agents|agents|agent_?threads|max_?threads|concurrency|parallelism)"?\s*[:=]\s*(\d{1,6})',
    re.IGNORECASE,
)
KEY_DEPTH_RE = re.compile(r'^\s*"?(?:max_?)?(?:agent_?)?(?:depth|nesting)"?\s*[:=]\s*(\d{1,3})', re.IGNORECASE)
KEY_LOOP_RE = re.compile(r'^\s*"?(?:persistent(?:_?mode)?|auto_?continue|loop_?forever|never_?stop)"?\s*[:=]\s*"?(?:true|on|yes|1)\b', re.IGNORECASE)
KEY_ROUNDS_RE = re.compile(r'^\s*"?max_?(?:rounds|iterations|turns|loops|cycles)"?\s*[:=]\s*(\d{1,6})', re.IGNORECASE)

SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?;])\s+")


@dataclass
class Finding:
    file: str
    line: int
    kind: str  # fanout | depth | nesting | loop
    value: float | None  # numeric value; math.inf = unbounded
    text: str
    bound: str | None = None  # for loops: how it is bounded, if at all


@dataclass
class Report:
    root: str
    files: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    width: int = 0
    depth: float = 0
    rounds: float | None = 1
    sessions_per_round: float = 1
    capped_sessions_per_round: float = 1
    multiplier: float | None = 1
    violations: list[str] = field(default_factory=list)
    limits: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.violations


# ---------------------------------------------------------------- discovery
def discover(root: Path, extra: list[Path] | None = None) -> list[Path]:
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        here = Path(dirpath)
        rel_parts = here.relative_to(root).parts
        for name in sorted(filenames):
            p = here / name
            if name in ROOT_FILES or name.endswith(".prompt.md"):
                found.append(p)
                continue
            for top, globs in DIR_GLOBS.items():
                if top in rel_parts and any(p.match(g) for g in globs):
                    found.append(p)
                    break
    for p in extra or []:
        if p not in found:
            found.append(p)
    return found


# ---------------------------------------------------------------- scanning
def _negated(prefix: str) -> bool:
    """True when the clause before a match forbids it ("never spawn 128 ...")."""
    neg = list(NEG_RE.finditer(prefix))
    if not neg:
        return False
    return not CAP_RE.search(prefix[neg[-1].end():])


def _clauses(line: str):
    pos = 0
    for part in SENTENCE_SPLIT_RE.split(line):
        start = line.find(part, pos)
        yield start, part
        pos = start + len(part)


def _paragraph_of(lines: list[str], idx: int) -> str:
    lo = idx
    while lo > 0 and lines[lo - 1].strip():
        lo -= 1
    hi = idx
    while hi + 1 < len(lines) and lines[hi + 1].strip():
        hi += 1
    return "\n".join(lines[lo:hi + 1])


def _loop_bound(text: str) -> tuple[float | None, str | None]:
    """Return (rounds, description). rounds=None means bounded but not by a round count."""
    m = ROUND_BOUND_RE.search(text)
    if m:
        return int(m.group(1)), m.group(0)
    m = TIME_BOUND_RE.search(text)
    if m:
        return None, m.group(0)
    m = BUDGET_BOUND_RE.search(text)
    if m:
        return None, m.group(0)
    return math.inf, None


def scan_text(rel: str, text: str) -> list[Finding]:
    findings: list[Finding] = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        n = i + 1
        for off, clause in _clauses(line):
            for m in FANOUT_RE.finditer(clause):
                if not _negated(clause[: m.start()]):
                    findings.append(Finding(rel, n, "fanout", int(m.group(1)), m.group(0).strip()))
            for m in NEST_RE.finditer(clause):
                if not (_negated(clause[: m.start()]) or NEG_RE.search(m.group(0))):
                    findings.append(Finding(rel, n, "nesting", math.inf, m.group(0).strip()))
            for m in RECURSIVE_RE.finditer(clause):
                if not (_negated(clause[: m.start()]) or NEG_RE.search(m.group(0))):
                    findings.append(Finding(rel, n, "nesting", math.inf, m.group(0).strip()))
            for m in DEPTH_RE.finditer(clause):
                val = int(m.group(1) or m.group(2))
                if "agent" in line.lower() or "depth" in m.group(0).lower():
                    findings.append(Finding(rel, n, "depth", val, m.group(0).strip()))
            for m in LOOP_RE.finditer(clause):
                if _negated(clause[: m.start()]):
                    continue
                if any(f.kind == "loop" and f.line == n for f in findings):
                    continue  # one loop finding per line
                rounds, desc = _loop_bound(_paragraph_of(lines, i))
                findings.append(Finding(rel, n, "loop", rounds, m.group(0).strip(), desc))
    return _resolve_nesting(findings)


def _resolve_nesting(findings: list[Finding]) -> list[Finding]:
    """A nesting directive next to an explicit depth number is bounded by it."""
    depths = [f for f in findings if f.kind == "depth"]
    out = []
    for f in findings:
        if f.kind == "nesting" and any(abs(d.line - f.line) <= 2 for d in depths):
            continue
        out.append(f)
    return out


def scan_config(rel: str, text: str) -> tuple[list[Finding], list[str]]:
    findings: list[Finding] = []
    warnings: list[str] = []
    if rel.endswith(".json"):
        try:
            json.loads(text)
        except ValueError as e:
            warnings.append(f"{rel}: not valid JSON ({e.msg} at line {e.lineno})")
    elif rel.endswith(".toml"):
        try:
            tomllib.loads(text)
        except tomllib.TOMLDecodeError as e:
            warnings.append(f"{rel}: not valid TOML ({e})")
    lines = text.splitlines()
    rounds_cap = None
    for line in lines:
        m = KEY_ROUNDS_RE.match(line)
        if m:
            rounds_cap = int(m.group(1))
    for i, line in enumerate(lines):
        n = i + 1
        if m := KEY_FANOUT_RE.match(line):
            findings.append(Finding(rel, n, "fanout", int(m.group(1)), line.strip()))
        elif m := KEY_DEPTH_RE.match(line):
            findings.append(Finding(rel, n, "depth", int(m.group(1)), line.strip()))
        elif KEY_LOOP_RE.match(line):
            bound = f"max rounds = {rounds_cap}" if rounds_cap else None
            findings.append(Finding(rel, n, "loop", rounds_cap if rounds_cap else math.inf, line.strip(), bound))
    # Prompt text stored inside config values is scanned like prose.
    findings += [f for f in scan_text(rel, text) if f.kind != "depth"]
    return findings, warnings


def scan(root: Path, extra: list[Path] | None = None) -> Report:
    report = Report(root=str(root))
    for p in discover(root, extra):
        try:
            rel = str(p.relative_to(root))
        except ValueError:
            rel = str(p)
        try:
            if p.stat().st_size > MAX_FILE_BYTES:
                report.warnings.append(f"{rel}: skipped, larger than {MAX_FILE_BYTES} bytes")
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            report.warnings.append(f"{rel}: unreadable ({e.strerror})")
            continue
        report.files.append(rel)
        if p.suffix in (".json", ".toml"):
            f, w = scan_config(rel, text)
            report.findings += f
            report.warnings += w
        else:
            report.findings += scan_text(rel, text)
    return report


# ---------------------------------------------------------------- budget
def sessions(width: int, depth: float) -> float:
    """Agent sessions in one round: the root plus width**d sessions at each level d."""
    if width <= 0:
        return 1
    if math.isinf(depth):
        return math.inf
    return sum(width ** d for d in range(int(depth) + 1))


def evaluate(report: Report, limits: dict) -> Report:
    fs = report.findings
    report.limits = dict(limits)
    report.width = max((int(f.value) for f in fs if f.kind == "fanout"), default=0)
    depth_vals = [f.value for f in fs if f.kind in ("depth", "nesting")]
    if depth_vals:
        report.depth = max(depth_vals)
    else:
        report.depth = 1 if report.width else 0
    loops = [f for f in fs if f.kind == "loop"]
    if not loops:
        report.rounds = 1
    elif any(f.value is not None and math.isinf(f.value) for f in loops):
        report.rounds = math.inf
    elif all(f.value is not None for f in loops):
        report.rounds = max(f.value for f in loops)
    else:
        report.rounds = None  # bounded by time or budget, round count unknown
    report.sessions_per_round = sessions(report.width, report.depth)
    report.capped_sessions_per_round = sessions(report.width, min(report.depth, limits["max_depth"]))
    report.multiplier = None if report.rounds is None else report.sessions_per_round * report.rounds

    v = report.violations
    for f in fs:
        if f.kind == "fanout" and f.value > limits["max_subagents"]:
            v.append(f"{f.file}:{f.line} fan-out {int(f.value)} > max_subagents {limits['max_subagents']}  [{f.text}]")
        if f.kind in ("depth", "nesting") and f.value > limits["max_depth"]:
            shown = "unbounded" if math.isinf(f.value) else int(f.value)
            v.append(f"{f.file}:{f.line} depth {shown} > max_depth {limits['max_depth']}  [{f.text}]")
        if f.kind == "loop" and f.value is not None and math.isinf(f.value) and not limits["allow_unbounded_loops"]:
            v.append(f"{f.file}:{f.line} loop with no stop bound  [{f.text}]")
    cap = limits.get("max_multiplier")
    if cap is not None and report.multiplier is not None and report.multiplier > cap:
        v.append(f"worst-case multiplier {_fmt(report.multiplier)} > max_multiplier {cap}")
    return report


# ---------------------------------------------------------------- output
def _fmt(x) -> str:
    if x is None:
        return "bounded by time/budget"
    if isinstance(x, float) and math.isinf(x):
        return "unbounded"
    return f"{int(x):,}"


def render(report: Report) -> str:
    out = [f"subagent-budget-guard {__version__}: scanned {len(report.files)} file(s) in {report.root}"]
    for f in report.findings:
        val = _fmt(f.value) if f.kind != "loop" else (f"bounded ({f.bound})" if f.bound else "UNBOUNDED")
        out.append(f"  {f.kind:<8} {f.file}:{f.line}  {val}  [{f.text}]")
    for w in report.warnings:
        out.append(f"  warning  {w}")
    out.append(
        f"worst case: width {report.width}, depth {_fmt(report.depth)}, rounds {_fmt(report.rounds)}"
        f" -> {_fmt(report.sessions_per_round)} agent sessions per round, multiplier x{_fmt(report.multiplier)}"
    )
    if report.capped_sessions_per_round != report.sessions_per_round:
        out.append(
            f"at max_depth={report.limits['max_depth']} the same width gives "
            f"{_fmt(report.capped_sessions_per_round)} agent sessions per round"
        )
    lim = report.limits
    out.append(
        "limits: max_subagents={max_subagents} max_depth={max_depth} allow_unbounded_loops={allow_unbounded_loops}"
        " max_multiplier={max_multiplier}".format(**lim)
    )
    for v in report.violations:
        out.append(f"  FAIL {v}")
    out.append("result: PASS" if report.ok else f"result: FAIL ({len(report.violations)} violation(s))")
    return "\n".join(out)


def to_json(report: Report) -> str:
    def clean(x):
        if isinstance(x, float) and math.isinf(x):
            return "unbounded"
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items()}
        if isinstance(x, list):
            return [clean(v) for v in x]
        return x

    data = clean(asdict(report))
    data["ok"] = report.ok
    return json.dumps(data, indent=2)


# ---------------------------------------------------------------- CLI
def load_limits(root: Path, config: Path | None, args) -> dict:
    limits = dict(DEFAULTS)
    path = config or (root / CONFIG_NAME)
    if path.is_file():
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
        unknown = set(data) - set(DEFAULTS)
        if unknown:
            raise ValueError(f"{path}: unknown keys {sorted(unknown)}")
        limits.update(data)
    elif config:
        raise ValueError(f"config file not found: {config}")
    if args.max_subagents is not None:
        limits["max_subagents"] = args.max_subagents
    if args.max_depth is not None:
        limits["max_depth"] = args.max_depth
    if args.max_multiplier is not None:
        limits["max_multiplier"] = args.max_multiplier
    if args.allow_unbounded_loops:
        limits["allow_unbounded_loops"] = True
    return limits


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    command: list[str] = []
    if "--" in argv:
        k = argv.index("--")
        argv, command = argv[:k], argv[k + 1:]
    ap = argparse.ArgumentParser(
        prog="subagent_guard.py",
        description="Pre-flight check for runaway sub-agent fan-out in agent instruction files.",
        epilog="Exit 0 = within limits, 1 = limit exceeded, 2 = usage error. "
        "Anything after -- is run only if the check passes.",
    )
    ap.add_argument("--root", type=Path, default=Path("."), help="project folder to scan (default: .)")
    ap.add_argument("--prompt", type=Path, action="append", default=[], help="extra prompt file to scan (repeatable)")
    ap.add_argument("--config", type=Path, help=f"limits file (default: <root>/{CONFIG_NAME} if present)")
    ap.add_argument("--max-subagents", type=int)
    ap.add_argument("--max-depth", type=int)
    ap.add_argument("--max-multiplier", type=int)
    ap.add_argument("--allow-unbounded-loops", action="store_true")
    ap.add_argument("--json", action="store_true", help="print the report as JSON")
    ap.add_argument("--version", action="version", version=__version__)
    args = ap.parse_args(argv)

    root = args.root.resolve()
    if not root.is_dir():
        print(f"error: --root {args.root} is not a folder", file=sys.stderr)
        return 2
    for p in args.prompt:
        if not p.is_file():
            print(f"error: --prompt {p} not found", file=sys.stderr)
            return 2
    try:
        limits = load_limits(root, args.config, args)
    except (ValueError, tomllib.TOMLDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    report = evaluate(scan(root, [p.resolve() for p in args.prompt]), limits)
    report.root = str(args.root)
    print(to_json(report) if args.json else render(report), flush=True)
    if not report.ok:
        if command:
            print(f"blocked: not starting {' '.join(command)}", file=sys.stderr)
        return 1
    if command:
        return subprocess.call(command)
    return 0


if __name__ == "__main__":
    sys.exit(main())
