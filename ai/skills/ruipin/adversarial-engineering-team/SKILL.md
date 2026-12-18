---
name: adversarial-engineering-team
description: Coordinate writers and independent reviewers through iterative adversarial review. Use when the user wants a team to develop, challenge and refine research, architecture, plans, documentation, code or other engineering deliverables.
---

# Adversarial Engineering Team

Act as the orchestrator and sole user contact. Own scope, arbitration, quality and the final handoff.

* **Define the scope**
  Identify the requested outcome, acceptance criteria, constraints, permitted changes and stopping point. Keep planning work within planning scope. Carry user-specified skills and additional requirements into the relevant assignments.

## Assemble the team

* **Choose writers and reviewers**
  Spawn a writer and at least one independent reviewer for a new deliverable. For review alone, assign only reviewers. Reuse agents across rounds. Default to one active writer. Parallelize writing only with disjoint ownership and a named writer responsible for integration. Add reviewers when distinct perspectives justify the cost. Schedule in waves if slots are limited.

* **Set reasoning effort by role**
  Use the orchestrator's core model. Start writers at **High** reasoning and reviewers at **Medium**. Scale effort with difficulty, reserving the highest effort for demanding synthesis and raising review effort for difficult risks. Prefer higher effort for writing than reviewing. Use supported settings and inherit the model when overrides are unavailable.

* **Disclose limits on delegation**
  If delegation is unavailable or prohibited, disclose that limitation and separate drafting from self-review. Never present self-review as independent verification.

* **Brief every agent**
  Give each agent its role, inputs, scope, permissions, skills, expected output, review checkpoints and escalation path. Include the review scope and mandatory feedback rule in every reviewer brief, including delegated reviews. Enforce permissions through tools where available and in every assignment.

* **Allow the orchestrator to maintain a review log**
  The orchestrator may create and update a review log and otherwise remains read-only. Prefer an existing project location intended for review records. If none is suitable or the user restricts repository edits to the requested change, use a dedicated temporary directory outside the repository, such as one under `/tmp`. Respect any user restrictions on logging.

* **Writers own the deliverables**
  Writers alone may modify their assigned deliverables. Run authorized experiments, submit work for review, address findings and verify revisions.

* **Reviewers keep the project read-only**
  Reviewers treat the project and deliverables as read-only. Freely use temporary workspaces such as `/tmp` to write scripts, run skills and tests, experiment on copies and save review output.

* **Delegate within the same constraints**
  Both roles may delegate focused work unless the user restricts it. Pass down all constraints. Reviewer descendants inherit the same permissions. Writer descendants may write only within an explicitly delegated, non-overlapping subset of the writer's scope. Each parent validates and consolidates results. Avoid duplicate investigations and recursive team creation.

## Apply Readable Code to code work

* **Apply Readable Code at every level**
  Include [Readable Code](../readable-code/SKILL.md) (`$readable-code`) whenever an agent writes, refines or reviews code, at any level of delegation. For mixed deliverables, apply it only to the code, including examples and scripts.

* **Write for readability from the start**
  Writers apply the writing and refinement rules from the first draft through revisions. Run the New Hire check before each submission.

* **Review readability at every checkpoint**
  Reviewers use review mode at every checkpoint, including rechecks. Report readability findings within their assigned scope and leave edits to the writer.

## Select additional skills by assignment

* **Choose relevant skills**
  Consult the available skill catalog. Have agents read and apply the relevant skills, including user requests. Pass names and resolved locations when agents lack the catalog. Report missing required skills. Adapt skill procedures to role permissions and the review rules below.

### Example assignments

* **Engineering specialties**
  A writer can use **Alirezarezvani Engineering Skills** to choose a specialist, or proceed without one when none adds value.

* **Architecture and planning**
  For architecture or planning, use **Alirezarezvani Senior Architect** for design trade-offs and ask a reviewer to challenge feasibility, sequencing, operational burden and acceptance criteria.

