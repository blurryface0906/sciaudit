"""Validate an article or a JSONL file against schemas and article references."""

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.contracts import PipelineError
from src.validation import validate_file


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", required=True, choices=["paper", "input", "prediction", "annotation", "review"])
    parser.add_argument("--path", type=Path, required=True)
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    root = args.repo_root.resolve()
    try:
        count = validate_file(args.kind, root / args.path, repo_root=root,
                              inputs_path=root / args.inputs if args.inputs else None)
    except PipelineError as exc:
        print(f"Validation failed: {exc}", file=sys.stderr)
        return 1
    print(f"Validated {count} {args.kind} record(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
