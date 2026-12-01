"""Область: Андрей. Сигнатуры из AGENTS.md, реализация впереди."""

from src.contracts import ClaimInput, LLMClient, Paper, Prediction, RetrievalResult, SelfCheckResult, Trace


def self_check(item: ClaimInput, paper: Paper, evidence: RetrievalResult, draft: Prediction, *, client: LLMClient, trace: Trace, call_id: str, allow_retrieval: bool) -> SelfCheckResult:
    raise NotImplementedError('self_check: реализация участника Андрей ещё не добавлена')
