"""Shared helpers: natural sorting, safe file names, heading parsing and
relative-link rewriting for Markdown files."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Callable, Iterator
from urllib.parse import quote, unquote

ASSETS_DIR = "_assets"
MD_EXTS = {".md", ".markdown"}

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
             *(f"LPT{i}" for i in range(1, 10))}
HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.*?)[ \t]*#*[ \t]*$")
FENCE_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})")
NUM_PREFIX_RE = re.compile(r"^\d+\s*[-_.]\s*")

# Markdown image/link targets:  ![alt](target "title")  /  [text](target)
MD_LINK_RE = re.compile(r"(!?\[(?:[^\[\]]|\[[^\]]*\])*\]\()\s*(<[^>]+>|(?:[^()\s]|\([^()\s]*\))+)((?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\))")
# HTML <img src="..."> / <a href="...">
HTML_ATTR_RE = re.compile(r"""(<(?:img|a|source)\b[^>]*?\b(?:src|href)\s*=\s*)(["'])(.*?)\2""", re.I)


def natural_key(name: str):
    return [(0, int(t), "") if t.isdigit() else (1, 0, t.lower())
            for t in re.split(r"(\d+)", name) if t]


def is_markdown(path: str | Path) -> bool:
    return Path(path).suffix.lower() in MD_EXTS


def sanitize_filename(name: str, max_len: int = 80) -> str:
    """Turn arbitrary heading text into a safe Windows/Unix file name."""
    name = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", name)          # images
    name = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", name)       # links -> text
    name = re.sub(r"<[^>]+>", "", name)                        # html tags
    name = re.sub(r"[*_`~]+", "", name)                        # emphasis markers
    name = name.replace("\\", "")
    name = _INVALID_CHARS.sub(" ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if len(name) > max_len:
        name = name[:max_len].rsplit(" ", 1)[0].strip(" .") or name[:max_len]
    if not name or name.upper() in _RESERVED:
        name = (name + "_") if name else "Untitled"
    return name


def clean_heading_text(text: str) -> str:
    """Remove wrapping emphasis like '**Title**' that PDF extraction adds."""
    text = text.strip()
    prev = None
    while prev != text:
        prev = text
        m = re.fullmatch(r"(\*\*|__|\*|_)(.+?)\1", text)
        if m:
            text = m.group(2).strip()
    text = re.sub(r"\*\*\s*\*\*", " ", text)  # '**A** **B**' -> '**A B**'
    return re.sub(r"\s+", " ", text).strip()


def display_name(name: str) -> str:
    """'03 - Some Chapter.md' -> 'Some Chapter'."""
    stem = Path(name).stem if is_markdown(name) else name
    return NUM_PREFIX_RE.sub("", stem) or stem


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = (path.stem, path.suffix) if path.is_file() or path.suffix else (path.name, "")
    i = 2
    while True:
        cand = path.with_name(f"{stem} ({i}){suffix}")
        if not cand.exists():
            return cand
        i += 1


def iter_lines_outside_code(lines: list[str]) -> Iterator[tuple[int, str]]:
    """Yield (index, line) for lines that are not inside fenced code blocks."""
    fence = None
    for i, line in enumerate(lines):
        m = FENCE_RE.match(line)
        if fence:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
            continue
        if m:
            fence = m.group(1)
            continue
        yield i, line


def find_headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """Return [(line_index, level, title)] for ATX headings outside code."""
    out = []
    for i, line in iter_lines_outside_code(lines):
        m = HEADING_RE.match(line)
        if m and m.group(2).strip():
            out.append((i, len(m.group(1)), m.group(2).strip()))
    return out


# --------------------------------------------------------------------------- links

def _is_external(target: str) -> bool:
    t = target.strip()
    if not t or t.startswith(("#", "//")):
        return True
    if re.match(r"^[a-zA-Z]:[\\/]", t):          # Windows drive path
        return False
    return re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", t) is not None


def encode_target(path: str) -> str:
    return quote(path.replace("\\", "/"), safe="/:._-~!$&'*+,;=@")


def decode_target(target: str) -> str:
    t = target.strip()
    if t.startswith("<") and t.endswith(">"):
        t = t[1:-1]
    return unquote(t)


def rewrite_targets(md: str, fn: Callable[[str], str | None]) -> str:
    """Apply fn(decoded_target) to every local link/image target in md.
    fn returns a new (unencoded) target, or None to keep the original."""

    def handle(raw: str) -> str | None:
        raw = raw.strip()
        if raw.startswith("<") and raw.endswith(">"):
            raw = raw[1:-1]
        if _is_external(raw):
            return None
        m = re.match(r"^([^#?]*)(.*)$", raw, re.S)
        path, frag = unquote(m.group(1)), m.group(2)
        if not path:
            return None
        new = fn(path)
        return None if new is None else encode_target(new) + frag

    def md_sub(m: re.Match) -> str:
        new = handle(m.group(2))
        return m.group(0) if new is None else m.group(1) + new + m.group(3)

    def html_sub(m: re.Match) -> str:
        new = handle(m.group(3))
        return m.group(0) if new is None else f"{m.group(1)}{m.group(2)}{new}{m.group(2)}"

    # don't touch fenced code
    lines = md.split("\n")
    code = set(range(len(lines))) - {i for i, _ in iter_lines_outside_code(lines)}
    for i, line in enumerate(lines):
        if i in code or ("](" not in line and "src" not in line.lower() and "href" not in line.lower()):
            continue
        line = MD_LINK_RE.sub(md_sub, line)
        lines[i] = HTML_ATTR_RE.sub(html_sub, line)
    return "\n".join(lines)


def relpath_posix(target: Path, start: Path) -> str:
    try:
        return Path(os.path.relpath(target, start)).as_posix()
    except ValueError:  # different drives on Windows
        return target.as_posix()


def relink(md: str, old_dir: Path, new_dir: Path,
           path_map: Callable[[Path], Path] | None = None) -> str:
    """Rewrite relative targets so they stay valid when a file moves from
    old_dir to new_dir. path_map maps an old absolute target to its new
    location (used when the target itself moved along with a folder)."""
    old_dir, new_dir = Path(old_dir), Path(new_dir)

    def fn(path: str):
        p = Path(path)
        abs_old = p if p.is_absolute() else (old_dir / p)
        abs_old = Path(os.path.normpath(abs_old))
        abs_new = path_map(abs_old) if path_map else abs_old
        return relpath_posix(abs_new, new_dir)

    return rewrite_targets(md, fn)
