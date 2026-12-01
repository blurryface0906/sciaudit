"""Область: Гоша. Сигнатуры из AGENTS.md, реализация впереди."""

from src.contracts import ClaimInput, LLMClient, Paper, Prediction, Trace


def run_baseline(item: ClaimInput, paper: Paper, *, client: LLMClient, trace: Trace, call_id: str) -> Prediction:
    raise NotImplementedError('run_baseline: реализация участника Гоша ещё не добавлена')
