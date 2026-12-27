"""File-system operations that keep Markdown image/links valid."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from .mdutils import (ASSETS_DIR, is_markdown, relink, sanitize_filename,
                      unique_path)


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def assets_dir_for(note: Path, library: Path) -> Path:
    """Folder for images added to note: the _assets folder of the document it
    belongs to, or a new one beside the note. The library root's own _assets is
    only used by notes directly in the root, so folders stay self-contained."""
    folder, library = Path(note).parent, Path(library)
    d = folder
    while _is_within(d, library) and d.resolve() != library.resolve():
        if (d / ASSETS_DIR).is_dir():
            return d / ASSETS_DIR
        d = d.parent
    return folder / ASSETS_DIR


def create_file(folder: Path, name: str, content: str | None = None) -> Path:
    name = sanitize_filename(name.removesuffix(".md")) + ".md"
    path = unique_path(Path(folder) / name)
    if content is None:
        content = f"# {Path(name).stem}\n\n"
    path.write_text(content, encoding="utf-8")
    return path


def create_folder(parent: Path, name: str) -> Path:
    path = unique_path(Path(parent) / sanitize_filename(name))
    path.mkdir(parents=True)
    return path


def delete(path: Path) -> None:
    """Send to the recycle bin when possible, otherwise delete."""
    path = Path(path)
    try:
        from send2trash import send2trash
        send2trash(str(path))
    except Exception:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()


def rename(path: Path, new_name: str) -> Path:
    path = Path(path)
    if path.is_file() and is_markdown(path) and not is_markdown(new_name):
        new_name += path.suffix
    new = path.with_name(sanitize_filename(new_name, max_len=150))
    if str(new) == str(path):
        return path
    if new.exists() and new.resolve() != path.resolve():
        raise FileExistsError(f"'{new.name}' already exists.")
    return move(path, new.parent, new.name)


def move(src: Path, dest_dir: Path, new_name: str | None = None) -> Path:
    """Move a file or folder into dest_dir, rewriting relative links in every
    moved Markdown file so images and links keep working."""
    src, dest_dir = Path(src).resolve(), Path(dest_dir).resolve()
    if src.is_dir() and _is_within(dest_dir, src):
        raise ValueError("A folder can't be moved inside itself.")
    target = dest_dir / (new_name or src.name)
    if str(target) == str(src):
        return src
    if target.exists() and target.resolve() != src:  # (case-only rename is OK)
        target = unique_path(target)

    def path_map(p: Path) -> Path:
        p = Path(os.path.normpath(p))
        if p == src or _is_within(p, src):
            return target / p.relative_to(src) if p != src else target
        return p

    if src.is_file():
        if is_markdown(src):
            text = src.read_text(encoding="utf-8", errors="replace")
            new_text = relink(text, src.parent, target.parent)
            shutil.move(str(src), str(target))
            if new_text != text:
                target.write_text(new_text, encoding="utf-8")
        else:
            shutil.move(str(src), str(target))
        return target

    old_root = src
    shutil.move(str(src), str(target))
    for md in target.rglob("*"):
        if md.is_file() and is_markdown(md):
            old_dir = old_root / md.parent.relative_to(target)
            text = md.read_text(encoding="utf-8", errors="replace")
            new_text = relink(text, old_dir, md.parent, path_map)
            if new_text != text:
                md.write_text(new_text, encoding="utf-8")
    return target


def copy_in(src: Path, dest_dir: Path) -> Path:
    """Copy an external file/folder into the library (links adjusted)."""
    src, dest_dir = Path(src), Path(dest_dir)
    target = unique_path(dest_dir / src.name)
    if src.is_dir():
        shutil.copytree(src, target)
        for md in target.rglob("*"):
            if md.is_file() and is_markdown(md):
                old_dir = src / md.parent.relative_to(target)
                text = md.read_text(encoding="utf-8", errors="replace")

                def pm(p: Path, s=src.resolve()):
                    return target / p.relative_to(s) if _is_within(p, s) else p
                md.write_text(relink(text, old_dir, md.parent, pm), encoding="utf-8")
    else:
        shutil.copy2(src, target)
        if is_markdown(target):
            text = target.read_text(encoding="utf-8", errors="replace")
            target.write_text(relink(text, src.parent, target.parent), encoding="utf-8")
    return target
