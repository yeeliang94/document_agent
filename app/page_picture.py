"""Pictures of document pages and images, for the agent to look at a file as a person would see it.

- PDF: pages drawn with PDFium, the library the file preview uses.
- Word: turned into a PDF first by a program that knows Word's layout (LibreOffice, or Microsoft Word on Windows),
  then drawn as a PDF. A machine with neither says so plainly.
- Images: shown as they are, made smaller when they are large.

Three levels of detail, so the agent pays for only as much as it needs:
- overview: up to 12 pages small on one picture, each numbered, to find the pages that matter
- normal: one page per picture, about as sharp as a page on screen
- close: one page in four overlapping quarters, each enlarged, for small print, thin lines, stamps and handwriting
"""

from __future__ import annotations

import hashlib
import io
import os
import platform
import re
import shutil
import subprocess
import tempfile
import threading
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import zips
from .preview import PDF_LOCK
from .sheet_picture import MODEL_SHORT_SIDE, _runs

DETAILS = ('overview', 'normal', 'close')
MAX_PICTURES = 4  # per look: each picture travels in every later request of the run
MODEL_LONG_SIDE = 2048  # pixels: the model shrinks a picture's longer side to this before reading it
OVERVIEW_COLUMNS, OVERVIEW_ROWS = 4, 3  # pages per overview picture
MAX_ENLARGE = 3  # a small picture file is enlarged at most this many times for a close look
OVERLAP = 0.04  # of a page: how far the close-up quarters overlap, so a line on the cut is in both
CONVERT_SECONDS = 120  # a fixed safety stop for Word or LibreOffice, not a choice the person makes
WORD = {'.docx', '.doc', '.docm', '.rtf'}
# Wider than the file preview's list: scans often come as TIFF, which the agent can read though a browser cannot.
IMAGES = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.tif', '.tiff'}
# Pillow refuses a picture of twice this many pixels: about 360 MB once unpacked, from a file of a few kilobytes.
Image.MAX_IMAGE_PIXELS = 60_000_000
# What makes Word or LibreOffice fetch something as a document opens: a picture, template or text kept elsewhere.
FETCHED = re.compile(rb'INCLUDEPICTURE|INCLUDETEXT|\\\*\\template|\\objautlink|\\objupdate|DDEAUTO', re.I)
OUTSIDE = re.compile(rb'<Relationship\b[^>]*TargetMode\s*=\s*["\']External["\'][^>]*>', re.I)
_CONVERT_LOCK = threading.Lock()  # one Word or LibreOffice at a time: neither likely runs two conversions at once


@dataclass
class Pages:
    images: list[bytes] = field(default_factory=list)  # JPEG
    shown: str = ''  # what the pictures cover, e.g. "pages 2-5 of 12"
    notes: list[str] = field(default_factory=list)


def parse_pages(text: str, count: int) -> tuple[list[int], list[str]]:
    """Page numbers from "3", "2-5" or "1, 4, 7-9", in the order given, without repeats, and a note for any past the
    end. Raises ValueError with a plain message the agent reads."""
    wanted: list[int] = []
    past: list[str] = []
    for part in (text or '').replace(' ', '').split(','):
        if not part:
            continue
        first, dash, last = part.partition('-')
        try:
            a, b = int(first), int(last if dash else first)
        except ValueError:
            raise ValueError(f'"{text}" is not a page list; write pages like "3", "2-5" or "1, 4, 7-9".') from None
        if a < 1 or b < a:
            raise ValueError(f'"{part}" is not a page range; pages count from 1.')
        if b > count:
            past.append(part)
        wanted += [p for p in range(a, min(b, count) + 1) if p not in wanted]
    if past and not wanted:
        raise ValueError(f'This document has {count} page(s); "{text}" is past the end.')
    notes = [f'This document has {count} page(s), so {", ".join(past)} reached past the end.'] if past else []
    return wanted or list(range(1, count + 1)), notes


