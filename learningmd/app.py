"""LearningMD main window."""
from __future__ import annotations

import secrets
import shutil
import subprocess
import sys
import traceback
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import (QAction, QColor, QDesktopServices, QIcon,
                           QKeySequence, QPalette, QTextCursor)
from PySide6.QtWidgets import (QApplication, QFileDialog, QInputDialog,
                               QLabel, QMainWindow, QMenu, QMessageBox,
                               QProgressDialog, QSplitter, QStyle, QToolBar,
                               QToolButton)

from . import exporters, fileops, sentences
from .importers import FILE_DIALOG_FILTER, import_document, is_supported
from .mdutils import (display_name, encode_target, is_markdown, relpath_posix,
                      sanitize_filename, unique_path)
from .widgets import DocumentPane, LibraryTree, Task

APP_NAME = "LearningMD"
FROZEN = getattr(sys, "frozen", False)
# The packaged exe keeps its library next to itself; a source run uses Documents.
DEFAULT_LIBRARY = (Path(sys.executable).resolve().parent if FROZEN
                   else Path.home() / "Documents" / "LearningMD Library")
# Separate setting so the exe and a source run don't share a library choice.
LIBRARY_KEY = "library_exe" if FROZEN else "library"
# Failed imports are logged here with a full traceback (next to the exe).
LOG_FILE = DEFAULT_LIBRARY / f"{APP_NAME}.log"


def log_failure(context: str, detail: str) -> Path | None:
    """Append a timestamped failure entry to LOG_FILE; returns it, or None
    if the log could not be written."""
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(f"===== {stamp}  {context}\n{detail.rstrip()}\n\n")
        return LOG_FILE
    except OSError:
        return None

WELCOME = """# Welcome to LearningMD

Your library lives in this folder. Everything on the left is a real folder or
Markdown file on disk.

## Getting started

- **Import a document** (PDF, Word, EPUB, MOBI…) with the toolbar button, the
  *File* menu, or by **dragging files** from Explorer onto the tree. A folder
  is created for the document, with a sub-folder per chapter and a Markdown
  file per section. Images are stored in a hidden `_assets` folder.
- **Create** files and folders from the toolbar or by right-clicking.
- **Move** files and folders by dragging them in the tree – image links are
  updated automatically.
- **Edit** a file with `Ctrl+E` (toggle reading / editing) and save with `Ctrl+S`.
- **Paste images** (`Ctrl+V`) while editing: the picture is saved to the
  `_assets` folder and linked for you.
- **Sentences** (`Ctrl+Shift+S`) shows the file one sentence at a time. Use
  **×** to remove a sentence and **+** to add it to the folder's *Master Notes*.
- **Read through** a document with `Alt+→` / `Alt+←` (next / previous file).
- **Export** by right-clicking a file or folder → *Export* (HTML or Word).
"""


