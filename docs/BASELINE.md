# Baseline Evaluation Report (Phase 2)

This file records our first real, un-tuned baseline run using a single simple prompt (`one call per case`) on a capped sample of at most 30 cases.

## Run Summary

- **Dataset:** `datasets/requests.jsonl` (`psf/requests`, 2,129 total cases: 538 buggy, 1,591 clean)
- **Sampling & Command:**
  ```powershell
  python -m devreview backtest datasets/requests.jsonl --max-cost-usd 0.10 --max-tokens 100000 --limit 30 --seed 1 --delay-seconds 4.0
  ```
- **Model:** `openai/gpt-oss-20b` (Groq)
- **Date:** `2026-12-12`
- **Saved Run Receipt:** `runs/2026-12-12T08-03-24-132736Z.json` (git-ignored)
- **Stop Reason:** `Stopped cleanly: max_tokens cap reached (103718 >= 100000)` after evaluating **24 of 30** planned cases.

## Metrics & Raw Counts

| Metric | Value | Raw Counts |
|---|---|---|
| **Cases Evaluated** | 24 | 12 buggy, 12 clean |
| **Recall** | **8.3%** | `1 / 12` buggy cases caught |
| **False-alarm rate** | **58.3%** | `7 / 12` clean cases flagged |
| **Finding precision** | **13.3%** | `2 / 15` matched findings |
| **Total Tokens** | **103,718** | `46,085` input / `57,633` output |
| **Total Spend** | **\$0.0207 USD** | From `config/models.json` (`$0.075/M` in, `$0.30/M` out) |
| **Cost per bug caught** | **\$0.0207** | `\$0.0207 / 1` caught bug |
| **Parse Errors** | **5** | Failed strict JSON parsing after 3 attempts (0 findings recorded) |

## Honest Reading & Error Bar

1. **Wide Error Bar on 24 Cases:** With only **12 buggy** and **12 clean** cases evaluated, each single case moves Recall or False-alarm rate by **8.3 percentage points** (`1 / 12`). A 95% Wilson confidence interval on `1 / 12` (8.3%) spans roughly **1.5% to 35.4%**, and on `7 / 12` (58.3%) spans roughly **32% to 81%**. This sample is a sanity check and starting benchmark, not a precision measurement.
2. **Reasoning Tokens Inflated Usage:** `openai/gpt-oss-20b` generated an average of ~2,401 output tokens per evaluated case (mostly reasoning + 3-attempt JSON retries on 5 parse failures), which is why `--max-tokens 100000` stopped the run cleanly at 24 cases even though USD spend was only \$0.0207.
3. **Full Dataset Projection:** Based on our naive estimator (~150 out tok/case), all 2,129 cases looked like `~1.85M` tokens (`~\$0.21 USD`). Based on the real `~4,322` total tok/case observed here (including parse retries), running all 2,129 cases with this exact model and prompt would require roughly `~9.2M` tokens (`~\$1.67 USD`) unless output reasoning/parse failures are reduced first (Phase 3+).

## Three Examples of Misses

1. **`requests-fixture_d22eaf96e2` (Missed buggy commit — JSON parse failure):**
   - **Commit / Fix:** `d22eaf96e2` -> fixed in `8bfe0d873f` (`requests/sessions.py` lines `325`, `327`).
   - **What happened:** The model failed to return valid JSON across all 3 attempts (`Failed to parse valid findings JSON after 3 attempts`), so `0` findings were recorded and the bug in cookie merging (`sessions.py`) was missed.
2. **`requests-fixture_003c795afe` (Missed buggy location — file/line mismatch + SZZ noise):**
   - **Commit / Fix:** `003c795afe` -> fixed in `cb233a101d` (`tests/test_requests.py` line `351`, `test_requests.py` line `350`).
   - **What happened:** The reviewer emitted `1` finding (`matched=0/1`), likely commenting on `requests/models.py` (`field.decode('utf-8')`), while SZZ attributed the buggy location to lines inside `test_requests.py` (which was later edited/moved).
3. **`requests-fixture_a8a4c9828a` (Missed buggy case — documentation-only label noise):**
   - **Commit / Fix:** `a8a4c9828a` -> fixed in `2a6303e018` (`docs/user/quickstart.rst` lines `370–372`).
   - **What happened:** The diff only reworded English documentation in a `.rst` file. The reviewer returned `[]` (no bugs), which was technically sensible, but counted as a miss because SZZ labeled any line changed in a later fix commit as "buggy" (consistent with our 45.2% audit noise rate from `T-106`).
