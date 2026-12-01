"""Область: Андрей. Сигнатуры из AGENTS.md, реализация впереди."""

from pathlib import Path
from src.contracts import ClaimInput, Paper, Prediction


def validate_paper(paper: Paper) -> None:
    raise NotImplementedError('validate_paper: реализация участника Андрей ещё не добавлена')


def validate_input(item: ClaimInput, paper: Paper, *, repo_root: Path) -> None:
    raise NotImplementedError('validate_input: реализация участника Андрей ещё не добавлена')


def validate_prediction(prediction: Prediction, item: ClaimInput, paper: Paper, *, allowed_bids: set[str] | None=None) -> None:
    raise NotImplementedError('validate_prediction: реализация участника Андрей ещё не добавлена')