def _is_within(p: Path, root: Path) -> bool:
    try:
        p.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QSettings(APP_NAME, APP_NAME)
        self.current: Path | None = None
        self.dirty = False
        self.tasks: list[Task] = []
        self.zoom = float(self.settings.value("zoom", 1.0))

        self.tree = LibraryTree(self)
        self.pane = DocumentPane(self)
        split = QSplitter(Qt.Horizontal, self)
        split.addWidget(self.tree)
        split.addWidget(self.pane)
        split.setStretchFactor(1, 1)
        split.setSizes([300, 900])
        self.main_split = split
        self.setCentralWidget(split)

        self.path_label = QLabel()
        self.statusBar().addPermanentWidget(self.path_label)

        self._live_timer = QTimer(self, singleShot=True, interval=350)
        self._live_timer.timeout.connect(self._refresh_preview)

        self.tree.fileActivated.connect(self.open_file)
        self.tree.pathsDropped.connect(self.on_drop)
        self.tree.customContextMenuRequested.connect(self.context_menu)
        self.pane.editor.textChanged.connect(self._on_text_changed)
        self.pane.preview.openMarkdown.connect(self.open_file)
        self.pane.preview.unitAction.connect(self._on_unit_action)
        self.pane.editor.save_image = self._save_image
        # sentence view: the text and units the visible buttons refer to
        self._units: tuple[str, str, list[sentences.Unit]] = ("", "", [])

        self._build_actions()
        self._restore()

    # ------------------------------------------------------------------ setup
    def _icon(self, sp):
        return self.style().standardIcon(sp)

    def _act(self, text, slot, shortcut=None, icon=None, checkable=False, tip=None):
        a = QAction(text, self)
        if icon is not None:
            a.setIcon(self._icon(icon))
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.setCheckable(checkable)
        if tip:
            a.setToolTip(tip)
        a.triggered.connect(slot)
        return a

    def _build_actions(self):
        S = QStyle.StandardPixmap
        self.a_new_file = self._act("New File", lambda: self.new_file(self._target_dir()),
                                    "Ctrl+N", S.SP_FileIcon)
        self.a_new_folder = self._act("New Folder", lambda: self.new_folder(self._target_dir()),
                                      "Ctrl+Shift+N", S.SP_FileDialogNewFolder)
        self.a_import = self._act("Import Document…", lambda: self.import_docs(self._target_dir()),
                                  "Ctrl+I", S.SP_DialogOpenButton)
        self.a_library = self._act("Open Library Folder…", self.choose_library, None, S.SP_DirHomeIcon)
        self.a_save = self._act("Save", self.save, "Ctrl+S", S.SP_DialogSaveButton)
        self.a_edit = self._act("Edit Mode", self.toggle_edit, "Ctrl+E", S.SP_FileDialogDetailedView,
                                checkable=True, tip="Toggle reading / editing (Ctrl+E)")
        self.a_source = self._act("Source Only", lambda: self.set_mode("source"), "Ctrl+Shift+E")
        self.a_sentences = self._act(
            "Sentences", self.toggle_sentences, "Ctrl+Shift+S", S.SP_FileDialogListView,
            checkable=True, tip="Split into sentences to remove (×) or add to Master Notes (+)"
                                " (Ctrl+Shift+S)")
        self.a_undo = self._act("Undo", self.pane.editor.undo, "Ctrl+Z", S.SP_ArrowLeft,
                                tip="Undo the last change to this file (Ctrl+Z)")
        self.a_undo.setEnabled(False)
        self.pane.editor.undoAvailable.connect(self.a_undo.setEnabled)
        self.a_prev = self._act("Previous", lambda: self.step(-1), "Alt+Left", S.SP_ArrowBack,
                                tip="Previous file (Alt+Left)")
        self.a_next = self._act("Next", lambda: self.step(1), "Alt+Right", S.SP_ArrowForward,
                                tip="Next file (Alt+Right)")
        self.a_dark = self._act("Dark Theme", self.toggle_dark, "Ctrl+Shift+D", checkable=True)
        self.a_zoom_in = self._act("Zoom In", lambda: self.set_zoom(self.zoom + 0.1), "Ctrl+=")
        self.a_zoom_out = self._act("Zoom Out", lambda: self.set_zoom(self.zoom - 0.1), "Ctrl+-")
        self.a_zoom_reset = self._act("Reset Zoom", lambda: self.set_zoom(1.0), "Ctrl+0")
        self.a_rename = self._act("Rename", lambda: self._with_sel(self.rename), "F2")
        self.a_delete = self._act("Delete", lambda: self.delete(self.tree.selected_paths()), "Del")
        self.a_refresh = self._act("Refresh", self.refresh, "F5", S.SP_BrowserReload)
        self.a_all_files = self._act("Show Non-Markdown Files", self.toggle_all_files, checkable=True)
        # Del/F2 only when the tree has focus
        for a in (self.a_rename, self.a_delete):
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            self.tree.addAction(a)

        m = self.menuBar().addMenu("&File")
        for a in (self.a_new_file, self.a_new_folder, self.a_import, None, self.a_save, self.a_undo, None,
                  self.a_library, self.a_refresh, None):
            m.addSeparator() if a is None else m.addAction(a)
        exp = m.addMenu("Export Current File")
        exp.addAction("To HTML…", lambda: self.current and self.export(self.current, "html"))
        exp.addAction("To Word (.docx)…", lambda: self.current and self.export(self.current, "docx"))
        m.addSeparator()
        m.addAction("Exit", self.close, QKeySequence.Quit)

        v = self.menuBar().addMenu("&View")
        for a in (self.a_edit, self.a_source, self.a_sentences, None, self.a_prev, self.a_next, None, self.a_dark,
                  self.a_zoom_in, self.a_zoom_out, self.a_zoom_reset, None, self.a_all_files):
            v.addSeparator() if a is None else v.addAction(a)

        h = self.menuBar().addMenu("&Help")
        h.addAction("About", self.about)

        tb = QToolBar("Main", self)
        tb.setObjectName("main_toolbar")
        tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        tb.setMovable(False)
        for a in (self.a_new_file, self.a_new_folder, self.a_import, None, self.a_save,
                  self.a_edit, self.a_sentences, self.a_undo, None, self.a_prev, self.a_next):
            tb.addSeparator() if a is None else tb.addAction(a)
        tb.addSeparator()
        exp_btn = QToolButton(self)
        exp_btn.setText("Export")
        exp_btn.setIcon(self._icon(S.SP_DriveFDIcon))
        exp_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        exp_btn.setPopupMode(QToolButton.InstantPopup)
        exp_btn.setMenu(exp)
        tb.addWidget(exp_btn)
        self.addToolBar(tb)

    def _restore(self):
        geo = self.settings.value("geometry")
        if geo:
            self.restoreGeometry(geo)
        else:
            self.resize(1300, 850)
        st = self.settings.value("split")
        if st:
            self.main_split.restoreState(st)
        root = Path(self.settings.value(LIBRARY_KEY, str(DEFAULT_LIBRARY)))
        if not root.exists():
            root = DEFAULT_LIBRARY
        self.set_library(root)
        if self.settings.value("dark", "false") == "true":
            self.a_dark.setChecked(True)
            self.toggle_dark()
        self.set_zoom(self.zoom)
        last = self.settings.value("last_file")
        if last and Path(last).is_file() and _is_within(Path(last), self.library):
            self.open_file(Path(last))
            self.tree.select_path(Path(last))
        else:
            self._update_title()

    # --------------------------------------------------------------- library
    def set_library(self, root: Path):
        root.mkdir(parents=True, exist_ok=True)
        exe = Path(sys.executable).name.lower() if FROZEN else None
        if not any(p.name.lower() not in (exe, f"{exe}.old") for p in root.iterdir()):
            (root / "Welcome.md").write_text(WELCOME, encoding="utf-8")
        self.library = root
        self.settings.setValue(LIBRARY_KEY, str(root))
        self.tree.set_root(root)

    def choose_library(self):
        d = QFileDialog.getExistingDirectory(self, "Choose library folder", str(self.library))
        if d and self.maybe_save():
            self.close_file()
            self.set_library(Path(d))

    def refresh(self):
        # QFileSystemModel watches the disk; re-rooting forces a re-read
        self.tree.set_root(self.library)
        if self.current and self.current.exists() and not self.dirty:
            self.open_file(self.current, force=True)

    def toggle_all_files(self):
        self.tree.proxy.show_all_files = self.a_all_files.isChecked()
        self.tree.proxy.invalidateFilter()

    def _target_dir(self) -> Path:
        """Folder for new items: the selected folder, the selected file's
        folder, or the library root."""
        sel = self.tree.selected_paths()
        if sel:
            p = sel[0]
            return p if p.is_dir() else p.parent
        return self.library

    def _with_sel(self, fn):
        sel = self.tree.selected_paths()
        if sel:
            fn(sel[0])

    # ----------------------------------------------------------- open / save
    def open_file(self, path: Path, force: bool = False):
        path = Path(path)
        if not force and self.current and str(path) == str(self.current):
            return
        if not is_markdown(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
            return
        if not self.maybe_save():
            return
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, f"Could not open file:\n{e}")
            return
        self.current = path
        ed = self.pane.editor
        ed.blockSignals(True)
        ed.setPlainText(text)
        ed.blockSignals(False)
        ed.document().setModified(False)
        self.a_undo.setEnabled(False)        # (signals were blocked above)
        self.dirty = False
        self._render()
        self.settings.setValue("last_file", str(path))
        self._update_title()

    def close_file(self):
        self.current = None
        self.dirty = False
        ed = self.pane.editor
        ed.blockSignals(True)
        ed.clear()
        ed.blockSignals(False)
        self.a_undo.setEnabled(False)
        self.pane.preview.clear()
        self._update_title()

    def save(self) -> bool:
        if not self.current:
            return True
        try:
            self.current.write_text(self.pane.editor.toPlainText(), encoding="utf-8")
        except OSError as e:
            QMessageBox.critical(self, APP_NAME, f"Could not save:\n{e}")
            return False
        self.dirty = False
        self._update_title()
        self.statusBar().showMessage("Saved", 2000)
        return True

    def maybe_save(self) -> bool:
        if not (self.dirty and self.current):
            return True
        r = QMessageBox.question(
            self, APP_NAME, f"Save changes to '{self.current.name}'?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        if r == QMessageBox.Save:
            return self.save()
        if r == QMessageBox.Discard:
            self.dirty = False
            return True
        return False

    def _on_text_changed(self):
        if self.current and not self.dirty:
            self.dirty = True
            self._update_title()
        self._live_timer.start()

    def _refresh_preview(self):
        if self.current and self.pane.preview.isVisible():
            self._render(keep_scroll=True)

    def _render(self, keep_scroll: bool = False):
        """Show the open file in the preview, as a document or as sentences."""
        text, folder = self.pane.editor.toPlainText(), self.current.parent
        if not self.a_sentences.isChecked():
            self.pane.preview.set_markdown(text, folder, keep_scroll)
            return
        units = sentences.split_units(text)
        token = secrets.token_hex(8)
        self._units = (token, text, units)
        try:
            master = sentences.read_master(self.current)
        except OSError:
            master = ""
        body = sentences.units_html(units, token, master, not sentences.is_master(self.current))
        self.pane.preview.set_markdown(text, folder, keep_scroll, body, sentences.CSS)

    def _update_title(self):
        if self.current:
            name = display_name(self.current.name)
            self.setWindowTitle(f"{'• ' if self.dirty else ''}{name} — {APP_NAME}")
            try:
                rel = self.current.relative_to(self.library)
            except ValueError:
                rel = self.current
            self.path_label.setText(str(rel))
        else:
            self.setWindowTitle(APP_NAME)
            self.path_label.setText(str(self.library) if hasattr(self, "library") else "")

    # ------------------------------------------------------------------ view
    def set_mode(self, mode: str):
        self.pane.set_mode(mode)
        self.a_edit.setChecked(mode != "read")
        if mode != "source":
            self._refresh_preview()

    def toggle_edit(self):
        self.set_mode("read" if self.pane.mode != "read" else "edit")

    def toggle_sentences(self):
        if self.a_sentences.isChecked() and self.pane.mode == "source":
            self.set_mode("edit")            # the preview has to be visible
        elif self.current:
            self._render()

    def toggle_dark(self):
        dark = self.a_dark.isChecked()
        self.settings.setValue("dark", "true" if dark else "false")
        apply_palette(QApplication.instance(), dark)
        self.pane.preview.dark = dark
        if self.current:
            self._render(keep_scroll=True)
        else:
            self.pane.preview.clear()

    def set_zoom(self, z: float):
        self.zoom = max(0.5, min(3.0, round(z, 2)))
        self.settings.setValue("zoom", self.zoom)
        self.pane.preview.set_zoom(self.zoom)
        f = self.pane.editor.font()
        f.setPointSizeF(11 * self.zoom)
        self.pane.editor.setFont(f)

    def step(self, delta: int):
        """Open the next/previous Markdown file in reading order."""
        if not self.current:
            return
        # walk within the top-level document folder the current file is in
        try:
            top = self.library / self.current.relative_to(self.library).parts[0]
        except (ValueError, IndexError):
            top = self.current.parent
        files = exporters.collect_md_files(top) if top.is_dir() else [self.current]
        keys = [str(f) for f in files]
        if str(self.current) not in keys:
            return
        i = keys.index(str(self.current)) + delta
        if 0 <= i < len(files):
            self.open_file(files[i])
            self.tree.select_path(files[i])
        else:
            self.statusBar().showMessage("End of document" if delta > 0 else "Start of document", 2000)

    # ------------------------------------------------------------- sentences
    def _on_unit_action(self, link: str):
        """A × or + button in the sentence view was clicked."""
        token, text, units = self._units
        action, _, rest = link.partition("/")
        got, _, index = rest.partition("/")
        if not self.current or got != token or not index.isdigit() or int(index) >= len(units):
            return
        if self.pane.editor.toPlainText() != text:    # edited since it was drawn
            self._render(keep_scroll=True)
            return
        unit = units[int(index)]
        if action == "remove":
            self._replace_range(text, unit.start, unit.end, unit.spacer)
            self.statusBar().showMessage("Removed. Ctrl+Z to undo, Ctrl+S to save", 4000)
        elif action == "add" and not sentences.is_master(self.current):
            try:
                added = sentences.add_to_master(self.current, unit.md)
            except OSError as e:
                QMessageBox.warning(self, APP_NAME, f"Could not update the master notes:\n{e}")
                return
            self.statusBar().showMessage(
                f"Added to {sentences.MASTER_NAME}" if added
                else f"Already in {sentences.MASTER_NAME}", 4000)
        else:
            return
        self._live_timer.stop()
        self._render(keep_scroll=True)

    def _replace_range(self, text: str, start: int, end: int, new: str):
        """Edit through the editor so the change can be undone and saved."""
        def qpos(i: int) -> int:             # Qt counts UTF-16 units
            return len(text[:i].encode("utf-16-le", "surrogatepass")) // 2

        cur = QTextCursor(self.pane.editor.document())
        cur.setPosition(qpos(start))
        cur.setPosition(qpos(end), QTextCursor.KeepAnchor)
        cur.insertText(new)

    def _save_image(self, image) -> str | None:
        """Store a pasted QImage or image file in _assets; returns its link."""
        if not self.current:
            self.statusBar().showMessage("Open a file before pasting an image", 4000)
            return None
        folder = fileops.assets_dir_for(self.current, self.library)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if isinstance(image, Path):
                alt = sanitize_filename(image.stem)
                target = unique_path(folder / (alt + image.suffix.lower()))
                shutil.copyfile(image, target)
            else:
                alt = "Image"
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                target = unique_path(folder / f"pasted_{stamp}.png")
                if not image.save(str(target), "PNG"):
                    raise OSError(f"Could not write {target}")
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, f"Could not save the image:\n{e}")
            return None
        self.statusBar().showMessage(f"Image saved to {target}", 4000)
        alt = alt.replace("[", "(").replace("]", ")")
        return f"![{alt}]({encode_target(relpath_posix(target, self.current.parent))})"

    # ---------------------------------------------------------- file actions
    def new_file(self, folder: Path):
        name, ok = QInputDialog.getText(self, "New File", "File name:", text="New Note")
        if not ok or not name.strip():
            return
        path = fileops.create_file(folder, name.strip())
        self.open_file(path)
        self.tree.select_path(path)
        self.set_mode("edit")

    def new_folder(self, parent: Path):
        name, ok = QInputDialog.getText(self, "New Folder", "Folder name:", text="New Folder")
        if ok and name.strip():
            path = fileops.create_folder(parent, name.strip())
            self.tree.select_path(path)

    def rename(self, path: Path):
        if str(path) == str(self.library):
            return
        current = path.stem if path.is_file() and is_markdown(path) else path.name
        name, ok = QInputDialog.getText(self, "Rename", "New name:", text=current)
        if not ok or not name.strip() or name.strip() == current:
            return
        if not self._prepare_move(path):
            return
        try:
            new = fileops.rename(path, name.strip())
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        self._remap_current(path, new)
        self.tree.select_path(new)

    def delete(self, paths: list[Path]):
        paths = [p for p in paths if str(p) != str(self.library)]
        if not paths:
            return
        what = f"'{paths[0].name}'" if len(paths) == 1 else f"{len(paths)} items"
        extra = " and everything inside it" if len(paths) == 1 and paths[0].is_dir() else ""
        if QMessageBox.question(self, "Delete", f"Move {what}{extra} to the Recycle Bin?") \
                != QMessageBox.Yes:
            return
        for p in paths:
            if self.current and (str(self.current) == str(p) or _is_within(self.current, p)):
                self.dirty = False
                self.close_file()
            try:
                fileops.delete(p)
            except Exception as e:
                QMessageBox.warning(self, APP_NAME, f"Could not delete {p.name}:\n{e}")

    def _prepare_move(self, path: Path) -> bool:
        """Save pending edits if the open file is affected by a move."""
        if self.current and self.dirty and (str(self.current) == str(path)
                                            or _is_within(self.current, path)):
            return self.save()
        return True

    def _remap_current(self, old: Path, new: Path):
        if not self.current:
            return
        if str(self.current) == str(old):
            self.current = new
        elif _is_within(self.current, old):
            self.current = new / self.current.resolve().relative_to(old.resolve())
        else:
            return
        self.settings.setValue("last_file", str(self.current))
        self.open_file(self.current, force=True)

    def on_drop(self, paths: list[Path], dest: Path, internal: bool):
        if internal:
            for p in paths:
                if str(p.parent) == str(dest) or str(p) == str(dest):
                    continue
                if not self._prepare_move(p):
                    return
                try:
                    new = fileops.move(p, dest)
                    self._remap_current(p, new)
                except Exception as e:
                    QMessageBox.warning(self, APP_NAME, f"Could not move {p.name}:\n{e}")
            return
        to_import = [p for p in paths if p.is_file() and is_supported(p) and not is_markdown(p)]
        for p in paths:
            if p in to_import:
                continue
            if p.is_dir() or is_markdown(p):
                fileops.copy_in(p, dest)
            else:
                self.statusBar().showMessage(f"Skipped unsupported file: {p.name}", 4000)
        if to_import:
            self._run_import(to_import, dest)

    def import_docs(self, folder: Path):
        files, _ = QFileDialog.getOpenFileNames(
            self, "Import documents", self.settings.value("import_dir", str(Path.home())),
            FILE_DIALOG_FILTER)
        if files:
            self.settings.setValue("import_dir", str(Path(files[0]).parent))
            self._run_import([Path(f) for f in files], folder)

    def _run_import(self, files: list[Path], dest: Path):
        def job(progress):
            done, errors = [], []
            for i, f in enumerate(files, 1):
                prefix = f"[{i}/{len(files)}] " if len(files) > 1 else ""
                try:
                    done.append(import_document(f, dest, lambda s: progress(prefix + s)))
                except Exception as e:
                    errors.append(f"{f.name}: {e}")
                    log_failure(f"Import failed: {f}", traceback.format_exc())
            return done, errors

        def finished(result):
            done, errors = result
            if errors:
                where = (f"\n\nDetails were written to:\n{LOG_FILE}"
                         if LOG_FILE.exists() else "")
                QMessageBox.warning(self, "Import", "Some files could not be imported:\n\n"
                                    + "\n\n".join(errors) + where)
            if done:
                first = exporters.collect_md_files(done[0])
                self.tree.select_path(done[0])
                if first:
                    self.open_file(first[0])
                    QTimer.singleShot(400, lambda: self.tree.select_path(first[0]))
                self.statusBar().showMessage(f"Imported {len(done)} document(s)", 5000)

        self.run_task("Importing", job, finished)

    # ---------------------------------------------------------------- export
    def export(self, src: Path, fmt: str):
        if self.current and self.dirty and (str(self.current) == str(src) or
                                            _is_within(self.current, src)):
            self.save()
        last = Path(self.settings.value("export_dir", str(Path.home() / "Documents")))
        name = display_name(src.name)
        if fmt == "html-tree":
            out = QFileDialog.getExistingDirectory(self, "Export HTML files into…", str(last))
            if not out:
                return
            self.settings.setValue("export_dir", out)
            job = lambda progress: exporters.export_html_tree(src, Path(out), progress)
        else:
            ext, filt = ((".html", "HTML (*.html)") if fmt == "html"
                         else (".docx", "Word document (*.docx)"))
            out, _ = QFileDialog.getSaveFileName(self, "Export", str(last / (name + ext)), filt)
            if not out:
                return
            self.settings.setValue("export_dir", str(Path(out).parent))
            fn = exporters.export_html if fmt == "html" else exporters.export_docx
            toc = src.is_dir()
            job = lambda progress: fn(src, Path(out), name, with_toc=toc, progress=progress)

        def finished(result):
            box = QMessageBox(QMessageBox.Information, "Export", f"Exported to:\n{result}",
                              parent=self)
            open_btn = box.addButton("Open", QMessageBox.AcceptRole)
            box.addButton(QMessageBox.Close)
            box.exec()
            if box.clickedButton() is open_btn:
                target = Path(result) / "index.html" if Path(result).is_dir() else Path(result)
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

        self.run_task("Exporting", job, finished)

    # ------------------------------------------------------------ background
    def run_task(self, title: str, job, on_done):
        dlg = QProgressDialog(f"{title}…", None, 0, 0, self)
        dlg.setWindowTitle(title)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setMinimumWidth(420)
        dlg.show()
        task = Task(job, parent=self)
        self.tasks.append(task)
        task.progressed.connect(dlg.setLabelText)

        def cleanup():
            dlg.close()
            if task in self.tasks:
                self.tasks.remove(task)

        task.succeeded.connect(lambda r: (cleanup(), on_done(r)))
        def failed(msg: str):
            cleanup()
            logged = log_failure(f"{title} failed", msg)
            QMessageBox.critical(self, title, msg + (f"\n\nLogged to:\n{logged}" if logged else ""))

        task.failed.connect(failed)
        task.start()

    # ---------------------------------------------------------- context menu
    def context_menu(self, pos):
        idx = self.tree.indexAt(pos)
        path = self.tree.path_of(idx)
        sel = self.tree.selected_paths()
        if path and path not in sel:
            self.tree.setCurrentIndex(idx)
            sel = [path]
        m = QMenu(self)
        if path is None:
            folder = self.library
            m.addAction(self.a_new_file.icon(), "New File…", lambda: self.new_file(folder))
            m.addAction(self.a_new_folder.icon(), "New Folder…", lambda: self.new_folder(folder))
            m.addAction(self.a_import.icon(), "Import Document…", lambda: self.import_docs(folder))
            m.addSeparator()
            self._export_menu(m, folder, folder=True)
        elif len(sel) > 1:
            m.addAction("Delete Selected…", lambda: self.delete(sel))
        elif path.is_dir():
            m.addAction(self.a_new_file.icon(), "New File…", lambda: self.new_file(path))
            m.addAction(self.a_new_folder.icon(), "New Folder…", lambda: self.new_folder(path))
            m.addAction(self.a_import.icon(), "Import Document Here…", lambda: self.import_docs(path))
            m.addSeparator()
            self._export_menu(m, path, folder=True)
            m.addSeparator()
            m.addAction("Rename…", lambda: self.rename(path))
            m.addAction("Delete…", lambda: self.delete([path]))
            m.addSeparator()
            m.addAction("Show in Explorer", lambda: reveal(path))
        else:
            m.addAction("Open", lambda: self.open_file(path))
            m.addAction("Open in Edit Mode", lambda: (self.open_file(path), self.set_mode("edit")))
            m.addSeparator()
            if is_markdown(path):
                self._export_menu(m, path, folder=False)
                m.addSeparator()
            m.addAction("New File Here…", lambda: self.new_file(path.parent))
            m.addAction("Rename…", lambda: self.rename(path))
            m.addAction("Delete…", lambda: self.delete([path]))
            m.addSeparator()
            m.addAction("Show in Explorer", lambda: reveal(path))
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def _export_menu(self, menu: QMenu, path: Path, folder: bool):
        e = menu.addMenu(self._icon(QStyle.StandardPixmap.SP_DriveFDIcon),
                         "Export Folder" if folder else "Export")
        if folder:
            e.addAction("To HTML (single file)…", lambda: self.export(path, "html"))
            e.addAction("To Word (.docx)…", lambda: self.export(path, "docx"))
            e.addAction("To HTML Files (keep folder structure)…",
                        lambda: self.export(path, "html-tree"))
        else:
            e.addAction("To HTML…", lambda: self.export(path, "html"))
            e.addAction("To Word (.docx)…", lambda: self.export(path, "docx"))

    # ----------------------------------------------------------------- misc
    def about(self):
        QMessageBox.about(self, APP_NAME,
                          f"<b>{APP_NAME}</b><br>Manage, read and edit Markdown documents."
                          "<br><br>Imports PDF, Word, EPUB, MOBI and more into chapter "
                          "folders and section files.")

    def closeEvent(self, event):
        if not self.maybe_save():
            event.ignore()
            return
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("split", self.main_split.saveState())
        for t in self.tasks:
            t.wait(5000)
        event.accept()


def reveal(path: Path):
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", str(path)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)])
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))


def apply_palette(app: QApplication, dark: bool):
    app.setStyle("Fusion")
    if not dark:
        app.setPalette(app.style().standardPalette())
        return
    p = QPalette()
    base, alt, text = QColor(30, 31, 34), QColor(43, 45, 48), QColor(223, 225, 229)
    p.setColor(QPalette.Window, alt)
    p.setColor(QPalette.WindowText, text)
    p.setColor(QPalette.Base, base)
    p.setColor(QPalette.AlternateBase, alt)
    p.setColor(QPalette.ToolTipBase, alt)
    p.setColor(QPalette.ToolTipText, text)
    p.setColor(QPalette.Text, text)
    p.setColor(QPalette.Button, alt)
    p.setColor(QPalette.ButtonText, text)
    p.setColor(QPalette.Highlight, QColor(53, 116, 240))
    p.setColor(QPalette.HighlightedText, Qt.white)
    p.setColor(QPalette.Link, QColor(84, 154, 255))
    p.setColor(QPalette.PlaceholderText, QColor(140, 140, 140))
    for role in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor(120, 120, 120))
    app.setPalette(p)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setStyle("Fusion")
    w = MainWindow()
    w.show()
    sys.exit(app.exec())
