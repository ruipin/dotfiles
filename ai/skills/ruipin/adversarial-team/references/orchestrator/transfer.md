# Transfer approved repairs

After the review-only session ends and all stops are confirmed, return to the eligible paused build or start a new build for authorized repairs. Report **review open** through transfer. In CLI mode follow the [session switch instructions](../cli/root.md#switching-sessions).

Root may reuse the original writers when reasonable. Weigh the value of continuity against the expertise needed for the approved changes. A new writer may be a better fit for substantially different work.

Recall the owner in a paused build only within their assigned scope. If existing ownership or scope prevents the repair, STOP that build and start a new one. In a new build give even returning writers new assignments. Follow the build’s [reviewer timing](setup.md#reviewer-timing) and explicitly activate each writer in WRITE before editing.

Assign outstanding findings to responsible writers. Record source session, ID, severity, location, evidence, impact, action and check. Keep stable public labels across sessions. If the issue was resolved in this build, REOPEN its original ID. Otherwise open a finding (CLI `root-find`). Keep prior reviews hidden from any new initial reviewers.

Confirm every outstanding finding has transferred before writing. Run normal writing, publication and rechecks by this build’s reviewers.
