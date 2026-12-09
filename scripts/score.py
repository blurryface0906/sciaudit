"""Score raw predictions against independently reviewed final annotations. No API calls."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.contracts import InputError, PipelineError, ValidationError
from src.validation import (index_records, load_validation_inputs, read_jsonl,
                            validate_annotation, validate_prediction)

LABELS = ["warranted", "overclaimed", "contradicted", "insufficient"]
MISSING = "missing"


def ratio(numerator, denominator):
    return {"numerator": numerator, "denominator": denominator,
            "value": numerator / denominator if denominator else None}


def average(values):
    defined = [v for v in values if v is not None]
    return {"sum": sum(defined), "defined_count": len(defined),
            "undefined_count": len(values) - len(defined),
            "value": sum(defined) / len(defined) if defined else None}


def summarize(gold, predictions):
    """Inputs are validated ID-indexed records; evidence is scored per claim."""
    matrix = {a: {b: 0 for b in LABELS + [MISSING]} for a in LABELS}
    missing = sorted(set(gold) - set(predictions))
    rows = []
    for iid, g in gold.items():
        p = predictions.get(iid)
        matrix[g["verdict"]][p["verdict"] if p else MISSING] += 1
        if p is None:
            continue
        expected, found = set(g["supporting_eids"]), set(p["predicted_eids"])
        tp = len(expected & found)
        rows.append({"instance_id": iid, "gold_verdict": g["verdict"],
                     "predicted_verdict": p["verdict"],
                     "verdict_correct": g["verdict"] == p["verdict"],
                     "tp": tp, "fp": len(found - expected), "fn": len(expected - found),
                     "gold_count": len(expected), "predicted_count": len(found),
                     "precision": ratio(tp, len(found))["value"],
                     "recall": ratio(tp, len(expected))["value"],
                     "f1": ratio(2 * tp, len(expected) + len(found))["value"],
                     "exact_match": expected == found})
    per_class = {}
    for label in LABELS:
        tp = matrix[label][label]
        support = sum(matrix[label].values())
        predicted = sum(matrix[a][label] for a in LABELS)
        per_class[label] = {"support": support, "predicted": predicted,
            "tp": tp, "fp": predicted - tp, "fn": support - tp,
            "errors": support - tp, "precision": ratio(tp, predicted),
            "recall": ratio(tp, support),
            "f1": 2 * tp / (support + predicted) if support + predicted else 0.0}
    tp, fp, fn = (sum(r[k] for r in rows) for k in ["tp", "fp", "fn"])
    correct = sum(matrix[label][label] for label in LABELS)
    return {"coverage": ratio(len(rows), len(gold)), "missing_ids": missing,
        "verdict": {"accuracy": ratio(correct, len(gold)),
            "accuracy_on_returned": ratio(correct, len(rows)),
            "confusion_matrix": {"rows_gold": LABELS, "columns_predicted": LABELS + [MISSING], "counts": matrix},
            "per_class": per_class,
            "macro_f1": {"labels": LABELS, "value": sum(c["f1"] for c in per_class.values()) / len(LABELS)}},
        "evidence": {"evaluated_records": len(rows), "excluded_missing": len(missing),
            "micro": {"tp": tp, "fp": fp, "fn": fn, "precision": ratio(tp, tp + fp),
                      "recall": ratio(tp, tp + fn), "f1": ratio(2 * tp, 2 * tp + fp + fn)},
            "macro": {k: average([r[k] for r in rows]) for k in ["precision", "recall", "f1"]},
            "exact_match": ratio(sum(r["exact_match"] for r in rows), len(rows)),
            "empty_gold": sum(r["gold_count"] == 0 for r in rows),
            "empty_prediction": sum(r["predicted_count"] == 0 for r in rows)},
        "per_instance": rows}


def load_records(path, *, allow_empty=False):
    if allow_empty and path.read_bytes() in (b"", b"\xef\xbb\xbf"):
        return {}
    return index_records(read_jsonl(path), label=str(path))


def score_files(gold_path, pred_path, *, inputs_path, repo_root=ROOT,
                allow_missing=False, holdout_papers=(), corrected_path=None):
    items, papers = load_validation_inputs(inputs_path, repo_root=repo_root)
    gold = load_records(gold_path)
    pred = load_records(pred_path, allow_empty=True)
    if set(gold) != set(items):
        raise ValidationError("Gold and inputs must contain exactly the same instance IDs")
    if set(pred) - set(gold):
        raise ValidationError(f"Unexpected prediction IDs: {sorted(set(pred) - set(gold))}")
    for iid, g in gold.items():
        validate_annotation(g, items[iid], papers[iid])
        if g["method"] != "final":
            raise ValidationError("Gold must contain only method=final")
    for iid, p in pred.items():
        validate_prediction(p, items[iid], papers[iid])
    if set(gold) - set(pred) and not allow_missing:
        raise ValidationError(f"Missing predictions: {sorted(set(gold) - set(pred))}; use --allow-missing for a partial report")
    paper_ids = sorted({i["paper_id"] for i in items.values()})
    if set(holdout_papers) - set(paper_ids):
        raise ValidationError("Unknown holdout paper ID")

    def subset(ids):
        return summarize({i: gold[i] for i in ids}, {i: pred[i] for i in ids if i in pred})

    report = {"complete": set(gold) == set(pred), "policies": {
        "verdict_macro_f1": "Mean over all four labels; absent class F1=0. Missing outputs count as false negatives.",
        "evidence": "Compare sets within each instance. Missing outputs excluded, coverage reported separately.",
        "empty_sets": "Zero denominator yields null. Macro averages exclude nulls and report counts. Two empty sets are an exact match."},
        "overall": summarize(gold, pred),
        "by_paper": {pid: subset([i for i in gold if items[i]["paper_id"] == pid]) for pid in paper_ids},
        "holdout": None}
    if holdout_papers:
        report["holdout"] = {"paper_ids": sorted(set(holdout_papers)),
            "metrics": subset([i for i in gold if items[i]["paper_id"] in holdout_papers])}
    if corrected_path:
        corrected = load_records(corrected_path, allow_empty=True)
        if set(corrected) != set(pred):
            raise ValidationError("Corrected and raw must contain the same instance IDs")
        methods = set()
        for iid, c in corrected.items():
            validate_annotation(c, items[iid], papers[iid])
            if c["method"] not in {"llm_corrected", "agent_corrected"}:
                raise ValidationError("Expected corrected annotations")
            if c["annotator_id"] != gold[iid]["annotator_id"]:
                raise ValidationError("Correction author differs from gold author")
            methods.add(c["method"])
        if len(methods) > 1:
            raise ValidationError("Do not mix correction methods")
        report["human_corrections"] = {"records": len(corrected), "method": next(iter(methods), None),
            "verdict_changed": sum(c["verdict"] != pred[i]["verdict"] for i,c in corrected.items()),
            "evidence_changed": sum(set(c["supporting_eids"]) != set(pred[i]["predicted_eids"]) for i,c in corrected.items()),
            "listed_changes": sum(len(c["changes_from_raw"]) for c in corrected.values()),
            "human_minutes_total": sum(c["human_minutes"] for c in corrected.values()),
            "human_minutes_mean": average([c["human_minutes"] for c in corrected.values()])["value"]}
    files = {"gold": gold_path, "predictions": pred_path, "inputs": inputs_path}
    if corrected_path:
        files["corrected"] = corrected_path
    report["source_sha256"] = {k: hashlib.sha256(p.read_bytes()).hexdigest() for k,p in files.items()}
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--pred", type=Path, required=True)
    parser.add_argument("--inputs", type=Path, help="Defaults to inputs.jsonl beside gold")
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    parser.add_argument("--holdout-paper", action="append", default=[])
    parser.add_argument("--corrected", type=Path)
    parser.add_argument("--allow-missing", action="store_true")
    parser.add_argument("--output", type=Path, help="New JSON file; existing files are never overwritten")
    args = parser.parse_args(argv)
    root = args.repo_root.resolve()
    gold = root / args.gold
    try:
        report = score_files(gold, root / args.pred,
            inputs_path=root / args.inputs if args.inputs else gold.parent / "inputs.jsonl",
            repo_root=root, allow_missing=args.allow_missing, holdout_papers=args.holdout_paper,
            corrected_path=root / args.corrected if args.corrected else None)
        text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        if args.output:
            with (root / args.output).open("x", encoding="utf-8") as stream:
                stream.write(text)
        else:
            print(text, end="")
        return 0 if report["complete"] else 2
    except (PipelineError, OSError) as exc:
        print(f"Scoring failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
