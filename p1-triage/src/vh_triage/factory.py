"""Builds a triage system by name. Everything that needs a system goes through here."""

from typing import Protocol

from vh_core.config import Settings
from vh_core.llm.base import LLMClient

from vh_triage.baseline import SYSTEM_NAME as KEYWORD_NAME
from vh_triage.baseline import KeywordBaseline
from vh_triage.llm_systems import FEW_SHOT_NAME, ZERO_SHOT_NAME, FewShotLarge, ZeroShotSmall
from vh_triage.schema import TriageOutcome

SYSTEM_NAMES = (KEYWORD_NAME, ZERO_SHOT_NAME, FEW_SHOT_NAME)


class TriageSystem(Protocol):
    """The one interface behind the baseline, the small zero-shot and the large few-shot."""

    name: str

    def triage(self, text: str) -> TriageOutcome: ...


def build_system(
    name: str, llm: LLMClient | None = None, settings: Settings | None = None
) -> TriageSystem:
    """``llm`` is only needed (and only built, if omitted) for the LLM-backed systems."""
    if name == KEYWORD_NAME:
        return KeywordBaseline()
    if name not in (ZERO_SHOT_NAME, FEW_SHOT_NAME):
        raise ValueError(
            f"Unknown triage system '{name}'. Choose one of: {', '.join(SYSTEM_NAMES)}."
        )
    client = llm or _default_llm(settings)
    system_class = ZeroShotSmall if name == ZERO_SHOT_NAME else FewShotLarge
    return system_class(client, settings)


def _default_llm(settings: Settings | None) -> LLMClient:
    from vh_core.llm.factory import build_llm

    return build_llm(settings)
