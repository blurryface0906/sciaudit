"""Optional preparation checks. Install requirements-paper.txt to run them."""

import pytest

bs4 = pytest.importorskip("bs4")
from scripts.prepare_ijepa import clean, expand_table


def test_merged_headers_and_method_names_do_not_shift_numeric_columns():
    table = bs4.BeautifulSoup('''<table>
      <tr><td rowspan="2">Method</td><td colspan="2">Evaluation</td></tr>
      <tr><td>Epochs</td><td>Top-1</td></tr>
      <tr><td rowspan="2">Model A</td><td>300</td><td>72.4</td></tr>
      <tr><td>600</td><td>76.1</td></tr>
      <tr><td colspan="3">Evaluation uses 1% labels.</td></tr>
    </table>''', "html.parser").table
    text, matrix, cells = expand_table(table)
    assert matrix[:4] == [
        ["Method", "Evaluation", "Evaluation"],
        ["Method", "Epochs", "Top-1"],
        ["Model A", "300", "72.4"],
        ["Model A", "600", "76.1"],
    ]
    assert text.count("Evaluation uses 1% labels.") == 1
    assert cells[-1]["colspan"] == 3


def test_formula_keeps_latex_indices_without_duplicate_mathml_text():
    p = bs4.BeautifulSoup(r'''<p>Loss <math alttext="\lVert x_i-y_i\rVert^2">
      <semantics><mi>x</mi><annotation encoding="application/x-tex">duplicate</annotation></semantics>
    </math> at ViT-H/16<sub>448</sub>.</p>''', "html.parser").p
    result = clean(p)
    assert result.count(r"$\lVert x_i-y_i\rVert^2$") == 1
    assert "duplicate" not in result
    assert "_{448}" in result
    assert p.math is not None  # Normalization does not destroy the source DOM.
