"""Comments a user pins to exact spots on a job's files, sent to the agent together as one round.

The browser says only where each comment points (a cell, a place on a page, a line) and what it says. Everything
the agent then sees is built here from the files themselves: what is at that spot now, and for pages and images a
picture with numbered pins. Each round keeps a folder under <job>/feedback/round-NN/:

  round.json   the comments, where each points, and the exact message the agent received
  pins/        the pictures sent with the message
  before/      the outputs as they were when the comments were made
  report.json  what changed where the comments asked, and what else changed since

The agent answers each comment with its save (what it changed, or why it left the spot as it was). Answers are kept
on the job's own entry for the round, as {"answers": {"1": "...", "2": "..."}}, next to the code's verdict in the
report: the answer explains, and the verdict says whether the spot changed.

A reply is a comment like any other, sent as a new round, with "reply_to" naming the comment it answers ("1.2"). It
points at that comment's spot, and the agent reads the earlier comment and answer with it. Resolving a comment
("resolved": [2, 3] on the round's entry) only tidies the screen; the agent is never told.

The copy in before/ is what makes the report possible: after the agent saves, its outputs are compared with it.
A round is "saving" while it is being written, "sent" once queued for the agent, "delivered" when a run has read it,
and "done" when that run finished its work and the final report was kept.
"""

from __future__ import annotations

import csv
import difflib
import functools
import hashlib
import io
import json
import re
import shutil
from pathlib import Path

from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string

from . import books, clients, preview, versioned
from .cleaning import now
from .engine.checks import DOCUMENT_MAP, PROVENANCE
from .files import atomic_json, within

MAX_COMMENTS = 50
MAX_TEXT = 2000
MAX_ANSWER = 1000  # characters in the agent's answer to one comment
MAX_PICTURES = 8  # pages or images with pins in one round; each is sent to the model on every later turn
MAX_IMAGE_PIXELS = 40_000_000  # a picture larger than this is refused before it is opened in full
SHOWN = 200  # characters of a cell or line quoted back to the agent
LISTED = 30  # changes outside the commented spots that are listed one by one
CELL = re.compile(r'[A-Z]{1,3}[1-9][0-9]{0,6}')
CELLS = re.compile(rf'({CELL.pattern})(?::({CELL.pattern}))?')  # one cell, or a block such as C3:E5
MAX_BLOCK = 1000  # cells in one commented block
PIN_COLOUR = (47, 111, 219)
CAPTION = 44  # pixels of white above each picture, holding its name
NOT_COMPARED = ('processing_summary.txt',)  # written by the app when a run ends, not by the agent
# The agent's own records of its work. It is meant to update them whenever it changes anything, so a change to one
# is reported only when a comment pointed at it, never as something that changed elsewhere.
RECORDS = (DOCUMENT_MAP, PROVENANCE, 'notes.md')


def _short(value) -> str:
    text = '' if value is None else str(preview._cell(value))
    return text if len(text) <= SHOWN else text[:SHOWN] + '…'


def quoted(text) -> str:
    """Text from a file or a person as one quoted line, so nothing in it can pass for another comment."""
    return json.dumps('' if text is None else str(text), ensure_ascii=False)


def _row_column(cell: str) -> tuple[int, int]:
    letters, row = coordinate_from_string(cell)
    return row, column_index_from_string(letters)


def _block(cell: str) -> list[tuple[int, int]]:
    """Every (row, column) of a commented cell or block, row by row."""
    first, _, last = cell.partition(':')
    (r1, c1), (r2, c2) = _row_column(first), _row_column(last or first)
    return [(r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]


def cells_spot(spot: dict) -> str:
    """The commented cell (D4) or block (C3:E5), checked and written top-left to bottom-right."""
    m = CELLS.fullmatch(str(spot.get('cell') or '').upper())
    if not m:
        raise ValueError('a comment on a sheet needs a cell such as D4, or a block such as C3:E5')
    (r1, c1), (r2, c2) = _row_column(m.group(1)), _row_column(m.group(2) or m.group(1))
    top, bottom, left, right = min(r1, r2), max(r1, r2), min(c1, c2), max(c1, c2)
    if (bottom - top + 1) * (right - left + 1) > MAX_BLOCK:
        raise ValueError(f'a comment can cover at most {MAX_BLOCK} cells')
    first = f'{get_column_letter(left)}{top}'
    return first if (top, left) == (bottom, right) else f'{first}:{get_column_letter(right)}{bottom}'


def _block_text(cell: str, value_at) -> str:
    """What a cell holds, or for a block its filled cells as "C3: 8450.5; D3: 676.04", cut short."""
    if ':' not in cell:
        return _short(value_at(_row_column(cell)))
    filled = [(f'{get_column_letter(c)}{r}', value_at((r, c))) for r, c in _block(cell)]
    text = '; '.join(f'{at}: {preview._cell(v)}' for at, v in filled if v not in (None, ''))
    return text if len(text) <= SHOWN * 3 else text[: SHOWN * 3] + '…'


def _spot_on_page(spot: dict) -> tuple[float, float, float, float]:
    """Where on a page or picture a comment points, as shares of its width and height: a point (no size), or the
    box the person drew from x, y across w and down h."""
    x, y, w, h = spot.get('x'), spot.get('y'), spot.get('w') or 0, spot.get('h') or 0
    if not all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in (x, y, w, h)) or x + w > 1.0001 or y + h > 1.0001:
        raise ValueError('a comment on a page or picture needs a position inside it')
    return float(x), float(y), float(w), float(h)


def _page_words(x: float, y: float, w: float, h: float) -> str:
    if w or h:
        return f'the area from about {x:.0%} to {x + w:.0%} across and {y:.0%} to {y + h:.0%} down'
    return f'about {x:.0%} across and {y:.0%} down'


