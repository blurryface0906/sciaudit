"""Offline regression tests for linked S08 pairs."""

from copy import deepcopy
import json

import pytest

from scripts import score_robustness as scoring
from src.contracts import PipelineError


@pytest.fixture
def dataset(tmp_path, fixture_data):
    paper = fixture_data("paper")
    (tmp_path / "paper.json").write_text(json.dumps(paper), encoding="utf-8")
    formatted = deepcopy(paper)
    formatted["blocks"][0]["text"] = formatted["blocks"][0]["text"].replace(" ", "\n", 1)
    (tmp_path / "formatted.json").write_text(json.dumps(formatted), encoding="utf-8")
    records = {name: [] for name in (
        "inputs", "robustness_inputs", "manifest_path", "original_pred", "variant_pred", "gold_path",
    )}
    predictions = {
        ("C1", "claim_paraphrase"): ("warranted", ["b003", "b005"]),
        ("C1", "article_format"): ("contradicted", ["b003", "b001"]),
        ("C2", "claim_paraphrase"): ("warranted", []),
        ("C2", "article_format"): ("contradicted", ["b001"]),
    }
    for iid in ("C1", "C2"):
        original = {**fixture_data("input"), "instance_id": iid, "article_path": "paper.json"}
        records["inputs"].append(original)
        records["original_pred"].append({
            **fixture_data("prediction"), "instance_id": iid,
            "verdict": "warranted" if iid == "C1" else "contradicted",
            "predicted_eids": ["b001", "b003"] if iid == "C1" else [],
        })
        records["gold_path"].append({
            "instance_id": iid, "method": "final", "verdict": "warranted", "supporting_eids": ["b003"],
            "rationale": "Synthetic gold", "annotator_id": "author", "reviewer_id": "reviewer",
            "changes_from_raw": [], "review_status": "agreed", "human_minutes": 1.0,
        })
        for kind in scoring.TRANSFORMATIONS:
            vid = f"{kind}-{iid}"
            variant = {**original, "instance_id": vid}
            if kind == "claim_paraphrase":
                variant["claim"] = {**original["claim"], "text": "Method Z obtains 82.0% on Dataset A."}
            else:
                variant["article_path"] = "formatted.json"
            records["robustness_inputs"].append(variant)
            records["manifest_path"].append({
                "source_instance_id": iid, "variant_instance_id": vid, "transformation": kind,
                "semantic_equivalence_checked": True, "checked_by": "reviewer",
            })
            verdict, eids = predictions[iid, kind]
            records["variant_pred"].append({
                **fixture_data("prediction"), "instance_id": vid, "verdict": verdict, "predicted_eids": eids,
            })
    return records


def write_dataset(tmp_path, dataset):
    paths = {}
    for name, records in dataset.items():
        path = tmp_path / f"{name}.jsonl"
        path.write_text("".join(json.dumps(row) + "\n" for row in records), encoding="utf-8")
        paths[name] = path
    return paths


def score(tmp_path, dataset, **options):
    return scoring.score_files(**write_dataset(tmp_path, dataset), repo_root=tmp_path, **options)


def test_paired_metrics_and_per_instance_transitions(tmp_path, dataset):
    dataset["manifest_path"].reverse()  # Join by IDs, independent of file order.
    report = score(tmp_path, dataset)
    overall = report["overall"]
    paired = overall["paired"]
    assert report["complete"]
    assert overall["original"]["accuracy"] == scoring.ratio(1, 2)
    assert overall["variant"]["accuracy"] == scoring.ratio(2, 4)
    assert paired["verdict_consistency"] == paired["evidence_exact_set_consistency"] == scoring.ratio(2, 4)
    assert paired["evidence_jaccard"]["defined_count"] == 4
    assert paired["evidence_jaccard"]["value"] == pytest.approx((1/3 + 1 + 1 + 0)/4)
    assert paired["original_accuracy"] == paired["variant_accuracy"] == scoring.ratio(2, 4)
    assert paired["accuracy_change_pp"] == 0
    assert paired["transitions"] == dict.fromkeys(scoring.TRANSITIONS, 1)
    groups = report["by_transformation"]
    assert groups["claim_paraphrase"]["paired"]["accuracy_change_pp"] == 50
    assert groups["article_format"]["paired"]["accuracy_change_pp"] == -50
    by_id = {row["variant_instance_id"]: row for row in report["per_instance"]}
    assert by_id["claim_paraphrase-C1"]["evidence_jaccard"] == pytest.approx(1/3)
    assert by_id["claim_paraphrase-C2"]["evidence_jaccard"] == 1
    assert by_id["article_format-C2"]["evidence_jaccard"] == 0
    assert by_id["article_format-C1"]["same_evidence"] is True


