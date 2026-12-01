"""Shared interfaces, version 1. No model or retrieval implementation here."""

from pathlib import Path
from typing import Any, Literal, NotRequired, Protocol, TypedDict, TypeAlias

CONTRACT_VERSION = "1"

Verdict: TypeAlias = Literal[
    "warranted", "overclaimed", "contradicted", "insufficient"
]
IssueTag: TypeAlias = Literal[
    "numerical_inconsistency", "unsupported_generalization",
    "evidence_missing_or_incomplete", "comparison_not_supported",
    "mismatched_experimental_conditions", "other",
]
BlockKind: TypeAlias = Literal["text", "table", "caption", "heading", "other"]


class PaperSource(TypedDict, total=False):
    url: str
    doi: str
    authors: list[str]
    year: int


class Block(TypedDict):
    bid: str
    kind: BlockKind
    text: str
    section: NotRequired[str]
    page: NotRequired[int | str]
    label: NotRequired[str]


class Paper(TypedDict):
    paper_id: str
    title: str
    blocks: list[Block]
    source: NotRequired[PaperSource]


class Claim(TypedDict):
    text: str
    claim_type: NotRequired[str]
    source_location: NotRequired[str]
    scope: NotRequired[str]


class ClaimInput(TypedDict):
    instance_id: str
    paper_id: str
    article_path: str
    claim: Claim


class Prediction(TypedDict):
    instance_id: str
    verdict: Verdict
    confidence: float
    predicted_eids: list[str]
    issue_tags: list[IssueTag]
    rationale_short: str


class ClaimEntities(TypedDict):
    methods: list[str]
    datasets: list[str]
    metrics: list[str]
    values: list[str]
    comparisons: list[str]
    conditions: list[str]


class ClaimAnalysis(TypedDict):
    query: str
    entities: ClaimEntities


class Candidate(TypedDict):
    block: Block
    rank: int
    score: float | None


class RetrievalResult(TypedDict):
    instance_id: str
    paper_id: str
    query: str
    candidates: list[Candidate]


class AcceptResult(TypedDict):
    action: Literal["accept"]
    prediction: Prediction
    issues: list[str]  # Must be empty. Runtime validation is still required.
    query: None


class ReviseResult(TypedDict):
    action: Literal["revise"]
    prediction: Prediction
    issues: list[str]  # Must be nonempty.
    query: None


class RetrieveResult(TypedDict):
    action: Literal["retrieve"]
    prediction: None
    issues: list[str]  # Must be nonempty.
    query: str  # Must be nonempty.


SelfCheckResult: TypeAlias = AcceptResult | ReviseResult | RetrieveResult


class PipelineError(Exception):
    """Base error for a failed pipeline operation."""


class InputError(PipelineError):
    """Invalid paper, claim or configuration."""


class RetrievalError(PipelineError):
    """Search failed technically, rather than returning no matches."""


class ModelError(PipelineError):
    """A model request could not complete successfully."""


class ContextLimitError(ModelError):
    """The requested context exceeds the model budget."""


class ModelOutputError(ModelError):
    """The model response violates the required output format."""


class ValidationError(PipelineError):
    """A prediction or a cross-object reference is invalid."""


class Trace(Protocol):
    def __call__(
        self, stage: str, *, attempt: int, status: str,
        duration_ms: float, details: dict[str, Any],
    ) -> None: ...


class LLMClient(Protocol):
    def complete_json(
        self, messages: list[dict[str, str]], *, schema: dict[str, Any],
        call_id: str, trace: Trace,
    ) -> dict[str, Any]: ...


# Callable protocols describe functions that each participant will implement.
class PaperLoader(Protocol):
    def __call__(self, article_path: str, *, repo_root: Path) -> Paper: ...


class ClaimAnalyzer(Protocol):
    def __call__(self, item: ClaimInput) -> ClaimAnalysis: ...


class Retriever(Protocol):
    def __call__(
        self, paper: Paper, item: ClaimInput, *, query: str, top_k: int = 8,
    ) -> RetrievalResult: ...


class Baseline(Protocol):
    def __call__(
        self, item: ClaimInput, paper: Paper, *,
        client: LLMClient, trace: Trace, call_id: str,
    ) -> Prediction: ...


class Verifier(Protocol):
    def __call__(
        self, item: ClaimInput, evidence: RetrievalResult, *,
        client: LLMClient, trace: Trace, call_id: str,
    ) -> Prediction: ...


class SelfChecker(Protocol):
    def __call__(
        self, item: ClaimInput, paper: Paper, evidence: RetrievalResult,
        draft: Prediction, *, client: LLMClient, trace: Trace,
        call_id: str, allow_retrieval: bool,
    ) -> SelfCheckResult: ...


class PaperValidator(Protocol):
    def __call__(self, paper: Paper) -> None: ...


class InputValidator(Protocol):
    def __call__(
        self, item: ClaimInput, paper: Paper, *, repo_root: Path,
    ) -> None: ...


class PredictionValidator(Protocol):
    def __call__(
        self, prediction: Prediction, item: ClaimInput, paper: Paper, *,
        allowed_bids: set[str] | None = None,
    ) -> None: ...
