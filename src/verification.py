"""Область: Гоша. Сигнатуры из AGENTS.md, реализация впереди."""

from src.contracts import ClaimInput, LLMClient, Prediction, RetrievalResult, Trace


def verify_claim(item: ClaimInput, evidence: RetrievalResult, *, client: LLMClient, trace: Trace, call_id: str) -> Prediction:
    raise NotImplementedError('verify_claim: реализация участника Гоша ещё не добавлена')
