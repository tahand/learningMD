"""Convert PDF / DOCX / EPUB / MOBI / ... into a folder of Markdown files.

Pipeline: source file -> one Markdown string (images extracted to a temp
folder) -> images copied into <Document>/_assets -> split into chapter folders
and section files by splitter.write_tree().
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Callable

from .mdutils import (ASSETS_DIR, clean_heading_text, find_headings,
                      iter_lines_outside_code, rewrite_targets,
                      sanitize_filename, unique_path)
from .splitter import write_tree

Progress = Callable[[str], None]

PANDOC_FORMATS = {
    ".docx": "docx", ".odt": "odt", ".rtf": "rtf", ".epub": "epub",
    ".html": "html", ".htm": "html", ".xhtml": "html", ".fb2": "fb2",
    ".rst": "rst", ".tex": "latex", ".org": "org", ".textile": "textile",
}
KINDLE_EXTS = {".mobi", ".azw", ".azw3", ".prc", ".kfx"}
OFFICE_LEGACY = {".doc", ".wps", ".pages"}
SUPPORTED_EXTS = ({".pdf", ".md", ".markdown", ".txt"} | set(PANDOC_FORMATS)
                  | KINDLE_EXTS | OFFICE_LEGACY)
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".svg", ".webp", ".tif",
              ".tiff", ".emf", ".wmf"}

FILE_DIALOG_FILTER = (
    "Documents (" + " ".join(f"*{e}" for e in sorted(SUPPORTED_EXTS)) + ");;"
    "PDF (*.pdf);;Word (*.docx *.doc *.odt *.rtf);;"
    "E-books (*.epub *.mobi *.azw *.azw3 *.fb2);;All files (*)"
)


class ImportError_(Exception):
    pass


def is_supported(path: str | Path) -> bool:
    return Path(path).suffix.lower() in SUPPORTED_EXTS


# ----------------------------------------------------------------- entry point

def import_document(src: str | Path, dest_parent: str | Path,
                    progress: Progress = lambda s: None) -> Path:
    """Import src into a new folder under dest_parent. Returns that folder."""
    src, dest_parent = Path(src), Path(dest_parent)
    if not src.is_file():
        raise ImportError_(f"File not found: {src}")
    if not is_supported(src):
        raise ImportError_(f"Unsupported file type: {src.suffix}")

    doc_dir = unique_path(dest_parent / sanitize_filename(src.stem))
    doc_dir.mkdir(parents=True)
    assets = doc_dir / ASSETS_DIR
    assets.mkdir()
    try:
        with tempfile.TemporaryDirectory(prefix="learningmd_") as tmp:
            progress(f"Converting {src.name}…")
            md, search_dirs = convert_to_markdown(src, Path(tmp), progress)
            progress("Collecting images…")
            md = collect_images(md, assets, search_dirs + [src.parent])
            progress("Writing chapters and sections…")
            write_tree(md, doc_dir, src.stem)
    except Exception:
        shutil.rmtree(doc_dir, ignore_errors=True)
        raise
    if not any(assets.iterdir()):
        assets.rmdir()
    progress("Done")
    return doc_dir


def convert_to_markdown(src: Path, tmp: Path, progress: Progress) -> tuple[str, list[Path]]:
    ext = src.suffix.lower()
    if ext == ".pdf":
        return pdf_to_markdown(src, tmp, progress)
    if ext in PANDOC_FORMATS:
        return pandoc_to_markdown(src, tmp, PANDOC_FORMATS[ext])
    if ext in KINDLE_EXTS:
        return kindle_to_markdown(src, tmp, progress)
    if ext in OFFICE_LEGACY:
        docx = office_to_docx(src, tmp)
        return pandoc_to_markdown(docx, tmp, "docx")
    if ext in (".md", ".markdown"):
        return src.read_text(encoding="utf-8", errors="replace"), [src.parent]
    if ext == ".txt":
        return _read_text(src), [src.parent]
    raise ImportError_(f"Unsupported file type: {ext}")


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


# ----------------------------------------------------------------------- images

def collect_images(md: str, assets: Path, search_dirs: list[Path]) -> str:
    """Copy every local image the markdown references into assets with a
    safe name and point the reference at the copy (absolute path)."""
    copied: dict[Path, Path] = {}
    counter = [len(list(assets.iterdir()))]

    def locate(path: str) -> Path | None:
        p = Path(path)
        cands = [p] if p.is_absolute() else []
        for d in search_dirs:
            cands += [d / p, d / p.name]
        return next((c for c in cands if c.is_file()), None)

    def fn(path: str):
        if Path(path).suffix.lower() not in IMAGE_EXTS:
            return None
        found = locate(path)
        if not found:
            return None
        found = found.resolve()
        if found not in copied:
            counter[0] += 1
            dest = assets / f"img_{counter[0]:04d}{found.suffix.lower()}"
            shutil.copy2(found, dest)
            copied[found] = dest
        return copied[found].as_posix()

    return rewrite_targets(md, fn)


# -------------------------------------------------------------------------- PDF

def pdf_to_markdown(src: Path, tmp: Path, progress: Progress) -> tuple[str, list[Path]]:
    import pymupdf
    import pymupdf4llm

    imgdir = tmp / "pdf_images"
    imgdir.mkdir()
    doc = pymupdf.open(src)
    if doc.needs_pass:
        raise ImportError_("This PDF is password protected.")
    toc = doc.get_toc(simple=True)
    n = doc.page_count
    pages: dict[int, str] = {}
    batch = 15
    for start in range(0, n, batch):
        progress(f"Reading PDF pages {start + 1}-{min(n, start + batch)} of {n}…")
        kwargs = dict(pages=list(range(start, min(n, start + batch))),
                      page_chunks=True, write_images=True, image_path=str(imgdir),
                      image_format="png", dpi=150, header=True, footer=True,
                      use_ocr=False, show_progress=False)
        try:
            chunks = pymupdf4llm.to_markdown(doc, **kwargs)
        except TypeError:
            # Layout analysis (pymupdf.layout + onnxruntime) failed to load,
            # leaving page.layout_information None; use the legacy parser.
            pymupdf4llm.use_layout(False)
            chunks = pymupdf4llm.to_markdown(doc, **kwargs)
        for i, ch in enumerate(chunks):
            pno = ch.get("metadata", {}).get("page_number") or (start + i + 1)
            text = ch.get("text", "")
            # make image paths short & space-free; resolved against tmp later
            for prefix in (str(imgdir), imgdir.as_posix()):
                text = text.replace(prefix, "pdf_images")
            pages[pno] = text
    texts = strip_running_headers([pages.get(p, "") for p in range(1, n + 1)])
    if toc:
        texts = apply_toc(texts, toc)
    md = "\n\n".join(t.strip() for t in texts if t.strip())
    return _tidy_pdf_markdown(md), [tmp, imgdir]


def strip_running_headers(pages: list[str], edge: int = 2) -> list[str]:
    """Remove page numbers and running headers/footers: short lines at the
    top/bottom of pages that repeat on many pages (digits ignored)."""
    def key(line: str) -> str:
        return re.sub(r"\d+", "#", _norm(line))

    def edges(lines: list[str]) -> list[int]:
        idx = [i for i, l in enumerate(lines) if l.strip()]
        e = edge if len(idx) > 2 * edge + 1 else 1   # short page: outermost only
        return sorted(set(idx[:e] + idx[-e:]))

    split = [p.split("\n") for p in pages]
    counts: dict[str, int] = defaultdict(int)
    for lines in split:
        for k in {key(lines[i]) for i in edges(lines) if len(lines[i]) < 120}:
            counts[k] += 1
    threshold = max(3, int(len(pages) * 0.3))
    out = []
    for lines in split:
        for i in edges(lines):
            line = lines[i].strip()
            bare = re.sub(r"[*_#\s]", "", line)
            if re.fullmatch(r"(page)?\d{1,4}(of\d+)?|(?=[ivxlc])x{0,3}(ix|iv|v?i{0,3})|l?x{0,3}",
                            bare, re.I) and bare or (
                    len(line) < 120 and counts.get(key(line), 0) >= threshold and key(line)):
                lines[i] = ""
        out.append("\n".join(lines))
    return out


def _norm(s: str) -> str:
    return re.sub(r"[^0-9a-z]+", "", s.lower())


def apply_toc(pages: list[str], toc: list[list]) -> list[str]:
    """Use the PDF's bookmarks (outline) as the authoritative heading
    structure: TOC entries become headings at their TOC level; other detected
    headings are demoted below the deepest TOC level."""
    max_lvl = max(e[0] for e in toc)
    demote_to = min(6, max_lvl + 1)
    by_page: dict[int, list[tuple[int, str]]] = defaultdict(list)
    for lvl, title, page in (e[:3] for e in toc):
        if 1 <= page <= len(pages) and _norm(title):
            by_page[page].append((min(lvl, 6), clean_heading_text(title)))

    all_lines = [text.split("\n") for text in pages]
    for lines in all_lines:                      # demote non-TOC headings
        for idx, level, _ in find_headings(lines):
            if level < demote_to:
                lines[idx] = "#" * demote_to + lines[idx].lstrip("#")
    used: set[tuple[int, int]] = set()
    inserts: dict[int, list[str]] = defaultdict(list)

    def find(pidx: int, title: str):
        lines = all_lines[pidx]
        nt = _norm(title)
        cands = [(i, l) for i, l in iter_lines_outside_code(lines) if l.strip()]
        for k, (i, line) in enumerate(cands):
            if (pidx, i) in used or len(line) > len(title) + 40:
                continue
            nl = _norm(line)
            if nl == nt:
                return i, None
            if k + 1 < len(cands) and nl and nt.startswith(nl):
                j, nxt = cands[k + 1]
                if _norm(line + nxt) == nt:       # title wrapped over 2 lines
                    return i, j
        return None

    for page in sorted(by_page):
        for lvl, title in by_page[page]:
            heading = "#" * lvl + " " + title
            # bookmarks are sometimes off by one page
            for pidx in (page - 1, page - 2, page):
                if 0 <= pidx < len(all_lines) and (hit := find(pidx, title)):
                    i, j = hit
                    all_lines[pidx][i] = heading
                    if j is not None:
                        all_lines[pidx][j] = ""
                    used.add((pidx, i))
                    break
            else:
                inserts[page - 1].append(heading)

    return ["\n\n".join(inserts[p] + ["\n".join(lines)]) if inserts.get(p) else "\n".join(lines)
            for p, lines in enumerate(all_lines)]


def _tidy_pdf_markdown(md: str) -> str:
    md = re.sub(r"[ \t]+\n", "\n", md)          # trailing spaces
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md


# ----------------------------------------------------------------------- pandoc

def pandoc_to_markdown(src: Path, tmp: Path, fmt: str) -> tuple[str, list[Path]]:
    import pypandoc

    # Run inside tmp with a relative media dir so the image paths pandoc
    # writes contain no spaces/backslashes.
    work = Path(tempfile.mkdtemp(dir=tmp))
    md = pypandoc.convert_file(
        str(src.resolve()), "gfm-raw_html", format=fmt,
        extra_args=["--wrap=none", "--extract-media=media",
                    "--markdown-headings=atx", f"--resource-path={src.parent.resolve()}"],
        cworkdir=str(work),
    )
    md = re.sub(r"\n{3,}", "\n\n", md.replace("\r\n", "\n"))
    return md, [work, work / "media", src.parent]


# ----------------------------------------------------------------- kindle/mobi

def _calibre() -> str | None:
    exe = shutil.which("ebook-convert")
    if exe:
        return exe
    for p in (r"C:\Program Files\Calibre2\ebook-convert.exe",
              r"C:\Program Files (x86)\Calibre2\ebook-convert.exe",
              "/Applications/calibre.app/Contents/MacOS/ebook-convert"):
        if Path(p).exists():
            return p
    return None


def kindle_to_markdown(src: Path, tmp: Path, progress: Progress) -> tuple[str, list[Path]]:
    errors = []
    try:
        import mobi
        progress("Unpacking Kindle file…")
        tempdir, extracted = mobi.extract(str(src))
        try:
            ext = Path(extracted).suffix.lower()
            if ext == ".pdf":
                md, dirs = pdf_to_markdown(Path(extracted), tmp, progress)
            else:
                md, dirs = pandoc_to_markdown(Path(extracted), tmp,
                                              "epub" if ext == ".epub" else "html")
            # images must be collected before tempdir disappears
            stash = tmp / "kindle_images"
            stash.mkdir(exist_ok=True)
            md = collect_images(md, stash, dirs + [Path(extracted).parent])
            return md, [stash]
        finally:
            shutil.rmtree(tempdir, ignore_errors=True)
    except Exception as e:  # DRM, KFX, or unsupported variant
        errors.append(f"mobi: {e}")

    calibre = _calibre()
    if calibre:
        progress("Converting with Calibre…")
        epub = tmp / (src.stem + ".epub")
        r = subprocess.run([calibre, str(src), str(epub)], capture_output=True, text=True)
        if r.returncode == 0 and epub.exists():
            return pandoc_to_markdown(epub, tmp, "epub")
        errors.append(f"calibre: {r.stderr.strip()[-300:]}")
    raise ImportError_("Could not read this Kindle file (it may be DRM protected). "
                       "Installing Calibre adds support for more formats.\n" + "\n".join(errors))


def office_to_docx(src: Path, tmp: Path) -> Path:
    soffice = shutil.which("soffice") or next(
        (p for p in (r"C:\Program Files\LibreOffice\program\soffice.exe",
                     r"C:\Program Files (x86)\LibreOffice\program\soffice.exe")
         if Path(p).exists()), None)
    if soffice:
        subprocess.run([soffice, "--headless", "--convert-to", "docx", "--outdir",
                        str(tmp), str(src)], capture_output=True, timeout=300)
        out = tmp / (src.stem + ".docx")
        if out.exists():
            return out
    # Fall back to Microsoft Word automation on Windows
    try:
        import win32com.client  # type: ignore
        word = win32com.client.Dispatch("Word.Application")
        try:
            d = word.Documents.Open(str(src.resolve()), ReadOnly=True)
            out = tmp / (src.stem + ".docx")
            d.SaveAs2(str(out), FileFormat=16)
            d.Close(False)
            return out
        finally:
            word.Quit()
    except Exception:
        pass
    raise ImportError_(f"{src.suffix} files need LibreOffice or Microsoft Word installed "
                       "(or save the file as .docx first).")
