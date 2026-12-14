# subagent-budget-guard

A pre-flight check for coding agents. Before you start Codex, Claude Code or any other agent
session, it reads the files that session will load (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`,
`.claude/`, `.codex/`, `.gemini/`, `prompts/`, `*.prompt.md`) and stops the run when they
ask for runaway fan-out:

- a fan-out count above your cap, like "spawn 128 parallel subagents" or `max_threads = 128`
- nesting with no depth bound, like "each subagent can spawn its own subagents"
- loops with no stop bound, like "persistent mode, keep working, do not stop"

It prints a worst-case count of agent sessions and exits non-zero when a limit is exceeded.
Python 3.11+ (tested on 3.12), standard library only, no API keys, no network.

## Why

On 14 Dec 2026 an OpenAI Codex team member [posted](https://x.com/thsottiaux/status/2132327938427425201)
a Codex prompt to "allow 128 subagents and to use persistent mode", plus an `AGENTS.md` line about
"spawning up to 128 subagents in parallel whenever beneficial". The
[next post](https://x.com/thsottiaux/status/2132328102026199477) said: "This will destroy your usage."

Those exact lines are in `tests/fixtures/from_post/`. The guard blocks them:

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
```

## Try it

```bash
git clone https://github.com/KovraLabsAI/subagent-budget-guard
cd subagent-budget-guard

# a config with 128 subagents, nesting and persistent mode: exit 1
python3 subagent_guard.py --root tests/fixtures/fanout128

# a safe config: exit 0
python3 subagent_guard.py --root tests/fixtures/safe

# your own project, then start the agent only if the check passes
python3 subagent_guard.py --root /path/to/project -- codex
```

Output on the `fanout128` fixture, which adds nesting and a `.codex` config key (copied from a real run, see `RESULTS.md`):

```
subagent-budget-guard 0.1.0: scanned 2 file(s) in fanout128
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
```

The `fanout128` text is written by us to cover more phrasings; `from_post` holds the
original lines.

## Limits

Defaults: `max_subagents = 8`, `max_depth = 2`, unbounded loops not allowed, no multiplier cap.
These are our defaults, not a vendor recommendation. Override them with flags or with a
`.subagent-guard.toml` in the project root:

```toml
max_subagents = 4
max_depth = 1
allow_unbounded_loops = false
max_multiplier = 50
```

```
--root PATH               folder to scan (default .)
--prompt FILE             extra prompt file, repeatable
--config FILE             limits file
--max-subagents N  --max-depth N  --max-multiplier N  --allow-unbounded-loops
--json                    machine-readable report
-- CMD ...                run CMD only if the check passes
```

Exit codes: `0` within limits, `1` a limit is exceeded (CMD is not started), `2` usage error.

## How the number is computed

It counts agent sessions, not tokens. With fan-out width `W` and nesting depth `D`,
one round runs `1 + W + W^2 + ... + W^D` sessions (the root agent plus each level).
That is multiplied by the number of rounds a loop is allowed. Examples from the test suite:

| Config | Width | Depth | Rounds | Sessions |
| --- | --- | --- | --- | --- |
| 4 subagents, no nesting, no loop | 4 | 1 | 1 | 5 |
| 3 subagents, "stop after 5 rounds" | 3 | 1 | 5 | 20 |
| 3 subagents, "max depth 2" | 3 | 2 | 1 | 13 |
| 128 subagents, no nesting | 128 | 1 | 1 | 129 |
| 128 subagents, capped at depth 2 | 128 | 2 | 1 | 16,513 |

Nesting with no depth number and loops with no round, time or budget bound are reported
as unbounded. How many tokens each session spends depends on the model and the task, so
the tool does not guess a token or dollar figure.

## What it does not do

- It reads text with patterns. Unusual phrasing can slip past it, and it can flag text
  that is only an example. Lines that forbid something ("never spawn 128 subagents",
  "subagents must not spawn their own subagents") are not counted.
- Config keys are matched by name pattern (`max_threads`, `max_subagents`, `concurrency`,
  `max_depth`, `persistent`, ...), not by an official Codex or Claude Code schema.
- It does not watch a running session. It is a gate before the start.

## Tests

```bash
python3 -m pip install pytest
python3 -m pytest -q
```

27 tests on real fixture folders in `tests/fixtures/` (safe, from_post, fanout128,
persistent, nested, bounded_loop). Full output in `RESULTS.md`.

## License

MIT, Kovra Labs.
