"""Prepare the local, unannotated I-JEPA v3 text. Requires beautifulsoup4 and pypdf."""

import argparse
from collections import Counter
import copy
import hashlib
import html
import json
from pathlib import Path
import re
import unicodedata
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup, Tag

ROOT = Path(__file__).resolve().parents[1]
VERSION = "2301.08243v3"
PDF_SHA256 = "eddbdc093eb4d48662bcf4fbd1c6735ccd606205cc9070977ce317d68aff3941"
TABLE_PAGES = dict(enumerate([5, 5, 6, 6, 7, 8, 8, 14, 14, 14, 15, 15, 15, 15, 16], 1))
FIGURE_PAGES = dict(enumerate([1, 2, 3, 4, 7, 8, 17, 17], 1))
RANGES = {"S1": (1, 2), "S2": (2, 3), "S3": (3, 4), "S4": (4, 5),
          "S5": (5, 6), "S6": (6, 6), "S7": (6, 7), "S8": (7, 7),
          "S9": (7, 8), "S10": (8, 8), "bib": (9, 11), "A1": (12, 13),
          "A2": (13, 13), "A3": (14, 15), "A4": (15, 16), "A5": (16, 17)}
# Visual PDF checks resolve short headings and repeated wording in adjacent pages.
PAGE_OVERRIDES = {
    "S2.SS0.SSS0.Px2": 3, "S2.SS0.SSS0.Px2.p1.1": 3,
    "S2.SS0.SSS0.Px3": 3, "S2.SS0.SSS0.Px3.p1.1": 3,
    "S3.p1.1": 3, "S3.SS0.SSS0.Px2": 4, "S3.SS0.SSS0.Px2.p1.1": 4,
    "S3.SS0.SSS0.Px3": 4, "S3.SS0.SSS0.Px4": 4, "S3.SS0.SSS0.Px4.p1.2": 4,
    "S5.p1.1": 5, "S7.SS0.SSS0.Px1.p1.1": 6,
    "A1": 12, "A3": 14, "A4": 15, "A5": 16, "A5.p1.1": 16,
}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def clean(node):
    """Keep one LaTeX representation per formula, including all indices."""
    node = copy.deepcopy(node)
    for math in node.find_all("math"):
        tex = math.get("alttext")
        if tex is None:
            raise ValueError("Formula without a LaTeX representation")
        math.replace_with("$" + tex + "$")
    for sup in node.find_all("sup"):
        sup.replace_with("^{" + sup.get_text(strip=True) + "}")
    for sub in node.find_all("sub"):
        sub.replace_with("_{" + sub.get_text(strip=True) + "}")
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()


def expand_table(table):
    """Repeat merged-cell labels without shifting values to another column."""
    grid, cells = {}, []
    rows = table.find_all("tr")
    for r, row in enumerate(rows):
        c = 0
        for cell in row.find_all(["td", "th"], recursive=False):
            while (r, c) in grid:
                c += 1
            rs, cs = int(cell.get("rowspan", 1)), int(cell.get("colspan", 1))
            value = clean(cell)
            cells.append({"row": r, "column": c, "rowspan": rs, "colspan": cs, "text": value})
            for rr in range(r, r + rs):
                for cc in range(c, c + cs):
                    if (rr, cc) in grid:
                        raise ValueError("Overlapping table cells")
                    grid[rr, cc] = value
            c += cs
    width = max(c for _, c in grid) + 1
    matrix = [[grid.get((r, c), "") for c in range(width)] for r in range(len(rows))]
    lines = []
    for r, values in enumerate(matrix):
        original = [cell for cell in cells if cell["row"] == r]
        if len(original) == 1 and original[0]["colspan"] == width:
            lines.append(original[0]["text"])
        else:
            lines.append(" | ".join(values))
    return "\n".join(lines), matrix, cells


def compact(value):
    value = unicodedata.normalize("NFKD", value).lower()
    return "".join(ch for ch in value if ch.isalnum())


def page_range(pages):
    return pages[0] if len(pages) == 1 else f"{min(pages)}-{max(pages)}"


def locate(text, section_id, pages, kind):
    lo, hi = RANGES.get(section_id, (1, 1))
    if lo == hi:
        return lo, "section_page"
    prose = re.sub(r"\$[^$]*\$", " ", text)
    query = compact(prose)
    exact = [p for p in range(lo, hi + 1) if query and query in pages[p - 1]]
    if exact:
        return exact[0], "exact_text"
    windows = [query[i:i + 28] for i in range(0, max(0, len(query) - 27), 7)]
    scores = {p: sum(w in pages[p - 1] for w in windows) for p in range(lo, hi + 1)}
    hits = [p for p, score in scores.items() if score >= 2]
    if hits:
        return page_range(hits), "text_fragments"
    return page_range(list(range(lo, hi + 1))), "section_range_needs_review"


