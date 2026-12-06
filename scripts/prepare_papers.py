"""Prepare and review one local scientific PDF before releasing a Paper."""

import argparse
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.contracts import PipelineError
from src.paper_loader import load_paper


KINDS = {"text", "table", "caption", "heading", "other"}
INSPECT_FILES = ("raw.json", "draft.json", "review.md", "issues.json")
INSPECTION_FORMAT = 2


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def model_file(root, repository, filename):
    folder = root / repository.replace("/", "--")
    weight = folder / filename
    metadata = folder / ".cache" / "huggingface" / "download" / f"{filename}.metadata"
    checksum = digest(weight)
    entries = metadata.read_text(encoding="utf-8").splitlines() if metadata.is_file() else []
    revision = entries[0] if len(entries) >= 2 and entries[1] == checksum else None
    return {"repository": repository, "revision": revision, "file": filename, "sha256": checksum}


def run_docling(pdf, raw_path, args):
    from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, TableFormerMode
    from docling.document_converter import DocumentConverter, PdfFormatOption
    from pypdfium2 import PdfDocument

    require(args.docling_models is not None, "Docling requires --docling-models with prefetched weights")
    models = [
        model_file(args.docling_models, "docling-project/docling-layout-heron", "model.safetensors"),
        model_file(args.docling_models, "docling-project/docling-models",
                   "model_artifacts/tableformer/accurate/tableformer_accurate.safetensors"),
    ]
    options = PdfPipelineOptions(
        artifacts_path=args.docling_models, do_ocr=False, do_table_structure=True,
        enable_remote_services=False,
        accelerator_options=AcceleratorOptions(device=AcceleratorDevice.CPU, num_threads=args.threads),
    )
    options.table_structure_options.mode = TableFormerMode.ACCURATE
    options.table_structure_options.do_cell_matching = True
    converter = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})
    result = converter.convert(pdf, raises_on_error=False)
    require(result.status.value in {"success", "partial_success"}, f"Docling conversion failed: {result.errors}")
    raw = result.document.export_to_dict()
    write_json(raw_path, raw)
    with PdfDocument(pdf) as document:
        total = len(document)
        labels = {page: document.get_page_label(page - 1) for page in range(1, total + 1)}
    tool = {
        "name": "docling",
        "versions": {package: version(package) for package in (
            "docling", "docling-core", "docling-parse", "docling-ibm-models", "torch", "pypdfium2",
        )},
        "configuration": {"device": "cpu", "threads": args.threads, "ocr": False,
                          "layout": "heron", "tableformer": "accurate", "cell_matching": True,
                          "enable_remote_services": False},
        "models": models,
        "diagnostics": [str(error) for error in result.errors],
    }
    return docling_pages(raw, labels), total, tool


def run_liteparse(pdf, raw_path, args):
    command = [args.lit, "parse", str(pdf), "--format", "json", "--extract-blocks",
               "--keep-headers-footers", "--num-workers", str(args.threads), "-o", str(raw_path)]
    environment = os.environ.copy()
    # An empty model directory also disables learned table layout for the text-only comparison.
    model_dir = args.liteparse_models
    if not args.ocria:
        model_dir = raw_path.parent / "empty-models"
        model_dir.mkdir()
        command.append("--no-ocr")
    require(model_dir is not None, "--ocria requires --liteparse-models")
    environment["LITEPARSE_MODEL_DIR"] = str(model_dir.resolve())
    if args.ocria:
        command.extend(["--ocr-backend", "ocria-nano"])
    if args.pages:
        command.extend(["--target-pages", args.pages])
    info = subprocess.check_output([args.lit, "--version"], text=True).strip()
    subprocess.run(command, env=environment, check=True)
    raw = read_json(raw_path)
    models = []
    if args.ocria:
        package_dir = model_dir / "ocria-nano"
        models.append({
            "package": read_json(package_dir / "manifest.json"),
            "weights": {weight.name: digest(weight) for weight in sorted(package_dir.glob("*.onnx"))},
        })
    return liteparse_pages(raw), raw["total_pages"], {
        "name": "liteparse", "versions": {"liteparse": info}, "models": models,
        "configuration": {"ocr": "ocria-nano" if args.ocria else False, "pages": args.pages,
                          "threads": args.threads}, "diagnostics": [],
    }