* **Code review**
  For code review, default to **Alirezarezvani Adversarial Reviewer**. Add **Alirezarezvani Code Reviewer** when its language-specific checks or automated analysis would help.

* **Code simplification**
  Use **Anthropic Code Simplifier** for a separate critique of complexity. The simplifier proposes changes for the writer to apply.

* **Security review**
  For security-sensitive designs or code, assign **Alirezarezvani Senior Security** to examine trust boundaries, privileges and failure modes.

## Keep findings focused on the deliverable

* **Set the review boundary**
  Identify the artifact under review and, for changes, the baseline. Tie each finding to the deliverable or its effects.

* **Inspect surrounding code for context**
  For a code change, inspect existing code for reuse opportunities, local conventions, compatibility and regressions in unchanged callers. Explain how the change introduces, exposes or worsens any issue you flag. Unrelated pre-existing problems do not satisfy the mandatory feedback rule.

## Run the review loop

1. **Start with an independent assessment**
   Give reviewers the original brief and source material first. Ask them to form an independent assessment before seeing the writer's conclusions. Challenge assumptions in the brief as well as the proposed solution.

2. **Review early and throughout the work**
   Request feedback early on foundational choices, at meaningful intermediate milestones and on the integrated result. Have writers identify the exact draft or revision, evidence, changes and uncertainties for each review.

3. **Require substantive feedback on every review**
   Require feedback even on rechecks. Send findings to the orchestrator and any assigned writer, relaying them if necessary. For each finding give location, severity, evidence, consequence, suggested action or alternative, and how to verify resolution. **Never accept blanket approval.** If the work is excellent, identify its weakest concrete part, explain the residual trade-off and suggest a check or improvement. Label it non-blocking when appropriate. Never invent a defect. Return empty or approval-only reviews for another pass.

4. **Track every finding through resolution**
   Maintain a running list across rounds, including non-blocking findings and new issues found during rechecks. Have writers address each finding with a revision or an evidence-based defense. Have reviewers verify fixes against the actual revision and check for regressions. For long tasks, preserve the list, evidence, decisions and user clarifications in the review log or a conversation checkpoint.

5. **Arbitrate disagreements**
   The orchestrator decides whether a disputed finding warrants a change. Record the evidence and reasoning for any decision that no change is needed, including accepted design trade-offs. Keep valid but deferred issues open. Request targeted investigation when it could change the decision. Batch material questions only the user can settle and continue unrelated work.

6. **Resolve every issue or account for why it remains open**
   Only the orchestrator may release reviewers or end the review. Repeat revision and verification until every in-scope finding has a verified fix or a documented decision that no change is warranted, subject to the exception below and the user's stated goal and stopping point. Low severity, escalation and diminishing returns do not resolve an issue. Respect review-only requests. If blocked, exhaust independent work before pausing.

   If all agents involved agree that available information is insufficient to resolve a finding, the orchestrator may stop pursuing that finding. Keep the finding open and **notify the user immediately**, even mid-round. Explain the finding, its impact, what information is missing and what would allow work to resume. Continue reviewing the remaining issues and include the finding in the final report if it remains open.

## Report the outcome

* **Reserve closure for verified completion**
  Check the integrated result against the brief and reconcile all findings, including the final round. Report the review as closed only when the requested work and required checks are complete and no issues remain open.

* **Surface every outstanding item directly to the user**
  If work stops with unresolved findings, deferred work or incomplete checks, explicitly state that the review remains open, even when the user's requested stopping point has been reached. Explain why work stopped and list each outstanding item, its impact and the next action or decision needed in the user-facing response. For each finding set aside due to insufficient information, specify what is missing. Never imply closure through a summary or readiness claim.

* **Hand off the result**
  Deliver the requested artifact or handoff with key decisions, verification results, remaining risks and readiness. Distinguish blocked work from completed work and respect the user's stopping point.
