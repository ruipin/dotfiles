# Root CLI commands

After setup use `team_review` with `actor=root`. Include acceptance criteria, permissions, required skills and stopping point. Keep the brief and constraints safe for initial reviewers.

For **low effort builds** use `init --mode build --low-effort`. Follow [reviewer timing](../orchestrator/setup.md#reviewer-timing). Switch directly to a writer. After first publication, newly assigned reviewers enter `review` directly. The example shows a standard build.

```sh
team_review init --brief "$brief" --constraints "$constraints" --mode build --check unit
# Example versions only. Use root's session version and check the receipt chain below.
team_review todo --current
team_review assign w_client --role writer --scope client.py --expected-version 1
team_review status
team_review assign r_retry --role reviewer --owner w_client --scope client.py --expected-version 2
team_review status
team_review assign r_read --role reviewer --owner w_client --scope client.py --expected-version 3
```

Repeat `--check` per requirement. For review alone use `--mode review` and omit writers and owners. Use `--parent NAME` for descendants. Nested reviewers inherit the parent owner for finding access. Dispatch absolute directory paths. Keep exports private.

## Switching sessions

[`team_review`](README.md) reads `session` and `actor` on each call. Before `init` or resumption, set `session` to the authorized absolute directory and `actor` to the assigned name. Restore the paused build’s values on return. Discard cached records, revision, versions, pass and epoch on each switch. Root reads `team_review todo --current` after initialization or resumption. Each assignee reads their own current view before acting. Relay these steps to returning writers with their assignments.

## Phase changes

For `assign`, `switch`, `advance`, `recover`, `reconcile`, `root-find`, checks, integration, STOP and CLOSE, use root’s top-level session `version` for `--expected-version`. A receipt’s `version` belongs to the returned record, e.g. an assignment for `assign` or `switch`, a submission for `submit`.

Between consecutive assignments or for any version-only refresh, use root’s `status` only with a complete cache and no missed receipts. Each receipt’s `previous_revision` must match your cached revision before you apply it. The resulting `revision` must match the one in `status`. Otherwise refresh with `todo --current` and reassess. Participant writes can change `revision` alone. Never advance your cache from a poll.

On `advance` or `recover`, replace shared constraints with `--constraints TEXT` plus the **complete** check list, e.g. `--check unit --check lint`. First compare the replacement check names with the brief. Omitted checks retire. Omit both flags to keep constraints and check names. Either way, passing evidence and integration reset. Assignment scopes stay fixed.

1. Validate and acknowledge each first report. Reviewers in `initial` still need `start NAME` or, if active, `advance` before disclosure or nested review. Low effort build reviewers already start in `review` and need no extra pass for nested review.
2. `switch NAME` enters WRITE. Each switch requires a new candidate. Apply the [reset rules](../orchestrator/review.md#reset-rules).
3. `submit` pauses the writer and changes the session version. Publish with `advance --submission ID` or resume via `switch NAME`. Review-only sessions omit `--submission`.
4. `advance` refreshes active reviewer passes. Use `start NAME` with the latest assignment version from `todo` for repeat passes and to restart each released reviewer. Require a validated recheck from every reviewer.

## Root decisions

Use the target's current `--expected-version` from `todo` or `show ID`. Root decisions in active sessions advance the session version. Both `advance` and `recover` refresh all unmerged finding versions. Consult `team_review COMMAND --help` for flags.

* **Report** — Use `show REPORT_ID` with the `id` from the `validate` or `reject` action. Prefer `--citations` when you have complete cached FINDs. Inspect the prose and every entry in `critique`.
* **Citations** — Inspect a complete cached FIND from this session and epoch only when its ID and version match the event’s `unchanged_finds` entry and its actor and pass match the report. Use `show EVENT_ID` for unmapped citations, OBSERVE, missing, incomplete or stale caches, mismatches, corrections, disputes or any doubt.
* **Decision** — Both decisions require the report version. For corrections use `reject REPORT_ID --reason TEXT`. Repeat `--invalid-critique EVENT_ID` to exclude invalid citations. Omit for prose alone. Resolve findings separately and relay phase-safe instructions. Only `validate REPORT_ID` counts.
* **Assignment** — `start NAME` and `release NAME` use the assignment version after report validation. Release ends access.
* **New finding** — Use `root-find --expected-version N` with `--severity`, `--location`, `--evidence`, `--impact`, `--action` and `--check`. Supply `--owner WRITER` in builds. In WRITE name only the active writer and use reported evidence. Root owns review-only findings.
* **Duplicates** — Use `merge CANONICAL DUPLICATE --other-version N --severity LEVEL --reason TEXT`.
* **Disposition** — In REVIEW investigate disputes. For OPEN (both modes), DISPUTED or PENDING_RECHECK only, use `accept ID --session-version N --reason TEXT --evidence TEXT`. Other options include `reopen ID --evidence TEXT` or `defer ID --reason TEXT`. In WRITE, use `reopen` only when reported evidence contradicts VERIFIED or ACCEPTED. Reuse the ID, including for any subsequent `block`.
* **Finding and notice** — When everyone agrees information is missing, notify the user immediately, before logging. Use `block ID --missing TEXT --resume TEXT`. For a new issue use `root-find` first. During WRITE after sealing or for an inactive owner, retain the notice evidence and record the new finding, block and delivery at the first allowed transition (owner active or REVIEW). Never substitute another owner or delay notice. Resume via `reopen` in REVIEW.
* **STOP before logging** — Include each communicated but unlogged gap in `stop --reason TEXT` with its owner, issue, impact, missing information, resume conditions and delivery evidence. Never invent notice IDs. Record delivery separately for existing due notices.
* **Delivery** — `block` returns the finding. In `todo`, match its ID to `finding` in `notices`. Use the notice ID and the matching `deliver` action's `expected_version` to record delivery once with `deliver NOTICE_ID --expected-version N --evidence TEXT`. After STOP only root may still record `deliver` for a due notice, using the current notice version and any required epoch. Access remains stopped. In `todo --full`, `problems_at_stop` preserves the old snapshot while `closure_blockers` shows current gates. CLOSE permits no further writes.
* **Checks** — In REVIEW use the session version for `check NAME --evidence TEXT` to record a pass. If a rerun fails or the evidence becomes invalid, withdraw that pass with `invalidate-check NAME --reason TEXT --expected-version N`. This clears only that check and final integration. Record fresh passing evidence and integrate again before closure. Use `todo --current` for all checks and `show EVENT_ID` for the saved snapshot and any withdrawal reason.
* **Session** — After all other gates clear, record the final review against the brief with `integrate --evidence TEXT`. Repeat after any restart or changed decision. Read `preflight`, then `close` to repeat gates atomically. Only root can run `preflight` or `export`.
* **Stop** — Use `stop --reason TEXT` with the session version at a stop boundary even with open issues. Prefer `--compact` with cached findings. It returns blockers and outstanding IDs, versions, owners and statuses in place of full snapshots. If the cached revision differs from `previous_revision` or details are missing, read `todo --full`. Both forms save the full snapshot for `export`.

On unexpected changes, interrupted handoffs or storage failure, stop all access immediately. Follow [root recovery](root-recovery.md) before restoring a backup or resuming work.
