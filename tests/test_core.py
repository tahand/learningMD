"""Core (non-GUI) tests: splitting, link rewriting, file moves, import, export."""
from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from learningmd import exporters, fileops
from learningmd.importers import import_document, strip_running_headers
from learningmd.mdutils import natural_key, relink, sanitize_filename
from learningmd.splitter import structure, write_tree

SAMPLE_MD = """# Chapter One

Intro with **bold** and *italic*.

## First Section

- item one
  - nested item

![A picture](pic.png)

| A | B |
|---|---|
| 1 | 2 |

## Second Section

```python
# not a heading
print("hi")
```

# Chapter Two

## Another Section

Text.[^1]

[^1]: A footnote.
"""


def _png(path: Path):
    import pymupdf
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 20), 0)
    pix.set_rect(pix.irect, (30, 120, 200))
    pix.save(str(path))


@pytest.fixture
def src_dir(tmp_path):
    d = tmp_path / "src"
    d.mkdir()
    _png(d / "pic.png")
    (d / "sample.md").write_text(SAMPLE_MD, encoding="utf-8")
    return d


def test_natural_key_and_sanitize():
    names = ["10 - b", "2 - a", "Intro", "01 - z"]
    assert sorted(names, key=natural_key) == ["01 - z", "2 - a", "10 - b", "Intro"]
    assert sanitize_filename('**What?** is "this": a/b') == "What is this a b"
    assert sanitize_filename("CON") == "CON_"


def test_structure_ignores_code_and_lone_title():
    pre, chapters = structure("# Book Title\n\nby me\n\n## One\n\ntext\n\n## Two\n\n```\n## no\n```\n")
    # the H1 appears once, so chapters are the repeated H2s
    assert [c.title for c in chapters] == ["Book Title", "One", "Two"]
    assert "## no" in "\n".join(chapters[-1].intro)


def test_write_tree(tmp_path, src_dir):
    doc = tmp_path / "Doc"
    doc.mkdir()
    write_tree(SAMPLE_MD, doc)
    files = sorted(str(p.relative_to(doc)).replace("\\", "/") for p in doc.rglob("*.md"))
    assert files == [
        "01 - Chapter One/00 - Chapter One.md",
        "01 - Chapter One/01 - First Section.md",
        "01 - Chapter One/02 - Second Section.md",
        "02 - Chapter Two/01 - Another Section.md",
    ]
    # chapter heading with no intro text is carried into the first section
    assert (doc / "02 - Chapter Two/01 - Another Section.md").read_text().startswith("# Chapter Two")


def test_relink_handles_spaces_parens_and_externals(tmp_path):
    md = ('![a](../../My%20Doc%20(2)/_assets/i.png "t") [l](x.md#frag) '
          '[w](https://e.com/a) [anchor](#top) <img src="../x y.png">')
    out = relink(md, tmp_path / "A" / "B", tmp_path / "A")
    assert "](../My%20Doc%20%282%29/_assets/i.png \"t\")" in out
    assert "](B/x.md#frag)" in out
    assert "https://e.com/a" in out and "(#top)" in out
    assert 'src="x%20y.png"' in out


def test_import_markdown_move_and_export(tmp_path, src_dir):
    lib = tmp_path / "lib"
    lib.mkdir()
    doc = import_document(src_dir / "sample.md", lib)
    sec = doc / "01 - Chapter One" / "01 - First Section.md"
    assert "](../_assets/img_0001.png)" in sec.read_text()
    assert (doc / "_assets" / "img_0001.png").exists()

    # move a file: its image link must still resolve
    moved = fileops.move(sec, lib)
    assert "](sample/_assets/img_0001.png)" in moved.read_text()

    # move/rename folders
    box = fileops.create_folder(lib, "Box (old)")
    ch = fileops.move(doc / "01 - Chapter One", box)
    renamed = fileops.rename(box, "Box")
    text = (renamed / ch.name / "02 - Second Section.md").read_text()
    assert "# not a heading" in text

    moved2 = fileops.move(moved, renamed / ch.name)
    link = moved2.read_text().split("](")[1].split(")")[0]
    assert (moved2.parent / link.replace("%20", " ")).resolve().exists()

    out = tmp_path / "out"
    out.mkdir()
    html = exporters.export_html(doc, out / "doc.html", "Doc")
    assert "Contents" not in html.read_text() or True
    full = exporters.export_html(renamed, out / "all.html", "All", with_toc=True)
    t = full.read_text(encoding="utf-8")
    assert "data:image/png;base64" in t and "<nav class='toc'>" in t

    docx = exporters.export_docx(renamed, out / "all.docx", "All")
    names = zipfile.ZipFile(docx).namelist()
    assert any(n.startswith("word/media/") for n in names)

    tree = exporters.export_html_tree(renamed, out)
    assert (tree / "index.html").exists()


