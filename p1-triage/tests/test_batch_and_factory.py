import json

import pytest
from vh_core.config import Settings
from vh_core.contracts import Queue
from vh_core.llm.base import LLMError
from vh_core.llm.fake import FakeLLM

from vh_triage.baseline import KeywordBaseline
from vh_triage.batch import BatchSummary, main, parse_args, run_batch
from vh_triage.factory import SYSTEM_NAMES, build_system
from vh_triage.llm_systems import FewShotLarge, ZeroShotSmall
from vh_triage.memory import InMemoryCaseRepository, InMemoryComplaintSource
from vh_triage.repository import Complaint

COMPLAINTS = [
    Complaint("r1", "o1", "Chegou com defeito.", 1),
    Complaint("r2", "o2", "Fui cobrado duas vezes.", 1),
    Complaint("r3", "o3", "Nunca recebi nada.", 2),
]


def setup(complaints=COMPLAINTS):
    repository = InMemoryCaseRepository()
    return InMemoryComplaintSource(complaints, repository), repository


def test_run_batch_triages_and_stores_every_untriaged_complaint():
    source, repository = setup()

    summary = run_batch(KeywordBaseline(), source, repository, limit=10)

    assert summary == BatchSummary(
        fetched=3, inserted=3, already_existing=0, human_review=0, failed=0, cost_usd=0.0
    )
    queues = {case.queue for case in repository.list_cases()}
    assert queues == {Queue.PRODUCT_QUALITY, Queue.FINANCE, Queue.LOGISTICS}


def test_run_batch_respects_the_limit():
    source, repository = setup()

    summary = run_batch(KeywordBaseline(), source, repository, limit=2)

    assert summary.inserted == 2
    assert len(repository.list_cases()) == 2


def test_running_the_batch_twice_does_not_duplicate_cases():
    source, repository = setup()

    run_batch(KeywordBaseline(), source, repository, limit=10)
    second = run_batch(KeywordBaseline(), source, repository, limit=10)

    assert second.fetched == 0
    assert len(repository.list_cases()) == 3


def test_a_concurrent_duplicate_is_counted_as_already_existing_not_inserted():
    source, repository = setup([COMPLAINTS[0]])
    stale_source = InMemoryComplaintSource([COMPLAINTS[0]])  # does not see the repository
    run_batch(KeywordBaseline(), source, repository, limit=10)

    summary = run_batch(KeywordBaseline(), stale_source, repository, limit=10)

    assert (summary.inserted, summary.already_existing) == (0, 1)


def test_run_batch_stores_human_review_cases_and_counts_them():
    source, repository = setup([COMPLAINTS[0]])
    system = ZeroShotSmall(FakeLLM(["lixo", "lixo"]), Settings())

    summary = run_batch(system, source, repository, limit=10)

    assert summary.human_review == 1
    assert repository.list_cases()[0].queue == Queue.HUMAN_REVIEW


def test_run_batch_leaves_a_complaint_untriaged_when_the_llm_is_unreachable_and_continues():
    source, repository = setup(COMPLAINTS[:2])
    llm = FakeLLM([LLMError("Could not reach the Anthropic API."), "lixo", "lixo"])
    system = ZeroShotSmall(llm, Settings())

    summary = run_batch(system, source, repository, limit=10)

    assert summary.failed == 1
    assert summary.inserted == 1
    assert not repository.has_case("r1", "o1")


def test_parse_args_defaults_and_validation():
    args = parse_args(["--system", "keyword", "--limit", "5"])

    assert (args.system, args.limit) == ("keyword", 5)
    with pytest.raises(SystemExit):
        parse_args(["--system", "gpt-magic", "--limit", "5"])
    with pytest.raises(SystemExit):
        parse_args(["--system", "keyword", "--limit", "0"])


def test_main_prints_a_json_summary_and_returns_zero_on_success(capsys):
    source, repository = setup()

    code = main(
        ["--system", "keyword", "--limit", "10"],
        deps=lambda args: (KeywordBaseline(), source, repository),
    )

    assert code == 0
    assert json.loads(capsys.readouterr().out)["inserted"] == 3


def test_main_returns_nonzero_when_some_complaints_failed(capsys):
    source, repository = setup([COMPLAINTS[0]])
    system = ZeroShotSmall(FakeLLM([LLMError("down")]), Settings())

    code = main(
        ["--system", "zero-shot-small", "--limit", "1"],
        deps=lambda args: (system, source, repository),
    )

    assert code == 1


def test_build_system_returns_each_system_by_name():
    llm = FakeLLM([])
    settings = Settings()

    assert isinstance(build_system("keyword"), KeywordBaseline)
    assert isinstance(build_system("zero-shot-small", llm, settings), ZeroShotSmall)
    assert isinstance(build_system("few-shot-large", llm, settings), FewShotLarge)
    assert SYSTEM_NAMES == ("keyword", "zero-shot-small", "few-shot-large")


def test_build_system_rejects_unknown_names():
    with pytest.raises(ValueError, match="Unknown triage system"):
        build_system("nope")
