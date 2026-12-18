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
  For a change, establish the baseline and address only added or touched code. Read surrounding code for context, conventions and reuse. Leave unrelated historical issues alone. For a requested file or snippet, cover the whole unit.

## Establish project conventions

* **Follow sound local practice**
  Follow language best practices and explicit project rules. Match nearby code where consistent with readability and these guidelines. If a convention violates language best practices and poses a concrete risk, show the user where, explain the risk and suggest a safer alternative. Skip purely stylistic disputes.

* **Infer line width**
  Check project guidance, EditorConfig, formatter and linter settings, and nearby code, comments and docs. Respect limits. Prefer 160 columns for code, or 140 if it fits better. For text documents without a limit, rely on automatic wrapping. Preserve intentional breaks and avoid reflowing existing prose.

* **Indent consistently**
  Match local tabs or spaces, width and continuation style. Fall back to language conventions when guidance is absent and examples conflict. Show nesting accurately and align siblings.

## Make the code easy to follow

* **Give each unit one responsibility**
  Summarize each class, function or block in one short sentence. Split unrelated actions, including hidden side effects like a validator saving data.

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

**Prefer concise comments, but never at the expense of comprehension.** A comment is redundant only when its information is already obvious to a reader unfamiliar with the codebase.

* **Document purpose and contracts**
  Give functions, methods, classes and similar declarations headers in the project's documentation format. Explain what they accomplish, why they exist and any non-obvious inputs, outputs, side effects or failures. For complex operations, summarize the transformations, responsibilities or processing stages. Scale detail with complexity. Avoid boilerplate and repeated signatures.

* **Explain non-obvious logic and intent**
  Place comments immediately above logical blocks. Explain in plain English what non-trivial code accomplishes, why it is necessary and any assumptions, constraints or invariants. Include domain knowledge a newcomer would otherwise need to discover elsewhere. Use examples where transformations, matching rules or edge cases are difficult to infer. Explain why an obvious alternative fails. Remove stale or genuinely redundant comments.

* **Avoid prompt leaks**
  Remove “as agreed”, “as requested” and comparisons meaningful only in the conversation. For example, if retries are expected but unsafe, replace `// Return immediately instead of retrying` with `// A timeout can occur after the charge succeeds. Retrying could charge the customer twice.` Omit needless comments and never invent a rationale.

* **Flag known gaps**
  Use local `TODO` or `REVISIT` conventions. State what remains and when to revisit it. Link any existing issue. Complete required work before deferring anything.

## Verify the result

* **Check the change**
  After edits, inspect the diff and run relevant tests. Run available formatter checks and linters, aiming for zero warnings or errors. Distinguish new failures from existing ones. Fix in-scope issues when editing and report findings when reviewing. Disclose verification gaps. If lint or formatting checks are missing, consider adding them within scope or flag the gap.

* **Run the New Hire check**
  Imagine maintaining this code in six months without the author or conversation. Apply these checks before handoff:

  1. Read each in-scope function in isolation. Can you understand its purpose, responsibilities and expected behavior from its documentation, name and parameters? Can you explain each logical block without reverse-engineering the implementation or relying on undocumented domain knowledge?
  2. Trace one representative path end to end. If a local decision requires opening three or more other files, identify missing context. Check implicit ordering, defaults, units and state.
  3. Would neighboring patterns show where to add a similar feature? Do tests explain behavior and survive internal refactoring?
  4. In reviews, always report the likeliest confusion, even for excellent code. Distinguish trade-offs from defects. When editing or writing, resolve avoidable confusion within scope.