def _encode(image: Image.Image) -> bytes:
    """A page or picture as a JPEG: a third fewer bytes than PNG for a scan, in every later request of the run. The
    model counts a picture by its pixels, so this saves bytes on the way, not tokens."""
    out = io.BytesIO()
    image.convert('RGB').save(out, 'JPEG', quality=85)
    return out.getvalue()


def _fit(width: float, height: float, short: int) -> float:
    """The scale that makes the short side `short` pixels, without the long side passing the model's limit."""
    return min(short / max(min(width, height), 1), MODEL_LONG_SIDE / max(width, height, 1))


def _quarters(image: Image.Image) -> list[Image.Image]:
    """Top left, top right, bottom left, bottom right, overlapping a little."""
    w, h = image.size
    dx, dy = round(w * OVERLAP), round(h * OVERLAP)
    return [image.crop((x1, y1, x2, y2)) for y1, y2 in ((0, h // 2 + dy), (h // 2 - dy, h))
            for x1, x2 in ((0, w // 2 + dx), (w // 2 - dx, w))]  # fmt: skip


def _overview(pages: list[tuple[int, Image.Image]]) -> bytes:
    """Pages side by side on one picture, each with its number in a corner."""
    cell_w = MODEL_LONG_SIDE // OVERVIEW_COLUMNS
    cell_h = round(cell_w * 1.42)  # an A4 page's shape; other shapes fit inside it
    rows = -(-len(pages) // OVERVIEW_COLUMNS)
    sheet = Image.new('RGB', (cell_w * min(len(pages), OVERVIEW_COLUMNS), cell_h * rows), '#e5e7eb')
    pen, font = ImageDraw.Draw(sheet), ImageFont.load_default(size=28)
    for i, (number, page) in enumerate(pages):
        page = page.copy()
        page.thumbnail((cell_w - 12, cell_h - 12))
        x, y = (i % OVERVIEW_COLUMNS) * cell_w + 6, (i // OVERVIEW_COLUMNS) * cell_h + 6
        sheet.paste(page, (x, y))
        pen.rectangle((x, y, x + 54, y + 36), fill='#111827')
        pen.text((x + 8, y + 2), str(number), fill='white', font=font)
    return _encode(sheet)


def _pictures(count: int, render, pages: str, detail: str) -> Pages:
    """Pictures of the pages asked for at the level of detail asked for. `render(number, short)` draws one page with
    its short side about `short` pixels; PDF pages and the frames of a picture file both come through it."""
    wanted, notes = parse_pages(pages, count)
    result = Pages(notes=notes)
    if detail == 'overview':
        shown = wanted[: OVERVIEW_COLUMNS * OVERVIEW_ROWS * MAX_PICTURES]
        drawn = [(n, render(n, MODEL_LONG_SIDE // OVERVIEW_COLUMNS)) for n in shown]
        per = OVERVIEW_COLUMNS * OVERVIEW_ROWS
        result.images = [_overview(drawn[i : i + per]) for i in range(0, len(drawn), per)]
        result.shown = f'pages {_runs(shown)} of {count}, small, numbered in the top left corner'
    elif detail == 'close':
        shown = wanted[:1]
        # Each quarter's short side reaches what the model reads, so the page is read at twice the normal size.
        result.images = [_encode(q) for q in _quarters(render(shown[0], MODEL_SHORT_SIDE * 2))]
        result.shown = (f'page {shown[0]} of {count}, enlarged, in four quarters: top left, top right, '
                        'bottom left, bottom right')  # fmt: skip
    else:
        shown = wanted[:MAX_PICTURES]
        result.images = [_encode(render(n, MODEL_SHORT_SIDE)) for n in shown]
        result.shown = f'page{"s" if len(shown) > 1 else ""} {_runs(shown)} of {count}'
    left = [p for p in wanted if p not in shown]
    if left and (detail != 'close' or pages.strip()):  # a close look at the first page needs no list of the rest
        many = len(left) > 1
        result.notes.append(
            f'Page{"s" if many else ""} {_runs(left)} {"are" if many else "is"} not shown; ask for '
            f'{"them" if many else "it"} with pages.'
        )
    return result


def pdf(path: Path, pages: str = '', detail: str = 'normal') -> Pages:
    """Pictures of a PDF's pages. PDFium is taken one page at a time, so a long look never keeps the person's own
    page previews waiting."""
    import pypdfium2 as pdfium

    with PDF_LOCK:
        document = pdfium.PdfDocument(path)
    try:

        def render(number: int, short: int) -> Image.Image:
            with PDF_LOCK:
                page = document[number - 1]
                try:
                    width, height = page.get_size()
                    bitmap = page.render(scale=_fit(width, height, short))
                    try:
                        return bitmap.to_pil().convert('RGB')
                    finally:
                        bitmap.close()
                finally:
                    page.close()

        with PDF_LOCK:
            count = len(document)
        return _pictures(count, render, pages, detail)
    finally:
        with PDF_LOCK:
            document.close()


def _flat(frame: Image.Image) -> Image.Image:
    """The frame on white, as a page shows it: a see-through part is not turned black."""
    if frame.mode in ('RGBA', 'LA', 'PA') or 'transparency' in frame.info:
        frame = frame.convert('RGBA')
        white = Image.new('RGB', frame.size, 'white')
        white.paste(frame, mask=frame.getchannel('A'))
        return white
    return frame.convert('RGB')


def image(path: Path, pages: str = '', detail: str = 'normal') -> Pages:
    """A picture file, each frame a page (a scanned TIFF often holds several), made smaller when large. Only the
    frames shown are read, one at a time. Only a close look enlarges, and at most MAX_ENLARGE times."""
    with Image.open(path) as opened:
        count = getattr(opened, 'n_frames', 1)
        w, h = opened.size

        def render(number: int, short: int) -> Image.Image:
            opened.seek(number - 1)
            frame = _flat(opened)
            scale = min(MAX_ENLARGE if short > MODEL_SHORT_SIDE else 1, _fit(*frame.size, short))
            if scale == 1:
                return frame
            size = (max(1, round(frame.width * scale)), max(1, round(frame.height * scale)))
            return frame.resize(size, Image.LANCZOS)

        if count > 1:
            return _pictures(count, render, pages, detail)
        if detail == 'close':
            return Pages([_encode(q) for q in _quarters(render(1, MODEL_SHORT_SIDE * 2))],
                         f'{w}x{h} pixels, enlarged, in four quarters: top left, top right, bottom left, bottom right')  # fmt: skip
        return Pages([_encode(render(1, MODEL_SHORT_SIDE))], f'{w}x{h} pixels')


# Word to PDF ---------------------------------------------------------------------------------------------------------

_WORD_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$word = New-Object -ComObject Word.Application
$word.Visible = $false
$word.DisplayAlerts = 0
$word.AutomationSecurity = 3  # macros off: Word started this way would otherwise run a document's own macros
try {
  # Read-only, and a dummy password so a protected file fails at once instead of waiting on a hidden dialog.
  $doc = $word.Documents.Open($env:DA_SOURCE, $false, $true, $false, 'x', 'x')
  try { $doc.ExportAsFixedFormat($env:DA_TARGET, 17) } finally { $doc.Close(0) }
} finally { $word.Quit() }
"""


def _reaches_out(data: bytes) -> bool:
    """Whether opening this Word document could fetch something from outside it. Such a fetch would leave from this
    computer, not from the sandbox, and could carry the document's contents or the person's sign-in with it. A
    plain web link is not fetched until someone clicks it."""
    try:
        with zips.opened(data) as archive:
            for info in archive.infolist():
                if not info.filename.lower().endswith(('.rels', '.xml')):
                    continue
                part = zips.read(archive, info, zips.ALWAYS_FINE)
                links = OUTSIDE.findall(part) if info.filename.lower().endswith('.rels') else ()
                if any(b'/hyperlink"' not in link.lower().replace(b"'", b'"') for link in links) or FETCHED.search(part):
                    return True
        return False
    except zipfile.BadZipFile:  # .doc and .rtf: a .doc keeps its text with a zero after each letter
        return bool(FETCHED.search(data) or FETCHED.search(data.replace(b'\0', b'')))
    except zips.Refused:
        return True


def _environment() -> dict[str, str]:
    """This app's environment without its keys, for a program that opens other people's documents."""
    return {name: value for name, value in os.environ.items() if not re.search('KEY|TOKEN|SECRET|PASS|CREDENTIAL', name, re.I)}


def _soffice() -> str | None:
    found = shutil.which('soffice') or shutil.which('libreoffice')
    if found:
        return found
    for candidate in (r'C:\Program Files\LibreOffice\program\soffice.exe',
                      r'C:\Program Files (x86)\LibreOffice\program\soffice.exe',
                      '/Applications/LibreOffice.app/Contents/MacOS/soffice'):  # fmt: skip
        if Path(candidate).exists():
            return candidate
    return None


def _with_libreoffice(program: str, source: Path, target: Path) -> None:
    with tempfile.TemporaryDirectory() as work:
        # Its own settings folder, so a LibreOffice the person has open does not swallow the request.
        profile = Path(work, 'profile').as_uri()
        subprocess.run([program, f'-env:UserInstallation={profile}', '--headless', '--convert-to', 'pdf',
                        '--outdir', work, str(source)], check=True, capture_output=True, timeout=CONVERT_SECONDS,
                       env=_environment())  # fmt: skip
        made = Path(work, source.stem + '.pdf')
        if not made.exists():
            raise RuntimeError('LibreOffice made no PDF.')
        shutil.move(made, target)


def _with_word(source: Path, target: Path) -> None:
    # The paths travel as environment values, never inside the script, so no file name can change what it runs.
    env = {**_environment(), 'DA_SOURCE': str(source.resolve()), 'DA_TARGET': str(target.resolve())}
    subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', _WORD_SCRIPT], check=True,
                   capture_output=True, timeout=CONVERT_SECONDS, env=env)  # fmt: skip
    if not target.exists():
        raise RuntimeError('Word made no PDF.')


def _word_installed() -> bool:
    if platform.system() != 'Windows':
        return False
    import winreg

    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r'Word.Application\CLSID'))
        return True
    except OSError:
        return False


def word_to_pdf(source: Path, folder: Path) -> Path:
    """The Word document as a PDF, kept in `folder` by its content so the same file is converted once. Raises
    ValueError with a plain message when this machine has nothing that can do it."""
    data = source.read_bytes()
    if _reaches_out(data):
        raise ValueError(f'{source.name} links to a picture, template or text outside itself, so its pages are not drawn '
                         'on this machine. Read its text with python-docx instead.')  # fmt: skip
    digest = hashlib.sha256(data).hexdigest()[:16]
    target = folder / f'{source.stem}-{digest}.pdf'
    if target.exists():
        return target
    folder.mkdir(parents=True, exist_ok=True)
    program = _soffice()
    # Made under another name and renamed when whole, so a stopped conversion never leaves a broken PDF to reuse.
    partial = target.with_name(target.stem + '.partial.pdf')
    with _CONVERT_LOCK:
        if target.exists():  # made while this one waited its turn
            return target
        try:
            if program:
                _with_libreoffice(program, source, partial)
            elif _word_installed():
                _with_word(source, partial)
            else:
                raise ValueError(f'{source.name}: Word pages cannot be drawn on this machine, which has neither '
                                 'Microsoft Word nor LibreOffice. Read its text with python-docx instead.')  # fmt: skip
        except subprocess.TimeoutExpired:
            raise ValueError(f'{source.name} took over {CONVERT_SECONDS} seconds to turn into a PDF; read its text '
                             'with python-docx instead.') from None  # fmt: skip
        except (subprocess.CalledProcessError, RuntimeError, OSError) as error:
            raise ValueError(f'{source.name} could not be turned into a PDF to draw its pages ({type(error).__name__}); '
                             'read its text with python-docx instead.') from None  # fmt: skip
        os.replace(partial, target)
    return target
