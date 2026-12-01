"""LLM-backed triage systems: one structured-output call, one retry, then a human."""

import logging
import time
from dataclasses import dataclass

from pydantic import ValidationError
from vh_core.config import Settings, get_settings
from vh_core.contracts import Queue
from vh_core.llm.base import LLMClient, LLMOutputError, LLMRefusalError, LLMResult

from vh_triage.examples import FEW_SHOT_EXAMPLES, FewShotExample
from vh_triage.prompts import SYSTEM_PROMPT, build_messages
from vh_triage.routing import build_result
from vh_triage.schema import TriageExtraction, TriageOutcome

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 2
MAX_OUTPUT_TOKENS = 1500  # 600 cut off the small model's JSON in about 2% of calls
MS_PER_SECOND = 1000.0
RAW_OUTPUT_LIMIT = 2000
ZERO_SHOT_NAME = "zero-shot-small"
FEW_SHOT_NAME = "few-shot-large"


@dataclass(frozen=True)
class _Attempt:
    extraction: TriageExtraction | None
    cost_usd: float
    raw_output: str | None
    refused: bool = False


class LLMTriage:
    """Shared workflow. Subclasses only choose the model and the examples."""

    def __init__(
        self,
        llm: LLMClient,
        *,
        name: str,
        model: str,
        examples: tuple[FewShotExample, ...] = (),
    ):
        self._llm = llm
        self.name = name
        self._model = model
        self._examples = examples

    def triage(self, text: str) -> TriageOutcome:
        started = time.perf_counter()
        messages = build_messages(text, self._examples)
        total_cost = 0.0
        last_raw: str | None = None
        attempts = 0
        while attempts < MAX_ATTEMPTS:
            attempts += 1
            attempt = self._attempt(messages)
            total_cost += attempt.cost_usd
            last_raw = attempt.raw_output
            if attempt.extraction is not None:
                return self._outcome(attempt.extraction, total_cost, started, attempts)
            if attempt.refused:
                return self._human_review("model refusal", last_raw, total_cost, started, attempts)
        failure = f"invalid output after {attempts} attempts"
        return self._human_review(failure, last_raw, total_cost, started, attempts)

    def _attempt(self, messages: list[dict]) -> _Attempt:
        # LLMError (API down, connection) is deliberately not caught: it is an
        # infrastructure failure, not a verdict on this complaint, so it propagates.
        try:
            result = self._llm.complete(
                model=self._model,
                messages=messages,
                system=SYSTEM_PROMPT,
                max_tokens=MAX_OUTPUT_TOKENS,
                schema=TriageExtraction,
            )
        except LLMRefusalError as exc:
            logger.warning("refusal system=%s", self.name)
            return _Attempt(None, 0.0, str(exc), refused=True)
        except LLMOutputError as exc:
            logger.warning("invalid output system=%s error=%s", self.name, exc)
            return _Attempt(None, 0.0, str(exc))
        return _validate(result)

    def _outcome(
        self, extraction: TriageExtraction, cost: float, started: float, attempts: int
    ) -> TriageOutcome:
        result = build_result(extraction)
        return TriageOutcome(
            system=self.name,
            queue=result.queue,
            result=result,
            cost_usd=cost,
            latency_ms=_elapsed_ms(started),
            attempts=attempts,
        )

    def _human_review(
        self, failure: str, raw: str | None, cost: float, started: float, attempts: int
    ) -> TriageOutcome:
        return TriageOutcome(
            system=self.name,
            queue=Queue.HUMAN_REVIEW,
            result=None,
            cost_usd=cost,
            latency_ms=_elapsed_ms(started),
            attempts=attempts,
            raw_output=(raw or "")[:RAW_OUTPUT_LIMIT],
            failure=failure,
        )


def _elapsed_ms(started: float) -> float:
    return (time.perf_counter() - started) * MS_PER_SECOND


def _validate(result: LLMResult) -> _Attempt:
    """Accept the provider-parsed object, or re-validate the raw text ourselves."""
    parsed = result.parsed
    if isinstance(parsed, TriageExtraction):
        return _Attempt(parsed, result.cost_usd, result.text)
    try:
        return _Attempt(
            TriageExtraction.model_validate_json(result.text), result.cost_usd, result.text
        )
    except ValidationError as exc:
        logger.warning("schema validation failed errors=%d", exc.error_count())
        return _Attempt(None, result.cost_usd, result.text)


class ZeroShotSmall(LLMTriage):
    def __init__(self, llm: LLMClient, settings: Settings | None = None):
        settings = settings or get_settings()
        super().__init__(llm, name=ZERO_SHOT_NAME, model=settings.llm_model_small)


class FewShotLarge(LLMTriage):
    def __init__(self, llm: LLMClient, settings: Settings | None = None):
        settings = settings or get_settings()
        super().__init__(
            llm, name=FEW_SHOT_NAME, model=settings.llm_model_large, examples=FEW_SHOT_EXAMPLES
        )
