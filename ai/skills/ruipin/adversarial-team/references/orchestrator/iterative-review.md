# Iterative Review

An explicit **Iterative Review** request authorizes fixes and Git commits within user limits. Start with a review-only session. For existing builds or known findings, continue at the applicable step.

1. Complete independent assessments, investigate uncertainties and adjudicate the round. If no findings above NIT remain, report any nits and ACCEPT them with reasons. Finish through normal gates without further fixes or commits.
2. Before fixing **anything** from this round, check for significant decisions needing user input or insufficient information for a correct fix, including low confidence after targeted investigation. If either arises at any point, even during edits or rechecks, preserve completed work and pause the whole batch, including obvious fixes, unless the user directs otherwise. Follow immediate notice rules. Explain the options and impact or missing evidence. Ask for the decision or evidence needed to resume. Keep the session and unresolved issues open while awaiting a reply. Never guess, declare success, commit or start another round while paused.
3. If reviewing without writers, STOP with evidence and [transfer to a build](transfer.md). When ready, fix **all** actionable findings from the round, including nits. Complete publication, original build reviewers’ rechecks and required checks.
4. After confirming all stops, root [commits](#git-commits) only that round’s approved, verified changes. Preserve unrelated work, including staged changes and unrelated hunks in the same files. Record the commit. Avoid empty or duplicate commits.
5. Run a [fresh review](fresh-review.md) of the full original scope before CLOSE. Apply steps 1–2 when adjudicating its findings. During a pause keep the review open and preserve the pending check and prior commits. Repeat steps 3–5 only when ready.

## Git commits

Before committing, check that the proposed repairs apply to `HEAD` and work without other staged or unstaged changes. If they depend on uncommitted work, pause as in step 2. Ask whether to include the specific dependency or leave the repairs uncommitted. Never include user changes without permission or commit a broken subset.

Use the subject `AI Review: <short imperative summary>`, then a blank line and a required body. For each fixed finding, list its stable public ID, the problem and the chosen solution. Write concisely for repository readers. Omit private information and review logistics.

```text
AI Review: Reject duplicate assignment flags

- F3 A second owner flag silently changed ownership. Reject duplicates during parsing.
- F4 The default parent made an explicit parent look repeated. Apply the default after parsing.
```

Outside Git or when commits are prohibited, disclose the omission and continue. Report commit failures and retry when safe. If still unavailable, explain the gap and continue only if permitted. Apply recovery and recheck on unexpected changes.
