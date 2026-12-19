# Writing NOMAD Skills (`SKILL.md`)

Skills are human-readable **Markdown + YAML frontmatter** files stored under:

```text
skills/<slug>/v<semver>/SKILL.md
```

The filesystem file is the source of truth for skill content; SQLite (or Postgres in Phase 4) holds the version index, verification score, embeddings, and rolling runtime metrics reconciled by `content_hash`.

## Example `SKILL.md`

```markdown
---
name: CSV Summary Report
slug: csv-summary-report
version: 1.0.0
trigger: Summarize numeric columns from a CSV file in the workspace
required_tools:
  - read_file
  - write_file
  - run_command
parameters:
  csv_path: string
known_pitfalls:
  - Handle empty lines and UTF-8 BOM headers gracefully.
min_success_rate: 0.8
verification_suite:
  - name: basic_csv
    goal: Summarize metrics.csv and write summary.txt
    expected_substrings:
      - "mean="
    expected_files:
      - summary.txt
---

# CSV Summary Report

## Procedure
1. Inspect the CSV header using `read_file`.
2. Write a short Python script using `csv.DictReader` and `statistics`.
3. Run the script in the sandbox and report `count`, `min`, `max`, and `mean`.
```

## Lifecycle
1. **`candidate`** — Proposed by reflection after a successful task or authored manually. Never injected into agent prompts yet.
2. **`verifying`** — Executed in isolated temporary sandboxes against `verification_suite` with zero side effects on user data.
3. **`active`** — Promoted only when `score >= min_success_rate`. Semantically matched and injected into task context.
4. **`demoted`** — Triggered if verification fails or rolling success rate drops below threshold (auto-rolls back to `parent_version` when present).
5. **`retired`** — Replaced by a newer promoted version.
