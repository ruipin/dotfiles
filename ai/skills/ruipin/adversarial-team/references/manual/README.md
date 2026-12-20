# Manual coordination

Example invocation — “Use $adversarial-team without the CLI to review this design.”

Coordinate only through messages and manual records. Never use review scripts or a database for coordination. Root supplies filtered checkpoints with phase, pass and permitted access. Each new pass replaces the previous one for that agent.

Stay within your session. Only root may access linked sessions to reconcile a [fresh review handoff or recovery](../orchestrator/fresh-review.md), one session at a time. Root may consult the pending link while the build remains suspended. Keep prior records out of fresh agents’ contexts. Never access unrelated sessions.

When maintaining this skill, you may run its scripts for isolated tests. Keep test data and databases in fresh temporary directories. Never use real review data for tests.

Only root follows [manual logging and example](root.md).
