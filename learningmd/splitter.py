"""Split one large Markdown document into a folder tree:

    <Document>/
        _assets/                       images referenced by the files
        00 - Introduction.md           text before the first chapter
        01 - <Chapter>/
            00 - <Chapter>.md          chapter intro (if it has text)
            01 - <Section>.md
            02 - <Section>.md
        02 - <Chapter>/ ...

Image/link targets in the incoming markdown must be absolute paths; they are
rewritten relative to each written file.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .mdutils import (HEADING_RE, clean_heading_text, find_headings, relink,
                      sanitize_filename)


MAX_PATH = 250   # stay safely under Windows' 260-char limit
MIN_NAME = 12    # never shorten a name below this, even in very deep folders


@dataclass
class Section:
    title: str
    lines: list[str] = field(default_factory=list)


@dataclass
class Chapter:
    title: str
    intro: list[str] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)


def _choose_levels(headings: list[tuple[int, int, str]]) -> tuple[int, int | None]:
    counts = Counter(level for _, level, _ in headings)
    levels = sorted(counts)
    # The chapter level is the highest level that repeats (a lone H1 is
    # usually the book title, not a chapter).
    chapter = next((lv for lv in levels if counts[lv] >= 2), levels[0])
    deeper = [lv for lv in levels if lv > chapter]
    return chapter, (deeper[0] if deeper else None)


def normalise_headings(md: str) -> str:
    """Tidy heading lines (e.g. '# **Title**' -> '# Title')."""
    lines = md.split("\n")
    for idx, level, title in find_headings(lines):
        lines[idx] = "#" * level + " " + clean_heading_text(title)
    return "\n".join(lines)


def structure(md: str) -> tuple[list[str], list[Chapter]]:
    lines = md.split("\n")
    headings = find_headings(lines)
    if not headings:
        return lines, []
    ch_level, sec_level = _choose_levels(headings)
    marks = {i: (lv, t) for i, lv, t in headings}

    preamble: list[str] = []
    chapters: list[Chapter] = []
    cur_ch: Chapter | None = None
    cur_sec: Section | None = None
    for i, line in enumerate(lines):
        mark = marks.get(i)
        if mark and mark[0] <= ch_level:
            cur_ch, cur_sec = Chapter(mark[1], [line]), None
            chapters.append(cur_ch)
            continue
        if mark and cur_ch and sec_level and mark[0] == sec_level:
            cur_sec = Section(mark[1], [line])
            cur_ch.sections.append(cur_sec)
            continue
        if cur_sec:
            cur_sec.lines.append(line)
        elif cur_ch:
            cur_ch.intro.append(line)
        else:
            preamble.append(line)
    return preamble, chapters


def _has_text(lines: list[str]) -> bool:
    return any(l.strip() and not HEADING_RE.match(l) for l in lines)


def _write(path: Path, lines: list[str]) -> Path:
    text = "\n".join(lines).strip("\n") + "\n"
    # incoming targets are absolute; make them relative to this file
    text = relink(text, path.parent, path.parent)
    path.write_text(text, encoding="utf-8")
    return path


def write_tree(md: str, doc_dir: Path, doc_title: str = "") -> list[Path]:
    """Write the split document into doc_dir (which must exist)."""
    doc_dir = Path(doc_dir)
    md = normalise_headings(md)
    preamble, chapters = structure(md)
    written: list[Path] = []

    if not chapters:
        name = sanitize_filename(doc_title or doc_dir.name)
        return [_write(doc_dir / f"{name}.md", preamble)]

    width = max(2, len(str(len(chapters))))
    if _has_text(preamble):
        title = "Introduction"
        written.append(_write(doc_dir / f"{0:0{width}d} - {title}.md", preamble))

    # Windows paths are limited to 260 chars (MAX_PATH): budget the chapter
    # folder + file name so <doc_dir>\NN - <chapter>\NN - <section>.md fits.
    base = len(str(doc_dir.resolve())) + 1
    for n, ch in enumerate(chapters, 1):
        sections = list(ch.sections)
        sw = max(2, len(str(len(sections))))
        overhead = base + (width + 3) + 1 + (sw + 3) + 3      # prefixes, seps, ".md"
        avail = MAX_PATH - overhead
        ch_name = sanitize_filename(clean_heading_text(ch.title),
                                    max(MIN_NAME, min(80, avail // 2)))
        ch_dir = doc_dir / f"{n:0{width}d} - {ch_name}"
        ch_dir.mkdir(parents=True, exist_ok=True)
        name_max = max(MIN_NAME, min(80, avail - len(ch_name)))
        if _has_text(ch.intro) or not sections:
            intro_name = sanitize_filename(ch_name, name_max)
            written.append(_write(ch_dir / f"{0:0{sw}d} - {intro_name}.md", ch.intro))
        else:
            # keep the chapter heading visible at the top of the first section
            sections[0] = Section(sections[0].title, ch.intro + [""] + sections[0].lines)
        for k, sec in enumerate(sections, 1):
            sec_name = sanitize_filename(clean_heading_text(sec.title), name_max)
            written.append(_write(ch_dir / f"{k:0{sw}d} - {sec_name}.md", sec.lines))
    return written
