"""Check the nine core submission data files. Experiments and report need separate review."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.contracts import PipelineError, ValidationError
from src.validation import (
    check_schema, index_records, load_validation_inputs, read_jsonl,
    validate_annotation, validate_prediction, validate_review,
)

FILES = {
    "manual": "manual", "llm_raw": "prediction", "agent_raw": "prediction",
    "llm_corrected": "llm_corrected", "agent_corrected": "agent_corrected",
    "reviews": "review", "final_annotations": "final",
}


def check_submission(data_dir: Path, *, repo_root: Path, min_papers: int = 3, min_claims_per_paper: int = 6) -> list[str]:
    errors = []
    if min_papers < 1 or min_claims_per_paper < 1:
        return ["Minimum paper and claim counts must be positive"]
    try:
        items, papers = load_validation_inputs(data_dir / "inputs.jsonl", repo_root=repo_root)
    except PipelineError as exc:
        return [f"inputs.jsonl: {exc}"]
    counts = Counter(item["paper_id"] for item in items.values())
    if len(counts) < min_papers:
        errors.append(f"Need at least {min_papers} papers, found {len(counts)}")
    for paper_id, count in counts.items():
        if count < min_claims_per_paper:
            errors.append(f"{paper_id}: need {min_claims_per_paper} claims, found {count}")
    article_versions = {}
    for iid, item in items.items():
        if not item["claim"].get("source_location", "").strip():
            errors.append(f"{iid}: claim.source_location is missing")
        pid = item["paper_id"]
        if pid in article_versions and article_versions[pid] != papers[iid]:
            errors.append(f"{pid}: conflicting paper content in original inputs")
        article_versions[pid] = papers[iid]
    try:
        sources = index_records(read_jsonl(data_dir / "paper_sources.jsonl"), key="paper_id", label="paper_sources")
        if set(sources) != set(counts):
            errors.append("paper_sources: paper IDs do not match inputs")
        for source in sources.values():
            # The course defines these metadata fields, but provides no separate schema.
            check_schema(source, {
                "type": "object", "required": ["paper_id", "title", "source", "authors", "year", "version"],
                "properties": {
                    **{key: {"type": "string", "pattern": r"\S"} for key in ["paper_id", "title", "source", "version"]},
                    "authors": {"type": "array", "minItems": 1, "items": {"type": "string", "pattern": r"\S"}},
                    "year": {"type": "integer", "minimum": 1800},
                },
            }, label="paper_sources")
    except PipelineError as exc:
        errors.append(f"paper_sources.jsonl: {exc}")

    batches = {}
    for name, kind in FILES.items():
        try:
            records = index_records(read_jsonl(data_dir / f"{name}.jsonl"), label=name)
        except PipelineError as exc:
            errors.append(f"{name}.jsonl: {exc}")
            continue
        missing, extra = set(items) - set(records), set(records) - set(items)
        if missing or extra:
            errors.append(f"{name}: missing={sorted(missing)}, extra={sorted(extra)}")
        valid = {}
        for iid in records.keys() & items.keys():
            record = records[iid]
            try:
                if kind == "prediction":
                    validate_prediction(record, items[iid], papers[iid])
                elif kind == "review":
                    validate_review(record, items[iid], papers[iid])
                    if not record["source_checked"]:
                        raise ValidationError("source_checked must be true for submission")
                else:
                    validate_annotation(record, items[iid], papers[iid])
                    if record["method"] != kind:
                        raise ValidationError(f"method must be {kind}")
                valid[iid] = record
            except PipelineError as exc:
                errors.append(f"{name}/{iid}: {exc}")
        batches[name] = valid

    authors = set()
    owners_by_paper = defaultdict(set)
    for iid, manual in batches.get("manual", {}).items():
        author = manual["annotator_id"]
        authors.add(author)
        owners_by_paper[items[iid]["paper_id"]].add(author)
        for name in ["llm_corrected", "agent_corrected", "final_annotations"]:
            record = batches.get(name, {}).get(iid)
            if record and record["annotator_id"] != author:
                errors.append(f"{name}/{iid}: annotator differs from the claim author")
        review = batches.get("reviews", {}).get(iid)
        final = batches.get("final_annotations", {}).get(iid)
        if review and review["author_id"] != author:
            errors.append(f"reviews/{iid}: author_id differs from manual")
        if review and final:
            if final["reviewer_id"] != review["reviewer_id"]:
                errors.append(f"final_annotations/{iid}: reviewer differs from reviews")
            if not review["agreed"] and final["review_status"] != "resolved":
                errors.append(f"final_annotations/{iid}: disagreement must be resolved")
    if len(authors) < min(3, min_papers):
        errors.append("Not enough distinct claim authors for the team")
    for pid, owners in owners_by_paper.items():
        if len(owners) > 1:
            errors.append(f"{pid}: multiple claim authors, expected one paper owner")
    for method in ["llm", "agent"]:
        for iid, corrected in batches.get(f"{method}_corrected", {}).items():
            raw = batches.get(f"{method}_raw", {}).get(iid)
            if raw and (raw["verdict"] != corrected["verdict"] or
                        set(raw["predicted_eids"]) != set(corrected["supporting_eids"])):
                if not corrected["changes_from_raw"]:
                    errors.append(f"{method}_corrected/{iid}: changes_from_raw is empty despite changes")
    return sorted(errors)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    parser.add_argument("--min-papers", type=int, default=3)
    parser.add_argument("--min-claims-per-paper", type=int, default=6)
    args = parser.parse_args(argv)
    root = args.repo_root.resolve()
    errors = check_submission(root / args.data_dir, repo_root=root,
                              min_papers=args.min_papers, min_claims_per_paper=args.min_claims_per_paper)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print("Core submission data checks passed. Report, logs and robustness require separate checks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