def test_partial_results_report_missing_invalid_and_unmatched_ids(tmp_path, dataset):
    original = dataset["original_pred"]
    original.pop()
    original.append({**original[0], "instance_id": "unknown"})
    variants = dataset["variant_pred"]
    variants.pop(1)
    variants[1]["predicted_eids"] = ["no-such-block"]
    with pytest.raises(PipelineError, match="coverage or validation failed"):
        score(tmp_path, dataset)
    report = score(tmp_path, dataset, allow_missing=True)
    assert not report["complete"]
    assert report["diagnostics"]["original"]["missing_ids"] == ["C2"]
    assert report["diagnostics"]["original"]["unmatched_ids"] == ["unknown"]
    assert report["diagnostics"]["variant"]["missing_ids"] == ["article_format-C1"]
    assert "Unknown paper bid" in report["diagnostics"]["variant"]["invalid"]["claim_paraphrase-C2"]
    assert report["overall"]["original"]["coverage"] == scoring.ratio(1, 2)
    assert report["overall"]["variant"]["coverage"] == scoring.ratio(2, 4)
    paired = report["overall"]["paired"]
    assert paired["coverage"] == scoring.ratio(1, 4)
    assert paired["original_accuracy"] == paired["variant_accuracy"] == scoring.ratio(1, 1)
    assert report["overall"]["variant"]["accuracy"] == scoring.ratio(1, 2)
    assert report["overall"]["available_accuracy_change_pp"] == -50
    assert paired["accuracy_change_pp"] == 0
    invalid = next(r for r in report["per_instance"] if r["variant_instance_id"] == "claim_paraphrase-C2")
    assert invalid["original"]["status"] == "missing" and invalid["variant"]["status"] == "invalid"
    assert invalid["transition"] is None


def test_empty_prediction_files_have_null_metrics(tmp_path, dataset):
    dataset["original_pred"].clear()
    dataset["variant_pred"].clear()
    report = score(tmp_path, dataset, allow_missing=True)
    overall = report["overall"]
    paired = overall["paired"]
    assert overall["original"]["coverage"] == scoring.ratio(0, 2)
    assert overall["variant"]["coverage"] == scoring.ratio(0, 4)
    assert overall["original"]["accuracy"] == scoring.ratio(0, 0)
    assert overall["available_accuracy_change_pp"] is None
    assert paired["verdict_consistency"] == paired["evidence_exact_set_consistency"] == scoring.ratio(0, 0)
    assert paired["evidence_jaccard"]["value"] is paired["accuracy_change_pp"] is None
    assert sum(paired["transitions"].values()) == 0


@pytest.mark.parametrize("file", [
    "inputs", "robustness_inputs", "manifest_path", "original_pred", "variant_pred", "gold_path",
])
def test_duplicate_ids_are_fatal_even_for_partial_reports(tmp_path, dataset, file):
    dataset[file].append(dataset[file][0])
    with pytest.raises(PipelineError, match="duplicate"):
        score(tmp_path, dataset, allow_missing=True)


@pytest.mark.parametrize(("field", "value", "message"), [
    ("source_instance_id", "not-a-source", "unknown source_instance_id"),
    ("source_instance_id", "C2", "duplicate claim_paraphrase"),
    ("variant_instance_id", "not-a-variant", "Manifest/input ID mismatch"),
    ("transformation", "order", "unsupported transformation"),
    ("semantic_equivalence_checked", False, "missing human H4"),
    ("checked_by", " ", "missing human H4"),
])
def test_invalid_manifest_is_rejected(tmp_path, dataset, field, value, message):
    dataset["manifest_path"][0][field] = value
    with pytest.raises(PipelineError, match=message):
        score(tmp_path, dataset, allow_missing=True)


def test_transformation_must_match_input(tmp_path, dataset):
    variant = dataset["robustness_inputs"][0]
    variant["claim"]["source_location"] = "Altered metadata"
    with pytest.raises(PipelineError, match="input does not match"):
        score(tmp_path, dataset)


def test_missing_transformation_pair_is_fatal(tmp_path, dataset):
    dataset["robustness_inputs"].pop()
    dataset["manifest_path"].pop()
    with pytest.raises(PipelineError, match="Missing transformation links"):
        score(tmp_path, dataset, allow_missing=True)


def test_all_sources_need_final_gold(tmp_path, dataset):
    dataset["gold_path"].pop()
    with pytest.raises(PipelineError, match="Gold ID mismatch"):
        score(tmp_path, dataset, allow_missing=True)


def test_counts_ignore_originals_outside_selected_sources(tmp_path, dataset):
    dataset["inputs"].append({**dataset["inputs"][0], "instance_id": "OUTSIDE"})
    dataset["original_pred"].append({**dataset["original_pred"][0], "instance_id": "OUTSIDE"})
    dataset["gold_path"].append({**dataset["gold_path"][0], "instance_id": "OUTSIDE"})
    report = score(tmp_path, dataset)
    assert report["complete"]
    assert report["diagnostics"]["original"]["out_of_scope_ids"] == ["OUTSIDE"]
    assert report["overall"]["original"]["coverage"] == scoring.ratio(2, 2)


def test_cli_reports_partial_and_refuses_to_overwrite(tmp_path, dataset, capsys):
    dataset["variant_pred"].pop()
    paths = write_dataset(tmp_path, dataset)
    output = tmp_path / "metrics.json"
    args = [
        "--repo-root", str(tmp_path), "--inputs", str(paths["inputs"]),
        "--robustness-inputs", str(paths["robustness_inputs"]), "--manifest", str(paths["manifest_path"]),
        "--original-pred", str(paths["original_pred"]), "--robustness-pred", str(paths["variant_pred"]),
        "--gold", str(paths["gold_path"]), "--output", str(output),
    ]
    assert scoring.main(args) == 1 and not output.exists()
    assert scoring.main([*args, "--allow-missing"]) == 2
    previous = output.read_bytes()
    assert not json.loads(previous)["complete"]
    assert scoring.main([*args, "--allow-missing"]) == 1
    assert output.read_bytes() == previous
    assert "File exists" in capsys.readouterr().err
