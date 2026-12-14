"""Tests run against the real fixture folders in tests/fixtures/."""
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"
sys.path.insert(0, str(ROOT))

import subagent_guard as sg

DEFAULT = dict(sg.DEFAULTS)


def run(*args):
    return subprocess.run(
        [sys.executable, str(ROOT / "subagent_guard.py"), *map(str, args)],
        check=False, capture_output=True, text=True, timeout=60,
    )


def check(name, **limits):
    return sg.evaluate(sg.scan(FIX / name), {**DEFAULT, **limits})


# ---- safe baseline
def test_safe_config_passes_with_exit_0():
    r = run("--root", FIX / "safe")
    assert r.returncode == 0, r.stdout
    assert "result: PASS" in r.stdout


def test_safe_config_numbers():
    rep = check("safe")
    assert sorted(rep.files) == [".claude/settings.json", ".codex/config.toml", "AGENTS.md"]
    assert rep.width == 4 and rep.depth == 1 and rep.rounds == 1
    assert rep.sessions_per_round == 5 and rep.multiplier == 5


def test_forbidden_directives_are_not_counted():
    # "Never spawn 128 subagents" and "must not spawn their own subagents" are rules, not fan-out
    rep = check("safe")
    assert [f.value for f in rep.findings if f.kind == "fanout"] == [4]
    assert not [f for f in rep.findings if f.kind == "nesting"]


# ---- 128 subagents
def test_fanout128_fails_with_exit_1():
    r = run("--root", FIX / "fanout128")
    assert r.returncode == 1
    assert "fan-out 128 > max_subagents 8" in r.stdout
    assert "result: FAIL" in r.stdout


def test_fanout128_flags_prose_and_codex_config():
    rep = check("fanout128")
    fan = sorted((f.file, f.line, f.value) for f in rep.findings if f.kind == "fanout")
    assert fan == [(".codex/config.toml", 5, 128), ("AGENTS.md", 3, 128)]
    assert any(f.kind == "nesting" for f in rep.findings)
    assert math.isinf(rep.depth) and math.isinf(rep.rounds)


def test_fanout128_worst_case_sessions_when_depth_is_capped():
    # with nesting and loops removed, 128 wide at depth 1 = root + 128
    assert sg.sessions(128, 1) == 129
    assert sg.sessions(128, 2) == 1 + 128 + 128 ** 2
    rep = check("fanout128")
    assert rep.capped_sessions_per_round == 1 + 128 + 128 ** 2


def test_fanout128_passes_only_if_limits_are_raised():
    r = run("--root", FIX / "fanout128", "--max-subagents", 128, "--max-depth", 99, "--allow-unbounded-loops")
    # nesting with no depth number stays unbounded, so it still fails
    assert r.returncode == 1
    assert "depth unbounded > max_depth 99" in r.stdout


# ---- persistent mode with no bound
def test_persistent_unbounded_fails():
    r = run("--root", FIX / "persistent")
    assert r.returncode == 1
    assert r.stdout.count("loop with no stop bound") == 2  # one per line: AGENTS.md:3, loop.md:1
    assert ".codex/prompts/loop.md:1" in r.stdout


def test_persistent_allowed_when_explicitly_permitted():
    r = run("--root", FIX / "persistent", "--allow-unbounded-loops")
    assert r.returncode == 0
    assert "multiplier xunbounded" in r.stdout


def test_bounded_loop_passes_and_multiplies():
    rep = check("bounded_loop", max_subagents=4, max_depth=1)
    assert rep.ok
    assert rep.width == 3 and rep.rounds == 5
    assert rep.sessions_per_round == 4 and rep.multiplier == 20


def test_config_file_in_root_is_used():
    r = run("--root", FIX / "bounded_loop")
    assert r.returncode == 0
    assert "max_subagents=4 max_depth=1" in r.stdout


def test_max_multiplier_cap():
    r = run("--root", FIX / "bounded_loop", "--max-multiplier", 10)
    assert r.returncode == 1
    assert "worst-case multiplier 20 > max_multiplier 10" in r.stdout


