"""Qt widgets: library tree, Markdown editor, preview and background tasks."""
from __future__ import annotations

import os
import re
import tempfile
import traceback
from pathlib import Path
from typing import Callable

from PySide6.QtCore import (QDir, QModelIndex, QSortFilterProxyModel, Qt,
                            QThread, QTimer, QUrl, Signal)
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QImage,
                           QSyntaxHighlighter, QTextCharFormat)
from PySide6.QtWidgets import (QAbstractItemView, QFileSystemModel,
                               QPlainTextEdit, QSplitter, QTextBrowser,
                               QTreeView, QVBoxLayout, QWidget)

from .mdutils import ASSETS_DIR, is_markdown, natural_key
from .render import md_to_fragment, page
from .sentences import SCHEME

try:
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView
    HAS_WEBENGINE = True
except Exception:  # pragma: no cover - fallback when WebEngine is missing
    HAS_WEBENGINE = False


# ------------------------------------------------------------------ background

class Task(QThread):
    """Run fn(*args, progress=callback) in a worker thread."""
    progressed = Signal(str)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, *args, parent=None):
        super().__init__(parent)
        self.fn, self.args = fn, args

    def run(self):
        try:
            self.succeeded.emit(self.fn(*self.args, progress=self.progressed.emit))
        except Exception as e:
            detail = traceback.format_exc(limit=4)
            self.failed.emit(f"{e}\n\n{detail}")


# ------------------------------------------------------------------------ tree