def docling_table(data):
    cells = []
    for cell in data["table_cells"]:
        cells.append({
            "row": cell["start_row_offset_idx"], "col": cell["start_col_offset_idx"],
            "row_span": cell["row_span"], "col_span": cell["col_span"], "text": cell["text"],
            "header": bool(cell.get("column_header")), "row_header": bool(cell.get("row_header")),
            "row_section": bool(cell.get("row_section")), "bbox": cell.get("bbox"),
        })
    return {"rows": data["num_rows"], "cols": data["num_cols"], "cells": cells}


def docling_pages(raw, labels):
    # The body tree is the source of reading order. Collections alone are not ordered together.
    items = {
        item["self_ref"]: item for collection in ("groups", "texts", "tables", "pictures",
                                                 "key_value_items", "form_items")
        for item in raw.get(collection, [])
    }
    pages = {
        page["page_no"]: {"page": page["page_no"], "label": labels.get(page["page_no"]) or None,
                          "size": page.get("size"), "blocks": []}
        for page in raw["pages"].values()
    }
    seen = set()
    emitted = set()
    caption_links = []

    def emit(item, area):
        ref = item["self_ref"]
        label = item["label"]
        kind = {"title": "heading", "section_header": "heading", "caption": "caption",
                "table": "table", "text": "text", "paragraph": "text", "list_item": "text"}.get(label, "other")
        provenance = item.get("prov", [])
        spans_pages = kind == "table" and len({entry["page_no"] for entry in provenance}) > 1
        # A table has one complete grid. Its page coordinates do not identify per-page rows.
        entries = [entry for entry in provenance if entry["page_no"] in pages]
        if kind == "table":
            entries = sorted(entries, key=lambda entry: entry["page_no"])[:1]
        for entry in entries:
            page = entry["page_no"]
            start, end = entry["charspan"]
            blocks = pages[page]["blocks"]
            block = {
                "id": f"p{page:04}-d{len(blocks) + 1:03}", "kind": kind, "parser_kind": label,
                "text": item.get("text", "")[start:end],
                "origin": {"ref": ref, "bbox": entry["bbox"], "charspan": [start, end], "area": area},
            }
            if kind == "table":
                block["table"] = docling_table(item["data"])
                block["origin"]["provenance"] = provenance
                if spans_pages:
                    block["origin"]["multi_page_table"] = True
            if label in {"table", "picture"}:
                block["origin"]["captions"] = item.get("captions", [])
                caption_links.append(block)
            blocks.append(block)
            if kind != "caption" or nonempty(block["text"]):
                emitted.add(ref)

    def walk(node, area):
        for link in node.get("children", []):
            ref = link["$ref"]
            if ref in seen:
                continue
            seen.add(ref)
            item = items[ref]
            emit(item, area)
            walk(item, area)

    walk(raw["body"], "body")
    walk(raw.get("furniture", {}), "furniture")
    for block in caption_links:
        for link in block["origin"]["captions"]:
            ref = link["$ref"]
            target = items.get(ref)
            if target and target["label"] == "caption" and ref not in seen:
                seen.add(ref)
                emit(target, "linked_caption")
            if not target or target["label"] != "caption" or ref not in emitted:
                block.setdefault("warnings", []).append(f"Unresolved caption reference {ref}; check source PDF")
    return pages


def liteparse_pages(raw):
    pages = {}
    for page in raw["pages"]:
        number = page["page"]
        blocks = []
        for source in page.get("blocks", []):
            label = source["kind"]
            kind = {"heading": "heading", "paragraph": "text", "list_item": "text",
                    "table": "table", "merged_table": "table", "caption": "caption"}.get(label, "other")
            text = source.get("text", "")
            if kind == "text" and re.match(r"^(Figure|Table)\s+\d+\s*[:.]", text):
                kind = "caption"
            block = {"id": f"p{number:04}-d{len(blocks) + 1:03}", "kind": kind,
                     "parser_kind": label, "text": text,
                     "origin": {"ref": len(blocks), "bbox": source.get("bbox"), "coord_origin": "TOPLEFT"}}
            if kind == "table":
                rows = source.get("rows", [])
                headers = source.get("header_rows", 0)
                if source.get("header"):
                    rows = [source["header"], *rows]
                    headers = 1
                block["table"] = liteparse_table(rows, headers)
            blocks.append(block)
        require(number not in pages, f"Duplicate LiteParse page {number}")
        pages[number] = {"page": number, "label": page.get("page_label"),
                         "size": {"width": page["width"], "height": page["height"]}, "blocks": blocks}
    return pages


