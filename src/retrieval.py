"""Область: Реналь. Сигнатуры из AGENTS.md, реализация впереди."""

from src.contracts import ClaimInput, Paper, RetrievalResult


def retrieve(paper: Paper, item: ClaimInput, *, query: str, top_k: int=8) -> RetrievalResult:
    raise NotImplementedError('retrieve: реализация участника Реналь ещё не добавлена')
