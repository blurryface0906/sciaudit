"""Measure robustness for one frozen S08 run against reviewed original gold."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.score import average, load_records, ratio
from src.contracts import PipelineError, ValidationError
from src.validation import (
    index_records, load_validation_inputs, read_jsonl, validate_annotation, validate_prediction,
)

TRANSFORMATIONS = ("claim_paraphrase", "article_format")
TRANSITIONS = (
    "correct_to_incorrect", "incorrect_to_correct", "correct_to_correct", "incorrect_to_incorrect",
)


def validate_links(manifest, originals, variants, original_papers, variant_papers):
    if originals.keys() & variants.keys():
        raise ValidationError("Original and variant inputs must use disjoint instance IDs")
    if manifest.keys() != variants.keys():
        raise ValidationError(
            f"Manifest/input ID mismatch: missing={sorted(variants.keys() - manifest.keys())}, "
            f"unknown={sorted(manifest.keys() - variants.keys())}"
        )
    seen = set()
    for vid, link in manifest.items():
        iid, kind = link.get("source_instance_id"), link.get("transformation")
        reviewer = link.get("checked_by")
        if not isinstance(iid, str) or iid not in originals:
            raise ValidationError(f"{vid}: unknown source_instance_id {iid!r}")
        if kind not in TRANSFORMATIONS:
            raise ValidationError(f"{vid}: unsupported transformation {kind!r}")
        if link.get("semantic_equivalence_checked") is not True or not isinstance(reviewer, str) or not reviewer.strip():
            raise ValidationError(f"{vid}: missing human H4 confirmation")
        if (iid, kind) in seen:
            raise ValidationError(f"{iid}: duplicate {kind} transformation")
        seen.add((iid, kind))
        original, variant = originals[iid], variants[vid]
        expected = {**original, "instance_id": vid}
        if kind == "claim_paraphrase":
            text = variant["claim"]["text"]
            if text == original["claim"]["text"]:
                raise ValidationError(f"{vid}: paraphrase must change claim.text")
            expected["claim"] = {**original["claim"], "text": text}
        else:
            if original["article_path"] == variant["article_path"]:
                raise ValidationError(f"{vid}: FORMAT must use a separate article path")
            expected["article_path"] = variant["article_path"]
            original_bids = {b["bid"] for b in original_papers[iid]["blocks"]}
            variant_bids = {b["bid"] for b in variant_papers[vid]["blocks"]}
            if original_bids != variant_bids:
                raise ValidationError(f"{vid}: FORMAT changed the set of block IDs")
        if variant != expected:
            raise ValidationError(f"{vid}: input does not match its source and transformation")
    source_ids = {iid for iid, _ in seen}
    missing = [(iid, kind) for iid in sorted(source_ids) for kind in TRANSFORMATIONS if (iid, kind) not in seen]
    if missing:
        raise ValidationError(f"Missing transformation links: {missing}")
    return source_ids


def audit_predictions(records, expected, items, papers):
    """Report each excluded output once, keeping out-of-scope originals separate."""
    accepted, invalid, unmatched, out_of_scope = {}, {}, [], []
    for iid, record in records.items():
        if iid not in items:
            unmatched.append(iid)
        elif iid not in expected:
            out_of_scope.append(iid)
        else:
            try:
                validate_prediction(record, items[iid], papers[iid])
            except PipelineError as exc:
                invalid[iid] = str(exc)
            else:
                accepted[iid] = record
    missing = sorted(expected - records.keys())
    issues = {
        "missing_count": len(missing), "missing_ids": missing,
        "invalid_count": len(invalid), "invalid": invalid,
        "unmatched_count": len(unmatched), "unmatched_ids": sorted(unmatched),
        "out_of_scope_ids": sorted(out_of_scope),
    }
    return accepted, issues


def prediction_side(iid, predictions, issues, gold):
    prediction = predictions.get(iid)
    if prediction is None:
        return {"status": "invalid" if iid in issues["invalid"] else "missing",
                "verdict": None, "evidence_ids": None, "correct": None}
    return {"status": "valid", "verdict": prediction["verdict"],
            "evidence_ids": sorted(prediction["predicted_eids"]),
            "correct": prediction["verdict"] == gold["verdict"]}


def compare_instance(link, gold, original, variant):
    result = {
        **link, "gold_verdict": gold["verdict"], "gold_evidence_ids": sorted(gold["supporting_eids"]),
        "original": original, "variant": variant,
        "same_verdict": None, "same_evidence": None, "evidence_jaccard": None, "transition": None,
    }
    if original["status"] == variant["status"] == "valid":
        a, b = set(original["evidence_ids"]), set(variant["evidence_ids"])
        union = a | b
        before = "correct" if original["correct"] else "incorrect"
        after = "correct" if variant["correct"] else "incorrect"
        result.update(
            same_verdict=original["verdict"] == variant["verdict"],
            same_evidence=a == b,
            evidence_jaccard=len(a & b) / len(union) if union else 1.0,
            transition=f"{before}_to_{after}",
        )
    return result


def summarize(rows):
    originals = {row["source_instance_id"]: row["original"] for row in rows}
    variants = [row["variant"] for row in rows]
    pairs = [row for row in rows if row["transition"] is not None]
    transitions = Counter(row["transition"] for row in pairs)

    def quality(sides):
        statuses = Counter(side["status"] for side in sides)
        valid = statuses["valid"]
        return {
            "coverage": ratio(valid, len(sides)),
            "accuracy": ratio(sum(side["correct"] is True for side in sides), valid),
            "missing_count": statuses["missing"], "invalid_count": statuses["invalid"],
        }

    before = ratio(sum(row["original"]["correct"] for row in pairs), len(pairs))
    after = ratio(sum(row["variant"]["correct"] for row in pairs), len(pairs))
    original_quality, variant_quality = quality(list(originals.values())), quality(variants)
    original_accuracy = original_quality["accuracy"]["value"]
    variant_accuracy = variant_quality["accuracy"]["value"]
    return {
        "original": original_quality,
        "variant": variant_quality,
        "available_accuracy_change_pp": (
            100 * (variant_accuracy - original_accuracy)
            if original_accuracy is not None and variant_accuracy is not None else None
        ),
        "paired": {
            "coverage": ratio(len(pairs), len(rows)),
            "verdict_consistency": ratio(sum(row["same_verdict"] for row in pairs), len(pairs)),
            "evidence_exact_set_consistency": ratio(sum(row["same_evidence"] for row in pairs), len(pairs)),
            "evidence_jaccard": average([row["evidence_jaccard"] for row in pairs]),
            "original_accuracy": before, "variant_accuracy": after,
            "accuracy_change_pp": (100 * (after["numerator"] - before["numerator"]) / len(pairs)
                                   if pairs else None),
            "transitions": {transition: transitions[transition] for transition in TRANSITIONS},
        },
    }


def score_files(inputs, robustness_inputs, manifest_path, original_pred, variant_pred, gold_path,
                *, repo_root=ROOT, allow_missing=False):
    originals, original_papers = load_validation_inputs(inputs, repo_root=repo_root)
    variants, variant_papers = load_validation_inputs(robustness_inputs, repo_root=repo_root)
    manifest = index_records(read_jsonl(manifest_path), key="variant_instance_id", label=str(manifest_path))
    source_ids = validate_links(manifest, originals, variants, original_papers, variant_papers)
    gold = load_records(gold_path)
    missing_gold, unknown_gold = source_ids - gold.keys(), gold.keys() - originals.keys()
    if missing_gold or unknown_gold:
        raise ValidationError(f"Gold ID mismatch: missing={sorted(missing_gold)}, unknown={sorted(unknown_gold)}")
    for iid in source_ids:
        record = gold[iid]
        validate_annotation(record, originals[iid], original_papers[iid])
        if record["method"] != "final":
            raise ValidationError(f"{iid}: expected method=final gold")

    before, original_issues = audit_predictions(
        load_records(original_pred, allow_empty=True), source_ids, originals, original_papers,
    )
    after, variant_issues = audit_predictions(
        load_records(variant_pred, allow_empty=True), set(variants), variants, variant_papers,
    )
    issues = {"original": original_issues, "variant": variant_issues}
    complete = not any(
        item[key] for item in issues.values() for key in ("missing_count", "invalid_count", "unmatched_count")
    )
    if not complete and not allow_missing:
        raise ValidationError(f"Prediction coverage or validation failed: {issues}; "
                              "use --allow-missing for a partial report")

    rows = []
    for vid, link in manifest.items():
        iid = link["source_instance_id"]
        anchor = gold[iid]
        rows.append(compare_instance(
            link, anchor, prediction_side(iid, before, original_issues, anchor),
            prediction_side(vid, after, variant_issues, anchor),
        ))
    files = {"inputs": inputs, "robustness_inputs": robustness_inputs, "manifest": manifest_path,
             "original_predictions": original_pred, "robustness_predictions": variant_pred, "gold": gold_path}
    return {
        "complete": complete, "diagnostics": issues,
        "source_sha256": {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in files.items()},
        "overall": summarize(rows),
        "by_transformation": {
            kind: summarize([row for row in rows if row["transformation"] == kind])
            for kind in TRANSFORMATIONS
        },
        "per_instance": rows,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True, help="Original claim inputs")
    parser.add_argument("--robustness-inputs", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--original-pred", type=Path, required=True, help="Original agent raw predictions")
    parser.add_argument("--robustness-pred", type=Path, required=True)
    parser.add_argument("--gold", type=Path, required=True, help="Original reviewed final annotations")
    parser.add_argument("--output", type=Path, required=True, help="New JSON report")
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    parser.add_argument("--allow-missing", action="store_true", help="Write an explicit partial report on output failures")
    args = parser.parse_args(argv)
    root = args.repo_root.resolve()
    try:
        report = score_files(
            root / args.inputs, root / args.robustness_inputs, root / args.manifest,
            root / args.original_pred, root / args.robustness_pred, root / args.gold,
            repo_root=root, allow_missing=args.allow_missing,
        )
        with (root / args.output).open("x", encoding="utf-8") as file:
            file.write(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
        return 0 if report["complete"] else 2
    except (PipelineError, OSError) as exc:
        print(f"Robustness scoring failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
