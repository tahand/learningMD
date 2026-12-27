"""Drives the real main window off-screen: image paste and the sentence view."""
from __future__ import annotations

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

import shiboken6  # noqa: E402
from PySide6.QtCore import QMimeData, QPoint, QSettings, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from learningmd import app as appmod  # noqa: E402
from learningmd import fileops, widgets  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(qapp, tmp_path, monkeypatch):
    # keep the user's own settings and library out of it
    ini = str(tmp_path / "settings.ini")
    monkeypatch.setattr(appmod, "QSettings", lambda *a: QSettings(ini, QSettings.IniFormat))
    monkeypatch.setattr(appmod, "DEFAULT_LIBRARY", tmp_path / "lib")
    w = appmod.MainWindow()
    w.show()
    yield w
    w.dirty = False
    w.close()
    shiboken6.delete(w)          # before Qt shuts down, or WebEngine crashes
    qapp.processEvents()


def wait(qapp, cond, secs=15):
    end = time.time() + secs
    while time.time() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def note(win, text, folder="Doc/01 - Ch"):
    d = win.library / folder
    d.mkdir(parents=True, exist_ok=True)
    p = d / "n.md"
    p.write_text(text, encoding="utf-8")
    win.open_file(p)
    return p


def picture():
    img = QImage(8, 6, QImage.Format_RGB32)
    img.fill(QColor("red"))
    return img


def test_paste_images(win, tmp_path):
    p = note(win, "Hello ")
    (win.library / "Doc" / "_assets").mkdir()
    ed = win.pane.editor
    ed.moveCursor(ed.textCursor().MoveOperation.End)
    mime = QMimeData()
    mime.setImageData(picture())
    assert ed.canInsertFromMimeData(mime)
    ed.insertFromMimeData(mime)
    saved = list((win.library / "Doc" / "_assets").glob("pasted_*.png"))
    assert len(saved) == 1 and QImage(str(saved[0])).width() == 8
    assert ed.toPlainText() == f"Hello ![Image](../_assets/{saved[0].name})"
    assert win.dirty and win.save()
    assert saved[0].name in p.read_text(encoding="utf-8")

    # an image file copied in Explorer
    src = tmp_path / "my pic.png"
    picture().save(str(src))
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(src))])
    ed.insertFromMimeData(mime)
    assert "![my pic](../_assets/my%20pic.png)" in ed.toPlainText()

    # text that also carries a picture (Excel, Word) is pasted as text
    mime = QMimeData()
    mime.setText("cells")
    mime.setImageData(picture())
    ed.insertFromMimeData(mime)
    assert ed.toPlainText().endswith("cells")
    assert len(list((win.library / "Doc" / "_assets").iterdir())) == 2


def test_assets_dir_for(tmp_path):
    (tmp_path / "_assets").mkdir()
    (tmp_path / "A" / "B").mkdir(parents=True)
    f = tmp_path / "A" / "B" / "x.md"
    assert fileops.assets_dir_for(f, tmp_path) == tmp_path / "A" / "B" / "_assets"
    (tmp_path / "A" / "_assets").mkdir()
    assert fileops.assets_dir_for(f, tmp_path) == tmp_path / "A" / "_assets"
    assert fileops.assets_dir_for(tmp_path / "x.md", tmp_path) == tmp_path / "_assets"


@pytest.mark.skipif(not widgets.HAS_WEBENGINE, reason="needs QtWebEngine")
def test_sentence_buttons(win, qapp):
    p = note(win, "Emoji 😀 one. Two. Three.\n")
    page = win.pane.preview.page

    def js(code):
        got = []
        page.runJavaScript(code, 0, got.append)
        assert wait(qapp, lambda: got)
        return got[0]

    def shows(n):
        return wait(qapp, lambda: js("document.querySelectorAll('.unit').length") == n)

    def click(unit, button):
        """A real mouse click: Chromium ignores scripted ones on these links."""
        xy = js(f"var r=document.querySelectorAll('.unit')[{unit}].querySelectorAll('a.btn')"
                f"[{button}].getBoundingClientRect(); `${{r.x+r.width/2}},${{r.y+r.height/2}}`")
        x, y = map(float, xy.split(","))
        QTest.mouseClick(win.pane.preview.view.focusProxy(), Qt.LeftButton, Qt.NoModifier,
                         QPoint(int(x * win.zoom), int(y * win.zoom)))

    win.a_sentences.trigger()
    assert shows(3)
    # add the second sentence, then remove it, by clicking the real buttons
    click(1, 1)
    master = p.parent / "Master Notes.md"
    assert wait(qapp, master.exists)
    assert master.read_text(encoding="utf-8") == "# Master Notes\n\nTwo.\n"
    assert wait(qapp, lambda: js("document.querySelectorAll('a.done').length") == 1)
    click(1, 0)
    assert shows(2)
    assert win.pane.editor.toPlainText() == "Emoji 😀 one. Three.\n"
    assert win.dirty and win.a_undo.isEnabled()
    win.a_undo.trigger()
    assert shows(3)
    assert win.pane.editor.toPlainText() == "Emoji 😀 one. Two. Three.\n"

    win.save()
    win.open_file(master)                       # no + button in the master itself
    assert shows(2)
    assert js("document.querySelectorAll('a.btn:not(.rm)').length") == 0
    win._on_unit_action("remove/stale/0")       # late click on an old rendering
    assert not win.dirty
    win.a_sentences.trigger()
    assert shows(0)
