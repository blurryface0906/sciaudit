from copy import deepcopy

import pytest

from src.claim_analysis import analyze_claim
from src.contracts import InputError


def test_extracts_fixture_claim_without_mutating_input(fixture_data):
    item = fixture_data("input")
    before = deepcopy(item)
    result = analyze_claim(item)
    assert result == fixture_data("analysis")
    result["entities"]["methods"].clear()
    assert item == before
    assert analyze_claim(item) == fixture_data("analysis")


def test_extracts_scientific_entities(fixture_data):
    item = fixture_data("input")
    text = "ViT-B/16 outperforms GPT-4o on CIFAR-100 in zero-shot top-1 accuracy by 2.5 %."
    item["claim"]["text"] = text
    assert analyze_claim(item) == {
        "query": text,
        "entities": {
            "methods": ["ViT-B/16", "GPT-4o"],
            "datasets": ["CIFAR-100"],
            "metrics": ["top-1 accuracy"],
            "values": ["2.5 %"],
            "comparisons": ["outperforms"],
            "conditions": ["zero-shot"],
        },
    }


def test_empty_entity_lists(fixture_data):
    item = fixture_data("input")
    item["claim"]["text"] = "The hypothesis holds."
    assert all(not values for values in analyze_claim(item)["entities"].values())


@pytest.mark.parametrize("text", ["", " \t", None])
def test_rejects_invalid_claim_text(fixture_data, text):
    item = fixture_data("input")
    item["claim"]["text"] = text
    with pytest.raises(InputError, match="Claim text"):
        analyze_claim(item)


def test_preserves_decimals_in_experimental_conditions(fixture_data):
    item = fixture_data("input")
    item["claim"]["text"] = "Method Z was trained with a learning rate of 0.0025."
    entities = analyze_claim(item)["entities"]
    assert entities["conditions"] == ["trained with a learning rate of 0.0025"]
    assert entities["values"] == ["0.0025"]


def test_preserves_grouped_numbers_and_model_spelling(fixture_data):
    item = fixture_data("input")
    text = (
        "Qwen2.5, Gemini, Claude-3.5, Mistral, DeepSeek-R1, DINOv2 and SigLIP2 "
        "use 1,024 samples, require +2,048.50 ms and attain 82.00 %."
    )
    item["claim"]["text"] = text
    result = analyze_claim(item)
    assert result["query"] == text
    assert result["entities"]["methods"] == [
        "Qwen2.5", "Gemini", "Claude-3.5", "Mistral", "DeepSeek-R1", "DINOv2", "SigLIP2",
    ]
    assert result["entities"]["values"] == ["1,024", "+2,048.50 ms", "82.00 %"]


def test_does_not_extract_fragments_of_ambiguous_comma_numbers(fixture_data):
    item = fixture_data("input")
    item["claim"]["text"] = "Readings are 1,02 and 1,024,5."
    assert analyze_claim(item)["entities"]["values"] == []
