---
name: Safe Code Refactor
slug: safe-code-refactor
version: 1.0.0
trigger: Edit, refactor, or fix existing code files safely with verification and rollback readiness
required_tools:
  - read_file
  - write_file
  - run_command
parameters:
  target_path: string
known_pitfalls:
  - Always read the existing file before overwriting it so unrelated logic and comments are preserved.
  - All `write_file` calls are snapshot-backed for `nomad undo <task_id>`.
min_success_rate: 0.8
verification_suite:
  - name: refactor_verify
    goal: Read target file, apply minimal fix, and re-run tests
    expected_substrings:
      - "verified"
---

# Safe Code Refactor

## Procedure
1. Inspect the target file with `read_file` to understand existing structure.
2. Apply minimal, type-annotated changes using `write_file` (automatically snapshot-backed).
3. Run tests or syntax checks via `run_command` to confirm zero regressions.
