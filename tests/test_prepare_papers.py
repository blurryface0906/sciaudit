"""Offline preparation tests using a minimal Docling-shaped document."""

import subprocess
import sys

import pytest

from scripts import prepare_papers as prep
from src.paper_loader import load_paper


def bbox():
    return {"l": 1, "t": 3, "r": 2, "b": 1, "coord_origin": "BOTTOMLEFT"}


def item(ref, label, text, page=1):
    return {"self_ref": ref, "label": label, "text": text,
            "prov": [{"page_no": page, "bbox": bbox(), "charspan": [0, len(text)]}]}


def cell(row, col, text, width=1, header=False):
    return {"start_row_offset_idx": row, "start_col_offset_idx": col,
            "row_span": 1, "col_span": width, "column_header": header, "text": text, "bbox": bbox()}


@pytest.fixture
def raw_document():
    texts = [
        item("#/texts/0", "caption", "Table 1: Timing."),
        item("#/texts/1", "section_header", "1 Results"),
        item("#/texts/2", "text", "Changed by −0.70%."),
        item("#/texts/3", "footnote", "¹ Run used +0.10 ms."),
        item("#/texts/4", "text", "Last page.", page=2),
    ]
    table = item("#/tables/0", "table", "")
    table["captions"] = [{"$ref": "#/texts/0"}]
    table["children"] = table["captions"]
    table["data"] = {"num_rows": 2, "num_cols": 2, "table_cells": [
        cell(0, 0, "Inference time (ms)", width=2, header=True),
        cell(1, 0, "−0.70¹"), cell(1, 1, "+1.20"),
    ]}
    refs = ["#/texts/1", "#/texts/2", "#/tables/0", "#/texts/0", "#/texts/3", "#/texts/4"]
    return {"pages": {str(n): {"page_no": n, "size": {"width": 10, "height": 20}} for n in (1, 2)},
            "body": {"children": [{"$ref": ref} for ref in refs]}, "texts": texts, "tables": [table]}


@pytest.fixture
def inspection(tmp_path, monkeypatch, raw_document):
    pdf = tmp_path / "source.pdf"
    pdf.write_bytes(b"synthetic fixture for integrity checks")

    def parse(pdf, output, args):
        prep.write_json(output, raw_document)
        return prep.docling_pages(raw_document, {1: "x", 2: "1"}), 3, {
            "name": "docling", "versions": {"docling": "fixture"}, "diagnostics": [],
        }

    monkeypatch.setattr(prep, "run_docling", parse)
    directory = tmp_path / "inspect"
    assert prep.cli(["inspect", "--pdf", str(pdf), "--paper-id", "SYNTH", "--title", "Synthetic",
                     "--output-dir", str(directory)]) == 0
    review = prep.read_json(directory / "review.template.json")
    assert review["confirmed"] is False
    review.update(confirmed=True, tables_checked=True, reviewer="Synthetic fixture")
    review["pages"] = {"1": {"status": "reviewed"}, "2": {"status": "reviewed"},
                       "3": {"status": "blank", "reason": "Synthetic blank page"}}
    return pdf, directory, review


def export(inspection, tmp_path, filename="paper.json"):
    pdf, directory, review = inspection
    review_path = tmp_path / "review.json"
    prep.write_json(review_path, review)
    return prep.cli(["export", "--pdf", str(pdf), "--inspection", str(directory),
                     "--review", str(review_path), "--output", str(tmp_path / filename)])


def test_docling_projection_order_spans_and_pages(inspection, raw_document):
    _, directory, _ = inspection
    raw = prep.read_json(directory / "raw.json")
    assert raw == raw_document
    pages = prep.read_json(directory / "draft.json")["pages"]
    assert [page["page"] for page in pages] == [1, 2, 3]
    assert pages[0]["label"] == "x"
    assert pages[2]["extraction"] == "missing"
    blocks = pages[0]["blocks"]
    assert [block["kind"] for block in blocks] == ["heading", "text", "table", "caption", "other"]
    assert blocks[1]["origin"]["bbox"] == bbox()
    assert blocks[2]["table"]["cells"][0]["col_span"] == 2
    markdown = (directory / "review.md").read_text(encoding="utf-8")
    assert all(value in markdown for value in ("Inference time (ms)", "−0.70¹", "+1.20", "¹ Run used +0.10 ms."))
    assert prep.read_json(directory / "issues.json")["issues"][0]["page"] == 3


