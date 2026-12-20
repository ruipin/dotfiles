# Specialty coverage

Assign each directly relevant skill to a named agent. Omit only for a concrete reason. Flag unmet requirements immediately.

Writers may combine compatible skills. Consider separate code and test writers working in sequence when this reduces the skill instructions each needs to load. Reviewers combine complementary skills for the same objective. Split distinct objectives across reviewers when independent judgment improves coverage. Consider bias between judgments, different assumptions, substantial dedicated context or independently consequential risks. Separate conflicting duties.

For substantial work, normally pair specialists with an independent general adversarial reviewer to challenge shared assumptions.

Match staffing to the requested [review effort](setup.md#review-effort).

## Defaults

Match the work and risks to the full catalog, including domain specialists beyond these examples.

* **Skills, prompts and agent instructions** — Use **Alirezarezvani Senior Prompt Engineer** for writing, review and all dedicated context assessments. Writers capture a baseline before editing and rerun the same cases against expected outcomes.
* **Architecture, design and planning** — Use **Alirezarezvani Senior Architect** for trade-offs. Have a reviewer challenge feasibility, sequencing, operational burden and acceptance criteria.
* **Code review** — Assign **Alirezarezvani Adversarial Reviewer**. Add **Alirezarezvani Code Reviewer** for language-specific checks and automated analysis where relevant.
* **Tests** — Use **Alirezarezvani Senior QA** for both writing and reviewing tests. Check coverage of success, failure and recovery paths.
* **Security-sensitive work** — Use **Alirezarezvani Senior Security** to examine trust boundaries, privileges and failure modes.
* **Simplification** — Use **Anthropic Code Simplifier** to identify unnecessary complexity. Only writers apply edits.
* **Domain work** — Select matching specialists from the catalog. **Alirezarezvani Engineering Skills** can help identify them.
