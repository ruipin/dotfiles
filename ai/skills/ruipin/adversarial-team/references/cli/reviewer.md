# Reviewer CLI

```sh
team_review find --pass "$pass" --severity MAJOR --location client.py:42 \
    --evidence "Timeout sent POST twice" --impact "Duplicate charge" --action "Restrict retries" --check "Assert one send"
# Set event_id from the successful find receipt's event_id.
# Stop all project access, including helpers, before reporting.
team_review report --pass "$pass" --critique "$event_id" \
    --text "Timeout reproduced. GET untested. POST guard outstanding."
```

In `initial`, findings are historical snapshots of your own work even after recovery.

In `review`, check `todo --current` for recurrence even on resolved findings. This applies from the first pass in low effort builds.

* For PENDING_RECHECK, inspect the canonical finding’s `decision` in `todo --current`. It retains the latest FIX, VERIFY or ACCEPT with its checkpoint, evidence and any reason. If unclear, read `history ID` for context, matching the canonical `finding_id`. If still uncertain, alert root and leave it pending.
* For PENDING_VERIFICATION or PENDING_RECHECK, test the current checkpoint and supply fresh evidence. Use `verify ID` on success or `reopen ID` on failure.
* If a VERIFIED or ACCEPTED issue recurs, use `reopen ID` on the same finding.
* Leave DISPUTED, BLOCKED and DEFERRED to root.

Supply `--pass`, `--expected-version` and `--evidence` for `verify ID` and `reopen ID`. Neither supplies report critique.

In `review` only, use `observe ID` with the latest version, `--pass` and all `find` fields to critique the same issue without changing disposition. Use `find` for a separate issue, even a nit. The observation receipt adds observation.evidence and observation.pass to the original fields. For a single failed recheck, `reopen ID`, then `observe ID` using the returned version, then `report` with the observation's event_id.

Cache each successful `find` or `observe` receipt’s `event_id`. Discard IDs on a new pass. With a complete cache, skip the extra `todo`. Cite every eligible event exactly once in any order, e.g. `--critique "$event_id" --critique "$other_event_id"`. Use `finding_id` (receipt `id`) for `show` and updates. Required `--text` summarizes checks, gaps and outstanding work, stating when none remain.

Alert root about superseded work. On REJECTED stay stopped until root gives correction instructions. Initial reviewers see status without reasons.

After rejection, recovery, lost replies, cache loss or uncertainty, follow [recovery](recovery.md) as applicable. Rebuild IDs from `todo --current` using the current pass’s `report` action (`critique`). Invalidated events remain in `history --mine`. If authorized to critique but no report action appears, record fresh critique because no events qualify.