def liteparse_table(rows, headers):
    cells = []
    occupied = set()
    cols = 0
    for row, values in enumerate(rows):
        col = 0
        for cell in values:
            height, width = cell.get("rowspan", 1), cell.get("colspan", 1)
            while (row, col) in occupied:
                col += 1
            cells.append({
                "row": row, "col": col, "row_span": height, "col_span": width,
                "text": cell["text"], "header": row < headers, "bbox": cell.get("bbox"),
            })
            occupied.update((r, c) for r in range(row, row + height) for c in range(col, col + width))
            col += width
            cols = max(cols, col)
    return {"rows": len(rows), "cols": cols, "cells": cells}


def render_table(table):
    require(isinstance(table, dict) and isinstance(table.get("cells"), list), "Invalid table")
    rows, cols = table["rows"], table["cols"]
    require(type(rows) is int and rows > 0 and type(cols) is int and cols > 0, "Invalid table dimensions")
    grid = [[""] * cols for _ in range(rows)]
    occupied = set()
    for cell in table["cells"]:
        require(isinstance(cell, dict), "Invalid table cell")
        row, col, height, width = (cell[key] for key in ("row", "col", "row_span", "col_span"))
        require(all(type(value) is int for value in (row, col, height, width))
                and 0 <= row < row + height <= rows and 0 <= col < col + width <= cols,
                "Invalid table cell coordinates or span")
        coordinates = {(r, c) for r in range(row, row + height) for c in range(col, col + width)}
        require(not occupied & coordinates, "Overlapping table cells")
        occupied.update(coordinates)
        text = cell["text"]
        require(isinstance(text, str), "Table cell text must be a string")
        tags = [name for key, name in (("header", "header"), ("row_header", "row header"),
                                       ("row_section", "row section")) if cell.get(key)]
        if height > 1 or width > 1:
            tags.append(f"span R{row + 1}–{row + height}/C{col + 1}–{col + width}")
        grid[row][col] = (f"[{', '.join(tags)}] " if tags else "") + text
        for r, c in coordinates - {(row, col)}:
            grid[r][c] = f"[see R{row + 1}/C{col + 1}]"
    require(any(nonempty(cell["text"]) for cell in table["cells"]), "Table has no text")
    return "\n".join(f"R{row}: " + " | ".join(f"C{col}: {text}" for col, text in enumerate(values, 1))
                     for row, values in enumerate(grid, 1))


def unassigned_cells(table):
    covered = sum(c["row_span"] * c["col_span"] for c in table["cells"])
    return covered < table["rows"] * table["cols"]


def review_material(pages, selected, title):
    lines = [f"# {title}"]
    issues = []
    for page in pages:
        number = page["page"]
        lines.append(f"\n## PDF {number} · {page.get('label') or '—'}")
        if number in selected and not page["blocks"]:
            issues.append({"page": number, "reason": "No parser blocks. Check if page is blank or missing."})
        for block in page["blocks"]:
            text = block["text"]
            warnings = list(block.get("warnings", []))
            if block["origin"].get("area") == "linked_caption":
                warnings.append("Caption recovered outside the reading-order tree; check its position")
            if block["origin"].get("multi_page_table"):
                warnings.append("Multi-page table: review and explicitly resolve its complete grid before export")
            issues.extend({"page": number, "block": block["id"], "reason": warning} for warning in warnings)
            if block["kind"] == "table":
                try:
                    text = render_table(block["table"])
                except (KeyError, ValueError) as exc:
                    text = f"Table needs correction: {exc}"
                    issues.append({"page": number, "block": block["id"], "reason": str(exc)})
                else:
                    table = block["table"]
                    if unassigned_cells(table):
                        issues.append({"page": number, "block": block["id"], "reason": "Table grid has unassigned positions"})
                    if "captions" in block["origin"] and not block["origin"]["captions"]:
                        issues.append({"page": number, "block": block["id"], "reason": "Table has no linked caption"})
            elif not text.strip():
                issues.append({"page": number, "block": block["id"],
                               "reason": f"{block['parser_kind']} has no extracted text"})
            lines.extend([f"\n### {block['id']} · {block['kind']} ({block['parser_kind']})", text])
    return "\n\n".join(lines) + "\n", issues