class LibraryProxy(QSortFilterProxyModel):
    """Shows folders + markdown files, hides _assets, natural sort order."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.show_all_files = False
        self.setDynamicSortFilter(True)

    def filterAcceptsRow(self, row: int, parent: QModelIndex) -> bool:
        src: QFileSystemModel = self.sourceModel()
        idx = src.index(row, 0, parent)
        name = src.fileName(idx)
        if src.isDir(idx):
            return name != ASSETS_DIR and not name.startswith(".")
        return self.show_all_files or is_markdown(name)

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        src: QFileSystemModel = self.sourceModel()
        return natural_key(src.fileName(left)) < natural_key(src.fileName(right))


class LibraryTree(QTreeView):
    fileActivated = Signal(Path)
    pathsDropped = Signal(list, Path, bool)  # [Path], destination folder, internal?

    def __init__(self, parent=None):
        super().__init__(parent)
        self.fs = QFileSystemModel(self)
        self.fs.setReadOnly(True)               # all changes go through fileops
        self.fs.setFilter(QDir.AllDirs | QDir.Files | QDir.NoDotAndDotDot)
        self.proxy = LibraryProxy(self)
        self.proxy.setSourceModel(self.fs)
        self.setModel(self.proxy)
        for col in (1, 2, 3):
            self.hideColumn(col)
        self.setHeaderHidden(True)
        self.setSortingEnabled(True)
        self.sortByColumn(0, Qt.AscendingOrder)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.setAnimated(True)
        self.setUniformRowHeights(True)
        self.activated.connect(self._on_activated)
        self.root: Path | None = None

    def set_root(self, root: Path):
        self.root = Path(root)
        self.fs.setRootPath(str(self.root))
        self.setRootIndex(self.proxy.mapFromSource(self.fs.index(str(self.root))))

    # -- helpers
    def path_of(self, index: QModelIndex) -> Path | None:
        if not index.isValid():
            return None
        return Path(self.fs.filePath(self.proxy.mapToSource(index)))

    def selected_paths(self) -> list[Path]:
        paths = [self.path_of(i) for i in self.selectionModel().selectedRows(0)]
        return [p for p in paths if p]

    def select_path(self, path: Path, retries: int = 5):
        idx = self.proxy.mapFromSource(self.fs.index(str(path)))
        if idx.isValid():
            self.setCurrentIndex(idx)
            self.scrollTo(idx)
        elif retries:  # file system model populates asynchronously
            QTimer.singleShot(150, lambda: self.select_path(path, retries - 1))

    def _on_activated(self, index: QModelIndex):
        p = self.path_of(index)
        if p and p.is_file():
            self.fileActivated.emit(p)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.LeftButton and not event.modifiers():
            p = self.path_of(self.indexAt(event.position().toPoint()))
            if p and p.is_file():          # single-click opens files
                self.fileActivated.emit(p)

    # -- drag & drop
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        super().dragMoveEvent(event)          # autoscroll + indicator
        if event.mimeData().hasUrls():
            event.setDropAction(Qt.MoveAction if event.source() is self else Qt.CopyAction)
            event.accept()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        paths = [Path(u.toLocalFile()) for u in urls if u.isLocalFile()]
        if not paths:
            return
        target = self.path_of(self.indexAt(event.position().toPoint()))
        if target is None:
            dest = self.root
        else:
            dest = target if target.is_dir() else target.parent
        internal = event.source() is self
        # Report CopyAction so Qt never tries to remove rows from the model
        # itself; the move is done by the main window via fileops.
        event.setDropAction(Qt.CopyAction)
        event.accept()
        self.pathsDropped.emit(paths, dest, internal)


# -------------------------------------------------------------------- editor

class MarkdownHighlighter(QSyntaxHighlighter):
    def __init__(self, doc):
        super().__init__(doc)

        def fmt(color, bold=False, italic=False, mono=False):
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            if bold:
                f.setFontWeight(QFont.Bold)
            if italic:
                f.setFontItalic(True)
            return f

        self.rules = [
            (re.compile(r"^#{1,6}\s.*$"), fmt("#3b82f6", bold=True)),
            (re.compile(r"\*\*[^*]+\*\*|__[^_]+__"), fmt("#d97706", bold=True)),
            (re.compile(r"(?<!\*)\*[^*\s][^*]*\*(?!\*)|(?<!\w)_[^_\s][^_]*_(?!\w)"), fmt("#a855f7", italic=True)),
            (re.compile(r"`[^`]+`"), fmt("#16a34a")),
            (re.compile(r"!?\[[^\]]*\]\((?:[^()]|\([^)]*\))*\)"), fmt("#0891b2")),
            (re.compile(r"^\s*([-*+]|\d+\.)\s"), fmt("#ef4444", bold=True)),
            (re.compile(r"^\s*>.*$"), fmt("#78716c", italic=True)),
            (re.compile(r"^\s*\|.*\|\s*$"), fmt("#0d9488")),
        ]
        self.code_fmt = fmt("#16a34a")
        self.fence = re.compile(r"^\s{0,3}(```|~~~)")

    def highlightBlock(self, text: str):
        in_code = self.previousBlockState() == 1
        if self.fence.match(text):
            self.setFormat(0, len(text), self.code_fmt)
            self.setCurrentBlockState(0 if in_code else 1)
            return
        if in_code:
            self.setFormat(0, len(text), self.code_fmt)
            self.setCurrentBlockState(1)
            return
        self.setCurrentBlockState(0)
        for rx, f in self.rules:
            for m in rx.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), f)


IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg"}


def _images_in(mime) -> list:
    """Images in clipboard/drag data: image files as Paths, or one QImage."""
    if mime.hasUrls():
        paths = [Path(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()]
        if paths and len(paths) == len(mime.urls()) and all(
                p.suffix.lower() in IMAGE_EXTS and p.is_file() for p in paths):
            return paths
    # Office apps add a picture of copied text; prefer the text then.
    if mime.hasImage() and not mime.text().strip():
        img = QImage(mime.imageData())
        if not img.isNull():
            return [img]
    # A picture copied in a browser comes with its address as the only text.
    if mime.hasImage() and mime.hasUrls():
        img = QImage(mime.imageData())
        if not img.isNull():
            return [img]
    return []


class Editor(QPlainTextEdit):
    # Set by the main window: stores a QImage or image file, returns its Markdown.
    save_image: Callable[[object], str | None] | None = None

    def __init__(self, parent=None):
        super().__init__(parent)
        font = QFont("Cascadia Mono")
        font.setStyleHint(QFont.Monospace)
        if not font.exactMatch():
            font = QFont("Consolas")
        font.setPointSize(11)
        self.setFont(font)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
        self.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.highlighter = MarkdownHighlighter(self.document())

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Tab and not event.modifiers():
            self.insertPlainText("    ")
            return
        super().keyPressEvent(event)

    def canInsertFromMimeData(self, source) -> bool:
        return source.hasImage() or source.hasUrls() or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source):
        images = _images_in(source) if self.save_image else []
        if not images:
            super().insertFromMimeData(source)
            return
        links = [md for md in map(self.save_image, images) if md]
        if links:
            self.textCursor().insertText("\n\n".join(links))
            self.ensureCursorVisible()


# -------------------------------------------------------------------- preview

if HAS_WEBENGINE:
    class _Page(QWebEnginePage):
        linkClicked = Signal(QUrl)

        def acceptNavigationRequest(self, url, nav_type, is_main_frame):
            if nav_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
                self.linkClicked.emit(url)
                return False
            return True


class Preview(QWidget):
    """Renders markdown. Uses Chromium (QtWebEngine) when available."""
    openMarkdown = Signal(Path)
    unitAction = Signal(str)     # a sentence button: "remove/<token>/<index>"

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.dark = False
        self.base_dir: Path | None = None
        self._pending_scroll = None
        self._tmp_html = Path(tempfile.gettempdir()) / f"learningmd_preview_{os.getpid()}.html"
        if HAS_WEBENGINE:
            self.view = QWebEngineView(self)
            self.page = _Page(self.view)
            self.view.setPage(self.page)
            s = self.page.settings()
            s.setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls, True)
            s.setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, True)
            self.page.linkClicked.connect(self._link)
            self.view.loadFinished.connect(self._restore_scroll)
        else:
            self.view = QTextBrowser(self)
            self.view.setOpenLinks(False)
            self.view.anchorClicked.connect(self._link)
        lay.addWidget(self.view)

    def set_markdown(self, md: str, base_dir: Path, keep_scroll: bool = False,
                     body: str | None = None, extra_head: str = ""):
        """Show md, or body (ready-made HTML) when given."""
        self.base_dir = Path(base_dir)
        base_url = QUrl.fromLocalFile(str(self.base_dir) + os.sep)
        if body is None:
            body = md_to_fragment(md)
        if not HAS_WEBENGINE:
            self.view.document().setBaseUrl(base_url)
            self.view.setHtml(page(body, dark=self.dark, extra_head=extra_head))
            return
        html_text = page(body, dark=self.dark,
                         extra_head=f"<base href='{base_url.toString()}'>{extra_head}")

        def load(scroll):
            self._pending_scroll = scroll if keep_scroll else None
            if len(html_text.encode("utf-8")) < 1_500_000:
                self.view.setHtml(html_text, base_url)
            else:  # setHtml is limited to 2MB; load from a temp file instead
                self._tmp_html.write_text(html_text, encoding="utf-8")
                self.view.load(QUrl.fromLocalFile(str(self._tmp_html)))

        if keep_scroll:
            self.page.runJavaScript("window.scrollY", 0, load)
        else:
            load(None)

    def clear(self):
        if HAS_WEBENGINE:
            self.view.setHtml(page("", dark=self.dark))
        else:
            self.view.setHtml("")

    def set_zoom(self, factor: float):
        if HAS_WEBENGINE:
            self.view.setZoomFactor(factor)
        else:
            f = self.view.font()
            f.setPointSizeF(10 * factor)
            self.view.setFont(f)

    def _restore_scroll(self, ok):
        if self._pending_scroll:
            self.page.runJavaScript(f"window.scrollTo(0, {int(self._pending_scroll)});")
        self._pending_scroll = None

    def _link(self, url: QUrl):
        if url.scheme() == SCHEME:
            self.unitAction.emit(url.path())
            return
        if url.isLocalFile() or url.scheme() in ("", "file"):
            local = Path(url.toLocalFile()) if url.toLocalFile() else None
            frag = url.fragment()
            if frag and (local is None or local.is_dir() or local == self._tmp_html):
                if HAS_WEBENGINE:
                    self.page.runJavaScript(
                        f"var e=document.getElementById({frag!r});if(e)e.scrollIntoView();")
                else:
                    self.view.scrollToAnchor(frag)
                return
            if local and is_markdown(local) and local.exists():
                self.openMarkdown.emit(local)
                return
            if local and local.exists():
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(local)))
            return
        QDesktopServices.openUrl(url)


class DocumentPane(QSplitter):
    """Editor + preview side by side. Modes: 'read', 'edit', 'source'."""

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.editor = Editor(self)
        self.preview = Preview(self)
        self.addWidget(self.editor)
        self.addWidget(self.preview)
        self.setChildrenCollapsible(False)
        self.mode = "read"
        self.set_mode("read")

    def set_mode(self, mode: str):
        self.mode = mode
        self.editor.setVisible(mode in ("edit", "source"))
        self.preview.setVisible(mode in ("edit", "read"))
        if mode == "edit":
            def even():
                half = max(200, self.width() // 2)
                self.setSizes([half, half])
            even()
            QTimer.singleShot(0, even)   # after the layout has updated
            self.editor.setFocus()
