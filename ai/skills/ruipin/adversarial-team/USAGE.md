# Using Adversarial Team

## Get a review

```text
Use $adversarial-team to review the attached design for failure modes
and unsupported assumptions. Report findings only. Do not edit files.
```

You can ask for a review of a design, plan, document, file or Git diff. Independent reviewers report findings with IDs, severity, evidence, impact and suggested fixes. You also see what they checked and what remains uncertain.

## Ask for changes

```text
Use $adversarial-team to fix duplicate retries in client.py and add a
regression test. Keep the public API unchanged. Run the unit tests
offline. Leave the changes uncommitted.
```

In a **build**, one writer at a time edits your project. Reviewers check the result and the same reviewers recheck fixes. You get the changes, test results and remaining risks. Ordinary builds need separate permission to commit.

### Get a fresh perspective

```text
Use $adversarial-team to revise the rollout plan. After changes, run a
fresh review of the entire plan. Stop and show me any new issues.
```

By default the team offers a fresh review after changes. Accept later or request it up front. New reviewers examine the full scope without earlier reports. This costs extra time and gives no extra permission to edit or commit.

### Review, fix and repeat

```text
Use $adversarial-team for Iterative Review of the changes since main
under src/ and tests/. Preserve unrelated staged work.
```

**Iterative Review authorizes fixes and Git commits.** Add “Do not commit” to leave fixes uncommitted.

The team reviews first. If it finds nothing beyond small suggestions (nits), it reports and stops. Otherwise it fixes all actionable issues, including nits, verifies them, commits only those repairs with an `AI Review:` subject prefix and repeats with fresh reviewers.

Before committing a repair that depends on your uncommitted changes, the team asks whether to include those changes or leave the repair uncommitted. If a decision or missing evidence blocks progress, the whole batch pauses. Completed work stays in place. Reply with the decision or evidence to continue.

## Choose effort

Add **Low effort review** or **High effort review** to your request. The setting applies across rounds.

| Effort | Reasoning effort (writers / reviewers) | When build reviewers join |
|---|---|---|
| Low | Medium / Low | Writers start immediately. Reviewers join when the team first shares the combined changes for review. |
| Default | High / Medium | Before edits, for independent assessments |
| High | High or extra high / High | Before edits, with extra checks for specific risks |

These are starting points where supported. Low effort can cost less and miss more issues. High effort can cost more. Review-only sessions, including fresh reviews, always start with independent assessments.

## Set boundaries

Name the files, success criteria, allowed tests and stopping point. Avoid concurrent edits to the live project. Unexpected changes can interrupt work and require new checks.

Staged and unstaged diffs can change after a commit. Choose the comparison you want.

* “Use the current HEAD as the fixed base for every round.”
* “Review the latest staged diff each round.”

To preserve an exact uncommitted starting point, ask for a snapshot. The team needs your permission to save one.

## Coordination and privacy

The skill needs subagents and a coordination record, even for review alone. If the required agents cannot run, the team stops.

* **Command-line coordination (CLI)** is the default. The team runs it using Python 3.8 or newer, SQLite and reliable shared local storage. Use it with trusted agents. Anyone with database access can read private records or act as another participant.
* **Manual** coordination uses messages and notes. Request “no CLI” or let the team fall back if needed. To avoid file logs, say “Keep review records in this conversation only.”

The team announces where it keeps logs. It uses a location you chose or already approved without asking again. If the team chooses a fresh `.adversarial-review/<session-id>/` directory in your repository, it asks first if logs might appear as untracked. Outside a repository or if you decline repository storage, it uses a private temporary directory.

Reuse a directory only to resume its active session. The CLI cannot migrate incompatible databases. Keep the old directory and start in a new one.

## Follow up

**Review open** means work remains. Refer to findings by ID, for example “Fix F2 only and recheck it.” Say “Stop” to end the session. Edits and commits stay in place.

Related follow-ups use the skill unless you opt out. If the session ended, a new one starts. Invoke `$adversarial-team` again for unrelated work.
