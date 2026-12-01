"""Run the 50 scenarios through the rule baseline and/or the agent.

    python evals/run_eval.py --system rules        # no LLM, runs anywhere
    python evals/run_eval.py --system agent        # needs ANTHROPIC_API_KEY (real model)
    python evals/run_eval.py --system all --update-readme

Raw results go to evals/results/<system>_latest.json. While the dataset is not
human-reviewed, every run is a harness check and is flagged ``reportable: false``; the
README table keeps ``not run yet`` (see vh_agent.eval_harness.render_readme_block).
"""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from vh_core.config import get_settings
from vh_core.evals.report import update_readme
from vh_core.evals.runner import save_run

from vh_agent.agent import AgentLimits, CaseAgent
from vh_agent.baseline import RuleBasedResolver
from vh_agent.eval_harness import (
    REVIEWED_STATUS,
    STATUS_AI_DRAFT,
    dataset_review_status,
    evaluate,
    is_reportable,
    render_readme_block,
)
from vh_agent.eval_scoring import summarize
from vh_agent.scenarios import EVAL_APPROVAL_THRESHOLD, Scenario, load_scenarios
from vh_agent.settings import get_agent_settings

ROOT = Path(__file__).resolve().parent
DATASET = ROOT / "datasets" / "scenarios.jsonl"
REVIEW_STATUS = ROOT / "datasets" / "review_status.json"
RESULTS_DIR = ROOT / "results"
README = ROOT.parent / "README.md"
CREDENTIAL_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
EXIT_NO_CREDENTIALS = 2
EXIT_ABORTED = 3
AI_DRAFT_PREFIX = "ai_drafted"


class EvalAbortedError(RuntimeError):
    """The run produced no usable output (for example the provider refused every call)."""



def rules_factory(scenario: Scenario) -> RuleBasedResolver:
    return RuleBasedResolver(scenario.gateway(), EVAL_APPROVAL_THRESHOLD)


def agent_factory(model: str):
    from vh_core.llm.factory import build_llm

    llm, settings = build_llm(), get_agent_settings()
    limits = AgentLimits(settings.max_steps, settings.max_cost_usd, EVAL_APPROVAL_THRESHOLD)

    def make(scenario: Scenario) -> CaseAgent:
        return CaseAgent(llm, scenario.gateway(), model, limits)

    return make


def load_summaries(results_dir: Path) -> dict[str, dict[str, Any]]:
    found = {}
    for system in ("rules", "agent"):
        path = results_dir / f"{system}_latest.json"
        if path.exists():
            found[system] = json.loads(path.read_text(encoding="utf-8"))["summary"]
    return found


def run_system(system: str, scenarios: list[Scenario], status: str, model: str) -> dict[str, Any]:
    factory = rules_factory if system == "rules" else agent_factory(model)
    run, scores = evaluate(system, scenarios, factory)
    if scenarios and run.errors == len(scenarios):
        # An outage or an account without credit must not be saved as a result.
        first = next((r.error for r in run.results if r.error), "unknown")
        raise EvalAbortedError(f"every {system} call failed; nothing written. First: {first}")
    summary = summarize(run, scores)
    summary.update(
        label_status=REVIEWED_STATUS if is_reportable(status) else STATUS_AI_DRAFT,
        dataset_status=status,
        reportable=is_reportable(status),
        model=model if system == "agent" else None,
        label=""
        if is_reportable(status)
        else "HARNESS CHECK on AI-drafted synthetic data; not a reportable result",
    )
    save_run(run, RESULTS_DIR / f"{system}_latest.json", summary)
    return summary


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--system", choices=["rules", "agent", "all"], default="rules")
    parser.add_argument("--update-readme", action="store_true")
    parser.add_argument(
        "--allow-draft",
        action="store_true",
        help="With --update-readme: show PRELIMINARY numbers for the unreviewed AI-drafted set.",
    )
    parser.add_argument("--model", default="")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    systems = ["rules", "agent"] if args.system == "all" else [args.system]
    if "agent" in systems and not any(os.environ.get(v) for v in CREDENTIAL_VARS):
        print("The agent eval needs a real model: set ANTHROPIC_API_KEY.", file=sys.stderr)
        return EXIT_NO_CREDENTIALS
    model = args.model or get_agent_settings().model or get_settings().llm_model_small
    scenarios, status = load_scenarios(DATASET), dataset_review_status(REVIEW_STATUS)
    for system in systems:
        try:
            summary = run_system(system, scenarios, status, model)
        except EvalAbortedError as exc:
            print(str(exc), file=sys.stderr)
            return EXIT_ABORTED
        print(json.dumps(summary, indent=2))
    if args.update_readme:
        preliminary = args.allow_draft and status.startswith(AI_DRAFT_PREFIX)
        block = render_readme_block(
            load_summaries(RESULTS_DIR), is_reportable(status), preliminary=preliminary
        )
        update_readme(README, block)
    return 0


if __name__ == "__main__":
    sys.exit(main())
