# Root CLI recovery

Stop all access first. Use `recover --reason TEXT` after unexpected changes or interrupted handoffs. If restoring a database, use only a consistent offline SQLite backup from the same CLI and recover immediately before resuming. Replace stale constraints and checks [together](root.md#phase-changes).

Under the [recovery protocol](../protocol.md#recovery), `recover` rotates the epoch and passes, pauses writers and clears prior reconciliation provenance. It restarts all reviewers, including released ones, in their prior phase pending reconciliation.

For low effort builds check `has_published` in `todo --current` before reconciliation. If a restored backup may predate an actual first publication, stay stopped.

1. Prefer a newer consistent backup that records publication. Reconcile any [pending fresh review](../orchestrator/fresh-review.md#decide-and-return) before proceeding. If completion or transfer cannot be established, follow its STOP rules and halt.
2. Only if the restore cannot recover publication history, STOP the affected build and start a replacement low effort build. Reconcile files and carry forward findings with their public labels and evidence. SWITCH to a writer solely to submit the reconciled work unchanged. Publish it and require validated reviewer coverage per writer before authorizing edits.

When resuming a recovered session, reconstruct gaps from receipts, participant accounts, files and current instructions. Reconcile disclosure history per actor outside the database. A backup may predate START and subsequent disclosure. For any restored `initial` reviewer with prior or uncertain exposure, require a fresh isolated context without old messages or hidden evidence. Halt if unavailable. Record provenance with `reconcile --evidence TEXT` and restore missing records through fresh passes. Require new reads and epoch tokens. Repeat checks and reports and republish builds before closure.

If the backup predates a finding, include its public label and source (such as a saved receipt) in reconciliation and the replacement finding’s evidence. This links the original label to the new ID. Keep using the label in reports. Recover team coverage from user-facing updates.

Start a fresh session in a new directory for stale briefs or outdated assignment scopes. Preserve the old directory and reconcile prior work manually before dispatch.
