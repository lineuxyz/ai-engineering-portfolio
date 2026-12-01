"""Run the keyword baseline, the small zero-shot and the large few-shot over the gold set.

    python evals/run_eval.py                      # all three systems, evals/datasets/gold.jsonl
    python evals/run_eval.py --systems keyword    # baseline only (needs no credentials)

Writes evals/results/<system>.json and errors.md, and rewrites the README results table.
Logic lives in vh_triage.evaluation; this file is only the entry point.
"""

from vh_triage.eval_cli import run_eval_main

if __name__ == "__main__":
    raise SystemExit(run_eval_main())