def locate(root: Path, spots: list[dict]) -> list[dict]:
    """Check where each comment points and read what is there now. Returns one entry per comment: path, kind
    ('cell', 'page', 'image' or 'line'), the spot's own fields, "where" in words and "now", the current content.
    Raises ValueError naming the first comment whose spot does not exist."""
    found = []
    for number, spot in enumerate(spots, 1):
        try:
            found.append(_locate_one(root, spot))
        except ValueError as error:
            raise ValueError(f'Comment {number}: {error}') from None
        except Exception:
            raise ValueError(f'Comment {number}: the file could not be read at that spot') from None
    # Workbook cells are read in one pass per sheet: a sheet opened for reading is walked from the top each time.
    wanted: dict[tuple[str, str], list[dict]] = {}
    for entry in found:
        if entry['kind'] == 'cell' and 'sheet' in entry:
            wanted.setdefault((entry['path'], entry['sheet']), []).append(entry)
    for (relative, sheet), entries in wanted.items():
        values = _read_cells(preview.job_file(root, relative), sheet, {at for e in entries for at in _block(e['cell'])})
        for entry in entries:
            entry['now'] = _block_text(entry['cell'], values.get)
    return found


def _read_cells(path: Path, sheet: str, cells: set[tuple[int, int]]) -> dict[tuple[int, int], object]:
    """The values of some cells of one sheet. A formula a program wrote has no stored result, so its text stands
    in, as in the preview."""
    rows = {r for r, _ in cells}
    box = {'min_row': min(rows), 'max_row': max(rows), 'values_only': True}
    found: dict[tuple[int, int], object] = {}
    for data_only in (False, True):  # the stored results, read second, win where there are any
        book = books.read_only(path, data_only=data_only)
        try:
            for r, row in enumerate(book[sheet].iter_rows(**box), box['min_row']):
                for c, value in enumerate(row, 1):
                    if (r, c) in cells and value is not None:
                        found[(r, c)] = value
        finally:
            book.close()
    return found


def _locate_one(root: Path, spot: dict) -> dict:
    relative = str(spot.get('path') or '')
    if spot.get('whole') and relative == 'outputs':  # a note that names none of the files: the agent knows which it meant
        return {'path': relative, 'kind': 'file', 'whole': True, 'where': 'no one file or cell', 'now': None}
    try:
        path = preview.job_file(root, relative)
    except (ValueError, FileNotFoundError):
        raise ValueError("the file is not one of this run's files") from None
    if spot.get('whole'):  # a note of the agent's that has no place on a sheet (app/notes.py)
        return {'path': relative, 'kind': 'file', 'whole': True, 'where': 'the file as a whole', 'now': None}
    kind = path.suffix.lower()
    if kind in preview.SHEETS or kind == '.csv':
        cell = cells_spot(spot)
        named = f'cells {cell}' if ':' in cell else f'cell {cell}'
        if kind == '.csv':
            rows = list(csv.reader(io.StringIO(preview._text(path))))
            now = _block_text(cell, lambda at: _csv_value(rows, at))
            return {'path': relative, 'kind': 'cell', 'cell': cell, 'where': named, 'now': now}
        book = books.read_only(path)
        try:
            names = book.sheetnames
        finally:
            book.close()
        sheet = spot.get('sheet') or names[0]
        if sheet not in names:
            raise ValueError(f'there is no sheet named "{sheet}"')
        return {'path': relative, 'kind': 'cell', 'sheet': sheet, 'cell': cell, 'where': f'sheet "{sheet}", {named}', 'now': ''}  # fmt: skip
    if kind == '.pdf':
        import pypdfium2 as pdfium

        x, y, w, h = _spot_on_page(spot)
        page = spot.get('page')
        with preview.PDF_LOCK, pdfium.PdfDocument(path) as document:
            pages = len(document)
        if not isinstance(page, int) or not 1 <= page <= pages:
            raise ValueError(f'the file has {pages} page(s)')
        where = f'page {page}, {_page_words(x, y, w, h)}'
        return {'path': relative, 'kind': 'page', 'page': page, 'x': x, 'y': y, 'w': w, 'h': h, 'where': where, 'now': None}  # fmt: skip
    if kind in preview.IMAGES:
        from PIL import Image

        x, y, w, h = _spot_on_page(spot)
        with Image.open(path) as image:  # reads the size only; nothing is unpacked yet
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise ValueError('the picture is too large to comment on')
        where = f'{_page_words(x, y, w, h)} the picture'
        return {'path': relative, 'kind': 'image', 'x': x, 'y': y, 'w': w, 'h': h, 'where': where, 'now': None}
    if kind in preview.TEXT or kind == '.docx':
        lines = (preview._docx(path) if kind == '.docx' else preview._text(path)).split('\n')
        line = spot.get('line')
        if not isinstance(line, int) or not 1 <= line <= len(lines):
            raise ValueError(f'the file has {len(lines)} line(s)')
        return {'path': relative, 'kind': 'line', 'line': line, 'where': f'line {line}', 'now': _short(lines[line - 1])}
    raise ValueError('this kind of file cannot take a comment')


