from copy import deepcopy
import math

import pytest

from src import retrieval
from src.claim_analysis import analyze_claim
from src.contracts import InputError, RetrievalError
from src.retrieval import retrieve


def test_ranks_fixture_table_first_and_copies_blocks(fixture_data):
    paper, item = fixture_data("paper"), fixture_data("input")
    before = deepcopy((paper, item))
    query = analyze_claim(item)["query"]
    result = retrieve(paper, item, query=query)
    assert result == retrieve(paper, item, query=query)
    assert result["instance_id"] == item["instance_id"]
    assert result["paper_id"] == paper["paper_id"]
    assert result["query"] == query
    assert result["candidates"][0]["block"] == paper["blocks"][1]
    for rank, candidate in enumerate(result["candidates"], 1):
        assert candidate["rank"] == rank
        assert math.isfinite(candidate["score"]) and candidate["score"] > 0
    result["candidates"][0]["block"]["text"] = "changed"
    assert (paper, item) == before


def test_model_names_decimals_and_percentages(fixture_data):
    paper, item = fixture_data("paper"), fixture_data("input")
    paper["blocks"] = [
        {"bid": "a", "kind": "caption", "text": "ViT-B/32 achieves 82.1%."},
        {"bid": "b", "kind": "table", "text": "ViT‑B/16 | 82.0 %"},
        {"bid": "c", "kind": "text", "text": "ViT-B/160 achieves 82.01%."},
    ]
    result = retrieve(paper, item, query="VIT-B/16 82.0%")
    assert [candidate["block"]["bid"] for candidate in result["candidates"]] == ["b"]


def test_repeat_search_can_find_caption_by_label_and_text(fixture_data):
    paper, item = fixture_data("paper"), fixture_data("input")
    caption = {
        "bid": "c", "kind": "caption", "label": "Figure 2",
        "section": "Ablation", "text": "Calibration under distribution shift.",
    }
    paper["blocks"].append(caption)
    first = retrieve(paper, item, query=analyze_claim(item)["query"], top_k=1)
    second = retrieve(paper, item, query="Figure 2 calibration", top_k=1)
    assert first["candidates"][0]["block"]["kind"] == "table"
    assert second["candidates"][0]["block"] == caption
    assert second["query"] == "Figure 2 calibration"
    assert item["claim"]["text"] == first["query"]


def test_ties_keep_paper_order_and_respect_top_k(fixture_data):
    paper, item = fixture_data("paper"), fixture_data("input")
    paper["blocks"] = [
        {"bid": bid, "kind": "text", "text": "Tie"} for bid in ("z", "a", "b")
    ]
    result = retrieve(paper, item, query="tie", top_k=2)
    assert [candidate["block"]["bid"] for candidate in result["candidates"]] == ["z", "a"]
    assert result["candidates"][0]["score"] == result["candidates"][1]["score"]


@pytest.mark.parametrize("query", ["unmatched", "..."])
def test_no_matches(fixture_data, query):
    assert retrieve(fixture_data("paper"), fixture_data("input"), query=query)["candidates"] == []


@pytest.mark.parametrize("top_k", [0, -1, 1.5, True])
def test_invalid_top_k(fixture_data, top_k):
    with pytest.raises(InputError, match="top_k"):
        retrieve(fixture_data("paper"), fixture_data("input"), query="test", top_k=top_k)


def test_empty_query(fixture_data):
    with pytest.raises(InputError, match="query"):
        retrieve(fixture_data("paper"), fixture_data("input"), query=" \t ")


def test_cross_paper_query_rejected(fixture_data):
    item = fixture_data("input")
    item["paper_id"] = "other"
    with pytest.raises(InputError, match="paper_id"):
        retrieve(fixture_data("paper"), item, query="test")


def test_duplicate_bids_rejected(fixture_data):
    paper = fixture_data("paper")
    paper["blocks"].append(paper["blocks"][0].copy())
    with pytest.raises(InputError, match="duplicate bids"):
        retrieve(paper, fixture_data("input"), query="test")


def test_index_failure_is_distinct_from_empty_result(fixture_data, monkeypatch):
    def fail(documents, terms):
        raise RuntimeError("index failure")

    monkeypatch.setattr(retrieval, "_bm25", fail)
    with pytest.raises(RetrievalError, match="index failure"):
        retrieve(fixture_data("paper"), fixture_data("input"), query="test")


@pytest.mark.parametrize(("query", "evidence"), [
    ("82%", "82.0%"),
    ("82.00 %", "82%"),
    ("1024", "1,024"),
    ("1,024.50 ms", "1024.5ms"),
    ("−0.5%", "-.50 %"),
    ("3D", "3d"),
    ("ViT-B/16", "ViT-\r\n B/16"),
])
def test_search_normalizes_equivalent_tokens(fixture_data, query, evidence):
    paper, item = fixture_data("paper"), fixture_data("input")
    paper["blocks"] = [{"bid": "a", "kind": "table", "text": evidence}]
    before = deepcopy((paper, item))
    result = retrieve(paper, item, query=query)
    assert result["query"] == query
    assert [candidate["block"] for candidate in result["candidates"]] == paper["blocks"]
    assert (paper, item) == before


@pytest.mark.parametrize(("query", "evidence"), [
    ("82%", "82.01%"),
    ("82%", "82"),
    ("82%", "82 percentage points"),
    ("+82%", "-82%"),
    ("+82%", "82%"),
    ("82 ms", "82 s"),
    ("82 mW", "82 MW"),
    ("1024", "1,02,4"),
    ("1.02", "1,02"),
    ("3D", "3 D"),
    ("3D", "3"),
    ("-83%", "82-83%"),
    ("82%", "82-83%"),
    ("1", "1/2"),
    ("state-of", "state-\nof the art"),
])
def test_search_keeps_distinct_or_ambiguous_tokens_separate(fixture_data, query, evidence):
    paper, item = fixture_data("paper"), fixture_data("input")
    paper["blocks"] = [{"bid": "a", "kind": "text", "text": evidence}]
    assert retrieve(paper, item, query=query)["candidates"] == []


def test_bm25_matches_reference_scores(fixture_data):
    paper, item = fixture_data("paper"), fixture_data("input")
    paper["blocks"] = [
        {"bid": "a", "kind": "text", "text": "alpha alpha beta"},
        {"bid": "b", "kind": "text", "text": "beta"},
        {"bid": "c", "kind": "text", "text": "gamma gamma"},
    ]
    candidates = retrieve(paper, item, query="alpha beta")["candidates"]
    assert [candidate["block"]["bid"] for candidate in candidates] == ["a", "b"]
    # Average length 2, IDFs ln(8/3) for alpha and ln(8/5) for beta.
    # A: ln(8/3)*4.4/3.65 + ln(8/5)*2.2/2.65. B: ln(8/5)*2.2/1.75.
    assert [candidate["score"] for candidate in candidates] == pytest.approx(
        [1.5725612026838962, 0.5908617053374963], rel=1e-12
    )
