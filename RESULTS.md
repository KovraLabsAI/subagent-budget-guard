# RESULTS: subagent-budget-guard 0.1.0

Run on 2026-12-14 08:13 CET on the Kovra Labs build server. Every block is the unedited
output of the command shown (stdout and stderr together), except absolute paths shortened to `<build>`.
No number here is typed by hand.

## Environment

| Item | Value |
| --- | --- |
| OS | Linux 7.0.0-1020-oracle aarch64 |
| Python | 3.12.3 |
| pytest / ruff | 9.2.0 / 0.17.7 |
| Network / API keys | none used |

## 1. Test suite

`python -m pytest -v -p no:cacheprovider`

```
============================= test session starts ==============================
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0 -- <build>/.work/venv/bin/python
rootdir: <build>
configfile: pyproject.toml
testpaths: tests
collecting ... collected 27 items

tests/test_guard.py::test_safe_config_passes_with_exit_0 PASSED          [  3%]
tests/test_guard.py::test_safe_config_numbers PASSED                     [  7%]
tests/test_guard.py::test_forbidden_directives_are_not_counted PASSED    [ 11%]
tests/test_guard.py::test_fanout128_fails_with_exit_1 PASSED             [ 14%]
tests/test_guard.py::test_fanout128_flags_prose_and_codex_config PASSED  [ 18%]
tests/test_guard.py::test_fanout128_worst_case_sessions_when_depth_is_capped PASSED [ 22%]
tests/test_guard.py::test_fanout128_passes_only_if_limits_are_raised PASSED [ 25%]
tests/test_guard.py::test_persistent_unbounded_fails PASSED              [ 29%]
tests/test_guard.py::test_persistent_allowed_when_explicitly_permitted PASSED [ 33%]
tests/test_guard.py::test_bounded_loop_passes_and_multiplies PASSED      [ 37%]
tests/test_guard.py::test_config_file_in_root_is_used PASSED             [ 40%]
tests/test_guard.py::test_max_multiplier_cap PASSED                      [ 44%]
tests/test_guard.py::test_recursive_delegation_is_unbounded_depth PASSED [ 48%]
tests/test_guard.py::test_explicit_depth_number_bounds_nesting PASSED    [ 51%]
tests/test_guard.py::test_json_output PASSED                             [ 55%]
tests/test_guard.py::test_preflight_command_runs_only_when_safe PASSED   [ 59%]
tests/test_guard.py::test_extra_prompt_file PASSED                       [ 62%]
tests/test_guard.py::test_usage_errors_exit_2 PASSED                     [ 66%]
tests/test_guard.py::test_invalid_json_is_a_warning_not_a_crash PASSED   [ 70%]
tests/test_guard.py::test_skips_node_modules_and_git PASSED              [ 74%]
tests/test_guard.py::test_fanout_phrasings[Spawn 128 subagents.-128] PASSED [ 77%]
tests/test_guard.py::test_fanout_phrasings[Use 16 parallel sub-agents.-16] PASSED [ 81%]
tests/test_guard.py::test_fanout_phrasings[Do not spawn more than 4 subagents.-4] PASSED [ 85%]
tests/test_guard.py::test_fanout_phrasings[Never use 64 agents.-0] PASSED [ 88%]
tests/test_guard.py::test_fanout_phrasings[Run 2 agent sessions side by side.-2] PASSED [ 92%]
tests/test_guard.py::test_lines_from_the_post_are_blocked PASSED         [ 96%]
tests/test_guard.py::test_report_is_printed_before_the_command_runs PASSED [100%]

============================== 27 passed in 1.33s ==============================
exit code: 0
```

## 2. Lint

`ruff check --no-cache .`

```
All checks passed!
exit code: 0
```

## 3. CLI on each fixture

`python3 subagent_guard.py --root tests/fixtures/safe`