def pin_pictures(root: Path, number: int, entries: list[dict]) -> dict[str, bytes]:
    """One picture per page or image that has comments in round `number`: the page under a line that names the
    picture and what it shows, with each comment's number drawn where it points. Sets each entry's "picture"."""
    from PIL import Image, ImageDraw, ImageFont

    grouped: dict[tuple, list[dict]] = {}
    for entry in entries:
        if entry['kind'] in ('page', 'image'):
            grouped.setdefault((entry['path'], entry.get('page')), []).append(entry)
    if len(grouped) > MAX_PICTURES:
        raise ValueError(f'These comments are on {len(grouped)} different pages or pictures. Send at most {MAX_PICTURES} at a time.')  # fmt: skip
    made = {}
    for index, ((relative, page), pins) in enumerate(grouped.items(), 1):
        name = f'round-{number:02d}-picture-{index:02d}.png'
        if page is not None:
            image = Image.open(io.BytesIO(preview.page_png(root, relative, page)))
        else:
            image = Image.open(preview.job_file(root, relative))
        image.thumbnail((preview.PAGE_PIXELS, preview.PAGE_PIXELS))
        sheet = Image.new('RGB', (image.width, image.height + CAPTION), 'white')
        sheet.paste(image.convert('RGB'), (0, CAPTION))
        draw = ImageDraw.Draw(sheet)
        caption = f'{name}: {relative}' + (f', page {page}' if page is not None else '')
        draw.text((8, CAPTION // 2), caption, fill='black', font=ImageFont.load_default(size=18), anchor='lm')
        radius = max(14, image.width // 60)
        font = ImageFont.load_default(size=radius * 1.3)
        for pin in pins:
            x, y = pin['x'] * image.width, pin['y'] * image.height + CAPTION
            if pin.get('w') or pin.get('h'):  # a drawn box: its outline, with the number on its top-left corner
                box = (x, y, x + pin['w'] * image.width, y + pin['h'] * image.height)
                draw.rectangle(box, outline=PIN_COLOUR, width=max(3, radius // 4))
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=PIN_COLOUR, outline='white', width=3)
            draw.text((x, y), str(pin['n']), fill='white', font=font, anchor='mm')
            pin['picture'] = name
        out = io.BytesIO()
        sheet.save(out, format='PNG')
        made[name] = out.getvalue()
    return made


def round_message(number: int, entries: list[dict], lessons: bool = False, client: str = '') -> str:
    """The comments as the agent reads them: one line each, with its file, its spot, what is there now and what the
    user wrote. What comes from a file or from the user is quoted, so it can only ever be read as content."""
    lines = [
        f'Round {number} of comments from the user, each at an exact spot in a file. Make the change each comment '
        'calls for, and whatever follows from it, such as a total; leave everything else as it is. The pin marks where '
        'the user was looking; the words decide how far a comment reaches. A comment that speaks of all, every or the '
        'whole table, or states a rule, reaches every place the same thing occurs, not only its pin: "remove all '
        'borders" pinned on one cell means every border of that table. After you save, '
        'save_outputs also returns comment_changes: which of these spots changed, and what else changed since these '
        'comments were made. With your save, pass answers: for every comment, by its number (e.g. '
        f'"{number}.1"), one or two plain sentences the user reads under their comment, saying what you changed, or why '
        "you left the spot as it was. Name cells as Sheet!B4 (or 'Sheet name'!B4) and files by their name. comment_changes "
        'lists any comment still unanswered. Where it shows that a spot did not change the way your answer says, '
        'fix the spot or correct the answer, and save again: the last answer you give is the one the user reads.'
    ]
    if lessons:
        lines[0] += (
            ' A comment can also show a lasting rule about how this user wants this kind of work done, one that '
            'would apply to later jobs as well. When it does, call remember with the comment and the rule, worded '
            'so that someone doing a different job of this kind could follow it, with the exact form wanted and an '
            'example where the comment gives one. A fix that is only about this '
            'file is not a lesson, and most comments are just fixes.'
        )
        if client:
            lines[0] += (
                f' Say where the rule belongs: scope "client" when it is about how {client} wants things, '
                '"playbook" when anyone doing this kind of work should follow it. Where the comment says where it '
                'is remembered, that place is used.'
            )
    if any(entry.get('note') for entry in entries):
        lines[0] += (
            ' These are the answers to notes you left for the user on your files: each comment is their answer to the '
            'note shown with it. Put it into effect at that spot and wherever else it bears, and say in its answer what '
            'you changed, figures included. If what the files show goes against an answer, say so in its answer.'
        )
    if any(given(entry['path']) for entry in entries):
        lines[0] += (
            ' You change only your outputs. A comment on a file you were given (a source file or the template) is a '
            'note or a question about that file, never a change to make to it, so leave that file as it is. Take a '
            'note into account wherever it bears on your outputs, and say in its answer what you did with it. Answer '
            'a question in its answer, from what the files show.'
        )
    if any(entry.get('picture') for entry in entries):
        lines[0] += (
            ' The pictures that come with this message show where the pins are. They are for you to look at; they '
            'are not files of this job, so leave them out of the outputs.'
        )
    for entry in entries:
        parts = [f'{number}.{entry["n"]} file: {entry["path"]}', f'spot: {entry["where"]}']
        if given(entry['path']):
            parts.append('a file you were given: a note or a question, not a change')
        if entry.get('picture'):
            parts.append(f'pin {entry["n"]} on picture {entry["picture"]}')
        if entry['now'] is not None:
            parts.append(f'there now: {quoted(entry["now"])}')
        if entry.get('note'):
            note = entry['note']
            at = f' (about {note["at"]})' if note.get('at') else ''
            parts.append(f'your note {note["n"]}{at}: {quoted(": ".join(filter(None, (note["title"], note["text"]))))}')
        if entry.get('earlier'):
            earlier = entry['earlier']
            answered = quoted(earlier['answer']) if earlier.get('answer') else 'nothing yet'
            parts.append(
                f'a reply to comment {entry["reply_to"]}: {quoted(earlier["text"])}, which you answered: {answered}'
            )
        parts.append(f'comment: {quoted(entry["text"])}')
        lines.append(' | '.join(parts))
    return '\n'.join(lines)


def given(relative: str) -> bool:
    """Whether a commented file is one the agent was given (an upload or the template), which it never edits,
    rather than one of its outputs."""
    return relative.partition('/')[0] != 'outputs'


SPOT_FIELDS = ('path', 'sheet', 'cell', 'page', 'x', 'y', 'w', 'h', 'line', 'whole')


def _replied(root: Path, job: dict, comments: list[dict]) -> list[dict | None]:
    """For each comment that replies to an earlier one: that comment's spot, text and the agent's answer, so the reply
    points where the comment did. Raises ValueError for a reply to a comment this run does not have."""
    found = []
    for number, comment in enumerate(comments, 1):
        name = comment.get('reply_to')
        if not name:
            found.append(None)
            continue
        round_number, _, n = str(name).partition('.')
        entry = next((r for r in job.get('feedback') or [] if str(r['number']) == round_number), None)
        try:
            record = json.loads((_folder(root, entry['number']) / 'round.json').read_text(encoding='utf-8'))
            earlier = next(c for c in record['comments'] if str(c['n']) == n)
        except (TypeError, OSError, ValueError, StopIteration):
            raise ValueError(f'Comment {number} replies to a comment this run does not have') from None
        found.append({'reply_to': f'{entry["number"]}.{earlier["n"]}', 'spot': {k: earlier[k] for k in SPOT_FIELDS if k in earlier},
                      'earlier': {'text': earlier['text'], 'answer': (entry.get('answers') or {}).get(n)}})  # fmt: skip
    return found


def _folder(root: Path, number: int) -> Path:
    return root / 'feedback' / f'round-{number:02d}'


def _compared(folder: Path) -> dict[str, Path]:
    """The files of an outputs folder (or a copy of one) that the agent wrote, by their path inside it."""
    if not folder.is_dir():
        return {}
    files = {p.relative_to(folder).as_posix(): p for p in folder.rglob('*') if p.is_file()}
    return {name: p for name, p in sorted(files.items()) if name not in NOT_COMPARED and not name.endswith('.pending')}


def create_round(store, job_id: str, round_id: str, comments: list[dict], also=None) -> dict:
    """Save one round of comments and queue it for the agent. The same round_id sent twice is one round: the
    second call returns the first with "duplicate" set. Raises ValueError, with words for the screen, when a
    comment's spot does not exist, the round cannot be stored, or a remembered comment cannot be added to the
    playbook; nothing is queued then and nothing is left behind. also(job, number) is called in the write that queues
    the round, for a caller that keeps its own record of what was sent (app/notes.py)."""
    root = store.path(job_id)
    replies = _replied(root, store.get(job_id), comments)
    # A reply points where its comment did, whatever spot the browser sent with it. A note keeps its own place, which
    # may have moved since (app/notes.py).
    spots = [
        {**{k: v for k, v in c.items() if k not in SPOT_FIELDS}, **r['spot']} if r and not c.get('note') else c
        for c, r in zip(comments, replies, strict=True)
    ]
    entries = [
        {'n': n, **spot, 'text': comment['text'].strip(), 'remember': bool(comment.get('remember')),
         'remember_to': comment.get('remember_to'), **({'note': comment['note']} if comment.get('note') else {}), **({k: reply[k] for k in ('reply_to', 'earlier')} if reply else {})}
        for n, (spot, comment, reply) in enumerate(zip(locate(root, spots), comments, replies, strict=True), 1)
    ]  # fmt: skip
    claim = {}

    def reserve(job):
        rounds = job.setdefault('feedback', [])
        claim['duplicate'] = next((r for r in rounds if r['id'] == round_id), None)
        if not claim['duplicate']:
            # Numbers are never reused, so a round that failed can never hand its folder to the next one.
            claim['number'] = job['feedback_rounds'] = job.get('feedback_rounds', 0) + 1
            rounds.append({'id': round_id, 'number': claim['number'], 'status': 'saving', 'comments': len(entries), 'created_at': now()})  # fmt: skip

    job = store.mutate(job_id, reserve)
    if claim['duplicate']:
        return {**claim['duplicate'], 'duplicate': True}
    number, folder = claim['number'], _folder(root, claim['number'])
    try:
        (folder / 'before').mkdir(parents=True)
        for name, source in _compared(root / 'outputs').items():
            (folder / 'before' / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, folder / 'before' / name)
        pictures = pin_pictures(root, number, entries)
        for name, data in pictures.items():
            (folder / 'pins').mkdir(exist_ok=True)
            (folder / 'pins' / name).write_bytes(data)
        # A job with a playbook can keep a lesson (app/lessons.py); the message says so only then. An answer to the
        # agent's own note is kept for next time only when the person says so on the note.
        asked = any(e.get('note') for e in entries)
        message = round_message(number, entries, lessons=bool((job.get('playbook') or {}).get('id')) and not asked,
                                client=(job.get('client') or {}).get('name', ''))
        record = {'id': round_id, 'number': number, 'created_at': now(), 'comments': entries, 'message': message,
                  'pictures': sorted(pictures), 'remembered_version': None}  # fmt: skip
        atomic_json(folder / 'round.json', record)
        # Last, because it is the one step that reaches outside this job.
        kept = _remember(store, job, round_id, number, entries)
        record['remembered_version'] = version = kept.get('playbook')
        record['remembered_client_version'] = client_version = kept.get('client')
        atomic_json(folder / 'round.json', record)
    except Exception as error:
        _drop(store, job_id, round_id, folder)
        if isinstance(error, ValueError):
            raise
        raise ValueError(f'The comments could not be saved ({type(error).__name__}). Try again in a moment.') from error
    images = [{'name': name, 'path': f'feedback/round-{number:02d}/pins/{name}'} for name in sorted(pictures)]
    sent = {}

    def send(job):
        entry = next(r for r in job['feedback'] if r['id'] == round_id)
        for reply in filter(None, replies):  # a reply opens its comment again
            at, n = (int(x) for x in reply['reply_to'].split('.'))
            for earlier in job['feedback']:
                if earlier['number'] == at and n in (earlier.get('resolved') or []):
                    earlier['resolved'] = [x for x in earlier['resolved'] if x != n]
        entry.update(status='sent', remembered_version=version, remembered_client_version=client_version)
        job['pending_messages'] = [*(job.get('pending_messages') or []), {'text': message, 'round': number, 'images': images}]  # fmt: skip
        if also:
            also(job, number)
        sent.update(entry)

    store.mutate(job_id, send)
    word = 'answer' if any(e.get('note') for e in entries) else 'comment'
    store.event(
        job_id, 'feedback.sent', f'{len(entries)} {word}{"" if len(entries) == 1 else "s"} sent to the agent',
        type='user', round=number, round_id=round_id, remembered_version=version,
        remembered_client_version=client_version,
        # With its spot, so the chat's card can open the file there.
        comments=[{k: e[k] for k in ('n', 'path', 'where', 'text', 'remember', 'remember_to', 'reply_to', 'note', *SPOT_FIELDS) if k in e} for e in entries],
    )  # fmt: skip
    return sent


def _drop(store, job_id: str, round_id: str, folder: Path) -> None:
    shutil.rmtree(folder, ignore_errors=True)
    store.mutate(job_id, lambda j: j.update(feedback=[r for r in j.get('feedback') or [] if r['id'] != round_id]))


def recover(store, job: dict) -> None:
    """Called when the app starts: a round still "saving" was cut off by the last shutdown and never reached the
    agent. Remove it, so the browser's retry of the same round is taken as new."""
    for entry in job.get('feedback') or []:
        if entry['status'] == 'saving':
            _drop(store, job['id'], entry['id'], _folder(store.path(job['id']), entry['number']))
            store.event(job['id'], 'feedback.dropped', 'Comments that were being saved when the app stopped were not sent. Send them again.', type='job', level='WARN', round=entry['number'])  # fmt: skip


def _remember(store, job: dict, round_id: str, number: int, entries: list[dict]) -> dict:
    """Add the comments marked "remember" to where each is kept: the job's playbook (the default) or its client's
    notes, one new version for each. Returns {"playbook": version, "client": version}, each only when added to. A
    round remembered once is never added twice. Every place is checked before any is written, so a round that
    cannot be kept in one place changes neither."""
    plan = {}
    for scope in clients.SCOPES:
        lines = [e['text'] for e in entries if e['remember'] and (e.get('remember_to') or 'playbook') == scope]
        if not lines:
            continue
        place = clients.where(store, job, scope)
        if not place:
            raise ValueError('This run has no client, so a comment can only be remembered in the playbook')
        books, target = place
        try:
            latest, history = books.get(target), books.versions(target)
        except KeyError:
            raise ValueError(f"This run's {books.label} no longer exists, so a comment cannot be remembered") from None
        # Found again by the job and the round's own id, not its number: a round cut off after this saved and sent
        # again is given a new number, and must still not add the same text twice.
        earlier = next((v for v in history if (v['detail'].get('job_id'), v['detail'].get('round_id')) == (job['id'], round_id)), None)  # fmt: skip
        if not earlier and len(latest['text'].rstrip()) + 2 + len('\n\n'.join(lines)) > versioned.MAX_TEXT:
            raise ValueError(f'The {books.text} of {latest["name"]} would pass {versioned.MAX_TEXT:,} characters. Shorten them first.')  # fmt: skip
        plan[scope] = (books, target, lines, earlier)
    detail = {'job_id': job['id'], 'round': number, 'round_id': round_id}
    found = {}
    for scope, (books, target, lines, earlier) in plan.items():
        found[scope] = earlier['version'] if earlier else books.save(
            target, '\n\n'.join(lines), 'remembered', ' '.join(lines), append=True, **detail
        )['version']  # fmt: skip
    return found


def answer(store, job_id: str, answers: list[dict]) -> dict:
    """Keep the agent's answer to each comment it names ({"comment": "2.1", "answer": "..."}), for the rounds it is
    acting on. A later answer to the same comment replaces the earlier one. Returns {"kept": [...], "not_kept":
    [...]} with a reason for each answer that names no open comment, for the agent to correct."""
    kept, not_kept, wanted = [], [], {}
    for item in answers:
        name, text = str(item.get('comment', '')).strip(), ' '.join(str(item.get('answer', '')).split())
        round_number, _, n = name.partition('.')
        if not (round_number.isdigit() and n.isdigit()):
            not_kept.append(f'{name or "(empty)"}: name a comment by its number, e.g. "2.1"')
        elif not text:
            not_kept.append(f'{name}: the answer is empty')
        else:
            wanted[(int(round_number), int(n))] = text[:MAX_ANSWER]

    def keep(job):
        for (number, n), text in wanted.items():
            entry = next((r for r in job.get('feedback') or [] if r['number'] == number), None)
            if entry is None or entry['status'] != 'delivered':
                not_kept.append(f'{number}.{n}: no round {number} is open in this run')
            elif not 1 <= n <= entry['comments']:
                not_kept.append(f'{number}.{n}: round {number} has {entry["comments"]} comments')
            else:
                entry.setdefault('answers', {})[str(n)] = text
                kept.append(f'{number}.{n}')

    if wanted:
        store.mutate(job_id, keep)
    return {'kept': kept, 'not_kept': not_kept}


def resolve(store, job_id: str, comment: str, resolved: bool) -> None:
    """Mark one comment ("2.1") resolved or open again. For the screen only: the agent is never told."""
    round_number, _, n = comment.partition('.')
    found = []

    def mark(job):
        entry = next((r for r in job.get('feedback') or [] if str(r['number']) == round_number), None)
        if entry is None or not n.isdigit() or not 1 <= int(n) <= entry['comments']:
            return
        found.append(True)
        rest = [x for x in entry.get('resolved') or [] if x != int(n)]
        entry['resolved'] = sorted([*rest, int(n)]) if resolved else rest

    store.mutate(job_id, mark)
    if not found:
        raise ValueError('This run has no such comment')


def rounds(store, job_id: str) -> list[dict]:
    """Every round of a job, oldest first, with its comments, its status, the agent's answers and its change report
    once there is one."""
    root, found = store.path(job_id), []
    for entry in store.get(job_id).get('feedback') or []:
        folder = _folder(root, entry['number'])
        try:
            record = json.loads((folder / 'round.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue  # still being saved
        report = folder / 'report.json'
        learned = {k: entry[k] for k in ('learned_version', 'learned_client_version', 'learned') if k in entry}  # see app/lessons.py
        found.append({**record, **learned, 'status': entry['status'], 'answers': entry.get('answers') or {}, 'resolved': entry.get('resolved') or [], 'report': json.loads(report.read_text(encoding='utf-8')) if report.exists() else None})  # fmt: skip
    return found


def open_pictures(store, job_id: str) -> list[dict]:
    """The pictures of every round a run has read but not finished acting on, for a run that continues in a fresh
    sandbox: the round's text is in its resume card, and the pictures it names must come with it."""
    root, found = store.path(job_id), []
    for entry in rounds(store, job_id):
        if entry['status'] == 'delivered':
            pins = _folder(root, entry['number']) / 'pins'
            found += [{'name': name, 'data': (pins / name).read_bytes()} for name in entry['pictures']]
    return found


@functools.lru_cache(maxsize=4)
def _cells_of(path: str, modified: int, size: int) -> dict[tuple[str, str], object]:
    """Every filled cell of a workbook as typed (formulas as text), keyed by sheet and cell. Kept for the files it
    was last asked about: a round's before-copy never changes, and is compared again after every save."""
    book, cells = books.read_only(path, data_only=False), {}
    try:
        for sheet in book.worksheets:
            for r, row in enumerate(sheet.iter_rows(values_only=True), 1):
                for c, value in enumerate(row, 1):
                    if value not in (None, ''):
                        cells[(sheet.title, f'{get_column_letter(c)}{r}')] = preview._cell(value)
    finally:
        book.close()
    return cells


def _cells(path: Path) -> dict[tuple[str, str], object]:
    stat = path.stat()
    return _cells_of(str(path), stat.st_mtime_ns, stat.st_size)


def _looks(path: Path, sheet: str, cell: str) -> dict[tuple[int, int], tuple]:
    """How each cell of a commented spot looks in Excel: its whole font, fill, alignment, protection and number
    format, and each edge as drawn. Excel draws the line between two cells from either one, so an edge with no line
    of its own takes the facing edge of the cell beside it. Only the spot and the cells around it are read."""
    (r1, c1), (r2, c2) = _row_column(cell.partition(':')[0]), _row_column(cell.partition(':')[2] or cell)
    top, left = max(r1 - 1, 1), max(c1 - 1, 1)
    book, styles = books.read_only(path, data_only=False), {}
    try:
        if sheet in book.sheetnames:
            rows = book[sheet].iter_rows(min_row=top, max_row=r2 + 1, min_col=left, max_col=c2 + 1)
            for r, row in enumerate(rows, top):
                for c, found in enumerate(row, left):
                    if getattr(found, 'has_style', False):
                        styles[(r, c)] = found
    finally:
        book.close()

    def side(at, name):
        found = styles.get(at)
        edge = getattr(found.border, name, None) if found is not None else None
        return repr(edge) if edge is not None and edge.style else ''

    looks = {}
    for r, c in _block(cell):
        found = styles.get((r, c))
        own = (
            (repr(found.font), repr(found.fill), repr(found.alignment), repr(found.protection), found.number_format,
             side((r, c), 'diagonal'))
            if found is not None else ()
        )  # fmt: skip
        edges = tuple(
            side((r, c), mine) or side(beside, facing)
            for mine, beside, facing in (('top', (r - 1, c), 'bottom'), ('bottom', (r + 1, c), 'top'),
                                         ('left', (r, c - 1), 'right'), ('right', (r, c + 1), 'left'))
        )  # fmt: skip
        looks[(r, c)] = (own, edges)
    return looks


def _look_changed(before: Path, after: Path, sheet: str, cell: str) -> list[str]:
    """The cells of a commented spot whose look in Excel changed."""
    was, is_now = _looks(before, sheet, cell), _looks(after, sheet, cell)
    return [f'{get_column_letter(c)}{r}' for (r, c) in is_now if was[(r, c)] != is_now[(r, c)]]


def _digest(path: Path | None) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path else None


def _differences(before: Path, outputs: Path) -> dict[str, dict | None]:
    """What differs between a before-copy and the outputs now, by file. A workbook gives its changed cells,
    {(sheet, cell): (was, is now)}; any other file, or one added or removed, gives None."""
    old, new, found = _compared(before), _compared(outputs), {}
    for name in sorted(old.keys() | new.keys()):
        if _digest(old.get(name)) == _digest(new.get(name)):
            continue
        if Path(name).suffix.lower() in preview.SHEETS and name in old and name in new:
            was, is_now = _cells(old[name]), _cells(new[name])
            found[name] = {k: (was.get(k), is_now.get(k)) for k in was.keys() | is_now.keys() if was.get(k) != is_now.get(k)}  # fmt: skip
        else:
            found[name] = None
    return found


def _at_spot(path: Path, comment: dict) -> str | None:
    """What a text file holds on a commented line, or a CSV in a commented cell. None when the file is of another
    kind or is not there."""
    kind = path.suffix.lower()
    if not path.is_file():
        return None
    if comment['kind'] == 'line' and kind in preview.TEXT:
        lines = preview._text(path).split('\n')
        return lines[comment['line'] - 1] if comment['line'] <= len(lines) else ''
    if comment['kind'] == 'cell' and kind == '.csv':
        rows = list(csv.reader(io.StringIO(preview._text(path))))
        return '\t'.join(_csv_value(rows, at) or '' for at in _block(comment['cell']))
    return None


def _csv_value(rows: list[list[str]], at: tuple[int, int]) -> str | None:
    row, column = at
    return rows[row - 1][column - 1] if row <= len(rows) and column <= len(rows[row - 1]) else None


def _spot_text(before: Path, after: Path, comment: dict) -> tuple[str, str] | None:
    was, is_now = _at_spot(before, comment), _at_spot(after, comment)
    return None if was is None or is_now is None else (was, is_now)


def _change(pair) -> str:
    return f'{quoted(_short(pair[0]))} -> {quoted(_short(pair[1]))}'


def changes_since(
    store, job_id: str, relative: str, sheet: str | None = None, version: int | None = None, since: int | None = None
) -> dict:
    """What changed in one output, as the preview shows it: for a sheet, each changed cell with what it showed before
    ({'value', 'text'}); for a text file, each changed line with the line it replaced (None for a new line), and under
    'removed' the lines taken out, each after the line it followed (0 for the top). Files the preview shows as
    pictures or pages are not compared: 'cells' and 'lines' are both missing.

    The file is the output as it is now, or as version `version` kept it. It is compared with the version `since`
    when given ('since' in the answer), otherwise with the files as they were at the last round of comments
    ('round': that round's number, None when no round has been sent; an older version has no round to compare
    with). 'new' says the file, or the sheet, was not there then."""
    root = store.path(job_id)
    current = preview.any_file(root, relative, version)
    folder, _, name = relative.partition('/')
    if since is not None:
        label = {'since': since}
        try:
            old = preview.version_file(root, since, relative)
        except (FileNotFoundError, ValueError):
            if not (root / 'versions' / f'v{since:04d}').is_dir():
                raise FileNotFoundError(f'version {since}') from None
            return {**label, 'new': True}
    else:
        entries = store.get(job_id).get('feedback') or [] if folder == 'outputs' and version is None else []
        before = next((b for e in reversed(entries) if (b := _folder(root, e['number']) / 'before').is_dir()), None)
        if before is None:
            return {'round': None}
        label = {'round': int(before.parent.name.removeprefix('round-'))}
        try:
            old = within(before, name)
        except ValueError:
            old = None
        if old is None or not old.is_file():
            return {**label, 'new': True}
    kind = current.suffix.lower()
    if kind in preview.SHEETS or kind == '.csv':
        now = preview._sheet(current, sheet) if kind != '.csv' else preview._csv(current)
        was = preview._sheet(old, now['sheet']) if kind != '.csv' else preview._csv(old)
        if was['sheet'] != now['sheet']:  # a sheet added since; the preview fell back to another one
            return {**label, 'new': True}
        return {**label, 'cells': _changed_cells(was, now)}
    if kind in preview.TEXT or kind == '.docx':
        return {**label, **_changed_lines(preview.text_of(old), preview.text_of(current))}
    return label


def _shown_cells(body: dict) -> dict[str, tuple]:
    """Each filled cell of a sheet preview as (value, the text Excel shows), keyed by its address."""
    formats, found = body.get('formats') or {}, {}
    for r, row in enumerate(body['rows'], 1):
        for c, value in enumerate(row, 1):
            at = f'{get_column_letter(c)}{r}'
            text = formats.get(at, {}).get('text')
            if value not in (None, '') or text:
                found[at] = (value, text)
    return found


def _changed_cells(was: dict, now: dict) -> dict[str, dict]:
    old, new = _shown_cells(was), _shown_cells(now)
    return {
        at: {'value': old.get(at, (None, None))[0], 'text': old.get(at, (None, None))[1]}
        for at in sorted(old.keys() | new.keys(), key=_row_column)
        if old.get(at) != new.get(at)
    }


MAX_MATCHED_LINES = 1000  # beyond this, lines are compared in place: matching them up is slow for long files


def _changed_lines(was: str, now: str) -> dict:
    """The lines of `now` that differ from `was`, with what they replaced, and the lines of `was` that are gone.
    Lines both files start and end with are set aside first, so a long file with a few edits is quick to compare."""
    old, new = was[: preview.MAX_CHARS].split('\n'), now[: preview.MAX_CHARS].split('\n')
    top = 0
    while top < min(len(old), len(new)) and old[top] == new[top]:
        top += 1
    tail = 0
    while tail < min(len(old), len(new)) - top and old[-1 - tail] == new[-1 - tail]:
        tail += 1
    a, b = old[top : len(old) - tail], new[top : len(new) - tail]
    if max(len(a), len(b)) <= MAX_MATCHED_LINES:
        steps = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    else:  # line by line in place, then what is left over at the end
        shared = min(len(a), len(b))
        steps = [('replace' if a[i] != b[i] else 'equal', i, i + 1, i, i + 1) for i in range(shared)]
        steps.append(('replace', shared, len(a), shared, len(b)))
    lines: dict[str, str | None] = {}
    removed: list[dict] = []
    for tag, i1, i2, j1, j2 in steps:
        if tag == 'equal':
            continue
        for k, j in enumerate(range(j1, j2)):
            lines[str(top + j + 1)] = a[i1 + k] if i1 + k < i2 else None
        removed += [{'after': top + j2, 'text': line} for line in a[i1 + (j2 - j1) : i2]]
    return {'lines': lines, 'removed': removed}


def change_report(store, job_id: str) -> dict | None:
    """Compare the outputs now with the copies taken when comments were made, for the rounds a run has read and
    not yet finished with. Each comment is judged against its own round's copy: did its spot change since the
    comment was made? Everything else that changed is listed against the oldest of those copies. None when no
    round is open. The comparison is cell by cell, so rows inserted or removed show as changes below them."""
    root = store.path(job_id)
    open_rounds = [r for r in rounds(store, job_id) if r['status'] == 'delivered']
    if not open_rounds:
        return None
    outputs = root / 'outputs'
    changed, unchanged, unverified, touched, spots, notes = [], [], [], set(), [], 0
    for entry in open_rounds:
        before_folder = _folder(root, entry['number']) / 'before'
        differs = _differences(before_folder, outputs)
        for comment in entry['comments']:
            label = f'{entry["number"]}.{comment["n"]} {comment["path"]}, {comment["where"]}'
            before = len(changed)
            unchecked_before = len(unverified)
            name = comment['path'].partition('/')[2]
            if given(comment['path']):
                unchanged.append(f'{label}: a note or question on a file you were given, which you do not change')
                notes += 1
            elif not name:  # about no one file
                moved = [n for n in differs if n not in RECORDS]
                if moved:
                    unverified.append(f'{label}: no specific file was identified. Files changed: {", ".join(moved)}')
                else:
                    unchanged.append(f'{label}: your outputs are as they were')
            elif name not in differs:
                unchanged.append(f'{label}: the file is as it was')
            elif (pair := _spot_text(before_folder / name, outputs / name, comment)) is not None:
                # A line of text or a cell of a CSV: the file changed, and what is at the spot says whether it did.
                touched.add((name, None))
                if pair[0] != pair[1]:
                    changed.append(f'{label}: {_change(pair)}')
                else:
                    unchanged.append(f'{label}: the file changed, but what is at this spot is as it was')
            elif differs[name] is None or comment['kind'] != 'cell' or 'sheet' not in comment:
                touched.add((name, None))
                changed.append(f'{label}: the file changed')
            elif hits := [
                (comment['sheet'], f'{get_column_letter(c)}{r}')
                for r, c in _block(comment['cell'])
                if (comment['sheet'], f'{get_column_letter(c)}{r}') in differs[name]
            ]:
                touched.update((name, key) for key in hits)
                if ':' in comment['cell']:
                    shown = '; '.join(f'{key[1]} {_change(differs[name][key])}' for key in hits[:5])
                    changed.append(
                        f'{label}: {len(hits)} of its cells changed: {shown}' + ('; …' if len(hits) > 5 else '')
                    )
                else:
                    changed.append(f'{label}: {_change(differs[name][hits[0]])}')
            elif restyled := _look_changed(before_folder / name, outputs / name, comment['sheet'], comment['cell']):
                touched.update((name, (comment['sheet'], cell)) for cell in restyled)
                changed.append(
                    f'{label}: the look of {len(restyled)} of its cells changed (borders, fill, font, alignment or '
                    'number format); their content is as it was'
                    if ':' in comment['cell']
                    else f'{label}: its look changed (borders, fill, font, alignment or number format); its content '
                    'is as it was'
                )
            else:
                unchanged.append(
                    f'{label}: '
                    + (
                        "these cells' own content and look are as they were"
                        if ':' in comment['cell']
                        else "this cell's own content and look are as they were"
                    )
                )
            spot = {'round': entry['number'], 'n': comment['n'], 'changed': len(changed) > before}
            if len(unverified) > unchecked_before:
                spot['unverified'] = True
            spots.append(spot)
    unanswered = [
        f'{e["number"]}.{c["n"]}' for e in open_rounds for c in e['comments'] if str(c['n']) not in e['answers']
    ]
    elsewhere, total = [], 0
    for name, cells in _differences(_folder(root, open_rounds[0]['number']) / 'before', outputs).items():
        if cells is None:
            if (name, None) not in touched and name not in RECORDS:
                total += 1
                elsewhere.append(f'{name}: the file was added, removed or rewritten')
            continue
        for key in sorted(cells, key=lambda k: (k[0], *_row_column(k[1]))):
            if (name, key) not in touched:
                total += 1
                if len(elsewhere) < LISTED:
                    elsewhere.append(f'{name}, sheet "{key[0]}", cell {key[1]}: {_change(cells[key])}')
    return {
        'rounds': [r['number'] for r in open_rounds],
        'changed_where_asked': changed,
        'unverified': unverified,
        'not_changed_where_asked': unchanged,
        'notes': notes,  # of those, comments on files the agent was given: notes or questions, never changed
        'spots': spots,  # the same verdict per comment, for the screen to mark the spots that changed
        'unanswered': unanswered,  # comments the agent has not yet answered with a save
        'changed_elsewhere': elsewhere,
        'changed_elsewhere_count': total,
        'note': f'Compared cell by cell with the files as they were saved when round {open_rounds[0]["number"]} was '
        f'sent ({open_rounds[0]["created_at"]}). Everything saved since then counts, whoever asked for it, except your own notes and records, which are meant to change. Rows '
        'inserted or removed shift every cell below them, which shows here as many changes.',
    }


def close_rounds(store, job_id: str) -> dict | None:
    """When a run has finished its work, keep the final change report beside each round it read and mark those
    rounds done; returns that report. A run that only stopped (paused, waiting, out of time) leaves them open for
    the run that continues."""
    report = change_report(store, job_id)
    if report is None:
        return None
    root = store.path(job_id)
    for number in report['rounds']:
        atomic_json(_folder(root, number) / 'report.json', report)

    def done(job):
        for entry in job.get('feedback') or []:
            if entry['number'] in report['rounds']:
                entry['status'] = 'done'

    store.mutate(job_id, done)
    store.event(
        job_id, 'feedback.done', 'Comments checked against the saved files', type='job', rounds=report['rounds'],
        changed=len(report['changed_where_asked']), notes=report['notes'],
        unverified=len(report['unverified']),
        unchanged=len(report['not_changed_where_asked']) - report['notes'],
        elsewhere=report['changed_elsewhere_count'],
    )  # fmt: skip
    return report
