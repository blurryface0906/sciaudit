"""Batch entry point for baseline and agent verification."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter
from uuid import uuid4

from src import baseline
from src.agent import run_agent
from src.contracts import LLMClient, PipelineError, InputError
from src.gigachat_client import GigaChatClient
from src.llm_client import ChatCompletionsClient
from src.paper_loader import load_paper
from src.validation import (
    check_schema, get_schema, index_records, read_json, read_jsonl, validate_input, validate_prediction,
)

ROOT = Path(__file__).resolve().parent


def build_client(config: dict) -> LLMClient:
    """Build the shared model client from run settings and the environment."""
    keys = ("base_url", "model", "temperature", "seed", "max_tokens", "timeout", "max_retries")
    settings = {key: config[key] for key in keys if key in config}
    provider = config.get("provider", "openai_compatible")
    if provider == "gigachat":
        return GigaChatClient(
            **settings, constrain_evidence_ids=config.get("constrain_evidence_ids", False),
        )
    if provider == "openai_compatible":
        return ChatCompletionsClient(**settings)
    raise InputError("Unknown provider in config. Expected openai_compatible or gigachat.")


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv=None, *, client=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--method", required=True, choices=["baseline", "agent"])
    parser.add_argument("--stage", choices=["development", "final"], default="development")
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    parser.add_argument("--config", type=Path, default=ROOT / "config/defaults.json")
    parser.add_argument("--log-dir", type=Path)
    args = parser.parse_args(argv)
    root = args.repo_root.resolve()
    source, output = (root / args.input).resolve(), (root / args.output).resolve()
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:10]
    log_dir = (root / args.log_dir).resolve() if args.log_dir else root / "logs" / run_id
    try:
        if output.exists():
            raise PipelineError(f"Output already exists: {output}")
        if log_dir.exists():
            raise PipelineError(f"Log directory already exists: {log_dir}")
        config_path = (root / args.config).resolve()
        config = read_json(config_path)
        top_k = config.get("retrieval_top_k", 8)
        extra = config.get("max_additional_retrievals", 1)
        if type(top_k) is not int or top_k < 1 or type(extra) is not int or extra not in (0, 1):
            raise PipelineError("Invalid retrieval configuration")
        items = index_records(read_jsonl(source), label=str(source))
        model_client = build_client(config) if client is None else client
        log_dir.mkdir(parents=True, exist_ok=False)
        output.parent.mkdir(parents=True, exist_ok=True)
        git = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True)
        status = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True)
        manifest = {
            "run_id": run_id, "stage": args.stage, "method": args.method,
            "started_utc": datetime.now(timezone.utc).isoformat(), "finished_utc": None,
            "code_commit": git.stdout.strip() if git.returncode == 0 else None,
            "dirty_tree": bool(status.stdout) if status.returncode == 0 else None,
            "input": str(source), "input_sha256": digest(source), "output": str(output),
            "config_sha256": digest(config_path), "retrieval_top_k": top_k,
            "max_additional_retrievals": extra, "client_class": type(model_client).__name__,
            "model": getattr(model_client, "model", config.get("model")),
            "model_parameters": getattr(model_client, "parameters", None),
            "prompts_sha256": {p.name: digest(p) for p in (ROOT / "config/prompts").glob("*.txt")},
            "papers_sha256": {}, "completed": 0, "failed": 0,
            "note": f"{args.stage.capitalize()} run. Provider settings, raw responses and usage must be logged by LLMClient.",
        }
        write_json(log_dir / "run_manifest.json", manifest)
        with output.open("x", encoding="utf-8", newline="\n") as results, \
             (log_dir / "events.jsonl").open("x", encoding="utf-8", newline="\n") as events, \
             (log_dir / "errors.jsonl").open("x", encoding="utf-8", newline="\n") as errors:
            for iid, item in items.items():
                def trace(stage, *, attempt, status, duration_ms, details):
                    event = {"run_id": run_id, "instance_id": iid,
                             "timestamp": datetime.now(timezone.utc).isoformat(),
                             "stage": stage, "attempt": attempt, "status": status,
                             "duration_ms": duration_ms, "details": details}
                    events.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
                    events.flush()

                started = perf_counter()
                try:
                    check_schema(item, get_schema("claim_input"), error_type=InputError, label=iid)
                    paper = load_paper(item["article_path"], repo_root=root)
                    validate_input(item, paper, repo_root=root)
                    # Both slash styles resolve identically in the loader and manifest.
                    manifest["papers_sha256"][item["article_path"]] = digest(root / item["article_path"].replace("\\", "/"))
                    if args.method == "agent":
                        prediction = run_agent(item, repo_root=root, client=model_client,
                                               trace=trace, call_id=f"{run_id}:{iid}",
                                               top_k=top_k, max_additional_retrievals=extra)
                    else:
                        prediction = baseline.run_baseline(item, paper, client=model_client,
                                                           trace=trace, call_id=f"{run_id}:{iid}:baseline")
                    validate_prediction(prediction, item, paper)
                    results.write(json.dumps(prediction, ensure_ascii=False, allow_nan=False) + "\n")
                    results.flush()
                    manifest["completed"] += 1
                except (PipelineError, TimeoutError, NotImplementedError) as exc:
                    message = "Required model component is not implemented" if isinstance(exc, NotImplementedError) else str(exc)
                    failure = {"instance_id": iid, "error": type(exc).__name__, "message": message}
                    errors.write(json.dumps(failure, ensure_ascii=False) + "\n")
                    errors.flush()
                    trace("item", attempt=1, status="error", duration_ms=(perf_counter() - started) * 1000, details=failure)
                    manifest["failed"] += 1
        manifest["finished_utc"] = datetime.now(timezone.utc).isoformat()
        write_json(log_dir / "run_manifest.json", manifest)
        print(f"Completed: {manifest['completed']}, failed: {manifest['failed']}. Logs: {log_dir}")
        return 1 if manifest["failed"] else 0
    except (PipelineError, OSError) as exc:
        print(f"Run failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
