# CLI

Use only this CLI for coordination records except root’s user-facing coverage updates. Anyone with database access could impersonate root or read hidden rows. In your shell set `session` to the authorized **absolute** session path and `actor` to your assigned name. Run this setup from the installed skill directory before changing directories.

```sh
review_script="$PWD/scripts/review.py"
team_review() {
    python3 -B "$review_script" --session "${session:?set absolute session path}" --as "${actor:?set assigned name}" "$@"
}
```

Read your commands only — [root](root.md), [writer](writer.md) or [reviewer](reviewer.md).

* On assignment, resumption, recovery or a new pass read `team_review todo --current` once. Check brief, constraints, scope, phase, checkpoint, project_access, assignment_phase and pass as applicable. Root authorization and stop rules still apply. Receipts never grant access.
* Current passes and assignments inherit matching top-level constraints. Resolved findings retain impact and action for recurrence. Current and changed findings group suggested actions under `commands` when available. Plain `todo` lists actions and waits. These suggestions are partial. Reviewers in `review` can also `observe` before reporting.
* Use `show ID` for detail, `todo --full` for visible record snapshots and `history FINDING_ID` for visible events, including observation evidence.
* Prefer waiting for a notification when practical. On notification refresh promptly. If polling `team_review status`, increase the interval up to a bound while status stays unchanged. Compare its actor-visible `revision` with your cached view. Status counts visible unresolved findings outside initial isolation. Root also sees due notice and pending report counts. Session version alone misses participant writes. Never skip changes between your cache and a receipt’s `previous_revision`. On `assignment ended` stop polling and stay stopped until root restarts you. Only `history --mine` remains available.
* Cache findings by ID with versions, pass and revision. On a visible change within a pass use `team_review todo --since "$revision"` with the **cached** revision. Replace entries in `changed`, drop any cached IDs in `removed`, then adopt the returned revision. This updates findings only. Read `todo` as needed for actions or blockers. On `refresh_required=true`, a lost cache or uncertain scope, replace the cache from `todo --current`. Reviewers can cite complete same-pass receipts directly.
* Use current `--expected-version` for finding updates. On conflict refresh and reassess. After recovery supply `--epoch "$epoch"` before every write command.
* The CLI sends no messages. Run experiments separately.
* For timeouts, lost replies, unexpected changes or storage failure follow [recovery](recovery.md) before retrying.

Read [architecture and tests](../../scripts/README.md) only when maintaining the CLI.
