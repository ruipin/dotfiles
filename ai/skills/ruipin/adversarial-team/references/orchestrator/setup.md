# Setup and staffing

## Review effort

Apply the requested effort to all rounds and pass it to delegates, including nested reviewers and helpers. Preserve independent review and dedicated roles. Effort alone never authorizes edits, commits or fresh reviews.

* **Default** — Start writers at High reasoning effort and reviewers at Medium. Prefer higher effort for writing, raise it for difficult risks and reserve the highest for demanding synthesis.
* **Low effort review** — Start writers at Medium and reviewers at Low. Combine compatible work to use fewer writers and reviewers where justified. Explain the lower cost and risk of reduced accuracy.
* **High effort review** — Start writers at High or xhigh and reviewers at High. Split work, add specialists or run targeted passes only for specific risks.

Use root's model where supported. Adjust reasoning to risk and task complexity. Inherit defaults when overrides are unavailable.

## Reviewer timing

* **Low effort builds only** — Plan coverage up front. Assign only writers at C1 and SWITCH directly to one writer. Defer all reviewer assignments and dispatch until the first ADVANCE publishes the work. Then assign reviewers per writer directly in `review`, including late and nested reviewers. Skip `initial` entirely.
* **All other sessions** — Assign reviewers in `initial`, even when joining late. This includes default and high effort builds and every review-only session, including fresh reviews at low effort.

Only the deferred period permits SWITCH without validated reviewer coverage, including handoffs and repeat switches. Recovery preserves whether first publication occurred, even when it clears publication credit. Always reconcile before resuming.

## Session setup

Every session requires a coordination record. If all records are prohibited, including conversation checkpoints, decline the team workflow before setup or dispatch and explain that the team needs a record to track decisions and recover work.

Choose **manual** immediately if requested (including “no CLI”), if files or logging are restricted or if the work includes editing this skill’s review scripts. Otherwise use **CLI** by default. Fall back to manual before dispatch if Python 3.8 or newer, SQLite, reliable shared local storage, trust or agreement on CLI-only database access is missing.

In CLI sessions warn the team that actor names are self-declared. Anyone with database access could impersonate root or read hidden material. Enforce project permissions separately.

Never change modes mid-session or maintain competing logs. If a CLI session expands to include edits to this skill’s review scripts, confirm all project access has stopped, issue STOP and start a fresh manual session before those edits.

If file logging is prohibited, skip directory setup and use a manual conversation checkpoint. For file logs, use a user-specified or previously authorized location without asking again.

Otherwise, in a repository, choose a fresh `.adversarial-review/<session-id>/` directory. Before creation or dispatch, check that exact path with the repository’s VCS. If it confirms the directory is ignored, proceed without asking. If the path is unignored or the result is uncertain, propose the path, warn that logs may appear as untracked files and await permission. Leave ignore rules unchanged.

If the user declines repository storage or there is no repository, use a private, unique directory in the system temporary directory (e.g. `/tmp`). This fallback is pre-authorized. Do not ask again.

Announce the review directory, if any, at startup, recovery and handoff. Omit log filenames. Pass the review directory exclusion to every agent.

Before each dispatch, match disciplines and risks for all roles to [specialties](specialties.md). Plan reviewers by independent objective and required skills before considering slot limits. Give each reviewer a distinct question. Duplicate a check only for a specific benefit.

In builds, ensure every affected writer has reviewers covering all applicable specialties, including for shared changes. A reviewer can verify only their assigned owner's findings. Nested reviewers inherit their parent's owner.

For each applicable objective below, assign a dedicated reviewer per affected writer. In review-only work assign one per applicable objective. Never combine either with another role or objective.

* **Readability** (`r_read`) for code, scripts, tests or executable examples.
* **Context cost** (`r_context`) for skills, prompts, agent instructions or other work materially affecting model context.

Context cost includes [duplication](dispatch.md#duplication) by default. Root may assign that check to a dedicated reviewer when an independent assessment would help or when duplication matters outside a context review. Assign the check once per affected writer, or once in review-only work.

Record outcome, acceptance criteria, baseline (including pre-existing changes), constraints, permitted changes, required skills, assignments, omissions and reasons, checks and stopping point. Describe the baseline without automatically saving a snapshot. If a snapshot would materially help comparison, ask the user before saving or committing it unless already authorized.

For a fixed Git comparison, record the effective base’s full commit ID before edits or commits. Resolve moving refs such as `HEAD~1`. For `git diff A...B` use the original merge base of A and B. Carry that ID as scope through dispatch, transfers and delayed acceptance. Re-evaluate the base each round only for an explicitly rolling comparison. Disclose unavailable refs or other gaps.

Staged and unstaged diffs can change after commits. If this materially affects scope and the user's intent is unclear, clarify whether to use the latest diff or preserve the original comparison before editing. Follow the snapshot permission rule above and preserve unrelated staged work.

Describe the planned team at startup. After dispatch and on recovery, tell the user who actually started. Give each agent’s name or ID, role, task and specialties, including delegates and helpers. Explain material decisions to combine distinct review objectives or specialties, intentional overlap, each omitted relevant specialty and any decision to skip a separate general reviewer on substantial work. Reassess, record and report coverage changes promptly.

In CLI mode these user-facing updates are the authoritative coverage record, including helpers and reasons for omissions. On recovery consult them, clarify gaps with participants and update the user. Keep no separate log.
