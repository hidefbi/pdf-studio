# PDF Studio

PDF Studio is a PDF editor that runs on your own computer. You open it in a browser tab, edit, and save back to PDF. Your files never leave your machine. The server only listens on localhost.

It started as a way to fix a few lines in a PDF without paying for a big suite. It now does text, pictures, markup, pages, watermarks, and a few export formats.

![Editing a page](docs/screenshots/overview.png)

## What it does

**Text**

- Click any line to edit it. Fonts, size, color, bold, italic, and underline all work on edited text.
- Bold just part of a line: select the text in the editor and hit Bold or Cmd/Ctrl+B.
- Line up selected lines on their baselines.
- Edit several lines at once in one box. Paste a block of text and it fills them in order.
- Add new text anywhere on a page. Text can be left, center, or right aligned.
- Set letter spacing (kerning) and line spacing for new text.
- Copy and paste text blocks, or move them with the mouse.
- With text selected, the arrow keys nudge it by 1 point. Hold Shift for 10. With nothing selected, the arrow keys still turn pages. A held key moves the text in one step, so one undo takes the whole move back.
- Search the document and jump to the matches.

![Adjusting line spacing and kerning](docs/screenshots/spacing.png)

**Lines and color bars**

- Click a line or box, then drag its handles. Text on top stays put.
- Arrow keys nudge it 1 pt. Hold Shift for 10.
- Change the stroke, fill, and width from the bar that pops up.
- Nothing else on the page moves when you stretch.
- Right-click a line or box, or select it and press Delete, to remove it.
- Right-click a line or box to bring it forward or send it back. Pictures and text keep their own layers.
- Use the Shapes button to draw a line, arrow, rectangle, ellipse, or triangle. Hold Shift to keep lines at 45 degrees and shapes even.
- Shift-click pictures, lines, and boxes to pick them together with text, or drag a box over them. The bar then shows align buttons for left, center, right, top, middle, bottom, and baseline. Delete removes the whole pick, and dragging any part of it moves the whole pick.
- Copy and paste lines, boxes, and pictures with Ctrl+C and Ctrl+V. Right-click empty space to paste. Copies also go to the system clipboard as PNG.

**Pictures and marks**

- Add PNG or JPEG images, then move and resize them.
- Highlight, underline, strike out, draw rectangles, and draw freehand lines.
- Add sticky notes and comments.
- Redact an area. The text, pictures, drawings and comments inside it are erased, and the undo history of that file is cleared.

**Pages**

- Rotate, delete, insert blank pages, and extract a range of pages.
- Merge several PDFs into one.
- Add headers, footers and page numbers. Watermarks are rules saved with the document: up to five, each a grid of copies on the pages you choose. They show on the pages and go into exports by default. You can hide them on screen, or leave them out of a PDF export.
- Edit bookmarks.
- Undo and redo. The history is saved with the document, so it still works after a reload. Redacting clears it.

![Selecting a line](docs/screenshots/selection.png)

**Fonts**

- Use the built-in fonts (Helvetica, Times, Courier, and Simplified Chinese, Japanese and Korean fonts).
- Upload your own TrueType (.ttf) fonts and use them in new text.

**Export**

- PDF
- Read-only PDF, with optional passwords and limits on printing, copying, and editing. Note that PDF readers decide how much of this they enforce.
- Word (.docx). This needs the optional `pdf2docx` package.
- Plain text (.txt)
- The current page as a PNG
- All pages as a ZIP of PNG files

**Scanned pages**

- Recognize text on a scanned page with the optional OCR package. The text becomes a hidden layer, so the page looks the same and the text can be searched and selected.

## Requirements

- macOS. The launcher scripts use macOS commands (`open`, `shasum`, `lsof`). The app itself should also run on Linux if you start it by hand.
- Python 3.11 or newer. OCR needs Python 3.12 or older.
- A modern browser. Chrome, Edge, Safari, and Firefox all work.

## Install and start

Double-click `start.command`. The first run makes a `.venv` folder, installs the packages, and opens the app. The first run needs internet. After that you don't need it.

Terminal version:

```bash
cd pdf-studio
python3 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Then open <http://127.0.0.1:8000> in your browser.

To stop the app, run `stop.command`. The server also stops by itself a little after the last browser tab is closed.

### OCR (optional)

OCR isn't installed by default. If you want it, run `install-ocr.command` after the first start. It needs internet and it's a big download. Then run `stop.command` and start the app again.

### How the packages are pinned

`requirements.in` is the wish list. `requirements.txt` is the exact pinned version of it, with hashes. The launcher only installs from the pinned files. Word export (`pdf2docx`) is in the main list.

## Where your files go

Documents, uploaded fonts, and the undo history are kept in a `data` folder inside the project. If you want the data somewhere else, set the `PDF_STUDIO_DATA` environment variable before you start the app. See [PRIVACY.md](PRIVACY.md) for details.

## Running the tests

The tests use pytest for the API and Playwright with Chromium for the browser tests.

```bash
.venv/bin/python -m pip install --require-hashes -r tests/requirements-dev.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python -m pytest tests -q
```

The browser tests start their own copy of the server, so you can run them while the app is open.

## Security

The server only listens on your computer, but a web page you visit in another tab could still try to send it requests. To block that, every change request (upload, edit, delete, export) must carry a custom header that only PDF Studio's own pages send, and its `Origin` must match the address you opened the app on. Other sites get a 403. Reading pages and files is not affected.

## Updating packages

Only when you change something in a `.in` file.

```bash
python3 -m pip install uv
uv pip compile requirements.in --universal --python-version 3.11 --generate-hashes --no-header -o requirements.txt
uv pip compile requirements-ocr.in --universal --python-version 3.11 --generate-hashes --no-header -o requirements-ocr.txt
uv pip compile tests/requirements-dev.in --universal --python-version 3.11 --generate-hashes --no-header -o tests/requirements-dev.txt
```

Then run the tests.

## Known limits

- Letter spacing adds the same gap after every character. It does not use the font's kerning pairs.
- Line spacing applies to new multi-line text. When you edit one existing line, the line keeps its own spacing.
- Bold and italic detection for OCR text is a rough estimate. Check the result on important pages.
- With OCR installed, both `opencv-python` and `opencv-python-headless` end up in the environment. They are the same version and work together, but it is untidy.
- Large files take longer to render. Pages are cached, so scrolling gets faster after the first view.
- A document can have up to 2000 pages. A single page can be drawn at about 50 million pixels at most, so a very large page needs a lower zoom for rendering, PNG export and OCR.
- Undo keeps up to 30 steps and 512 MB of older copies per document. A very large file keeps fewer steps.
- Changing or moving a line works on simple fonts and two-byte fonts with Identity-H or UTF-16 encoding. Text inside form objects, Type 3 fonts and other encodings can't be changed that way. The app refuses those edits and leaves the page as it was.
- Lines and boxes that are clipped or blended can't be changed, and on a rotated page none of them can.
- Arrows, ellipses, and triangles from other apps may show up as plain drawings. The ones made here work fully.
- Arrow keys and copy or cut don't work on a mixed pick yet.
- Redaction removes a drawing only when the area covers all of it. A drawing that crosses the edge of the area stays in the file and shows outside the area. If that matters, remove it with another tool first.
- When a PDF is imported, its JavaScript and launch actions are removed. Links and attachments are kept. Files added before this change keep their scripts.

## Project layout

```
app/
  main.py           FastAPI app, security middleware, routers
  config.py         Paths and limits
  store.py          Saved documents, undo history, page cache
  documents.py      Upload, info, delete, extract, merge
  pages.py          Page images, text lines, images, search, blank pages
  text.py           Fonts, wrapping, placing new text
  ops.py            Edit operations: text, pictures, redaction
  edit.py           Apply edits, undo, redo
  ocr.py            Text recognition for scanned pages
  export.py         PDF, read-only PDF, Word, text, PNG and ZIP
  watermark.py      Watermark rules and drawing
  annots.py         Bookmarks and annotations
  fonts.py          Uploaded fonts
  session.py        Browser heartbeat and auto-stop
  linetext.py       Finds and removes lines in page content
  shapes.py         Finds and reshapes lines and color bars
  version.py        Version number
static/             Browser front end (HTML, CSS, ES modules in static/js)
static/locales/     English, Simplified Chinese, Japanese and Korean text
tests/              pytest and Playwright tests, with sample PDFs
docs/               Screenshots for this README
start.command       Starts the app on macOS
stop.command        Stops the app
install-ocr.command Adds OCR (optional)
requirements*.in    What the app needs
requirements*.txt   Pinned versions, with hashes
```

## Contributing

Bug reports and small fixes are welcome. Please open an issue first if you plan a larger change, so we can talk about the approach before you spend time on it.

## Privacy

PDF Studio does not send your files or any usage data anywhere. Read [PRIVACY.md](PRIVACY.md) for the full details.

## License

PDF Studio is released under the GNU Affero General Public License v3.0. See [LICENSE](LICENSE).

Copyright (C) 2026 hidefbi.

PDF Studio depends on PyMuPDF, which is available under AGPL-3.0 or a commercial license from Artifex. Because of that, this project is distributed under AGPL-3.0 as well. The other dependencies and their licenses are listed in [THIRD_PARTY.md](THIRD_PARTY.md).

Version 3.0.3
