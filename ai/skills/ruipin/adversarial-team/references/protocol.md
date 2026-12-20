# Shared protocol

Exclude all review directories from project searches, diffs and commits. Report material updates to root immediately, directly or via parents. Only root contacts the user, assigns canonical finding IDs, adjudicates findings, breaks team ties, issues reviewer RELEASE (one assignment, any depth) or ends review via STOP or CLOSE. After stopping access and reporting, agents may end their turn pending recall. Assignments remain active.

On every resumption refresh the filtered checkpoint and confirm authorization before access. Reuse instructions only if fully visible and known unchanged. Reread them after changes, recovery, compaction or any doubt.

## Skills and delegation

Consult the catalog per assignment. Within permissions apply requested, assigned and directly relevant skills. Report skill changes and missing requirements to root promptly.

Every writer must use the [`$readable-code`](../../readable-code/SKILL.md) skill from first draft through every revision. The dedicated readability reviewer must use it in review mode every pass. Other roles, including evidence helpers, omit it unless specifically requested or required by higher-priority instructions.

Before delegating, including evidence collection, follow [delegation](delegation.md). Route delegated judgments and rechecks through root as independent reviewer assignments. Never start another team. If required delegation is prohibited or unavailable, halt and alert root immediately.

## One live project

Start the session at C1 in REVIEW. Respect existing dirty and untracked work. Checkpoints require no copies, hashes or commits. They label scope and project state but cannot lock files, detect outside edits or restore contents.

* REVIEW — Root and reviewers on authorized passes may read concurrently. Nobody edits. Paused writers have no project access and may respond from existing evidence only.
* WRITE — Only the writer activated by root accesses the project. Integrate prior work in place.

Stop all project access including helpers before reporting, submitting or handing off. Confirm the stop to root. Resume only on explicit root instructions for a correction or fresh pass. Publication advances the checkpoint and restarts REVIEW.

## Recovery

If unexpected changes, unclear ownership or uncertain recovery cast doubt on a checkpoint, stop access immediately and alert root, even during WRITE or after sealing. Preserve user work. Never automatically restore files.

After confirming all stops, root enters a fresh root-only REVIEW checkpoint before inspecting files. Retire old passes and withdraw any candidate and publication credit. Root applies the [reset rules](orchestrator/review.md#reset-rules) and reconciles files and instructions before explicitly reauthorizing access. Never reuse stale evidence. Repeat uncertain work.

## Findings

Use stable IDs for agents, checkpoints, passes and findings. Track even nits. Rate impact separately from disposition.

* BLOCKER prevents safe use or a required outcome.
* MAJOR substantially impairs correctness or reliability.
* MINOR has limited impact.
* NIT flags a small improvement or residual trade-off.

Reviewers send findings to root immediately and file critique only for their assigned owner.

* For your assigned writer, relay findings through root in `initial`. In `review` also notify the writer directly.
* For another writer, notify root alone on every pass. Root records the issue under the responsible owner (CLI `root-find` for new issues) and routes rechecks to an authorized reviewer in `review` for that owner.

## Dispositions

* FIND or failed verification → OPEN with owner, evidence and next action.
* Writer FIX → PENDING_VERIFICATION. Reviewer VERIFY with current evidence → VERIFIED.
* Writer DEFEND → DISPUTED. In REVIEW root may ACCEPT OPEN (both modes), DISPUTED or PENDING_RECHECK with evidence and reasoning that no change is warranted → ACCEPTED.
* Root DEFER or BLOCK → DEFERRED or BLOCKED. Only root may REOPEN a BLOCKED, DEFERRED or DISPUTED finding → OPEN.
* OBSERVE appends checkpoint-specific critique without changing disposition.
* Root may open findings independently. Every reviewer still owes critique. Merge duplicates only within one owner and reset the canonical finding to OPEN. Resolve cross-owner findings separately.

Only VERIFIED and ACCEPTED resolve findings. When evidence undermines either, REOPEN the same ID even at the same checkpoint. In WRITE only root may REOPEN, and only for these resolutions on reported evidence.

Alert root immediately if a passing check becomes unreliable.

At each new checkpoint prior resolutions and pending verifications move to PENDING_RECHECK, blocking CLOSE. VERIFY or ACCEPT with fresh evidence, or REOPEN on failure.