def parse_pages(selection, total):
    if selection is None:
        return set(range(1, total + 1))
    pages = set()
    for token in selection.split(","):
        require(re.fullmatch(r"[1-9]\d*(?:-[1-9]\d*)?", token), f"Invalid page selection: {token}")
        first, _, last = token.partition("-")
        start, end = int(first), int(last or first)
        require(start <= end <= total, f"Invalid page range: {token}")
        pages.update(range(start, end + 1))
    return pages


def inspect(args):
    pdf = args.pdf.resolve(strict=True)
    require(nonempty(args.paper_id), "paper_id must be nonempty")
    require(args.threads > 0, "--threads must be positive")
    require(args.parser == "liteparse" or not (args.ocria or args.pages or args.liteparse_models),
            "--pages, --ocria and --liteparse-models apply only to LiteParse")
    output = args.output_dir
    pdf_hash = digest(pdf)
    output.mkdir(parents=True, exist_ok=False)
    if args.parser == "docling":
        parsed, total, tool = run_docling(pdf, output / "raw.json", args)
    else:
        parsed, total, tool = run_liteparse(pdf, output / "raw.json", args)
    require(digest(pdf) == pdf_hash, "PDF changed during parsing")
    require(type(total) is int and total > 0, "Invalid PDF page count")
    selected = parse_pages(args.pages, total)
    require(set(parsed) <= selected, "Parser returned unexpected physical pages")
    pages = [parsed.get(i, {"page": i, "label": None, "blocks": []}) for i in range(1, total + 1)]
    for page in pages:
        page["extraction"] = ("parsed" if page["page"] in parsed else
                              "missing" if page["page"] in selected else "not_requested")
    title = args.title or next((
        b["text"] for p in pages for b in p["blocks"] if b["parser_kind"] == "title" and b["text"].strip()
    ), pdf.stem)
    draft = {"paper_id": args.paper_id, "title": title, "pages": pages}
    if args.source:
        draft["source"] = read_json(args.source)
    markdown, issues = review_material(pages, selected, title)
    write_json(output / "draft.json", draft)
    write_json(output / "issues.json", {"issues": issues, "parser_diagnostics": tool["diagnostics"]})
    (output / "review.md").write_text(markdown, encoding="utf-8")
    manifest = {
        "format": INSPECTION_FORMAT, "paper_id": args.paper_id, "pdf_name": pdf.name,
        "pdf_sha256": pdf_hash, "page_count": total, "python": platform.python_version(),
        "selected_pages": sorted(selected), "tool": tool,
        "artifact_sha256": {name: digest(output / name) for name in INSPECT_FILES},
    }
    write_json(output / "manifest.json", manifest)
    write_json(output / "review.template.json", {
        "manifest_sha256": digest(output / "manifest.json"), "reviewer": "",
        "confirmed": False, "tables_checked": False, "limitations": [],
        "pages": {str(p["page"]): {"status": "pending"} for p in pages},
    })


def load_inspection(directory, pdf, review):
    manifest_path = directory / "manifest.json"
    manifest_bytes = manifest_path.read_bytes()
    require(review.get("manifest_sha256") == hashlib.sha256(manifest_bytes).hexdigest(),
            "Review does not match manifest SHA-256")
    manifest = json.loads(manifest_bytes)
    require(isinstance(manifest, dict) and manifest.get("format") == INSPECTION_FORMAT,
            "Unsupported manifest format; run inspect again in a new directory")
    require(nonempty(manifest.get("paper_id")) and isinstance(manifest.get("tool"), dict),
            "Invalid manifest metadata")
    require(manifest.get("pdf_sha256") == digest(pdf), "PDF SHA-256 differs from manifest")
    hashes = manifest["artifact_sha256"]
    require(isinstance(hashes, dict) and set(hashes) == set(INSPECT_FILES), "Invalid manifest artifact list")
    draft_bytes = (directory / "draft.json").read_bytes()
    for filename, expected in hashes.items():
        actual = hashlib.sha256(draft_bytes).hexdigest() if filename == "draft.json" else digest(directory / filename)
        require(actual == expected, f"{filename} SHA-256 differs from manifest")
    draft = json.loads(draft_bytes)
    total = manifest["page_count"]
    require(type(total) is int and total > 0, "Invalid manifest page count")
    require(isinstance(draft, dict) and draft.get("paper_id") == manifest["paper_id"],
            "Manifest and draft paper_id differ")
    require([page["page"] for page in draft["pages"]] == list(range(1, total + 1)),
            "Draft must contain every physical page once, in order")
    require(manifest["selected_pages"] == list(range(1, total + 1)),
            "Export requires an inspection of the full PDF, not a selected-page comparison")
    return manifest, draft


