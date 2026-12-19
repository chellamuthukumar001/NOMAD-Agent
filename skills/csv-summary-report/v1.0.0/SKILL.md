---
name: CSV Summary Report
slug: csv-summary-report
version: 1.0.0
trigger: Summarize numeric columns, mean, median, min, max, or statistics from CSV or number lists
required_tools:
  - read_file
  - write_file
  - run_command
parameters:
  input_path: string
known_pitfalls:
  - Strip UTF-8 BOM headers (`utf-8-sig`) and skip blank rows when parsing CSV files.
  - Handle even-length collections properly using Python's `statistics.median`.
min_success_rate: 0.8
verification_suite:
  - name: stats_smoke
    goal: Compute mean, median, min, and max for [12, 18, 25, 31, 44]
    expected_substrings:
      - "26"
      - "25"
    expected_files:
      - stats.py
---

# CSV Summary Report

## Procedure
1. Inspect input files with `read_file` (or parse inline numeric lists).
2. Author a small Python script using `csv.DictReader` and `statistics` (`mean`, `median`, `min`, `max`).
3. Run the script in the sandbox and present a concise Markdown table of verified results.