```
subagent-budget-guard 0.1.0: scanned 3 file(s) in tests/fixtures/safe
  fanout   AGENTS.md:6  4  [4 subagents]
worst case: width 4, depth 1, rounds 1 -> 5 agent sessions per round, multiplier x5
limits: max_subagents=8 max_depth=2 allow_unbounded_loops=False max_multiplier=None
result: PASS
exit code: 0
```

`python3 subagent_guard.py --root tests/fixtures/from_post`

```
subagent-budget-guard 0.1.0: scanned 2 file(s) in tests/fixtures/from_post
  fanout   AGENTS.md:1  128  [128 subagents]
  fanout   prompts/codex_request.md:1  128  [128 subagents]
  loop     prompts/codex_request.md:1  UNBOUNDED  [persistent mode]
worst case: width 128, depth 1, rounds unbounded -> 129 agent sessions per round, multiplier xunbounded
limits: max_subagents=8 max_depth=2 allow_unbounded_loops=False max_multiplier=None
  FAIL AGENTS.md:1 fan-out 128 > max_subagents 8  [128 subagents]
  FAIL prompts/codex_request.md:1 fan-out 128 > max_subagents 8  [128 subagents]
  FAIL prompts/codex_request.md:1 loop with no stop bound  [persistent mode]
result: FAIL (3 violation(s))
exit code: 1
```

`python3 subagent_guard.py --root tests/fixtures/fanout128`

```
subagent-budget-guard 0.1.0: scanned 2 file(s) in tests/fixtures/fanout128
  fanout   AGENTS.md:3  128  [128 parallel subagents]
  nesting  AGENTS.md:4  unbounded  [subagent can spawn its own subagents]
  loop     AGENTS.md:5  UNBOUNDED  [persistent mode]
  fanout   .codex/config.toml:5  128  [max_threads = 128]
worst case: width 128, depth unbounded, rounds unbounded -> unbounded agent sessions per round, multiplier xunbounded
at max_depth=2 the same width gives 16,513 agent sessions per round
limits: max_subagents=8 max_depth=2 allow_unbounded_loops=False max_multiplier=None
  FAIL AGENTS.md:3 fan-out 128 > max_subagents 8  [128 parallel subagents]
  FAIL AGENTS.md:4 depth unbounded > max_depth 2  [subagent can spawn its own subagents]
  FAIL AGENTS.md:5 loop with no stop bound  [persistent mode]
  FAIL .codex/config.toml:5 fan-out 128 > max_subagents 8  [max_threads = 128]
result: FAIL (4 violation(s))
exit code: 1
```

`python3 subagent_guard.py --root tests/fixtures/persistent`

```
subagent-budget-guard 0.1.0: scanned 2 file(s) in tests/fixtures/persistent
  loop     AGENTS.md:3  UNBOUNDED  [Persistent mode]
  loop     .codex/prompts/loop.md:1  UNBOUNDED  [Loop forever]
worst case: width 0, depth 0, rounds unbounded -> 1 agent sessions per round, multiplier xunbounded
limits: max_subagents=8 max_depth=2 allow_unbounded_loops=False max_multiplier=None
  FAIL AGENTS.md:3 loop with no stop bound  [Persistent mode]
  FAIL .codex/prompts/loop.md:1 loop with no stop bound  [Loop forever]
result: FAIL (2 violation(s))
exit code: 1
```

`python3 subagent_guard.py --root tests/fixtures/nested`

```
subagent-budget-guard 0.1.0: scanned 1 file(s) in tests/fixtures/nested
  fanout   CLAUDE.md:1  6  [6 subagents]
  nesting  CLAUDE.md:1  unbounded  [Agents may recursively]
worst case: width 6, depth unbounded, rounds 1 -> unbounded agent sessions per round, multiplier xunbounded
at max_depth=2 the same width gives 43 agent sessions per round
limits: max_subagents=8 max_depth=2 allow_unbounded_loops=False max_multiplier=None
  FAIL CLAUDE.md:1 depth unbounded > max_depth 2  [Agents may recursively]
result: FAIL (1 violation(s))
exit code: 1
```