def apply_edits(page, review):
    number = page["page"]
    blocks = {block["id"]: block for block in page["blocks"]}
    require(len(blocks) == len(page["blocks"]), f"Duplicate draft block ID on page {number}")
    edits = review.get("edits", {})
    require(isinstance(edits, dict), f"Page {number}: edits must be an object")
    for block_id, edit in edits.items():
        require(isinstance(edit, dict), f"{block_id}: edit must be an object")
        require(nonempty(edit.get("reason")), f"{block_id}: edit requires a reason")
        action = set(edit) - {"reason"}
        require(action in ({"set"}, {"add"}, {"remove"}), f"{block_id}: use exactly one of set/add/remove")
        if action == {"remove"}:
            require(block_id in blocks and edit["remove"] is True, f"{block_id}: invalid removal")
            del blocks[block_id]
            continue
        adding = action == {"add"}
        fields = edit["add" if adding else "set"]
        require(isinstance(fields, dict) and fields and set(fields) <= {"kind", "text", "table", "section", "label"},
                f"{block_id}: invalid editable fields")
        if adding:
            require(block_id not in blocks and block_id.startswith(f"p{number:04}-new-"),
                    f"{block_id}: new block ID must start with p{number:04}-new- and be unique")
            blocks[block_id] = {"id": block_id, "text": "", "origin": {"restored_from": "source PDF"}}
        else:
            require(block_id in blocks, f"{block_id}: unknown block")
        blocks[block_id] = {**blocks[block_id], **fields}
    order = review.get("order", list(blocks))
    require(isinstance(order, list) and all(isinstance(item, str) for item in order)
            and len(order) == len(blocks) and set(order) == set(blocks),
            f"Page {number}: order must list every retained block exactly once")
    if order != list(blocks):
        require(nonempty(review.get("reason")), f"Page {number}: reordered blocks require a reason")
    for block_id in order:
        block = blocks[block_id]
        if block["kind"] == "table" and block["origin"].get("multi_page_table"):
            require("table" in edits.get(block_id, {}).get("set", {}),
                    f"{block_id}: multi-page table requires an explicit reviewed grid or removal")
    return [blocks[block_id] for block_id in order]


def reviewed_paper(draft, review):
    require(review.get("confirmed") is True and review.get("tables_checked") is True
            and nonempty(review.get("reviewer")), "Human review and substantial tables must be confirmed")
    limitations = review.get("limitations")
    require(isinstance(limitations, list) and all(nonempty(note) for note in limitations),
            "Review limitations must be a list of nonempty strings")
    decisions = review["pages"]
    require(isinstance(decisions, dict) and set(decisions) == {str(page["page"]) for page in draft["pages"]},
            "Review must cover every physical page")
    paper = {"paper_id": draft["paper_id"], "title": draft["title"], "blocks": []}
    if "source" in draft:
        paper["source"] = draft["source"]
    provenance = {}
    section = None
    accepted = []
    captions = {}
    for page in draft["pages"]:
        number = page["page"]
        decision = decisions[str(number)]
        require(isinstance(decision, dict), f"Page {number}: review entry must be an object")
        status = decision["status"]
        require(status in ("reviewed", "blank", "unavailable"), f"Page {number}: unresolved review status")
        if page["extraction"] != "parsed" or status != "reviewed":
            require(nonempty(decision.get("reason")), f"Page {number}: missing/empty page requires a reason")
        blocks = apply_edits(page, decision)
        if status != "reviewed":
            require(not blocks, f"Page {number}: {status} page must have no retained blocks")
        accepted.append((page, decision, blocks))
        for block in blocks:
            ref = block["origin"].get("ref")
            if block["kind"] == "caption" and ref is not None and nonempty(block["text"]):
                captions.setdefault(ref, []).append(block["text"])

    for page, decision, blocks in accepted:
        number = page["page"]
        if decision["status"] != "reviewed":
            if decision["status"] == "unavailable":
                section = None
            continue
        rank = 0
        for block in blocks:
            kind = block["kind"]
            require(kind in KINDS, f"{block['id']}: invalid block kind")
            text = render_table(block["table"]) if kind == "table" else block["text"]
            if kind == "table" and unassigned_cells(block["table"]):
                edit = decision.get("edits", {}).get(block["id"], {})
                grid_reviewed = "table" in edit.get("set", {}) or "table" in edit.get("add", {})
                require(grid_reviewed or nonempty(decision.get("reason")),
                        f"{block['id']}: document unassigned table positions in the review")
            if text == "" and block.get("parser_kind") in {"figure", "picture", "rule"} and kind == "other":
                continue
            require(nonempty(text), f"{block['id']}: empty block must be corrected or removed with a reason")
            if "section" in block:
                section = block["section"]
                require(section is None or nonempty(section), f"{block['id']}: invalid section")
            elif kind == "heading" and block.get("parser_kind") != "title":
                section = text
            rank += 1
            bid = f"p{number:04}-b{rank:03}"
            official = {"bid": bid, "page": number, "kind": kind, "text": text}
            if section:
                official["section"] = section
            if "label" in block:
                official["label"] = block["label"]
            elif kind == "table":
                linked = [text for link in block["origin"].get("captions", [])
                          for text in captions.get(link["$ref"], [])]
                if linked:
                    official["label"] = "\n".join(dict.fromkeys(linked))
            paper["blocks"].append(official)
            provenance[bid] = {"draft_id": block["id"], "page_label": page.get("label"),
                               "parser_kind": block.get("parser_kind"), "origin": block["origin"]}
            if kind == "table":
                provenance[bid]["table"] = block["table"]
        require(rank, f"Page {number}: reviewed page has no exportable text; review its status")
    return paper, provenance


