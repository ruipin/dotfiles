# Fresh review

Only root runs this sequence, on request. Coordinate one session at a time.

Use the [change comparison](review.md#after-changes) only to decide when to run. Every round, even after a replacement build, keep the full scope of the original request, user clarifications and applicable constraints.

* For a change, have reviewers inspect the latest in-scope diff including writer edits. Honor explicit comparison refs where available. For a fixed comparison, use the [original resolved base](setup.md#session-setup) even after repair commits. Cover committed, staged and unstaged changes plus any in-scope untracked files.
* For a whole artifact, have reviewers inspect the entire current artifact.

No exact starting snapshot is required. Disclose comparison gaps. On delayed acceptance leave closed sessions closed and reconcile drift against the offered result before dispatch. Clarify material uncertainty about the target with the user.

## Start from zero

Choose the authorized fresh directory or conversation checkpoint under [setup](setup.md#session-setup). For an open build ready for CLOSE, confirm all stops including helpers. **Before pausing**, record a pending fresh review with that destination in the build’s root-only records. This must block CLOSE.

* CLI — Withdraw one passing required check with `invalidate-check NAME --reason "Fresh review pending at DIRECTORY" --expected-version N`. Verify the check and integration cleared.
* Manual — Log a pending check and the destination in events and state. Clear final integration.

Then suspend the build’s project access, polling and logging. Keep the link out of the fresh session.

In CLI mode follow the [session switch instructions](../cli/root.md#switching-sessions) on entry and return.

As the same root, complete setup and dispatch for a separate **review-only** session at C1. Start with empty records at the chosen destination.

* CLI — Use `init --mode review` with the usual brief, constraints and required checks.
* Manual — Start new event and state logs or a new conversation checkpoint if files are prohibited.

Staff all required objectives with entirely new reviewers in isolated contexts, including nested reviews. Supply only the scoped inputs above. Exclude prior sessions’ records, assessments, hints, explanations and decisions from all fresh dispatches, logs and reviewer contexts. Apply the usual independent reports, critique and validation rules.

## Decide and return

Adjudicate every finding under the requested stopping and repair conditions. Never assign writers or switch to WRITE here.

* If no changes are warranted, resolve findings with evidence and CLOSE after all gates pass.
* If fixes are needed, leave actionable findings unresolved. STOP with their evidence and next actions.
* If setup, review or transfer cannot finish or repairs lack authorization, follow STOP and notice rules. STOP the open build too as soon as safe. Cite the fresh session and outstanding work in the build, disclose gaps and halt.

Return to a paused build only after the fresh session ends and all stops are confirmed. Refresh its checkpoint and confirm the project is unchanged. Apply recovery on doubt. Never resume a stopped or closed session. Without a paused build, finish at handoff unless authorized repairs require a new build.

On interruption, recover the link from the build’s manual records or locally filter root’s `history --mine` output to the relevant check withdrawals and outcomes before reading it. Reconcile both sessions, stops and every transfer. Preserve the pending check across recovery. If completion or transfer cannot be established, follow the incomplete review rule above.

For authorized repairs, [transfer findings to the build](transfer.md).

## Finish

Only after a clean fresh result or full transfer and resolution, rerun any withdrawn check and clear the pending gate with passing evidence, fresh session and outcome in the build.

* For further actual changes, complete any requested steps before repeating from zero.
* Otherwise integrate again and finish through the usual CLOSE gates.

At handoff account for every session, including transferred issues and their final outcomes.
