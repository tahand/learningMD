"""Markdown -> HTML rendering used for the reading view and HTML export."""
from __future__ import annotations

import base64
import html
import mimetypes
import re
from pathlib import Path

from markdown_it import MarkdownIt
from mdit_py_plugins.deflist import deflist_plugin
from mdit_py_plugins.footnote import footnote_plugin
from mdit_py_plugins.tasklists import tasklists_plugin

from .mdutils import rewrite_targets

_md = (MarkdownIt("commonmark", {"html": True, "linkify": False, "typographer": False})
       .enable(["table", "strikethrough"])
       .use(footnote_plugin).use(deflist_plugin).use(tasklists_plugin))

CSS = """
:root { --fg:#1f2328; --bg:#ffffff; --muted:#59636e; --border:#d1d9e0;
        --code-bg:#f6f8fa; --link:#0969da; --quote:#59636e; }
body.dark { --fg:#e6edf3; --bg:#0d1117; --muted:#9198a1; --border:#3d444d;
            --code-bg:#151b23; --link:#4493f8; --quote:#9198a1; }
html { background: var(--bg); }
body { color: var(--fg); background: var(--bg); margin: 0 auto; max-width: 860px;
       padding: 32px 40px 80px; line-height: 1.65; font-size: 16px;
       font-family: -apple-system, "Segoe UI", "Noto Sans", Helvetica, Arial, sans-serif; }
h1, h2, h3, h4, h5, h6 { line-height: 1.25; margin: 1.6em 0 .6em; font-weight: 600; }
h1 { font-size: 2em; border-bottom: 1px solid var(--border); padding-bottom: .3em; }
h2 { font-size: 1.5em; border-bottom: 1px solid var(--border); padding-bottom: .3em; }
h3 { font-size: 1.25em; } h4 { font-size: 1em; } h5 { font-size: .875em; }
h6 { font-size: .85em; color: var(--muted); }
body > :first-child { margin-top: 0; }
a { color: var(--link); text-decoration: none; } a:hover { text-decoration: underline; }
img { max-width: 100%; height: auto; }
code, pre { font-family: ui-monospace, "Cascadia Code", Consolas, monospace; font-size: .9em; }
code { background: var(--code-bg); padding: .15em .35em; border-radius: 5px; }
pre { background: var(--code-bg); padding: 14px 16px; border-radius: 6px; overflow: auto; line-height: 1.45; }
pre code { background: none; padding: 0; }
blockquote { margin: 0 0 1em; padding: 0 1em; color: var(--quote); border-left: .25em solid var(--border); }
table { border-collapse: collapse; margin: 1em 0; display: block; overflow: auto; }
th, td { border: 1px solid var(--border); padding: 6px 13px; }
th { background: var(--code-bg); font-weight: 600; }
hr { border: 0; border-top: 1px solid var(--border); margin: 2em 0; }
ul.contains-task-list { list-style: none; padding-left: 1.2em; }
.footnotes { font-size: .9em; color: var(--muted); }
nav.toc { border: 1px solid var(--border); border-radius: 6px; padding: 12px 20px; margin-bottom: 2em; }
nav.toc ul { margin: 0; padding-left: 1.2em; } nav.toc > ul { padding-left: 0; list-style: none; }
section.doc-part + section.doc-part { margin-top: 3em; }
@media print { body { max-width: none; padding: 0; } h1 { page-break-before: always; }
               body > section:first-of-type h1:first-child { page-break-before: avoid; }
               nav.toc { page-break-after: always; } }
"""


def md_to_fragment(md: str) -> str:
    return _md.render(md)


def md_to_inline(md: str) -> str:
    return _md.renderInline(md)


def page(body: str, title: str = "", dark: bool = False, extra_head: str = "") -> str:
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width, initial-scale=1'>"
            f"<title>{html.escape(title)}</title><style>{CSS}</style>{extra_head}</head>"
            f"<body class='{'dark' if dark else ''}'>{body}</body></html>")


def absolutize(md: str, base_dir: Path) -> str:
    """Make local targets absolute (posix) so a fragment can be moved."""
    def fn(p: str):
        path = Path(p)
        return (path if path.is_absolute() else (base_dir / path).resolve()).as_posix()
    return rewrite_targets(md, fn)


_IMG_SRC = re.compile(r"""(<img\b[^>]*?\bsrc\s*=\s*)(["'])(.*?)\2""", re.I)


def embed_images(html_text: str, base_dir: Path | None = None) -> str:
    """Inline local images as data: URIs so the HTML is self-contained."""
    from urllib.parse import unquote

    def sub(m: re.Match) -> str:
        src = m.group(3)
        if re.match(r"^(data:|https?:|//)", src, re.I):
            return m.group(0)
        p = Path(unquote(src.replace("file:///", "")))
        if not p.is_absolute() and base_dir:
            p = base_dir / p
        if not p.is_file():
            return m.group(0)
        mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        data = base64.b64encode(p.read_bytes()).decode("ascii")
        return f"{m.group(1)}{m.group(2)}data:{mime};base64,{data}{m.group(2)}"

    return _IMG_SRC.sub(sub, html_text)


_HEAD = re.compile(r"<h([1-6])([^>]*)>(.*?)</h\1>", re.S | re.I)


def add_heading_ids(html_text: str, prefix: str = "h") -> tuple[str, list[tuple[int, str, str]]]:
    """Give each heading a unique id; returns (html, [(level, id, text)])."""
    heads: list[tuple[int, str, str]] = []
    counter = [0]

    def sub(m: re.Match) -> str:
        counter[0] += 1
        hid = f"{prefix}{counter[0]}"
        text = re.sub(r"<[^>]+>", "", m.group(3)).strip()
        heads.append((int(m.group(1)), hid, text))
        attrs = re.sub(r"\s+id\s*=\s*(['\"]).*?\1", "", m.group(2))
        return f"<h{m.group(1)} id='{hid}'{attrs}>{m.group(3)}</h{m.group(1)}>"

    return _HEAD.sub(sub, html_text), heads


def toc_html(heads: list[tuple[int, str, str]], max_level: int = 3) -> str:
    heads = [h for h in heads if h[0] <= max_level]
    if not heads:
        return ""
    base = min(h[0] for h in heads)
    out, depth = ["<nav class='toc'><strong>Contents</strong><ul>"], 0
    for level, hid, text in heads:
        level -= base
        while depth < level:
            out.append("<ul>"); depth += 1
        while depth > level:
            out.append("</ul>"); depth -= 1
        out.append(f"<li><a href='#{hid}'>{text}</a></li>")
    out.append("</ul>" * depth + "</ul></nav>")
    return "".join(out)
