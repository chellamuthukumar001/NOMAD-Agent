---
name: Python Script Runner
slug: python-script-runner
version: 1.0.0
trigger: Write a Python script, test or run it in the sandbox, and summarize the output
required_tools:
  - write_file
  - run_command
parameters:
  script_path: string
known_pitfalls:
  - Always execute the script with `python <script_path>` after writing it instead of guessing output.
  - Keep all scripts self-contained using Python standard library modules unless dependencies are confirmed.
min_success_rate: 0.8
verification_suite:
  - name: fibonacci_smoke
    goal: Write fib.py printing the first 5 Fibonacci numbers and run it
    expected_substrings:
      - "[0, 1, 1, 2, 3]"
    expected_files:
      - fib.py
---

# Python Script Runner

## Procedure
1. Write a clean, self-contained Python script inside the task workspace using `write_file`.
2. Execute `python <script_path>` via `run_command` inside the sandbox.
3. Confirm `exit_code=0`, inspect `STDOUT`/`STDERR`, and summarize both the implementation and exact verified output.
