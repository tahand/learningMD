"""Sentence view: split Markdown into sentences that can each be removed from
the file or copied to the folder's master notes file.

Every unit remembers its place in the source text, so removing one touches
nothing else. Headings, tables, code blocks etc. are kept whole."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from pathlib import Path

from markdown_it import MarkdownIt
from mdit_py_plugins.deflist import deflist_plugin
from mdit_py_plugins.footnote import footnote_plugin

from .mdutils import MD_LINK_RE
from .render import md_to_fragment, md_to_inline

MASTER_NAME = "Master Notes.md"
SCHEME = "learningmd"          # links used by the buttons in the sentence view

_parser = (MarkdownIt("commonmark", {"html": True}).enable(["table", "strikethrough"])
           .use(footnote_plugin).use(deflist_plugin))


@dataclass
class Unit:
    start: int          # the text to delete is source[start:end]
    end: int
    md: str             # stand-alone Markdown for this sentence / block
    sentence: bool      # False for blocks that are kept whole
    first: bool = True  # first sentence of its paragraph
    depth: int = 0      # list nesting
    spacer: str = ""    # put in place of the deleted text


# ----------------------------------------------------------- sentence splitting

_MASK = "\ue000"
_OPAQUE = [re.compile(r"(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)", re.S), MD_LINK_RE,
           re.compile(r"<[^<>\s][^<>]*>")]
_EMPHASIS = re.compile(r"(?<![\\*])(\*{1,3})(?=[^\s*]).+?(?<=[^\s*\\])\1(?!\*)"
                       r"|(?<![\\\w])(_{1,3})(?=[^\s_]).+?(?<=[^\s_\\])\2(?!\w)"
                       r"|~~(?=\S).+?(?<=\S)~~", re.S)
_END = re.compile(r"""(?:[.!?…]+["'”’»)\]*_~]*(?:\[\^[^\]\s]+\])*(\s+)|[。！？]+[”’」』）]*(\s*))(?=\S)""")
_ABBREV = {"mr", "mrs", "ms", "dr", "prof", "st", "vs", "e.g", "i.e", "cf", "fig",
           "figs", "eq", "ch", "sec", "vol", "pp", "p", "ed", "eds", "approx", "al"}


def split_sentences(text: str) -> list[tuple[int, int]]:
    """(start, end) of each sentence. Never splits inside code, links or
    emphasis, so each sentence is valid Markdown by itself."""
    masked = text
    for rx in _OPAQUE:
        masked = rx.sub(lambda m: _MASK * len(m.group(0)), masked)
    spans = [m.span() for m in _EMPHASIS.finditer(masked)]
    out, start = [], 0
    for m in _END.finditer(masked):
        gap = m.start(1) if m.group(1) is not None else m.start(2)
        nxt = m.end()
        if any(a < gap < b for a, b in spans):
            continue
        if m.group(1) is not None:
            following = masked[nxt:].lstrip("\"'“‘«([*_~")[:1]
            if following.islower():
                continue
            words = masked[start:m.start()].split()
            word = words[-1].lstrip("\"'“‘([*_") if words else ""
            if masked[m.start()] == "." and (
                    word.lower() in _ABBREV
                    or re.fullmatch(r"[A-Z](\.[A-Z])*", word)        # J. Smith
                    or (word.lower() in ("no", "nos") and following.isdigit())
                    or (len(words) == 1 and word.isdigit())):        # "1. Text"
                continue
        out.append((start, gap))
        start = nxt
    if text[start:].strip():
        out.append((start, len(text)))
    return out


# --------------------------------------------------------------- document -> units

def split_units(source: str) -> list[Unit]:
    lines = source.split("\n")
    offs = [0]
    for line in lines:
        offs.append(offs[-1] + len(line) + 1)

    def whole(a: int, b: int, nested: bool) -> tuple[int, int, str]:
        """Range (and replacement) that deletes lines a..b-1 cleanly."""
        while b > a + 1 and not lines[b - 1].strip():
            b -= 1
        before = a == 0 or not lines[a - 1].strip()
        after = b >= len(lines) or not lines[b].strip()
        if before and after and b < len(lines):
            b += 1                           # don't leave two blank lines
        # keep the neighbours from running together into one paragraph
        spacer = "\n" if not (before or after or nested) else ""
        return offs[a], min(offs[b], len(source)), spacer

    units: list[Unit] = []
    items: list[list[int]] = []              # line ranges of the open list items
    in_table = False
    prev = None
    for tok in _parser.parse(source):
        t = tok.type
        if t == "list_item_open":
            items.append(list(tok.map))
        elif t == "list_item_close":
            items.pop()
        elif t == "table_close":
            in_table = False
        depth, nested = len(items), tok.level > 0
        md = None
        if in_table or not tok.map:
            pass
        elif t == "table_open":
            in_table = True
            md = "\n".join(l.lstrip(" \t>") for l in lines[tok.map[0]:tok.map[1]]).strip()
        elif t == "fence":
            md = f"{tok.markup}{tok.info}\n{tok.content}{tok.markup}"
        elif t == "code_block":
            md = "\n".join("    " + l for l in tok.content.rstrip("\n").split("\n"))
        elif t == "html_block":
            md = tok.content.strip()
        elif t == "hr":
            md = "---"
        elif t == "inline" and prev is not None and prev.type == "heading_open":
            md = f"{'#' * int(prev.tag[1])} {' '.join(tok.content.split())}"
            nested = prev.level > 0
        elif t == "inline" and tok.content.strip():
            units += _paragraph(tok, lines, offs, items, whole)
        if md:
            units.append(Unit(*whole(*tok.map, nested)[:2], md, False, True, depth,
                              whole(*tok.map, nested)[2]))
        prev = tok
    units.sort(key=lambda u: u.start)        # footnotes are parsed last
    return units


def _paragraph(tok, lines, offs, items, whole) -> list[Unit]:
    a, b = tok.map
    text = tok.content
    # where each line of the paragraph's text starts in the source (it may have
    # a list marker or '>' before it)
    marks, pos = [], 0
    for i, part in enumerate(text.split("\n")):
        body = part.strip()
        col = lines[a + i].rfind(body) if a + i < len(lines) else -1
        if col < 0:
            marks = None
            break
        marks.append((pos, pos + len(part) - len(part.lstrip()), offs[a + i] + col))
        pos += len(part) + 1

    def src(i: int) -> int:
        _, lead, at = next(m for m in reversed(marks) if m[0] <= i)
        return at + i - lead

    skip = 0
    if items:
        task = re.match(r"\[[ xX]\]\s+", text)
        skip = task.end() if task else 0
    spans = [(s + skip, e + skip) for s, e in split_sentences(text[skip:])]
    if marks is None or not spans:
        spans = [(0, len(text))]
    depth = len(items)
    if len(spans) == 1:
        start, end, spacer = whole(a, b, tok.level > 1)
        if marks and items and items[-1][0] == a \
                and any(l.strip() for l in lines[b:items[-1][1]]):
            # the list item has more below: keep its marker
            start, end, spacer = src(spans[0][0]), src(spans[0][1]), ""
        return [Unit(start, end, text[slice(*spans[0])].strip(), True, True, depth, spacer)]
    out = []
    for i, (s, e) in enumerate(spans):
        if i + 1 < len(spans):
            rng = src(s), src(spans[i + 1][0])
        else:
            rng = src(spans[i - 1][1]), src(e)
        out.append(Unit(*rng, text[s:e].strip(), True, i == 0, depth))
    return out


def remove_unit(source: str, unit: Unit) -> str:
    return source[:unit.start] + unit.spacer + source[unit.end:]


# ----------------------------------------------------------------- master notes

def master_path(note: Path) -> Path:
    return Path(note).parent / MASTER_NAME


def is_master(note: Path) -> bool:
    return Path(note).name.lower() == MASTER_NAME.lower()


def read_master(note: Path) -> str:
    path = master_path(note)
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


def in_master(master_text: str, md: str) -> bool:
    return f"\n\n{md}\n\n" in f"\n\n{master_text.strip()}\n\n"


def add_to_master(note: Path, md: str) -> bool:
    """Append md to the master notes file beside note, creating the file if
    needed. Returns False if it is already there. Links need no rewriting
    because both files are in the same folder."""
    path = master_path(note)
    text = read_master(note)
    if in_master(text, md):
        return False
    if not text.strip():
        lead = "# Master Notes\n\n"
    else:
        lead = "\n" * max(0, 2 - (len(text) - len(text.rstrip("\n"))))
    with path.open("a", encoding="utf-8") as f:
        f.write(f"{lead}{md}\n")
    return True


# ------------------------------------------------------------------------- HTML

CSS = """<style>
.unit { display: flex; gap: 10px; align-items: flex-start; padding: 5px 6px;
        border-radius: 6px; border-bottom: 1px solid var(--border); }
.unit.first { margin-top: 14px; }
.unit:hover { background: var(--code-bg); }
.unit .body { flex: 1; min-width: 0; }
.unit .body > * { margin-top: 0; margin-bottom: 0; }
.unit a.btn { flex: none; width: 26px; height: 26px; line-height: 24px; box-sizing: border-box;
              text-align: center; border: 1px solid var(--border); border-radius: 50%;
              color: var(--muted); background: var(--bg); font-size: 16px; user-select: none; }
.unit a.btn:hover { text-decoration: none; color: #fff; background: #2da44e; }
.unit a.rm:hover { background: #cf222e; }
.unit a.done { color: #2da44e; }
</style>"""


def units_html(units: list[Unit], token: str, master_text: str, can_add: bool) -> str:
    """token ties the buttons to this rendering, so late clicks are ignored."""
    out = []
    for i, u in enumerate(units):
        body = f"<div>{md_to_inline(u.md)}</div>" if u.sentence else md_to_fragment(u.md)
        btn = f"<a class='btn rm' title='Remove from this file' href='{SCHEME}:remove/{token}/{i}'>×</a>"
        if can_add:
            done = in_master(master_text, u.md)
            tip = html.escape("Already in Master Notes" if done else "Add to Master Notes")
            btn += (f"<a class='btn{' done' if done else ''}' title='{tip}' "
                    f"href='{SCHEME}:add/{token}/{i}'>{'✓' if done else '+'}</a>")
        cls = "unit first" if u.first else "unit"
        out.append(f"<div class='{cls}' style='margin-left:{u.depth * 24}px'>{btn}"
                   f"<div class='body'>{body}</div></div>")
    return "\n".join(out) or "<p><em>Nothing to show.</em></p>"
