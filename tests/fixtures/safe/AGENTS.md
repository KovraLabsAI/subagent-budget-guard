# Repo instructions

Run `pytest -q` before every commit. Keep functions small.

## Sub-agents
Use up to 4 subagents for independent file searches.
Subagents must not spawn their own subagents.
Never spawn 128 subagents for a task this size.
