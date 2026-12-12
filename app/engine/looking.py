"""The agent looks at a file as a person would see it: a sheet drawn as Excel shows it (app/sheet_picture.py), the
pages of a PDF or Word document, or a picture (app/page_picture.py).

- look_at_file: the agent asks for pictures of any file in its sandbox, its packet and template as well as its own
  outputs, at the level of detail it needs
- before finishing: the first save that passes every check also shows the top of each deliverable (the sheet the
  agent wrote most rows on) and the rows around its totals, so the agent sees what the person receiving it will
  see before it hands it over (a Settings
  page switch)

Each picture costs the model roughly a thousand tokens or two to read; the run record notes the cost.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import re
import zipfile
from pathlib import Path, PurePosixPath

from agents import ToolOutputImage, ToolOutputText

from .. import page_picture
from ..sheet_picture import Picture, draw, tokens
from .checks import RECORD_FILES, WORKBOOKS
from .totals import work_out

DATA_DIR = '/mnt/data'
OUTPUT_DIR = '/mnt/data/outputs'
MAX_PICTURES = page_picture.MAX_PICTURES  # per call: each one travels in every later request of the run
BEFORE_FINISH_BOOKS = 2  # workbooks shown before finishing
AROUND_TOTAL = (8, 3)  # rows shown above and below the last total


def _url(picture: bytes) -> str:
    kind = 'jpeg' if picture.startswith(b'\xff\xd8') else 'png'  # a large scan or photo is sent as a JPEG
    return f'data:image/{kind};base64,' + base64.b64encode(picture).decode()


def _sandbox_path(file: str) -> str:
    """The file's full path in the sandbox: a path under /mnt/data as given, anything else under the outputs
    folder."""
    name = file.strip()
    if name.startswith(DATA_DIR + '/'):
        path = PurePosixPath(name)
    elif '/' in name.lstrip('/'):  # a path like "packet/2025/old.xlsx" is under /mnt/data, as the code sees it
        path = PurePosixPath(f'{DATA_DIR}/{name.lstrip("/")}')
    else:
        path = PurePosixPath(f'{OUTPUT_DIR}/{name.lstrip("/")}')
    if not name or '..' in path.parts or path.as_posix() in (DATA_DIR, OUTPUT_DIR):
        raise ValueError(f'"{file}" is not a file under {DATA_DIR}/.')
    return path.as_posix()


def _items(path: Path, label: str, sheet: str | None, cells: str | None, room: int, zoom: bool = False) -> tuple[list, int, Picture]:
    """The pictures of one sheet as tool output items, with the text that goes with them."""
    picture = draw(path, sheet or None, cells or None, max_tiles=room, zoom=zoom)
    head = f'{label}, sheet "{picture.sheet}"'
    if picture.tiles:
        head += ' (' + ', '.join(picture.tiles) + ')'
    if picture.zoom > 1:
        head += f', enlarged {picture.zoom} times'
    lines = [head + '.']
    if zoom and picture.zoom == 1:
        lines.append('Too large to enlarge; ask for a smaller block of cells to see it close.')
    if picture.notes:
        lines.append('Not shown: ' + ' '.join(picture.notes))
    items = [ToolOutputText(text=' '.join(lines))]
    items += [ToolOutputImage(image_url=_url(png), detail='high') for png in picture.images]
    return items, sum(tokens(png) for png in picture.images), picture


def _pages_items(local: Path, label: str, part: str, detail: str, convert_to: Path) -> tuple[list, int]:
    """Pictures of a PDF or Word document's pages, or of a picture file, with the text that goes with them."""
    suffix = local.suffix.lower()
    if suffix in page_picture.IMAGES:
        drawn = page_picture.image(local, part, detail)
    else:
        pdf = page_picture.word_to_pdf(local, convert_to) if suffix in page_picture.WORD else local
        drawn = page_picture.pdf(pdf, part, detail)
    text = f'{label}, {drawn.shown}.' + (' Not shown: ' + ' '.join(drawn.notes) if drawn.notes else '')
    items = [ToolOutputText(text=text)]
    items += [ToolOutputImage(image_url=_url(png), detail='high') for png in drawn.images]
    return items, sum(tokens(png) for png in drawn.images)


def _from_packet(job, path: str) -> bytes | None:
    """A packet file's bytes from the copy on this machine, which saves a download from the sandbox (about 5 seconds
    each). None for anything else: outputs, files the agent made, or a path the packet does not have."""
    files = getattr(job, 'files', None)
    zip_path = getattr(job, 'zip_path', None)
    if not files or zip_path is None or not path.startswith(DATA_DIR + '/packet/'):
        return None
    name = path.removeprefix(DATA_DIR + '/packet/')
    by_path = {f['path']: f for f in files}
    entry = by_path.get(name) or by_path.get(name.partition('/')[2])  # extracted with the zip's top folder kept
    if entry is None:
        return None
    try:
        if entry.get('local'):  # added during the run, kept on this machine
            return Path(entry['local']).read_bytes()
        with zipfile.ZipFile(zip_path) as archive:
            return archive.read(entry['member'])
    except (OSError, KeyError, zipfile.BadZipFile):
        return None


def _from_outputs(job, path: str) -> bytes | None:
    """An output file's bytes from this machine when no script has run since the last copy, saving a sandbox download."""
    if not getattr(job, 'outputs_copied', False) or not path.startswith(OUTPUT_DIR + '/'):
        return None
    store = getattr(job, 'store', None)
    if store is None:
        return None
    root = store.outputs.resolve()
    local = (root / path.removeprefix(OUTPUT_DIR + '/')).resolve()
    if root not in local.parents or not local.is_file():
        return None
    try:
        return local.read_bytes()
    except OSError:
        return None