def export(args):
    review_bytes = args.review.read_bytes()
    review = json.loads(review_bytes)
    require(isinstance(review, dict), "Review must be a JSON object")
    manifest, draft = load_inspection(args.inspection, args.pdf, review)
    paper, provenance = reviewed_paper(draft, review)
    output = args.output.absolute()
    sidecar = output.with_name(output.name + ".manifest.json")
    require(not os.path.lexists(output) and not os.path.lexists(sidecar),
            "Output Paper or its manifest already exists")
    output.parent.mkdir(parents=True, exist_ok=True)
    metadata = {
        "inspection": manifest, "review_sha256": hashlib.sha256(review_bytes).hexdigest(),
        "review": review, "blocks": provenance,
        "pages": [{"page": page["page"], "label": page.get("label"), "extraction": page["extraction"]}
                  for page in draft["pages"]],
    }
    # Stage in the output filesystem, validate through the runtime loader, then publish without replacing.
    with tempfile.TemporaryDirectory(prefix=".prepare-", dir=output.parent) as temp:
        staging = Path(temp)
        candidate = staging / "paper.json"
        write_json(candidate, paper)
        require(load_paper(candidate.name, repo_root=staging) == paper,
                "Paper differs after loading")
        metadata["paper_sha256"] = digest(candidate)
        review_manifest = staging / "manifest.json"
        write_json(review_manifest, metadata)
        os.link(review_manifest, sidecar)
        try:
            os.link(candidate, output)
        except OSError:
            sidecar.unlink()
            raise


def cli(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    inspection = commands.add_parser("inspect", help="Extract a PDF into a new review directory")
    inspection.add_argument("--pdf", type=Path, required=True)
    inspection.add_argument("--paper-id", required=True)
    inspection.add_argument("--output-dir", type=Path, required=True)
    inspection.add_argument("--title")
    inspection.add_argument("--source", type=Path, help="JSON with official Paper.source fields")
    inspection.add_argument("--parser", choices=("docling", "liteparse"), default="docling")
    inspection.add_argument("--docling-models", type=Path)
    inspection.add_argument("--threads", type=int, default=4)
    inspection.add_argument("--lit", default="lit")
    inspection.add_argument("--pages", help="LiteParse only, e.g. 6,8-9")
    inspection.add_argument("--ocria", action="store_true")
    inspection.add_argument("--liteparse-models", type=Path)
    inspection.set_defaults(handler=inspect)
    release = commands.add_parser("export", help="Validate and publish a reviewed Paper")
    release.add_argument("--pdf", type=Path, required=True)
    release.add_argument("--inspection", type=Path, required=True)
    release.add_argument("--review", type=Path, required=True)
    release.add_argument("--output", type=Path, required=True)
    release.set_defaults(handler=export)
    args = parser.parse_args(argv)
    try:
        args.handler(args)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, ImportError,
            subprocess.SubprocessError, PipelineError) as exc:
        print(f"prepare_papers: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(cli())
