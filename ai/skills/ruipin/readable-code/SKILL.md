---
name: readable-code
description: Write, refactor or review code for readability. Assess naming, structure, formatting, documentation and maintainability from a newcomer's perspective.
---

# Readable Code

Write code that reads like concise prose. A newcomer should understand its purpose, follow the main path and know where to make changes.

## Match the request

* **Write or refine**
  Apply these rules from the first draft. When refining, edit in place and preserve behavior, public interfaces, side effects and error handling.

* **Review without editing**
  Rank findings by how much they hinder understanding. Cite each location, explain the likely misunderstanding and suggest the smallest useful fix.

* **Stay in scope**
  For a change, including a diff filtered by file, establish the baseline. Read surrounding code for context, conventions and reuse. Trace how the change interacts with unchanged code. Keep the focus on the change. Consider findings or edits in adjacent code when they would simplify the change or make it easier to understand. Leave unrelated historical issues alone. When the file or snippet itself is the target, cover it in full.

## Establish project conventions

* **Follow sound local practice**
  Follow language best practices and explicit project rules. Match nearby code where consistent with readability and these guidelines. If a convention violates language best practices and poses a concrete risk, show the user where, explain the risk and suggest a safer alternative. Skip purely stylistic disputes.

* **Infer line width**
  Check project guidance, EditorConfig, formatter and linter settings, and nearby code, comments and docs. Respect limits. Prefer 160 columns for code, or 140 if it fits better. For text documents without a limit, rely on automatic wrapping. Preserve intentional breaks and avoid reflowing existing prose.

* **Indent consistently**
  Match local tabs or spaces, width and continuation style. Fall back to language conventions when guidance is absent and examples conflict. Show nesting accurately and align siblings.

## Make the code easy to follow

* **Give each unit one responsibility**
  Mentally check whether you can summarize each class, function or block in one short sentence. Split unrelated actions, including hidden side effects like a validator saving data.

* **Keep the main path clear**
  Prefer guard clauses and named conditions over deep nesting, nested ternaries and clever one-liners. Reuse existing helpers where possible. Extract functions to name steps, reduce nesting or centralize shared rules. Keep simple operations in one file unless splitting them offers substantial reuse, weighing that benefit against the cost of tracing logic across files.

* **Name values and actions precisely**
  Follow idiomatic language and project naming conventions, including established prefixes and suffixes. For example, use `m_packet_count` where a SystemVerilog project prefixes class members with `m_`. Use domain nouns for values and types, verbs for actions and predicates for booleans. Read calls aloud. Prefer `if can_retry(request)` to `if check(data)`. Name unexplained literals, include units (`timeout_ms`) and clarify types, optional inputs and returns when readers would otherwise trace callers.

* **Justify workarounds**
  Allow shortcuts during prototyping, debugging and exploration. Remove hacks from final code and proposals unless a concrete constraint rules out a straightforward solution. Document each workaround's necessity, limitations and removal conditions.

## Show structure through layout

* **Separate logical groups**
  Keep related statements together. Leave a blank line when intent changes, such as between validation and persistence. Default to two line breaks between methods, three between classes and four before section comments. Keep headers, annotations and decorators with declarations.

* **Mark major file sections**
  Where customary, use multiline headings.

  ```cpp
  //------------------------------
  // Permission model
  //------------------------------
  ```

* **Break expressions at logical boundaries**
  Use multiple lines when clearer, even below the width limit. Indent nested groups in conditions, assignments and other expressions. Add optional parentheses for clarity and retain those required for syntax or evaluation order.

  ```text
  if (
    (
      permissions.is_allowed(feature) &&
      features   .is_enabled(feature)
    ) || is_forced(feature)
  )

  can_access = (
    (
      is_allowed &&
      is_enabled
    ) || is_forced
  );
  ```

* **Align comparable lines**
  Where syntax and tooling permit, align `=`, `.`, commas or parentheses across similar consecutive lines when it highlights differences. Avoid padding that obscures individual expressions.

  ```text
  foobar = foo.get_value(foobar);
  xyz    = x  .get_value(xyz   );
  ```

## Document intent and constraints

* **Give declarations a header by default**
  Document functions, methods, classes, helpers, scripts and similar units in the project's format. Omit a header only where permitted for a trivial unit whose declaration makes the entire contract obvious. Explain purpose, inputs, results, side effects, failures and constraints as relevant. Call out surprising effects even in short helpers, such as a cache read renewing expiry. Summarize complex stages. Avoid boilerplate and repeated signatures.

* **Explain each substantial step locally**
  Immediately above the block, explain in plain English what it achieves and why. Cover ordering dependencies, exceptions to rules, special failure handling and invariants. State hidden assumptions and why tempting alternatives fail. Illustrate hard transformations or edge cases.

  ```python
  def retire(worker):
      """Shut down the worker after delivering all pending results."""
      # Closing the connection would discard unacknowledged results.
      worker.flush_and_wait()
      worker.close()
  ```

* **Explain complex tests**
  Outline the scenario and each stage's purpose. Explain why actions repeat, why the count matters, which preconditions change and what controls isolate. Prefer assertions that distinguish failure reasons. Explain what each non-obvious assertion proves. Skip filler in simple, clearly named tests.

* **Keep comments factual**
  Remove stale comments, “as requested” and comparisons meaningful only in conversation. Replace “skip retries” with the actual risk, such as charging twice after a timeout. Never invent a rationale. Omit only details already obvious to a newcomer.

* **Flag known gaps**
  Use local `TODO` or `REVISIT` conventions. State what remains and when to revisit it. Link any existing issue. Complete required work before deferring anything.

## Verify the result

* **Check the change**
  After edits, inspect the diff and run relevant tests. Run available formatter checks and linters, aiming for zero warnings or errors. Distinguish new failures from existing ones. Fix in-scope issues when editing and report findings when reviewing. Disclose verification gaps. If lint or formatting checks are missing, consider adding them within scope or flag the gap.

* **Run the New Hire check**
  Set aside author knowledge and conversation history. Use only evidence available to a newcomer.

  1. For each in-scope unit, hide the body. Can you predict the purpose and contract from the declaration and header alone?
  2. Check that prediction against the body. Look for missing explanations, especially in long uncommented stretches and repetitive tests. Can you explain each step from nearby names and comments without reverse-engineering it?
  3. Trace one representative path end to end. If a local decision requires opening three or more other files, identify missing context. Check implicit ordering, defaults, units and state.
  4. Would neighboring patterns show where to add a similar feature? Do tests explain behavior and survive internal refactoring?
  5. In reviews, always report the likeliest confusion, even for excellent code. Distinguish trade-offs from defects. When editing or writing, resolve avoidable confusion within scope.
