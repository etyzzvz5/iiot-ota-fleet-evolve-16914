# Isolated Blind Model Trial Report

## Protocol

This trial ran an independent external AI model (`gpt-6.3-astra` via OpenAI Codex CLI `--json`) inside a physically isolated clean-room workspace containing only the starter source tree and task environment. Hidden tests, solutions, checkpoints, and audit files were absent during every model turn and were never shown or applied to the trial workspace.

## Measured Results

| Step | Stage | Model | Input / Output Tokens (API Metered) | Wall Time | Outcome |
| ---: | :--- | :--- | :--- | ---: | :--- |
| 1 | blind_model_attempt_M1 | gpt-6.3-astra | 20262 / 69 | 5.472 s | edited 0 file(s) |
| 2 | blind_model_attempt_M2 | gpt-6.3-astra | 18308 / 610 | 16.117 s | edited 1 file(s) |
| 3 | blind_model_attempt_M3 | gpt-6.3-astra | 19857 / 2697 | 57.85 s | edited 2 file(s) |
| 4 | blind_model_attempt_M4 | gpt-6.3-astra | 19900 / 1362 | 31.197 s | edited 1 file(s) |
| 5 | blind_model_live_grading | gpt-6.3-astra (cumulative clean-room diff) | 0 / 0 | 11.331 s | exit 1 |

## Calibration Summary

- Total API-metered tokens consumed: `78327` input tokens, `4738` output tokens.
- Distinct files modified autonomously by the blind model: `3` (`environment/app/manifest_guard.py, environment/app/ring_planner.py, environment/app/rollback_mgr.py`).
- Complete unified diff preserved in `audit/model_trial_diff.patch` (`22019` bytes), verified clean with `git apply --check`.
- Final blind model live grading outcome: `exit 1` (`exit 1`).
