"""Fill the gold labels by hand, one complaint at a time. Saves after every row; resumable.

python evals/label.py                  # labels evals/datasets/gold.jsonl
python evals/label.py --file other.jsonl
"""

from vh_triage.eval_cli import label_main

if __name__ == "__main__":
    raise SystemExit(label_main())
