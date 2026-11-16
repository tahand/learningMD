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
| `learningmd/exporters.py` | HTML and Word export |
| `learningmd/fileops.py` | Create / move / rename / delete with link fixing |
| `learningmd/render.py` | Markdown → HTML and the reading stylesheet |
| `learningmd/mdutils.py` | Shared helpers (sorting, safe names, link rewriting) |