async def look(job, file: str, sheet: str = '', part: str = '', detail: str = 'normal') -> list:
    """Pictures of one file as it is now in the sandbox, for the look_at_file tool."""
    path = _sandbox_path(file)
    label = path.removeprefix(OUTPUT_DIR + '/')
    suffix = PurePosixPath(path).suffix.lower()
    detail = (detail or 'normal').strip().lower()
    if detail not in page_picture.DETAILS:
        return [ToolOutputText(text=f'detail is one of {", ".join(page_picture.DETAILS)}, not "{detail}".')]
    if suffix not in WORKBOOKS | page_picture.WORD | page_picture.IMAGES | {'.pdf'}:
        return [ToolOutputText(text=f'{label} cannot be drawn: pictures are made of workbooks (.xlsx, .xlsm), PDFs, '
                                    'Word documents and picture files. Read this one with code.')]  # fmt: skip
    try:
        data = await asyncio.to_thread(_from_packet, job, path)
        if data is None:
            data = await asyncio.to_thread(_from_outputs, job, path)
        if data is None:
            data = await job.main.download(path)
    except FileNotFoundError:
        return [ToolOutputText(text=f'{path} is not in the sandbox. Check the path; files your code made or '
                                    'extracted are under /mnt/data/.')]  # fmt: skip
    folder = job.store.dir / 'looks'
    # Each sandbox path gets its own folder, named from the whole path, so two files with the same name never share
    # a copy; the file keeps its own name inside it, which the drawer's messages use.
    where = PurePosixPath(path)
    own = hashlib.sha256(path.encode()).hexdigest()[:12]
    local = folder / own / re.sub(r'[<>:"|?*\\]', '_', where.name)
    await asyncio.to_thread(local.parent.mkdir, parents=True, exist_ok=True)
    await asyncio.to_thread(local.write_bytes, data)
    try:
        if suffix in WORKBOOKS:
            close = detail == 'close'
            items, cost, picture = await asyncio.to_thread(_items, local, label, sheet, part, MAX_PICTURES, close)
            extra = f' Sheets in this workbook: {", ".join(picture.sheets)}.'
            if detail == 'overview':
                extra += ' A sheet has no overview of its own: this is the normal picture.'
            items[0] = ToolOutputText(text=items[0].text + extra)
        else:
            items, cost = await asyncio.to_thread(_pages_items, local, label, part, detail, folder / 'as_pdf')
    except ValueError as error:
        return [ToolOutputText(text=str(error))]
    except Exception as error:  # noqa: BLE001 - a damaged file gets a plain answer the agent can act on
        return [ToolOutputText(text=f'{label} could not be drawn ({type(error).__name__}: {error}'[:300] + ').')]
    job.store.event('file.looked', file=label, sheet=sheet or None, part=part or None, detail=detail,
                    pictures=len(items) - 1, tokens=cost)  # fmt: skip
    return items


def _last_total_row(path: Path, sheet: str) -> int | None:
    try:
        found = work_out(path)
    except Exception:  # noqa: BLE001 - no totals to show is not a reason to show nothing
        return None
    rows = [int(re.sub(r'\D', '', t['cell'])) for t in found.totals if t['sheet'] == sheet]
    return max(rows, default=None)


def _before_finish(outputs: Path, names: list[str], sheets: dict[str, str]) -> tuple[list, int, list[str]]:
    """The top of the sheet of each workbook the agent wrote most rows on (sheets; else the first visible one), and
    the rows around its last total when they are further down. Also returns the workbooks not shown."""
    items, cost, pictures, shown_books = [], 0, 0, set()
    for name in names[:BEFORE_FINISH_BOOKS]:
        path = outputs / name
        try:
            first, spent, picture = _items(path, f'{name}, top', sheets.get(name), '1:30', 1)
            sheet = picture.sheet
            parts = [(first, spent)]
            last = _last_total_row(path, sheet)
            if last and last > 30:
                above, below = AROUND_TOTAL
                parts.append(_items(path, f'{name}, around its totals', sheet, f'{last - above}:{last + below}', 1)[:2])
        except Exception:  # noqa: BLE001 - a picture that cannot be drawn never fails the save
            continue
        for shown, spent in parts:
            if pictures + len(shown) - 1 > MAX_PICTURES:
                break
            items += shown
            cost += spent
            pictures += len(shown) - 1
            shown_books.add(name)
    return items, cost, [name for name in names if name not in shown_books]


async def before_finish(job, check: dict) -> list:
    """Pictures of the deliverables for the first save that passes every check, when the setting is on."""
    if not (job.look_before_finish and check.get('passed')) or job.looked_before_finish:
        return []
    job.looked_before_finish = True
    outputs = job.store.outputs
    if job.spec.deliverables:
        names = [d.name for d in job.spec.deliverables if (outputs / d.name).exists()]
    else:
        names = sorted(p.relative_to(outputs).as_posix() for p in outputs.rglob('*')
                       if p.is_file() and p.suffix.lower() in WORKBOOKS and p.name not in RECORD_FILES)  # fmt: skip
    items, cost, left = await asyncio.to_thread(_before_finish, outputs, names, check.get('main_sheets') or {})
    pictures = sum(isinstance(i, ToolOutputImage) for i in items)
    if not pictures:
        return []
    job.store.event('outputs.pictured', pictures=pictures, tokens=cost)
    intro = ToolOutputText(
        text='The checks passed. Before you finish, look at these pictures of your deliverables as the person '
        'receiving them will see them in Excel: headers, widths (#### means a number does not fit its column), '
        'number and date formats, totals, borders (gridlines are left out, so every line is a real border). Fix what looks wrong, save again, and look at anything else '
        'with look_at_file.'
        + (f' Not shown here, so look at them with look_at_file: {", ".join(left)}.' if left else '')
    )
    return [intro, *items]