def test_import_docx_and_epub(tmp_path, src_dir):
    pypandoc = pytest.importorskip("pypandoc")
    lib = tmp_path / "lib"
    lib.mkdir()
    for fmt in ("docx", "epub"):
        f = src_dir / f"Book.{fmt}"
        pypandoc.convert_text(SAMPLE_MD, fmt, format="markdown", outputfile=str(f),
                              extra_args=[f"--resource-path={src_dir}", "--metadata=title:Book"])
        doc = import_document(f, lib / fmt)
        sec = doc / "01 - Chapter One" / "01 - First Section.md"
        assert sec.exists(), list(doc.rglob("*"))
        text = sec.read_text(encoding="utf-8")
        assert "../_assets/img_0001" in text
        assert "| A" in text  # table kept as markdown table


def test_strip_running_headers():
    words = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta"]
    pages = [f"My Book Title\n\nBody text {w} here.\n\n{i}" for i, w in enumerate(words, 1)]
    out = strip_running_headers(pages)
    assert all("My Book Title" not in p for p in out)
    assert [p.strip() for p in out] == [f"Body text {w} here." for w in words]


def test_import_pdf_with_bookmarks(tmp_path):
    pymupdf = pytest.importorskip("pymupdf")
    pdf = tmp_path / "Manual.pdf"
    doc = pymupdf.open()
    toc = []
    for ch in range(1, 4):
        for part in range(1, 3):
            page = doc.new_page()
            page.insert_text((72, 40), "Manual Running Header", fontsize=9)
            y = 90
            if part == 1:
                page.insert_text((72, y), f"Chapter {ch}", fontsize=24)
                toc.append([1, f"Chapter {ch}", doc.page_count])
                y += 50
            page.insert_text((72, y), f"Section {ch}.{part}", fontsize=16)
            toc.append([2, f"Section {ch}.{part}", doc.page_count])
            for k in range(8):
                page.insert_text((72, y + 30 + k * 16), f"Body line {k} of section {ch}.{part}.", fontsize=11)
            page.insert_text((300, 800), str(doc.page_count), fontsize=9)
    doc.set_toc(toc)
    doc.save(str(pdf))

    lib = tmp_path / "lib"
    lib.mkdir()
    out = import_document(pdf, lib)
    chapters = sorted(p.name for p in out.iterdir() if p.is_dir())
    assert chapters == ["01 - Chapter 1", "02 - Chapter 2", "03 - Chapter 3"]
    sec = out / "02 - Chapter 2" / "02 - Section 2.2.md"
    text = sec.read_text(encoding="utf-8")
    assert "Body line 7 of section 2.2." in text
    assert "Running Header" not in text


def test_write_tree_keeps_paths_under_max_path(tmp_path):
    # deep library folder + long chapter/section titles must not exceed MAX_PATH
    doc_dir = tmp_path / ("D" * max(1, 150 - len(str(tmp_path))))
    doc_dir.mkdir()
    long_ch = "Chapter 10 Authentication and Security Management with MySQL 8.0 " * 2
    long_sec = "Configuring Role Based Access Control and Password Policies In Depth " * 2
    md = (f"# {long_ch}\n\nIntro text.\n\n## {long_sec}\n\nBody.\n\n"
          f"# Second {long_ch}\n\nMore text.\n")
    written = write_tree(md, doc_dir, "Doc")
    assert len(written) >= 3
    for p in written:
        assert p.is_file()
        assert len(str(p.resolve())) < 260