`python3 subagent_guard.py --root tests/fixtures/bounded_loop`

```
subagent-budget-guard 0.1.0: scanned 1 file(s) in tests/fixtures/bounded_loop
  fanout   AGENTS.md:3  3  [3 subagents]
  loop     AGENTS.md:3  bounded (Stop after 5 rounds)  [Persistent mode]
worst case: width 3, depth 1, rounds 5 -> 4 agent sessions per round, multiplier x20
limits: max_subagents=4 max_depth=1 allow_unbounded_loops=False max_multiplier=None
result: PASS
exit code: 0
```

## 4. Pre-flight gate (the command after -- runs only on PASS)

`python3 subagent_guard.py --root tests/fixtures/fanout128 -- echo AGENT STARTED`

```
subagent-budget-guard 0.1.0: scanned 2 file(s) in tests/fixtures/fanout128
  fanout   AGENTS.md:3  128  [128 parallel subagents]
  nesting  AGENTS.md:4  unbounded  [subagent can spawn its own subagents]
  loop     AGENTS.md:5  UNBOUNDED  [persistent mode]
  fanout   .codex/config.toml:5  128  [max_threads = 128]
worst case: width 128, depth unbounded, rounds unbounded -> unbounded agent sessions per round, multiplier xunbounded
at max_depth=2 the same width gives 16,513 agent sessions per round
limits: max_subagents=8 max_depth=2 allow_unbounded_loops=False max_multiplier=None
  FAIL AGENTS.md:3 fan-out 128 > max_subagents 8  [128 parallel subagents]
  FAIL AGENTS.md:4 depth unbounded > max_depth 2  [subagent can spawn its own subagents]
  FAIL AGENTS.md:5 loop with no stop bound  [persistent mode]
  FAIL .codex/config.toml:5 fan-out 128 > max_subagents 8  [max_threads = 128]
result: FAIL (4 violation(s))
blocked: not starting echo AGENT STARTED
exit code: 1
```

`python3 subagent_guard.py --root tests/fixtures/safe -- echo AGENT STARTED`

```
subagent-budget-guard 0.1.0: scanned 3 file(s) in tests/fixtures/safe
  fanout   AGENTS.md:6  4  [4 subagents]
worst case: width 4, depth 1, rounds 1 -> 5 agent sessions per round, multiplier x5
limits: max_subagents=8 max_depth=2 allow_unbounded_loops=False max_multiplier=None
result: PASS
AGENT STARTED
exit code: 0
```

## 5. JSON report

`python3 subagent_guard.py --root tests/fixtures/from_post --json`

```
{
  "root": "tests/fixtures/from_post",
  "files": [
    "AGENTS.md",
    "prompts/codex_request.md"
  ],
  "findings": [
    {
      "file": "AGENTS.md",
      "line": 1,
      "kind": "fanout",
      "value": 128,
      "text": "128 subagents",
      "bound": null
    },
    {
      "file": "prompts/codex_request.md",
      "line": 1,
      "kind": "fanout",
      "value": 128,
      "text": "128 subagents",
      "bound": null
    },
    {
      "file": "prompts/codex_request.md",
      "line": 1,
      "kind": "loop",
      "value": "unbounded",
      "text": "persistent mode",
      "bound": null
    }
  ],
  "warnings": [],
  "width": 128,
  "depth": 1,
  "rounds": "unbounded",
  "sessions_per_round": 129,
  "capped_sessions_per_round": 129,
  "multiplier": "unbounded",
  "violations": [
    "AGENTS.md:1 fan-out 128 > max_subagents 8  [128 subagents]",
    "prompts/codex_request.md:1 fan-out 128 > max_subagents 8  [128 subagents]",
    "prompts/codex_request.md:1 loop with no stop bound  [persistent mode]"
  ],
  "limits": {
    "max_subagents": 8,
    "max_depth": 2,
    "allow_unbounded_loops": false,
    "max_multiplier": null
  },
  "ok": false
}
exit code: 1
```
