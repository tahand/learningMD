# LearningMD

A desktop app (Python + Qt) for managing, reading and editing Markdown files.
Import PDFs, Word documents and e-books, and they are broken into a folder per
chapter and a Markdown file per section, so long documents are easy to read
and work through.

## Features

- **Library tree**: real folders and `.md` files on disk, sorted in natural
  order (`2` before `10`).
- **Create, rename, delete** files and folders from the toolbar or by
  right-clicking. Deleted items go to the Recycle Bin.
- **Drag and drop** to move files and folders. Relative image and link paths
  inside moved Markdown files are rewritten so they keep working.
  Dropping files from Explorer imports them.
- **Reading and editing**: a clean reading view, plus an edit mode with a
  syntax-highlighted editor and live preview (`Ctrl+E`). Step through a
  document with `Alt+→` / `Alt+←`. Has a dark theme and zoom.
- **Paste images**: in edit mode, paste (`Ctrl+V`) or drop a picture or image
  file into the editor. It is saved to the document's `_assets` folder (created
  beside the file if there isn't one) and linked at the cursor.
- **Sentences** (`Ctrl+Shift+S`): shows the open file one sentence at a time.
  **×** removes a sentence from the file (undo with `Ctrl+Z`, keep with
  `Ctrl+S`). **+** adds it to `Master Notes.md` in the same folder, which is
  created if needed. Headings, tables and code blocks are kept whole.
- **Import**: PDF, DOCX, ODT, RTF, EPUB, MOBI/AZW3, FB2, HTML, TXT and MD
  (DOC works too if LibreOffice or Word is installed):

  ```
  <Document name>/
      _assets/                    extracted images (hidden in the tree)
      00 - Introduction.md        text before the first chapter
      01 - <Chapter>/
          00 - <Chapter>.md       chapter intro text
          01 - <Section>.md
          02 - <Section>.md
      02 - <Chapter>/ ...
  ```

  Headings, bold/italic, lists, tables, code blocks, footnotes and images are
  kept as standard (GitHub-flavoured) Markdown. For PDFs, the bookmarks/outline
  set the chapter and section structure when the PDF has them. Repeated
  running headers and page numbers are removed.
- **Export** (right-click):
  - a file → HTML (self-contained, images embedded) or Word `.docx`
  - a folder → one combined HTML file with a table of contents, one combined
    Word document, or a mirror of the folder as separate HTML files with an
    `index.html`

## Running

Windows: double-click `run.bat`. The first run creates a virtual environment
and installs the dependencies.

Manually:

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m learningmd
```

The library defaults to `Documents\LearningMD Library`. You can change it with
**File → Open Library Folder…**.

## Building the exe

Every commit rebuilds `LearningMD.exe` in the background (a `post-commit`
hook in `.githooks/`) and copies it to
`%USERPROFILE%\OneDrive\Documents\learningMD`. The build log goes to
`build/build.log`. The exe uses its own folder as the library, so Markdown
files are kept alongside it.

If an import (or export) fails, the full error is appended to
`LearningMD.log` in the exe's folder (`Documents\LearningMD Library` when
run from source).

On a fresh clone, turn the hook on with:

```bash
git config core.hooksPath .githooks
```

To build by hand: `powershell -ExecutionPolicy Bypass -File build_exe.ps1`.

## Boox / Android app

`boox/` is a small companion app for Android e-readers (built for the Boox
Nova Color) to read and edit the same Markdown files. It keeps its library in
**Documents › LearningMD Library** on the device, so you can move notes between the
PC and the device by copying files or folders over USB. Notes you create or
change on the device show up in File Explorer straight away.

- Browse folders. Tap to open, long-press to rename or delete. `_assets` is hidden.
- Read formatted Markdown, with images, tables, code and footnotes. Use
  **Prev / Next** to step through notes in reading order, page buttons
  (volume keys work too), and **A− / A+** to change the text size.
- Tap the **×** in the margin beside a paragraph or heading to delete it from
  the file at once. **Undo** brings it back.
- **Edit** shows the raw Markdown. The app saves when it is paused. If a newer
  copy arrived from the PC while you were editing, it asks before overwriting.

Build (needs Android Studio's SDK and JDK, no Gradle):
`powershell -ExecutionPolicy Bypass -File boox\build_apk.ps1`, then copy
`boox\build\LearningMD-Boox.apk` to the device and open it to install.

## Tests

```bash
python -m pytest tests
```

## Notes and limitations

- Scanned (image-only) PDFs have no text layer, so only their images are
  extracted. Run OCR on them first.
- DRM-protected Kindle books can't be read. Installing
  [Calibre](https://calibre-ebook.com) adds a fallback for unusual Kindle
  variants, and it is used automatically when found.
- In PDFs without bookmarks, headings are detected from the layout (font
  size and weight). Check the resulting structure and adjust it by dragging
  files if needed.

## Project layout

| Module | Purpose |
|---|---|
| `learningmd/app.py` | Main window, menus, context menus, actions |
| `learningmd/widgets.py` | Library tree (drag/drop), editor, preview, worker thread |
| `learningmd/importers.py` | PDF / pandoc / Kindle → Markdown + images |
| `learningmd/splitter.py` | Splits Markdown into chapter folders and section files |
| `learningmd/sentences.py` | Sentence view: splitting, removing, master notes |
| `learningmd/exporters.py` | HTML and Word export |
| `learningmd/fileops.py` | Create / move / rename / delete with link fixing |
| `learningmd/render.py` | Markdown → HTML and the reading stylesheet |
| `learningmd/mdutils.py` | Shared helpers (sorting, safe names, link rewriting) |
