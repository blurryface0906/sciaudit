"""Extract explicit entities from the claim using local text patterns."""

import re

from src.contracts import ClaimAnalysis, ClaimInput, InputError


_NAME = r"[\w]+(?:[./‐‑–-][\w]+)*"
_METHODS = re.compile(
    rf"\b(?:(?i:method|model|baseline)\s+(?=[A-Z0-9]){_NAME}|"
    r"(?:ViT|ResNet|BERT|RoBERTa|GPT|YOLO|Llama|CLIP|EfficientNet|I-JEPA|"
    r"Qwen|Gemini|Claude|Mistral|DeepSeek|DINO|SigLIP)"
    r"(?:[-/‐‑]?(?:v(?=[0-9])|[A-Z0-9])[\w]*(?:[./‐‑-][\w]+)*)?)(?![\w/‐‑-])"
)
_DATASETS = re.compile(
    rf"\b(?:(?i:dataset|benchmark)\s+(?=[A-Z0-9]){_NAME}|"
    r"ImageNet(?:-\w+)?|CIFAR-\d+|COCO|MNIST|SQuAD|GLUE)\b"
)
_METRICS = re.compile(
    r"\b(?:(?:top[- ]\d+\s+)?accuracy|balanced accuracy|average precision|"
    r"precision|recall|F1(?:[- ]score)?|AUROC|AUC(?:-ROC)?|mAP|RMSE|MAE|"
    r"MSE|BLEU|ROUGE(?:-[L12])?|perplexity|latency|throughput)\b",
    re.IGNORECASE,
)
_VALUES = re.compile(
    r"(?<![\w./‐‑–-])(?<![0-9],)[+−-]?"
    r"(?:(?:[1-9][0-9]{0,2}(?:,[0-9]{3})+|\d+)(?:\.\d+)?|\.\d+)"
    r"(?:[eE][+−-]?\d+)?"
    r"(?:\s*%|\s+(?:percentage points?|percent|ms|seconds?|epochs?)\b)?"
    r"(?![\w]|[.,]\d)",
    re.IGNORECASE,
)
_COMPARISONS = re.compile(
    r"\b(?:outperform(?:s|ed)?|exceed(?:s|ed)?|better than|worse than|"
    r"higher than|lower than|at least|at most|compared (?:to|with)|versus)\b",
    re.IGNORECASE,
)
_CONDITION_TEXT = r"(?:[^,;.!?]|(?<=\d)\.(?=\d))+"
_CONDITIONS = re.compile(
    r"\b(?:zero[- ]shot|few[- ]shot|linear probing|fine[- ]tuning|"
    rf"(?:train(?:ed|ing)?|evaluat(?:e[ds]?|ion|ing))\s+(?:on|with|at)\s+{_CONDITION_TEXT}|"
    rf"without\s+{_CONDITION_TEXT})\b",
    re.IGNORECASE,
)


def _matches(pattern: re.Pattern[str], text: str) -> list[str]:
    matches = {}
    for match in pattern.finditer(text):
        value = match.group()
        matches.setdefault(value.casefold(), value)
    return list(matches.values())


def analyze_claim(item: ClaimInput) -> ClaimAnalysis:
    try:
        text = item["claim"]["text"]
    except (KeyError, TypeError) as exc:
        raise InputError("Claim must contain text") from exc
    if not isinstance(text, str) or not text.strip():
        raise InputError("Claim text must be a nonempty string")

    return {
        "query": text,
        "entities": {
            "methods": _matches(_METHODS, text),
            "datasets": _matches(_DATASETS, text),
            "metrics": _matches(_METRICS, text),
            "values": _matches(_VALUES, text),
            "comparisons": _matches(_COMPARISONS, text),
            "conditions": _matches(_CONDITIONS, text),
        },
    }
