"""Deterministic BM25 search over all blocks of a structured article."""

from collections import Counter
import math
import re
import unicodedata

from src.contracts import ClaimInput, InputError, Paper, RetrievalError, RetrievalResult


_INTEGER = r"(?:[1-9][0-9]{0,2}(?:,[0-9]{3})+|[0-9]+)"
_UNITS = (
    r"%|(?:percentage points?|percent|ns|µs|μs|ms|s|min|h|Hz|kHz|MHz|GHz|"
    r"B|KB|MB|GB|TB|mm|cm|m|km|mg|g|kg|mW|W|kW|MW|°C|°F)\b"
)
_TOKEN = re.compile(
    rf"(?P<number>(?:(?<![\w%])[+-])?(?:{_INTEGER}(?:\.[0-9]+)?|\.[0-9]+))"
    r"(?P<exponent>[eE][+-]?[0-9]+)?"
    rf"(?:[^\S\r\n]*(?P<unit>{_UNITS}))?(?![\w]|[.,/–-][0-9])|"
    r"[+-]?[0-9]+(?:[.,/–-][0-9]+)+%?|"
    r"(?:[^\W\d_]|[0-9]+[^\W\d_])\w*(?:[-./]\w+)*"
)
_DASHES = str.maketrans("‐‑−", "---")
_MODEL_WRAP = re.compile(r"\b([A-Z][A-Za-z0-9]*)-[ \t]*\r?\n[ \t]*(?=[A-Z]+/[0-9]+\b)")
_K1 = 1.2
_B = 0.75


def _tokenize(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFC", text).translate(_DASHES)
    normalized = _MODEL_WRAP.sub(r"\1-", normalized)
    tokens = []
    for match in _TOKEN.finditer(normalized):
        number = match["number"]
        if number is None:
            tokens.append(match[0].casefold())
            continue
        integer, _, fraction = number.replace(",", "").partition(".")
        if integer in ("", "+", "-"):
            integer += "0"
        fraction = fraction.rstrip("0")
        number = f"{integer}.{fraction}" if fraction else integer
        unit = match["unit"] or ""
        if unit and unit != "%":
            unit = " " + unit
        tokens.append(number + (match["exponent"] or "").lower() + unit)
    return tokens


def _bm25(documents: list[list[str]], terms: list[str]) -> list[tuple[int, float]]:
    average_length = sum(map(len, documents)) / len(documents) if documents else 0
    if not average_length or not terms:
        return []

    frequencies = [Counter(document) for document in documents]
    document_frequencies = Counter(term for counts in frequencies for term in counts)
    weights = {}
    for term in terms:
        df = document_frequencies[term]
        if df:
            weights[term] = math.log1p((len(documents) - df + 0.5) / (df + 0.5))

    scores = []
    for index, counts in enumerate(frequencies):
        normalization = _K1 * (1 - _B + _B * len(documents[index]) / average_length)
        score = sum(
            weight * counts[term] * (_K1 + 1) / (counts[term] + normalization)
            for term, weight in weights.items()
            if term in counts
        )
        if score > 0:
            scores.append((index, score))
    return sorted(scores, key=lambda candidate: -candidate[1])


def retrieve(paper: Paper, item: ClaimInput, *, query: str, top_k: int = 8) -> RetrievalResult:
    if not isinstance(query, str) or not query.strip():
        raise InputError("query must be a nonempty string")
    if type(top_k) is not int or top_k <= 0:
        raise InputError("top_k must be a positive integer")
    if paper["paper_id"] != item["paper_id"]:
        raise InputError("Claim and article paper_id must match")
    blocks = paper["blocks"]
    if len({block["bid"] for block in blocks}) != len(blocks):
        raise InputError("Article contains duplicate bids")

    try:
        terms = list(dict.fromkeys(_tokenize(query)))
        documents = [
            _tokenize(block["text"])
            + _tokenize(block.get("section", ""))
            + _tokenize(block.get("label", ""))
            for block in blocks
        ]
        scores = _bm25(documents, terms)
    except (ArithmeticError, KeyError, TypeError, ValueError, RuntimeError) as exc:
        raise RetrievalError(f"BM25 search failed: {exc}") from exc

    return {
        "instance_id": item["instance_id"],
        "paper_id": paper["paper_id"],
        "query": query,
        "candidates": [
            {"block": blocks[index].copy(), "rank": rank, "score": score}
            for rank, (index, score) in enumerate(scores[:top_k], 1)
        ],
    }
