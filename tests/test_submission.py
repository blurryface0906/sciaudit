from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

import pytest

from scripts.check_submission import check_submission
from src.contracts import ValidationError
from src.validation import validate_annotation, validate_review


def write_rows(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


@pytest.fixture
def submission(tmp_path, fixture_data):
    """A synthetic 3-paper/18-claim submission in a temporary directory only."""
    root = tmp_path / "repo"
    directory = root / "data/submission"
    directory.mkdir(parents=True)
    (root / "data/papers").mkdir()
    rows = {name: [] for name in ["inputs", "paper_sources", "manual", "llm_raw", "agent_raw",
                                 "llm_corrected", "agent_corrected", "reviews", "final_annotations"]}
    for number in range(3):
        pid = f"SYNTH_{number}"
        author, reviewer = f"student_{number}", f"student_{(number + 1) % 3}"
        paper = fixture_data("paper")
        paper["paper_id"] = pid
        (root / f"data/papers/{pid}.json").write_text(json.dumps(paper), encoding="utf-8")
        rows["paper_sources"].append({"paper_id": pid, "title": "Synthetic test paper",
            "source": f"https://example.invalid/{pid}", "authors": ["Synthetic Author"],
            "year": 2026, "version": "fixture"})
        for claim in range(6):
            iid = f"{pid}_C{claim}"
            item = fixture_data("input")
            item.update(instance_id=iid, paper_id=pid, article_path=f"data/papers/{pid}.json")
            rows["inputs"].append(item)
            prediction = {**fixture_data("prediction"), "instance_id": iid}
            for method in ["llm_raw", "agent_raw"]:
                rows[method].append(deepcopy(prediction))
            for filename, method in [("manual", "manual"), ("llm_corrected", "llm_corrected"),
                                     ("agent_corrected", "agent_corrected"), ("final_annotations", "final")]:
                rows[filename].append({"instance_id": iid, "method": method, "verdict": "warranted",
                    "supporting_eids": ["b003"], "rationale": "Synthetic table value matches.",
                    "annotator_id": author, "reviewer_id": reviewer if method == "final" else None,
                    "changes_from_raw": [], "review_status": "agreed" if method == "final" else "draft",
                    "human_minutes": 0.0})
            rows["reviews"].append({"instance_id": iid, "author_id": author, "reviewer_id": reviewer,
                                   "agreed": True, "source_checked": True, "note": "Synthetic review."})
    for name, values in rows.items():
        write_rows(directory / f"{name}.jsonl", values)
    return root, directory, rows


def test_complete_synthetic_submission(submission):
    root, directory, rows = submission
    assert check_submission(directory, repo_root=root) == []


@pytest.mark.parametrize("name,fault", [
    ("agent_raw", "missing"), ("agent_raw", "duplicate"), ("agent_raw", "extra"),
    ("reviews", "same_person"), ("reviews", "unchecked"), ("reviews", "unresolved"),
    ("reviews", "wrong_author"), ("reviews", "bad_bid"),
    ("final_annotations", "wrong_reviewer"), ("final_annotations", "wrong_author"),
    ("final_annotations", "disputed"), ("manual", "changes"),
    ("llm_corrected", "wrong_method"), ("llm_corrected", "unrecorded_change"),
    ("inputs", "missing_location"), ("paper_sources", "missing"),
    ("paper_sources", "metadata"),
])
def test_submission_detects_missing_data_and_cross_file_errors(submission, name, fault):
    root, directory, rows = submission
    values = rows[name]
    first = values[0]
    if fault == "missing":
        values.pop()
    elif fault == "duplicate":
        values.append(deepcopy(first))
    elif fault == "extra":
        values.append({**first, "instance_id": "unknown"})
    elif fault == "same_person":
        first["reviewer_id"] = first["author_id"]
    elif fault == "unchecked":
        first["source_checked"] = False
    elif fault == "unresolved":
        first["agreed"] = False
    elif fault == "wrong_author":
        first["author_id" if name == "reviews" else "annotator_id"] = "someone_else"
    elif fault == "bad_bid":
        first["suggested_eids"] = ["missing"]
    elif fault == "wrong_reviewer":
        first["reviewer_id"] = "someone_else"
    elif fault == "disputed":
        first["review_status"] = "disputed"
    elif fault == "changes":
        first["changes_from_raw"] = ["manual cannot correct model output"]
    elif fault == "wrong_method":
        first["method"] = "agent_corrected"
    elif fault == "unrecorded_change":
        first["supporting_eids"] = ["b001"]
    elif fault == "missing_location":
        first["claim"].pop("source_location")
    else:
        first.pop("version")
    write_rows(directory / f"{name}.jsonl", values)
    assert check_submission(directory, repo_root=root)


def test_resolved_disagreement_is_allowed(submission):
    root, directory, rows = submission
    rows["reviews"][0]["agreed"] = False
    rows["final_annotations"][0]["review_status"] = "resolved"
    for name in ["reviews", "final_annotations"]:
        write_rows(directory / f"{name}.jsonl", rows[name])
    assert check_submission(directory, repo_root=root) == []


def test_volume_requirement_and_empty_submission(submission, tmp_path):
    root, directory, _ = submission
    assert check_submission(directory, repo_root=root, min_papers=4)
    assert check_submission(directory, repo_root=root, min_claims_per_paper=7)
    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / "inputs.jsonl").write_text("", encoding="utf-8")
    assert "no records" in check_submission(empty, repo_root=root)[0]


def test_submission_cli_from_other_directory(submission, repo_root, tmp_path):
    root, directory, _ = submission
    command = [sys.executable, str(repo_root / "scripts/check_submission.py"),
               "--repo-root", str(root), "--data-dir", "data/submission"]
    result = subprocess.run(command, cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert "Core submission data checks passed" in result.stdout
    (directory / "agent_raw.jsonl").write_text("", encoding="utf-8")
    result = subprocess.run(command, cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 1 and "agent_raw" in result.stderr
    assert "Traceback" not in result.stderr


def test_annotation_and_review_validators_link_to_current_input(fixture_data):
    item, paper = fixture_data("input"), fixture_data("paper")
    annotation = {"instance_id": item["instance_id"], "method": "final", "verdict": "warranted",
                  "supporting_eids": ["missing"], "rationale": "Synthetic", "annotator_id": "a",
                  "reviewer_id": "b", "changes_from_raw": [], "review_status": "agreed", "human_minutes": 0}
    with pytest.raises(ValidationError, match="Unknown paper bid"):
        validate_annotation(annotation, item, paper)
    review = {"instance_id": "wrong", "author_id": "a", "reviewer_id": "b", "agreed": True,
              "source_checked": True, "note": "Synthetic"}
    with pytest.raises(ValidationError, match="instance_id"):
        validate_review(review, item, paper)
