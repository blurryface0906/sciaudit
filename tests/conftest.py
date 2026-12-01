import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def repo_root():
    return ROOT


@pytest.fixture
def fixture_data():
    """Return a fresh reader so tests never share mutable fixture objects."""
    def read(name):
        return json.loads((ROOT / "tests/fixtures/contracts" / f"{name}.json").read_text(encoding="utf-8"))
    return read


@pytest.fixture
def official_schema():
    def read(name):
        return json.loads((ROOT / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8"))
    return read