def test_liteparse_merged_cells():
    table = prep.liteparse_table([
        [{"text": "row heading", "rowspan": 2}, {"text": "Time (ms)", "colspan": 2}],
        [{"text": "−0.20"}, {"text": "+0.80"}],
    ], headers=1)
    assert table["cols"] == 3
    assert [c["col"] for c in table["cells"]] == [0, 1, 1, 2]
    assert "[see R1/C1]" in prep.render_table(table)
    assert "−0.20" in prep.render_table(table)


def test_export_edits_ids_and_loader(inspection, tmp_path):
    _, directory, review = inspection
    page = review["pages"]["1"]
    page["edits"] = {
        "p0001-d002": {"reason": "Corrected against source", "set": {"text": "Changed by −0.80%."}},
        "p0001-d004": {"reason": "False caption", "remove": True},
        "p0001-new-caption": {"reason": "Recovered from source PDF",
                             "add": {"kind": "caption", "text": "Table 1: Timing (ms).", "label": "Table 1"}},
        "p0001-d003": {"reason": "Corrected one cell", "set": {"table": {
            "rows": 1, "cols": 1, "cells": [{"row": 0, "col": 0, "row_span": 1,
                                             "col_span": 1, "text": "−0.70¹ ms"}],
        }}},
    }
    page["order"] = ["p0001-d001", "p0001-d002", "p0001-new-caption", "p0001-d003", "p0001-d005"]
    page["reason"] = "Source puts caption above table"
    raw_hash = prep.digest(directory / "raw.json")
    assert export(inspection, tmp_path) == 0
    result = load_paper("paper.json", repo_root=tmp_path)
    assert [block["bid"] for block in result["blocks"]] == [
        "p0001-b001", "p0001-b002", "p0001-b003", "p0001-b004", "p0001-b005", "p0002-b001",
    ]
    assert [block["page"] for block in result["blocks"]] == [1, 1, 1, 1, 1, 2]
    assert result["blocks"][1]["text"] == "Changed by −0.80%."
    assert result["blocks"][2]["label"] == "Table 1"
    assert "−0.70¹ ms" in result["blocks"][3]["text"]
    assert "label" not in result["blocks"][3]
    assert result["blocks"][3]["section"] == "1 Results"
    sidecar = prep.read_json(tmp_path / "paper.json.manifest.json")
    assert sidecar["review"]["pages"]["1"]["edits"]["p0001-d004"]["reason"] == "False caption"
    assert sidecar["blocks"]["p0001-b003"]["origin"] == {"restored_from": "source PDF"}
    assert sidecar["paper_sha256"] == prep.digest(tmp_path / "paper.json")
    assert export(inspection, tmp_path, "same.json") == 0
    assert (tmp_path / "paper.json").read_bytes() == (tmp_path / "same.json").read_bytes()
    assert prep.digest(directory / "raw.json") == raw_hash


@pytest.mark.parametrize(("problem", "error"), [
    ("unconfirmed", "Human review"),
    ("page_omitted", "every physical page"),
    ("no_reason", "requires a reason"),
    ("bad_order", "exactly once"),
    ("review_object", "JSON object"),
    ("pdf_changed", "PDF SHA-256"),
    ("manifest_changed", "manifest SHA-256"),
    ("draft_changed", "draft.json SHA-256"),
    ("raw_changed", "raw.json SHA-256"),
    ("legacy_manifest", "run inspect again"),
    ("partial", "inspection of the full PDF"),
])
def test_export_rejects_unreviewed_or_inconsistent_inputs(inspection, tmp_path, capsys, problem, error):
    pdf, directory, review = inspection
    if problem == "unconfirmed":
        review["tables_checked"] = False
    elif problem == "page_omitted":
        del review["pages"]["3"]
    elif problem == "no_reason":
        review["pages"]["3"].pop("reason")
    elif problem == "bad_order":
        review["pages"]["1"]["order"] = ["p0001-d001", "p0001-d001"]
    elif problem == "review_object":
        inspection = (pdf, directory, [])
    elif problem == "pdf_changed":
        pdf.write_bytes(b"changed")
    elif problem in {"partial", "legacy_manifest"}:
        manifest_path = directory / "manifest.json"
        manifest = prep.read_json(manifest_path)
        if problem == "partial":
            manifest["selected_pages"] = [1]
        else:
            manifest["format"] = 1
        prep.write_json(manifest_path, manifest)
        review["manifest_sha256"] = prep.digest(manifest_path)
    else:
        (directory / f"{problem.removesuffix('_changed')}.json").write_text("{}")
    assert export(inspection, tmp_path) == 1
    assert error in capsys.readouterr().err
    assert not (tmp_path / "paper.json").exists()