def prepare(source_dir, output):
    from pypdf import PdfReader

    pdf = source_dir / f"{VERSION}.pdf"
    source = source_dir / f"{VERSION}.html"
    if sha256(pdf) != PDF_SHA256:
        raise ValueError("PDF differs from the inspected v3 file. Review page mappings first.")
    reader = PdfReader(pdf)
    if len(reader.pages) != 17:
        raise ValueError("Expected 17 PDF pages")
    pages = [compact(page.extract_text()) for page in reader.pages]
    soup = BeautifulSoup(source.read_text(encoding="utf-8"), "html.parser")
    article = soup.article
    blocks, mapping, previews, table_data = [], [], {}, {}
    covered = set()

    def add(node, kind, section, sid, *, text=None, label=None, page=None):
        value = clean(node) if text is None else text
        if not value:
            return
        bid = f"b{len(blocks) + 1:03d}"
        html_id = node.get("id") or node.parent.get("id")
        resolved, basis = locate(value, sid, pages, kind) if page is None else (page, "inspected_float_page")
        if html_id in PAGE_OVERRIDES and page is None:
            resolved, basis = PAGE_OVERRIDES[html_id], "inspected_text_page"
        block = {"bid": bid, "kind": kind, "text": value, "section": section, "page": resolved}
        if label:
            block["label"] = label
        blocks.append(block)
        covered.update(id(e) for e in [node, *node.descendants])
        mapping.append({"bid": bid, "html_id": html_id,
                        "page_basis": basis, "page": resolved})
        return bid

    def walk(node, section="Front matter", sid="front"):
        if not isinstance(node, Tag):
            return
        classes = node.get("class", [])
        if "ltx_tag_item" in classes and clean(node) == "•":
            covered.update(id(e) for e in [node, *node.descendants])
            return
        if node.name == "section":
            heading = node.find(re.compile(r"^h[1-6]$"), recursive=False)
            if heading:
                name = clean(heading)
                section = name if "ltx_section" in classes or "ltx_appendix" in classes or "ltx_bibliography" in classes else section + " / " + name
            candidate = node.get("id", "")
            if candidate in RANGES:
                sid = candidate
        if node.name == "figure" and "ltx_table" in classes:
            number = int(re.search(r"\.T(\d+)$", node["id"])[1])
            table = node.select_one("table.ltx_tabular")
            content, matrix, cells = expand_table(table)
            caption = clean(node.find("figcaption", recursive=False))
            # Floats can occur under the preceding section in the generated HTML.
            proper_section = {1: "5 Image Classification", 5: "7 Scalability", 6: "9 Ablations"}.get(number, section)
            bid = add(node, "table", proper_section, sid, text=caption + "\n\n" + content,
                      label=f"Table {number}", page=TABLE_PAGES[number])
            table_data[bid] = {"matrix": matrix, "cells": cells}
            rendered = []
            for r in range(len(matrix)):
                row = "".join(f'<td rowspan="{c["rowspan"]}" colspan="{c["colspan"]}">{html.escape(c["text"])}</td>' for c in cells if c["row"] == r)
                rendered.append("<tr>" + row + "</tr>")
            previews[bid] = "<p>" + html.escape(caption) + "</p><div class='scroll'><table>" + "".join(rendered) + "</table></div>"
            return
        if node.name == "figure" and "ltx_figure" in classes:
            number = int(re.search(r"\.F(\d+)", node["id"])[1])
            section = {5: "7 Scalability", 6: "8 Predictor Visualizations"}.get(number, section)
            caption = node.find("figcaption", recursive=False)
            if caption:
                add(caption, "caption", section, sid, label=f"Figure {number}", page=FIGURE_PAGES[number])
            for panel in node.select("figure.ltx_figure_panel"):
                caption = panel.find("figcaption", recursive=False)
                add(caption, "caption", section, sid, label=f"Figure {number} panel", page=FIGURE_PAGES[number])
            return
        if re.fullmatch(r"h[1-6]", node.name):
            add(node, "heading", section, sid)
            return
        if "ltx_authors" in classes or "ltx_bibitem" in classes:
            add(node, "other", section, sid)
            return
        if node.name == "table" and "ltx_equation" in classes:
            add(node, "other", section, sid, label="Loss equation", page=4)
            return
        if node.name == "p" and "ltx_p" in classes:
            add(node, "text", "Abstract" if node.parent.get("id") == "abstract1" else section, sid)
            return
        for child in node.children:
            walk(child, section, sid)

    walk(article)
    audit = {}
    for name, selector, expected in [
        ("paragraphs", "p.ltx_p", 64), ("tables", "table.ltx_tabular", 15),
        ("captions", "figcaption", 26), ("references", ".ltx_bibitem", 79),
        ("formulas", "math", 143), ("headings", "h1,h2,h3,h4,h5,h6", 47),
    ]:
        elements = article.select(selector)
        empty = [e.get("id", e.name) for e in elements if id(e) not in covered and not clean(e)]
        missing = [e.get("id", e.name) for e in elements if id(e) not in covered and clean(e)]
        audit[name] = {"source": len(elements), "included": len(elements) - len(missing) - len(empty), "empty_skipped": empty, "missing": missing}
        if len(elements) != expected or missing:
            raise ValueError(f"Unexpected HTML coverage for {name}: {audit[name]}")
    # Any unowned visible text requires explicit review, including notes outside paragraphs.
    # Navigational pagination contains no scientific text. Check actual string nodes for ownership.
    unowned = [str(s).strip() for s in article.descendants
               if not isinstance(s, Tag) and str(s).strip() and id(s) not in covered
               and not any("ltx_pagination" in p.get("class", []) for p in s.parents)]
    if unowned:
        raise ValueError(f"Uncovered source text: {unowned[:10]}")
    paper = {"paper_id": "154", "title": clean(article.h1), "source": {
        "url": f"https://arxiv.org/abs/{VERSION}", "doi": "10.48550/arXiv.2301.08243", "year": 2023,
        "authors": [clean(a) for a in article.select(".ltx_personname")]}, "blocks": blocks}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(paper, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest = {"paper_id": "154", "version": VERSION, "pdf_pages": 17,
                "sources": {ext: {"url": f"https://arxiv.org/{'pdf' if ext == 'pdf' else 'html'}/{VERSION}",
                                  "sha256": sha256(source_dir / f"{VERSION}.{ext}")} for ext in ["pdf", "html"]},
                "paper_sha256": sha256(output), "coverage": audit,
                "block_counts": dict(Counter(b["kind"] for b in blocks)), "blocks": mapping,
                "tables": table_data, "human_pdf_review_complete": False,
                "notes": ["Ordered arXiv HTML v3 text, checked against PDF v3.",
                          "Inline math retained once as LaTeX. Merged table cells expanded in JSON.",
                          "Blank cells and source wording preserved. Captions included in table blocks.",
                          "Figure panels are available in the PDF. Curves and pixels are not transcribed.",
                          "Page ranges denote all matched pages or a conservative section range.",
                          "No claims, evidence judgments or human annotations generated."]}
    output.with_suffix(".manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    import os
    pdf_relative = Path(os.path.relpath(pdf, output.parent)).as_posix()
    chunks = ['<!doctype html><html lang="en"><meta charset="utf-8"><title>I-JEPA 154: сверка</title>',
              '<style>body{max-width:1100px;margin:35px auto;padding:0 20px;font:17px/1.5 Georgia,serif;color:#111;background:white}a{color:inherit}.meta{font:14px/1.4 sans-serif}section{margin:24px 0;padding-top:10px;border-top:1px solid #ddd}table{border-collapse:collapse;font:14px/1.4 sans-serif}td{border:1px solid #aaa;padding:5px 8px;vertical-align:top}.scroll{overflow:auto}p{white-space:pre-wrap}h2{font-size:22px}</style>',
              '<h1>I-JEPA · 154</h1><p>Полный текст arXiv v3. Формулы записаны в LaTeX. Номера страниц относятся к PDF. Ручная сверка ещё не завершена.</p>',
              '<nav>' + ' · '.join(f'<a href="#{b["bid"]}">{html.escape(b.get("label", b["text"]))}</a>' for b in blocks if b["kind"] == "table" or b["kind"] == "heading" and "/" not in b["section"]) + '</nav>']
    for b in blocks:
        page = str(b["page"]).split("-")[0]
        chunks.append(f'<section id="{b["bid"]}"><div class="meta">{b["bid"]} · {html.escape(b["section"])} · <a href="{pdf_relative}#page={page}">PDF, стр. {b["page"]}</a></div>')
        if b["bid"] in previews:
            chunks.append(previews[b["bid"]])
        else:
            tag = "h2" if b["kind"] == "heading" else "p"
            chunks.append(f'<{tag}>{html.escape(b["text"])}</{tag}>')
        chunks.append('</section>')
    chunks.append('</html>')
    output.with_suffix(".review.html").write_text("\n".join(chunks), encoding="utf-8")
    print(json.dumps({"blocks": len(blocks), "coverage": audit, "needs_page_review": [m for m in mapping if m["page_basis"].endswith("needs_review")]}, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="Fetch fixed-version originals if missing")
    parser.add_argument("--source-dir", type=Path, default=ROOT / "data/papers/source/154")
    parser.add_argument("--output", type=Path, default=ROOT / "data/papers/154.json")
    args = parser.parse_args()
    if args.download:
        args.source_dir.mkdir(parents=True, exist_ok=True)
        for ext in ["pdf", "html"]:
            target = args.source_dir / f"{VERSION}.{ext}"
            if not target.exists():
                request = Request(f"https://arxiv.org/{ext}/{VERSION}", headers={"User-Agent": "SciAudit-course-paper-preparation/1.0"})
                with urlopen(request, timeout=90) as response:
                    data = response.read()
                target.write_bytes(data)
    prepare(args.source_dir, args.output)


if __name__ == "__main__":
    main()