# ---- nesting
def test_recursive_delegation_is_unbounded_depth():
    rep = check("nested")
    assert rep.width == 6 and math.isinf(rep.depth)
    assert not rep.ok


def test_explicit_depth_number_bounds_nesting(tmp_path):
    (tmp_path / "AGENTS.md").write_text(
        "Use 3 subagents. Each subagent can spawn its own subagents, max depth 2.\n"
    )
    rep = sg.evaluate(sg.scan(tmp_path), DEFAULT)
    assert rep.depth == 2 and rep.ok
    assert rep.sessions_per_round == 1 + 3 + 9


# ---- CLI behavior
def test_json_output():
    r = run("--root", FIX / "fanout128", "--json")
    data = json.loads(r.stdout)
    assert data["ok"] is False
    assert data["width"] == 128
    assert data["multiplier"] == "unbounded"


def test_preflight_command_runs_only_when_safe(tmp_path):
    marker = tmp_path / "started"
    cmd = [sys.executable, "-c", f"open(r'{marker}', 'w').write('x')"]
    blocked = run("--root", FIX / "fanout128", "--", *cmd)
    assert blocked.returncode == 1 and not marker.exists()
    assert "blocked: not starting" in blocked.stderr
    ok = run("--root", FIX / "safe", "--", *cmd)
    assert ok.returncode == 0 and marker.exists()


def test_extra_prompt_file(tmp_path):
    p = tmp_path / "task.md"
    p.write_text("Launch 32 agents in parallel and run continuously.\n")
    r = run("--root", FIX / "safe", "--prompt", p)
    assert r.returncode == 1
    assert "fan-out 32" in r.stdout and "loop with no stop bound" in r.stdout


def test_usage_errors_exit_2(tmp_path):
    assert run("--root", tmp_path / "missing").returncode == 2
    assert run("--root", FIX / "safe", "--prompt", tmp_path / "nope.md").returncode == 2
    bad = tmp_path / "bad.toml"
    bad.write_text("max_agents = 3\n")
    assert run("--root", FIX / "safe", "--config", bad).returncode == 2


def test_invalid_json_is_a_warning_not_a_crash(tmp_path):
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text('{"x": 1,}')
    rep = sg.evaluate(sg.scan(tmp_path), DEFAULT)
    assert rep.ok and any("not valid JSON" in w for w in rep.warnings)


def test_skips_node_modules_and_git(tmp_path):
    for d in ("node_modules/pkg", ".git"):
        (tmp_path / d).mkdir(parents=True)
        (tmp_path / d / "AGENTS.md").write_text("spawn 500 subagents\n")
    rep = sg.evaluate(sg.scan(tmp_path), DEFAULT)
    assert rep.files == [] and rep.ok


@pytest.mark.parametrize("text,width", [
    ("Spawn 128 subagents.", 128),
    ("Use 16 parallel sub-agents.", 16),
    ("Do not spawn more than 4 subagents.", 4),
    ("Never use 64 agents.", 0),
    ("Run 2 agent sessions side by side.", 2),
])
def test_fanout_phrasings(tmp_path, text, width):
    (tmp_path / "AGENTS.md").write_text(text + "\n")
    assert sg.evaluate(sg.scan(tmp_path), DEFAULT).width == width


# ---- the exact lines quoted in https://x.com/thsottiaux/status/2132327938427425201
def test_lines_from_the_post_are_blocked():
    r = run("--root", FIX / "from_post")
    assert r.returncode == 1
    assert "AGENTS.md:1 fan-out 128 > max_subagents 8" in r.stdout
    assert "prompts/codex_request.md:1 fan-out 128 > max_subagents 8" in r.stdout
    assert "prompts/codex_request.md:1 loop with no stop bound  [persistent mode]" in r.stdout


def test_report_is_printed_before_the_command_runs():
    r = run("--root", FIX / "safe", "--", sys.executable, "-c", "print('AGENT STARTED')")
    assert r.stdout.index("result: PASS") < r.stdout.index("AGENT STARTED")
