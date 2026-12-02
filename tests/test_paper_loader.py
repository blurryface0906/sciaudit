import json

import pytest

from src import paper_loader
from src.contracts import InputError, PipelineError
from src.paper_loader import load_paper


def test_loads_fixture_relative_to_explicit_root(repo_root, fixture_data, tmp_path, monkeypatch):
    item = fixture_data("input")
    monkeypatch.chdir(tmp_path)
    assert load_paper(item["article_path"], repo_root=repo_root) == fixture_data("paper")


@pytest.mark.parametrize("content", [b"{", b'{"value": NaN}', b"\xff", b"[]", b'{"paper_id": 1}'])
def test_rejects_bad_json_or_paper(tmp_path, content):
    (tmp_path / "paper.json").write_bytes(content)
    with pytest.raises(InputError):
        load_paper("paper.json", repo_root=tmp_path)


def test_rejects_duplicate_bid(tmp_path, fixture_data):
    paper = fixture_data("paper")
    paper["blocks"].append(paper["blocks"][0].copy())
    (tmp_path / "paper.json").write_text(json.dumps(paper), encoding="utf-8")
    with pytest.raises(InputError, match="Duplicate bid"):
        load_paper("paper.json", repo_root=tmp_path)


@pytest.mark.parametrize("path", ["missing.json", "", "../outside.json", "/paper.json"])
def test_rejects_unusable_path(tmp_path, path):
    with pytest.raises(InputError):
        load_paper(path, repo_root=tmp_path)


def test_rejects_symlink_outside_root(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "paper.json").symlink_to(tmp_path / "outside.json")
    with pytest.raises(InputError, match="outside repo_root"):
        load_paper("paper.json", repo_root=root)


@pytest.mark.parametrize("schema", [None, b"\xff", b"{", b'{"type": "bogus"}', b"false"])
def test_schema_failure_is_a_technical_pipeline_error(
    monkeypatch, tmp_path, repo_root, fixture_data, schema,
):
    path = tmp_path / "paper.schema.json"
    if schema is not None:
        path.write_bytes(schema)
    monkeypatch.setattr(paper_loader, "_SCHEMA_PATH", path)
    with pytest.raises(PipelineError, match="Cannot load the official paper schema") as error:
        load_paper(fixture_data("input")["article_path"], repo_root=repo_root)
    assert not isinstance(error.value, InputError)
    assert error.value.__cause__ is not None