def test_never_overwrites_paper_or_archive(inspection, tmp_path, capsys):
    assert export(inspection, tmp_path) == 0
    path = tmp_path / "paper.json"
    before = path.read_bytes()
    inspection[2]["pages"]["1"]["edits"] = {
        "p0001-d002": {"set": {"text": "New version"}, "reason": "Fixture"},
    }
    assert export(inspection, tmp_path) == 1
    assert "already exists" in capsys.readouterr().err
    assert path.read_bytes() == before


def test_script_cli_outside_repository(repo_root, tmp_path):
    script = repo_root / "scripts" / "prepare_papers.py"
    result = subprocess.run([sys.executable, str(script), "inspect", "--pdf", "absent.pdf",
                             "--paper-id", "SYNTH", "--output-dir", "result"],
                            cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 1
    assert "absent.pdf" in result.stderr
    assert "Traceback" not in result.stderr
    assert not (tmp_path / "result").exists()


def test_table_rejects_overlap():
    table = prep.docling_table({"num_rows": 2, "num_cols": 2, "table_cells": [
        cell(0, 0, "heading", width=2), cell(0, 1, "overlap"),
    ]})
    with pytest.raises(ValueError, match="Overlapping"):
        prep.render_table(table)


def test_review_changes_kind_and_section_and_records_unavailable_page(inspection, tmp_path):
    _, _, review = inspection
    review["pages"]["1"]["edits"] = {
        "p0001-d002": {"reason": "Verified source heading", "set": {"kind": "heading", "section": "Metrics"}},
    }
    review["pages"]["3"] = {"status": "unavailable", "reason": "Source page damaged"}
    review["limitations"] = ["Page 3 has no recoverable text"]
    assert export(inspection, tmp_path) == 0
    paper = load_paper("paper.json", repo_root=tmp_path)
    assert paper["blocks"][1]["kind"] == "heading"
    assert paper["blocks"][2]["section"] == "Metrics"
    sidecar = prep.read_json(tmp_path / "paper.json.manifest.json")
    assert sidecar["review"]["pages"]["3"]["status"] == "unavailable"
    assert sidecar["review"]["limitations"] == ["Page 3 has no recoverable text"]


def test_preexisting_manifest_alone_blocks_export(inspection, tmp_path, capsys):
    sidecar = tmp_path / "paper.json.manifest.json"
    sidecar.write_text("existing reservation")
    assert export(inspection, tmp_path) == 1
    assert "already exists" in capsys.readouterr().err
    assert sidecar.read_text() == "existing reservation"
    assert not (tmp_path / "paper.json").exists()


def test_corrected_caption_context_is_searchable_on_the_table(inspection, tmp_path, fixture_data):
    from src.retrieval import retrieve

    _, _, review = inspection
    corrected = "Table 1: Electrochemical calibration."
    review["pages"]["1"]["edits"] = {
        "p0001-d004": {"reason": "Verified source caption", "set": {"text": corrected}},
    }
    assert export(inspection, tmp_path) == 0
    paper = load_paper("paper.json", repo_root=tmp_path)
    table = next(block for block in paper["blocks"] if block["kind"] == "table")
    assert table["label"] == corrected
    assert "Electrochemical" not in table["text"]
    item = fixture_data("input")
    result = retrieve(paper, item, query="Electrochemical")
    assert {(c["block"]["kind"], c["block"]["bid"]) for c in result["candidates"]} == {
        ("caption", "p0001-b004"), ("table", table["bid"]),
    }


def reviewed(raw):
    pages = list(prep.docling_pages(raw, {}).values())
    for page in pages:
        page["extraction"] = "parsed"
    return {"paper_id": "SYNTH", "title": "Synthetic", "pages": pages}, {
        "reviewer": "Synthetic fixture", "confirmed": True, "tables_checked": True, "limitations": [],
        "pages": {str(page["page"]): {"status": "reviewed"} for page in pages},
    }


def test_multi_page_table_exports_once_only_after_explicit_resolution(raw_document):
    source = raw_document["tables"][0]
    source["prov"].insert(0, {"page_no": 2, "bbox": bbox(), "charspan": [0, 0]})
    draft, review = reviewed(raw_document)
    tables = [block for page in draft["pages"] for block in page["blocks"] if block["kind"] == "table"]
    assert len(tables) == 1
    assert tables[0]["id"].startswith("p0001-")
    assert tables[0]["origin"]["provenance"] == source["prov"]
    _, issues = prep.review_material(draft["pages"], {1, 2}, draft["title"])
    assert any("Multi-page table" in issue["reason"] for issue in issues)
    with pytest.raises(ValueError, match="multi-page table"):
        prep.reviewed_paper(draft, review)
    review["pages"]["1"]["edits"] = {
        tables[0]["id"]: {"reason": "Verified full table spans PDF 1–2 and starts on PDF 1",
                          "set": {"table": tables[0]["table"]}},
    }
    paper, provenance = prep.reviewed_paper(draft, review)
    exported = [block for block in paper["blocks"] if block["kind"] == "table"]
    assert len(exported) == 1 and exported[0]["page"] == 1
    assert provenance[exported[0]["bid"]]["origin"]["provenance"] == source["prov"]


@pytest.mark.parametrize("parent_kind", ["table", "picture"])
def test_caption_only_linked_by_reference_is_recovered_once(raw_document, parent_kind):
    raw_document["body"]["children"].remove({"$ref": "#/texts/0"})
    table = raw_document["tables"][0]
    del table["children"]
    if parent_kind == "picture":
        picture = item("#/pictures/0", "picture", "")
        picture["captions"] = table.pop("captions")
        raw_document["pictures"] = [picture]
        raw_document["body"]["children"].append({"$ref": "#/pictures/0"})
    draft, review = reviewed(raw_document)
    captions = [block for page in draft["pages"] for block in page["blocks"] if block["kind"] == "caption"]
    assert len(captions) == 1 and captions[0]["origin"]["area"] == "linked_caption"
    _, issues = prep.review_material(draft["pages"], {1, 2}, draft["title"])
    assert any("outside the reading-order tree" in issue["reason"] for issue in issues)
    paper, _ = prep.reviewed_paper(draft, review)
    caption = next(block for block in paper["blocks"] if block["kind"] == "caption")
    table = next(block for block in paper["blocks"] if block["kind"] == "table")
    if parent_kind == "table":
        assert table["label"] == caption["text"]
    else:
        assert "label" not in table


def test_unresolved_caption_reference_warns_without_guessing(raw_document):
    table = raw_document["tables"][0]
    table["captions"] = [{"$ref": "#/texts/99"}]
    draft, review = reviewed(raw_document)
    _, issues = prep.review_material(draft["pages"], {1, 2}, draft["title"])
    assert any("Unresolved caption reference #/texts/99" in issue["reason"] for issue in issues)
    paper, _ = prep.reviewed_paper(draft, review)
    assert "label" not in next(block for block in paper["blocks"] if block["kind"] == "table")


def test_unassigned_cells_require_note_but_explicit_empty_cells_do_not(raw_document):
    cells = raw_document["tables"][0]["data"]["table_cells"]
    cells[-1]["text"] = ""
    draft, review = reviewed(raw_document)
    prep.reviewed_paper(draft, review)
    cells.pop()
    draft, review = reviewed(raw_document)
    with pytest.raises(ValueError, match="unassigned table positions"):
        prep.reviewed_paper(draft, review)
    review["pages"]["1"]["reason"] = "Original table has an unlabeled, empty final position"
    prep.reviewed_paper(draft, review)


def test_second_link_failure_rolls_back_publication(inspection, tmp_path, monkeypatch, capsys):
    real_link = prep.os.link
    destinations = []

    def fail_second(source, destination):
        destinations.append(destination.name)
        if len(destinations) == 2:
            raise OSError("simulated second link failure")
        real_link(source, destination)

    monkeypatch.setattr(prep.os, "link", fail_second)
    assert export(inspection, tmp_path) == 1
    assert destinations == ["paper.json.manifest.json", "paper.json"]
    assert "simulated second link failure" in capsys.readouterr().err
    assert not (tmp_path / "paper.json").exists()
    assert not (tmp_path / "paper.json.manifest.json").exists()
    assert not list(tmp_path.glob(".prepare-*"))
