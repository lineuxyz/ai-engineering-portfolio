"""Draw a stratified sample of 200 score-1/2 reviews from the database, with empty labels.

    python evals/sample_for_labelling.py            # writes evals/datasets/gold.jsonl
    python evals/sample_for_labelling.py --n 200 --seed 42 --out path.jsonl

Refuses to overwrite an existing file unless --force is given (it may hold hand labels).
"""

from vh_triage.eval_cli import sample_main

if __name__ == "__main__":
    raise SystemExit(sample_main())
