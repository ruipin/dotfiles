# Dispatch

* For new work assign at least one writer and follow [reviewer timing](setup.md#reviewer-timing) for independent coverage per writer.
* For review alone assign only reviewers. Adjudicate findings from their reports without requesting edits or writer responses.
* Use fresh reviewers for independent judgments. Reuse reviewers for their own rechecks.
* Across all roles, concurrency limits simultaneous work only. Schedule assignments in waves. Never combine or drop independent objectives solely to fit available slots. Check capacity before spawning. Idle or released agents may still occupy slots.
* Apply [review effort](setup.md#review-effort) at each dispatch.
* Enforce permissions with tools where possible. Confirm required roles can be staffed before work begins. If required delegation is prohibited or unavailable, even mid-run or for one role, issue STOP immediately and halt all active assignments. Explain the constraint and leave the next step to the user. Never continue solo or substitute self-review.

Choose portable lowercase names with underscores (`r_retry`, `r_retry_2` on collision). Match launcher names and actor IDs where supported. Agree on scope and keep the live project stable for each review. Give each agent its role, mode, authorized directory if applicable, actor, checkpoints, expected output and escalation path.

For every `initial` assignment, including nested ones, isolate the reviewer from inherited history, writer commentary, submission records, other assessments and shared logs. On recovery reconcile prior exposure by actor. For exposed or uncertain initial reviewers disclose the gap and require fresh isolated contexts. Halt if unavailable.

Fill in the assignment phase from setup for every reviewer dispatch. In manual mode supply the complete filtered checkpoint in the message. Pass all [delegation constraints](../delegation.md) and share only phase-allowed inputs.

```text
mode=<manual or CLI> directory=<absolute path if applicable> role=reviewer
agent=<actor> parent=<parent actor> owner=<responsible writer or root for review-only>
phase=REVIEW assignment_phase=<initial or review> checkpoint=<current checkpoint> pass=<assigned pass>
Follow <skill>/SKILL.md. Project access=<authorized read-only scope or none>. Exclude all review directories.
Brief=<goal and acceptance criteria> scope=<assigned work> constraints=<applicable instructions and limits>
Use <all assigned skills and their resolved paths>.
Challenge the current project on <assigned question>.
```

For dedicated reviewers keep all assignment fields and tailor the question as follows.

For `r_read` (readability)

```text
Use $readable-code in review mode.
Check the change against every applicable rule, including comment style,
indentation and code style. Also run the New Hire check.
Where could a newcomer misunderstand <assigned scope>, its tests or documentation?
```

For `r_context` (context cost)

```text
Is the context cost justified on representative paths? Measure or estimate input size
by role and path, including repeated loads. Propose safe reductions with a check
for required behavior, or explain what would be lost by cutting further.
```

## Duplication

Append this question to `r_context` or use it for the separate `r_duplication` assignment with the applicable specialties, as selected during setup.

```text
Prioritize duplicated or misplaced responsibilities across files. Also check for
repetition within each file, including across sections. Where should each rule
or behavior live? Identify useful reminders to keep and how to verify any cuts.
```
