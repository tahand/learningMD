"""Export Markdown files / folders to HTML or Word (.docx)."""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Callable

from .mdutils import (ASSETS_DIR, display_name, is_markdown, natural_key,
                      rewrite_targets)
from .render import (absolutize, add_heading_ids, embed_images, md_to_fragment,
                     page, toc_html)

Progress = Callable[[str], None]


def collect_md_files(folder: Path) -> list[Path]:
    """All markdown files under folder in reading (natural) order."""
    out: list[Path] = []
    entries = sorted(Path(folder).iterdir(), key=lambda p: natural_key(p.name))
    for p in entries:
        if p.is_dir() and p.name != ASSETS_DIR and not p.name.startswith("."):
            out.extend(collect_md_files(p))
        elif p.is_file() and is_markdown(p):
            out.append(p)
    return out


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


def _combined_fragment(files: list[Path]) -> str:
    """Render each file (with absolute image paths) and join as sections."""
    parts = []
    for f in files:
        md = absolutize(_read(f), f.parent)
        parts.append(f"<section class='doc-part'>{md_to_fragment(md)}</section>")
    return "\n".join(parts)


# ------------------------------------------------------------------------ HTML

def export_html(sources: list[Path] | Path, out_file: Path, title: str = "",
                with_toc: bool | None = None, progress: Progress = lambda s: None) -> Path:
    """Export one md file, or a folder (combined), to a single self-contained
    HTML file with embedded images."""
    files = _resolve_sources(sources)
    progress(f"Rendering {len(files)} file(s)…")
    body, heads = add_heading_ids(_combined_fragment(files))
    if with_toc is None:
        with_toc = len(files) > 1
    if with_toc:
        body = toc_html(heads) + body
    progress("Embedding images…")
    html_text = embed_images(page(body, title or _title_for(sources)))
    out_file = Path(out_file)
    out_file.write_text(html_text, encoding="utf-8")
    return out_file


def export_html_tree(folder: Path, out_dir: Path, progress: Progress = lambda s: None) -> Path:
    """Mirror a folder as separate HTML files (one per md file), keeping the
    folder structure; links between .md files are rewritten to .html."""
    folder, out_dir = Path(folder), Path(out_dir) / Path(folder).name
    files = collect_md_files(folder)
    for i, f in enumerate(files, 1):
        progress(f"Exporting {i}/{len(files)}: {f.name}")
        rel = f.relative_to(folder)
        target = (out_dir / rel).with_suffix(".html")
        target.parent.mkdir(parents=True, exist_ok=True)

        def fn(p: str, base=f.parent):
            if is_markdown(p):
                return str(Path(p).with_suffix(".html").as_posix())
            return (base / p).resolve().as_posix() if not Path(p).is_absolute() else None

        md = rewrite_targets(_read(f), fn)
        html_text = embed_images(page(md_to_fragment(md), display_name(f.name)))
        target.write_text(html_text, encoding="utf-8")
    # simple index page
    links = "".join(
        f"<li><a href='{(f.relative_to(folder)).with_suffix('.html').as_posix()}'>"
        f"{' / '.join(display_name(x) for x in f.relative_to(folder).parts)}</a></li>"
        for f in files)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.html").write_text(
        page(f"<h1>{display_name(folder.name)}</h1><ul>{links}</ul>", folder.name), encoding="utf-8")
    return out_dir


# ------------------------------------------------------------------------ DOCX

def export_docx(sources: list[Path] | Path, out_file: Path, title: str = "",
                with_toc: bool = False, progress: Progress = lambda s: None) -> Path:
    """Export to Word via pandoc (markdown -> HTML -> docx keeps tables,
    images, footnotes and raw HTML content)."""
    import pypandoc

    files = _resolve_sources(sources)
    progress(f"Rendering {len(files)} file(s)…")
    fragment = _combined_fragment(files)
    out_file = Path(out_file).resolve()
    with tempfile.TemporaryDirectory(prefix="learningmd_export_") as tmp:
        # pandoc can be picky about absolute Windows paths: copy images next
        # to the HTML and reference them relatively.
        img_dir = Path(tmp) / "img"
        img_dir.mkdir()
        fragment = _localize_images(fragment, img_dir)
        html_file = Path(tmp) / "doc.html"
        html_file.write_text(page(fragment, title or _title_for(sources)), encoding="utf-8")
        progress("Building Word document…")
        args = ["--resource-path=" + tmp]
        if with_toc:
            args.append("--toc")
        pypandoc.convert_file(str(html_file), "docx", format="html",
                              outputfile=str(out_file), extra_args=args, cworkdir=tmp)
    return out_file


def _localize_images(fragment: str, img_dir: Path) -> str:
    import re
    from urllib.parse import unquote
    seen: dict[str, str] = {}

    def sub(m: re.Match) -> str:
        src = m.group(3)
        if re.match(r"^(data:|https?:|//)", src, re.I):
            return m.group(0)
        p = Path(unquote(src))
        if not p.is_file():
            return m.group(0)
        if src not in seen:
            name = f"i{len(seen) + 1:04d}{p.suffix.lower()}"
            shutil.copy2(p, img_dir / name)
            seen[src] = f"img/{name}"
        return f"{m.group(1)}{m.group(2)}{seen[src]}{m.group(2)}"

    return re.sub(r"""(<img\b[^>]*?\bsrc\s*=\s*)(["'])(.*?)\2""", sub, fragment, flags=re.I)


# ---------------------------------------------------------------------- helpers

def _resolve_sources(sources: list[Path] | Path) -> list[Path]:
    if isinstance(sources, (str, os.PathLike)):
        sources = [Path(sources)]
    files: list[Path] = []
    for s in map(Path, sources):
        files.extend(collect_md_files(s) if s.is_dir() else [s])
    if not files:
        raise ValueError("There are no Markdown files to export.")
    return files


def _title_for(sources) -> str:
    if isinstance(sources, (str, os.PathLike)):
        return display_name(Path(sources).name)
    return display_name(Path(sources[0]).name) if sources else "Export"
