"""Scans and pictures read before the lead agent starts, so its conversation holds words, not pictures.

Every page of the packet's PDFs and picture files, and each picture inside a Word file, goes to a reader: one short
model call per page, several at once, outside the sandbox. A reader writes down everything on the page in Markdown,
says how sure it is and lists what it could not read for certain. The lead gets the readings as text files in its
sandbox and works from them; it settles a doubt with ask_about_page or look_at_file.

Why: a picture the lead looks at stays in its conversation and is sent again on every later step. On a 51-file packet
the lead looked 42 times, and the run used 3 million tokens. Reading the same 43 pages this way took 13 seconds and
84,000 tokens, with every report amount read right (reports/Performance audit - large packets.md).

How a page is drawn matters more than the prompt: the page is drawn sharp, its blank margins are cut off so the print
is as large as the model will see it, and it is sent as a JPEG (a third fewer bytes than PNG for a scan; the model
counts a picture by its pixels, so tokens do not change). A page with a text layer goes with that text, so its words
and figures come from the text and the reader adds what only the eye sees.

Readings are kept on this machine under the page's fingerprint, so a follow-up, a re-run or another job with the same
file reads nothing again.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from openai import APIConnectionError, APIStatusError
from PIL import Image, ImageOps

from .. import page_picture
from ..preview import PDF_LOCK
from .endpoint import Settings
from .pictures import MAX_URL, smaller

AT_ONCE = 8  # pages read at the same time in one run; a busy gateway is waited for and tried again (see _call)
BATCH_SIZE = 24  # pages drawn and held in RAM at once during batched reading
WAITS = (2, 10, 30)  # seconds before each retry of a busy or failed call
DRAW_SIDE = 3200  # pixels along a page's longer side when drawn, before its margins are cut off
SEND_SIDE = 2048  # the model shrinks a picture's longer side to this, so no larger is sent
MARGIN = 30  # pixels of white kept around what is on the page
INK = 24  # how far from white a pixel must be to count as something on the page (0-255)
SMALLEST = 200  # pixels: a picture in a Word file smaller than this on both sides is a logo or an icon, not a page
TEXT_LIMIT = 8000  # characters of a page's text layer sent with it
EFFORT = 'low'  # reading needs care, not long thought; tried live on 43 pages
VERSION = 3  # change when the prompt, the drawing or the checking changes, so earlier readings are not reused
BUDGET_SHARE = 0.5  # reading stops starting pages once it has used this share of the run's token limit
QUARTER_SIDE = 1600  # pixels along a quarter's longer side for the second reading
OVERLAP = 0.06  # of a page: how far the quarters overlap, so a line on a cut is whole in one of them
# A figure or code: amounts, dates, invoice and account numbers. A page the reader is not sure of is read a second
# time as four enlarged quarters, and the two readings compared. A clear page reads the same both ways; a blurred
# scan reads differently, though each reading on its own may state no doubt (tried live: read whole three times, a
# blurred invoice gave the same wrong number twice).
FIGURE = re.compile(r'[A-Za-z]{0,6}[-/#]?\d[\d\-/.,:]*\d|\d')
DOCUMENTS = {'.pdf'} | page_picture.IMAGES | {'.docx', '.docm'}
# Files that may hold pictures the reader does not reach, listed as not read so the lead knows to look.
OTHERS = {'.zip': 'a zip inside the packet; its files were not read', '.doc': 'any pictures in it were not read',
          '.rtf': 'any pictures in it were not read'}  # fmt: skip

PROMPT = """You read one page of a business document for an accountant who cannot see it. Write down everything on the page in Markdown, in reading order:
- every word, name, date, number and amount exactly as printed or written; never correct, total or reformat a figure
- tables as Markdown tables, keeping every row and column
- marks a reader would notice: stamps, signatures, handwriting, ticks, crossings-out, highlights, logos (say what they show)
Where the page prints a total or subtotal, add up the figures you read and compare. If they disagree, look again at each figure; if they still disagree, say so under Unsure.
End with two lines:
Confidence: high, medium or low, for the page as a whole
Unsure: each item you could not read for certain and what it might be, or "none"."""

WITH_TEXT = """

This page also has a text layer, given below between the lines. Take words and figures from it where it is clear, as it is exact; check it against the picture, and add what only the eye sees (stamps, signatures, handwriting, ticks, layout). Say under Unsure where the text and the picture disagree.
----
{text}
----"""

QUARTERS = (
    'This is one page of a business document shown as four overlapping enlarged quarters, in order: top left, top '
    'right, bottom left, bottom right. Text on a cut appears in two quarters; write it once.\n\n'
)

QUESTION = """You are looking at one page of a business document, {where}, for an accountant who asked about it. Answer the question from what is on the page only. Quote words and figures exactly as printed or written, and say where on the page they are. If the page does not answer the question, or you cannot read it for certain, say so plainly.

Question: {question}"""


@dataclass
class Page:
    file: str  # the packet path, as packet_files.json gives it
    number: int  # from 1
    picture: bytes  # JPEG (may be released after reading to keep peak memory low)
    text: str = ''  # the page's text layer, if it has one
    what: str = 'page'  # 'page', or 'picture' for a picture inside a Word file
    zip_path: Path | None = None  # source archive, used to redraw lazily if picture was released
    member: str = ''  # zip member path for lazy redraw
    _key: str = field(default='', repr=False, compare=False)

    @property
    def key(self) -> str:
        """The page's fingerprint: what it shows, its text and how it is read."""
        if not self._key:
            digest = hashlib.sha256(f'{VERSION}|{PROMPT}|{EFFORT}'.encode())
            digest.update(self.picture)
            digest.update(self.text.encode())
            self._key = digest.hexdigest()
        return self._key

    def release(self) -> None:
        """Compute and cache the page's fingerprint, then drop its JPEG bytes to free memory."""
        _ = self.key
        self.picture = b''

    def load_picture(self) -> bytes:
        """Return JPEG bytes, redrawing only this single page lazily from zip_path if previously released."""
        if self.picture:
            return self.picture
        if self.zip_path and self.member:
            with zipfile.ZipFile(self.zip_path) as archive:
                raw = archive.read(self.member)
            suffix = PurePosixPath(self.file).suffix.lower()
            if suffix == '.pdf':
                redrawn = _draw_one_pdf_page(self.file, raw, self.number)
                return redrawn.picture if redrawn is not None else b''
            redrawn_list = draw(self.file, raw)
            match = next((p for p in redrawn_list if p.number == self.number and p.what == self.what), None)
            if match is not None:
                return match.picture
        return self.picture

    @property
    def label(self) -> str:
        return f'{self.what} {self.number}'


@dataclass
class Reading:
    text: str
    confidence: str  # high, medium, low, or "not read"
    unsure: str  # what the reader could not read for certain, or ''
    usage: dict = field(default_factory=dict)  # tokens this reading cost now; empty when it was read before


@dataclass
class Readings:
    pages: list[Page]
    readings: dict[str, Reading]  # by page key
    skipped: list[str] = field(default_factory=list)  # files that could not be drawn, with why
    fresh: int = 0  # pages read now; the rest were read before
    seconds: float = 0.0

    @property
    def usage(self) -> list[dict]:
        return [r.usage for r in self.readings.values() if r.usage]

    def page(self, file: str, number: int) -> Page | None:
        return next((p for p in self.pages if p.file == file and p.number == number), None)


# Drawing ---------------------------------------------------------------------------------------------------------------


def _trimmed(image: Image.Image) -> bytes:
    """The picture on white, cut to what is on it plus a margin, no larger than the model reads, as a JPEG."""
    image = page_picture._flat(image)
    box = ImageOps.invert(image.convert('L')).point(lambda v: 255 if v > INK else 0).getbbox()
    if box:
        left, top, right, bottom = box
        image = image.crop((max(0, left - MARGIN), max(0, top - MARGIN),
                            min(image.width, right + MARGIN), min(image.height, bottom + MARGIN)))  # fmt: skip
    scale = SEND_SIDE / max(image.size)
    if scale < 1:
        image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.LANCZOS)
    out = io.BytesIO()
    image.save(out, 'JPEG', quality=85)
    return out.getvalue()


def _quarters(picture: bytes) -> list[bytes]:
    """A page as four overlapping quarters, each enlarged, as JPEGs: small or blurred print read closer."""
    with Image.open(io.BytesIO(picture)) as opened:
        image = opened.convert('RGB')
    width, height = image.size
    out = []
    for left, top in ((0, 0), (0.5, 0), (0, 0.5), (0.5, 0.5)):
        box = (round(max(0, left - OVERLAP) * width), round(max(0, top - OVERLAP) * height),
               round(min(1, left + 0.5 + OVERLAP) * width), round(min(1, top + 0.5 + OVERLAP) * height))  # fmt: skip
        quarter = image.crop(box)
        scale = QUARTER_SIDE / max(quarter.size)
        size = (max(1, round(quarter.width * scale)), max(1, round(quarter.height * scale)))
        buffer = io.BytesIO()
        quarter.resize(size, Image.LANCZOS).save(buffer, 'JPEG', quality=90)
        out.append(buffer.getvalue())
    return out


def _draw_one_pdf_page(name: str, data: bytes, page_number: int) -> Page | None:
    """Draw a single 1-based page from a PDF without rendering any other page."""
    import pypdfium2 as pdfium

    with PDF_LOCK:
        document = pdfium.PdfDocument(data)
        try:
            idx = page_number - 1
            if idx < 0 or idx >= len(document):
                return None
            page = document[idx]
            try:
                textpage = page.get_textpage()
                text = textpage.get_text_range().strip()
                textpage.close()
                bitmap = page.render(scale=DRAW_SIDE / max(page.get_size()))
                picture = bitmap.to_pil().convert('RGB')
                bitmap.close()
            finally:
                page.close()
        finally:
            document.close()
    return Page(name, page_number, _trimmed(picture), text[:TEXT_LIMIT])


def _iter_pdf_pages(name: str, data: bytes):
    """Yield pages of a PDF one at a time so a large PDF never sits in memory in full."""
    import pypdfium2 as pdfium

    with PDF_LOCK:
        document = pdfium.PdfDocument(data)
        count = len(document)
    try:
        for index in range(count):
            with PDF_LOCK:
                page = document[index]
                try:
                    textpage = page.get_textpage()
                    text = textpage.get_text_range().strip()
                    textpage.close()
                    bitmap = page.render(scale=DRAW_SIDE / max(page.get_size()))
                    picture = bitmap.to_pil().convert('RGB')
                    bitmap.close()
                finally:
                    page.close()
            yield Page(name, index + 1, _trimmed(picture), text[:TEXT_LIMIT])
    finally:
        with PDF_LOCK:
            document.close()


def _pdf_pages(name: str, data: bytes) -> list[Page]:
    return list(_iter_pdf_pages(name, data))


def _image_pages(name: str, data: bytes) -> list[Page]:
    pages = []
    with Image.open(io.BytesIO(data)) as opened:
        for index in range(getattr(opened, 'n_frames', 1)):
            opened.seek(index)
            pages.append(Page(name, index + 1, _trimmed(opened.copy())))
    return pages


def _word_pictures(name: str, data: bytes, skipped: list[str]) -> list[Page]:
    """The pictures inside a Word file, in the order Word keeps them. Its text is read by code, as before. A picture
    that cannot be drawn is added to skipped."""
    pages = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        media = sorted(n for n in archive.namelist() if n.startswith('word/media/'))
        for member in media:
            try:
                with Image.open(io.BytesIO(archive.read(member))) as opened:
                    if max(opened.size) < SMALLEST:
                        continue
                    picture = _trimmed(opened.copy())
            except Exception:  # noqa: BLE001 - a drawing format Pillow cannot open (EMF, WMF) is left to the agent
                skipped.append(f'{name}, {PurePosixPath(member).name} (a picture kind the reader cannot draw)')
                continue
            pages.append(Page(name, len(pages) + 1, picture, what='picture'))
    return pages


def draw(name: str, data: bytes, skipped: list[str] | None = None) -> list[Page]:
    """The pages of one packet file to read; none for a kind of file code reads better."""
    suffix = PurePosixPath(name).suffix.lower()
    if suffix == '.pdf':
        return _pdf_pages(name, data)
    if suffix in page_picture.IMAGES:
        return _image_pages(name, data)
    if suffix in ('.docx', '.docm'):
        return _word_pictures(name, data, [] if skipped is None else skipped)
    return []


def collect(zip_path: Path, files: list[dict]) -> tuple[list[Page], list[str]]:
    """Every page to read in the packet, and the files that could not be drawn, each with why."""
    pages, skipped = [], []
    with zipfile.ZipFile(zip_path) as archive:
        for entry in files:
            suffix = PurePosixPath(entry['path']).suffix.lower()
            if not entry.get('junk') and suffix in OTHERS:
                skipped.append(f'{entry["path"]} ({OTHERS[suffix]})')
            if entry.get('junk') or suffix not in DOCUMENTS:
                continue
            try:
                pages += draw(entry['path'], archive.read(entry['member']), skipped)
            except Exception as error:  # noqa: BLE001 - a damaged or locked file is the agent's to look into
                skipped.append(f'{entry["path"]} ({type(error).__name__}: {error})'[:200])
    return pages, skipped


# Reading ---------------------------------------------------------------------------------------------------------------


def _parse(text: str) -> Reading:
    confidence = re.search(r'^\W*Confidence\W*\s*(high|medium|low)', text, re.I | re.M)
    unsure = re.search(r'^\W*Unsure\W*\s*(.+)', text, re.I | re.M | re.S)
    doubt = (unsure.group(1).strip() if unsure else '').strip()
    if re.fullmatch(r'["“]?none\.?["”]?', doubt, re.I):
        doubt = ''
    return Reading(text.strip(), confidence.group(1).lower() if confidence else 'not given', doubt)


async def _call(client, model: str, prompt: str, picture: bytes | list[bytes], gate: asyncio.Semaphore, check=None):
    """One model call with the picture or pictures, retried when the service is busy or drops the call; refused
    calls fail. check(), when given, runs as the call takes its slot, so a limit is tested when the paid call starts."""
    import base64

    pictures = picture if isinstance(picture, list) else [picture]
    urls = ['data:image/jpeg;base64,' + base64.b64encode(p).decode() for p in pictures]
    urls = [smaller(u) or u if len(u) > MAX_URL else u for u in urls]  # a grainy photo can be over the service's limit
    content = [{'type': 'input_text', 'text': prompt}] + [
        {'type': 'input_image', 'image_url': u, 'detail': 'high'} for u in urls
    ]
    # _call owns the retry schedule (WAITS); disable the SDK's own retries so a busy gateway is not retried 4x4 times.
    call_client = client.with_options(max_retries=0) if hasattr(client, 'with_options') else client
    for wait in (*WAITS, None):
        try:
            async with gate:
                if check:
                    check()
                return await call_client.responses.create(
                    model=model, store=False, reasoning={'effort': EFFORT},
                    input=[{'role': 'user', 'content': content}],
                )  # fmt: skip
        except (APIConnectionError, APIStatusError) as error:
            status = getattr(error, 'status_code', None)
            retryable = status is None or status in (408, 409, 429) or status >= 500
            if wait is None or not retryable:
                raise
            # Honour Retry-After when the gateway sends a numeric delay, capped at 60 s.
            after = getattr(getattr(error, 'response', None), 'headers', {}).get('retry-after')
            try:
                delay = min(60.0, max(0.0, float(after))) if after is not None else wait
            except ValueError:
                delay = wait
            await asyncio.sleep(delay)
    raise AssertionError('unreachable')


def _usage(response) -> dict:
    usage = response.usage
    details = getattr(usage, 'input_tokens_details', None)
    return {'requests': 1, 'input_tokens': usage.input_tokens,
            'cached_input_tokens': getattr(details, 'cached_tokens', 0) or 0, 'output_tokens': usage.output_tokens}  # fmt: skip


def _figures(text: str) -> set[str]:
    body = re.split(r'^\W*Confidence\W', text, flags=re.I | re.M)[0]
    return {f.rstrip('.,') for f in FIGURE.findall(body)}


def _compare(first: Reading, second: str) -> Reading:
    """The first reading, with every figure the second disagrees on made a doubt, and its confidence lowered."""
    one, two = _figures(first.text), _figures(second)
    if one == two:
        return first
    only_first, only_second = sorted(one - two), sorted(two - one)
    said = 'A second reading of this page disagrees'
    if only_first:
        said += ': the first reads ' + ', '.join(only_first[:12])
    if only_second:
        said += (', the second ' if only_first else ': the second reads ') + ', '.join(only_second[:12])
    said += '. Settle these before you rely on them.'
    first.unsure = f'{first.unsure} {said}'.strip()
    first.confidence = 'low'
    return first


def _doubt(reading: Reading) -> bool:
    return reading.confidence != 'high' or bool(reading.unsure)


def _kept(keep: Path, model: str, key: str) -> Path:
    """Where a page's reading is kept: by the page's fingerprint and the model that read it."""
    name = hashlib.sha256(f'{model}|{key}'.encode()).hexdigest()
    return keep / name[:2] / f'{name}.json'


async def read_all(
    settings: Settings, pages: list[Page], keep: Path, on_progress=None, budget: int | None = None, spent_log=None
) -> dict[str, Reading]:
    """Read every page not read before, AT_ONCE at a time. on_progress(done, to_read, read_before) after each.
    Once the readings have used budget tokens, the calls not yet started are not made. spent_log, a list, gets each
    call's usage as the call returns."""
    loop = asyncio.get_running_loop()
    readings: dict[str, Reading] = {}
    to_read: dict[str, Page] = {}
    spent = 0
    for page in pages:
        if page.key in readings or page.key in to_read:
            continue
        kept = _kept(keep, settings.model, page.key)
        if kept.exists():
            readings[page.key] = Reading(**{**json.loads(kept.read_text(encoding='utf-8')), 'usage': {}})
        else:
            to_read[page.key] = page
    before, done = len(readings), 0
    if on_progress:
        on_progress(0, len(to_read), before)
    gate = asyncio.Semaphore(AT_ONCE)
    client = settings.client()

    def within_budget():  # run as each paid call takes its slot, so calls queued behind others cannot pass it early
        if budget is not None and spent >= budget:
            raise Spent()

    def paid(usage: dict) -> None:  # counted as each call returns, so a run cut short still counts what it paid for
        nonlocal spent
        spent += usage['input_tokens'] + usage['output_tokens']
        if spent_log is not None:
            spent_log.append(usage)

    async def one(key: str, page: Page):
        nonlocal done
        prompt = PROMPT + (WITH_TEXT.format(text=page.text) if page.text else '')
        try:
            response = await _call(client, settings.model, prompt, page.picture, gate, within_budget)
            reading = _parse(response.output_text or '')
            reading.usage = _usage(response)
            paid(reading.usage)
        except Spent:
            reading = Reading(
                '', 'not read', f"Reading stopped at its share of the run's token limit before this {page.what}."
            )
        except Exception as error:  # noqa: BLE001 - one page the reader cannot read is the lead's to look at
            reading = Reading('', 'not read', f'The reader could not read this {page.what}: {type(error).__name__}.')
        if reading.confidence != 'not read':
            whole = True
            if _doubt(reading):  # a page the reader is not sure of is read again, and the two compared
                try:
                    quarters = await loop.run_in_executor(None, _quarters, page.picture)
                    again = await _call(client, settings.model, QUARTERS + prompt, quarters, gate, within_budget)
                    extra = _usage(again)
                    paid(extra)
                    reading = _compare(reading, again.output_text or '')
                    reading.usage = {k: v + extra[k] for k, v in reading.usage.items()}
                except Spent:  # the first reading stands with its doubt; a later run tries the second reading again
                    whole = False
                    reading.unsure = (
                        f"{reading.unsure} Not read a second time: reading's share of the token limit was used.".strip()
                    )
                except Exception as error:  # noqa: BLE001 - the first reading still stands, with its doubt said
                    whole = False
                    reading.unsure = f'{reading.unsure} A second reading failed ({type(error).__name__}).'.strip()
            if whole:  # kept only when complete, so a later run tries the second reading again
                record = {'text': reading.text, 'confidence': reading.confidence, 'unsure': reading.unsure}
                with contextlib.suppress(OSError):
                    await loop.run_in_executor(None, _write, _kept(keep, settings.model, key), record)
        readings[key] = reading
        done += 1
        if on_progress:
            on_progress(done, len(to_read), before)

    await asyncio.gather(*(one(key, page) for key, page in to_read.items()))
    return readings


class Spent(Exception):
    """Reading's share of the run's tokens is used up."""


def _write(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix('.partial')
    partial.write_text(json.dumps(record, ensure_ascii=False), encoding='utf-8')
    partial.replace(path)


def _count_document_pages(zip_path: Path, files: list[dict]) -> int:
    """Fast page count across packet documents without rendering bitmaps, for accurate progress totals."""
    import pypdfium2 as pdfium

    total = 0
    with zipfile.ZipFile(zip_path) as archive:
        for entry in files:
            if entry.get('junk'):
                continue
            suffix = PurePosixPath(entry['path']).suffix.lower()
            if suffix not in DOCUMENTS:
                continue
            try:
                raw = archive.read(entry['member'])
                if suffix == '.pdf':
                    with PDF_LOCK:
                        doc = pdfium.PdfDocument(raw)
                        try:
                            total += len(doc)
                        finally:
                            doc.close()
                elif suffix in page_picture.IMAGES:
                    with Image.open(io.BytesIO(raw)) as img:
                        total += getattr(img, 'n_frames', 1)
                elif suffix in ('.docx', '.docm'):
                    with zipfile.ZipFile(io.BytesIO(raw)) as docx_zip:
                        for media_name in docx_zip.namelist():
                            if not media_name.startswith('word/media/'):
                                continue
                            if PurePosixPath(media_name).suffix.lower() in ('.emf', '.wmf'):
                                continue
                            try:
                                with Image.open(io.BytesIO(docx_zip.read(media_name))) as img:
                                    if max(img.size) >= SMALLEST:
                                        total += 1
                            except Exception:  # noqa: BLE001 - unreadable drawing skipped during draw
                                continue
            except Exception:  # noqa: BLE001 - corrupt file will be recorded in skipped during draw
                continue
    return total


def _iter_entry_pages(zip_path: Path, entry: dict, skipped: list[str]):
    """Yield pages for one packet entry one at a time, tagging zip_path/member for lazy redraw."""
    name = entry['path']
    suffix = PurePosixPath(name).suffix.lower()
    with zipfile.ZipFile(zip_path) as archive:
        raw = archive.read(entry['member'])
    source = _iter_pdf_pages(name, raw) if suffix == '.pdf' else iter(draw(name, raw, skipped))
    for page in source:
        page.zip_path = zip_path
        page.member = entry['member']
        yield page


async def read_batched(
    settings: Settings,
    zip_path: Path,
    files: list[dict],
    keep: Path,
    on_progress=None,
    budget: int | None = None,
    spent_log=None,
    batch_size: int = BATCH_SIZE,
) -> tuple[list[Page], dict[str, Reading], list[str]]:
    """Stream packet pages through a bounded queue into AT_ONCE concurrent readers, releasing each page's JPEG
    bytes as soon as it is read. Overlaps drawing with reading and keeps memory bounded even on large PDFs."""
    loop = asyncio.get_running_loop()
    total_est = await asyncio.to_thread(_count_document_pages, zip_path, files)
    all_pages: list[Page] = []
    all_readings: dict[str, Reading] = {}
    skipped: list[str] = []
    in_flight: dict[str, asyncio.Event] = {}
    spent = 0
    done = 0
    before = 0
    dups = 0
    queue: asyncio.Queue[Page | None] = asyncio.Queue(maxsize=max(1, batch_size))
    gate = asyncio.Semaphore(AT_ONCE)
    client = settings.client()

    if on_progress and total_est:
        on_progress(0, total_est, 0)

    def within_budget():
        if budget is not None and spent >= budget:
            raise Spent()

    def paid(usage: dict) -> None:
        nonlocal spent
        spent += usage['input_tokens'] + usage['output_tokens']
        if spent_log is not None:
            spent_log.append(usage)

    def report() -> None:
        if on_progress:
            to_read = max(done, total_est - before - dups)
            on_progress(done, to_read, before)

    async def process_page(page: Page) -> None:
        nonlocal done, before, dups
        key = page.key
        if key in all_readings:
            dups += 1
            page.release()
            return
        waiter = in_flight.get(key)
        if waiter is not None:
            dups += 1
            page.release()
            await waiter.wait()
            return
        kept = _kept(keep, settings.model, key)
        if kept.exists():
            all_readings[key] = Reading(**{**json.loads(kept.read_text(encoding='utf-8')), 'usage': {}})
            before += 1
            page.release()
            return

        done_evt = asyncio.Event()
        in_flight[key] = done_evt
        try:
            prompt = PROMPT + (WITH_TEXT.format(text=page.text) if page.text else '')
            try:
                response = await _call(client, settings.model, prompt, page.picture, gate, within_budget)
                reading = _parse(response.output_text or '')
                reading.usage = _usage(response)
                paid(reading.usage)
            except Spent:
                reading = Reading(
                    '', 'not read', f"Reading stopped at its share of the run's token limit before this {page.what}."
                )
            except Exception as error:  # noqa: BLE001
                reading = Reading('', 'not read', f'The reader could not read this {page.what}: {type(error).__name__}.')

            if reading.confidence != 'not read':
                whole = True
                if _doubt(reading):
                    try:
                        quarters = await loop.run_in_executor(None, _quarters, page.picture)
                        again = await _call(client, settings.model, QUARTERS + prompt, quarters, gate, within_budget)
                        extra = _usage(again)
                        paid(extra)
                        reading = _compare(reading, again.output_text or '')
                        reading.usage = {k: v + extra[k] for k, v in reading.usage.items()}
                    except Spent:
                        whole = False
                        reading.unsure = (
                            f"{reading.unsure} Not read a second time: reading's share of the token limit was used.".strip()
                        )
                    except Exception as error:  # noqa: BLE001
                        whole = False
                        reading.unsure = f'{reading.unsure} A second reading failed ({type(error).__name__}).'.strip()
                if whole:
                    record = {'text': reading.text, 'confidence': reading.confidence, 'unsure': reading.unsure}
                    with contextlib.suppress(OSError):
                        await loop.run_in_executor(None, _write, _kept(keep, settings.model, key), record)
            all_readings[key] = reading
            done += 1
            report()
        finally:
            page.release()
            done_evt.set()
            in_flight.pop(key, None)

    stop_flag = False

    def producer_sync() -> None:
        nonlocal total_est
        for entry in files:
            if stop_flag:
                return
            suffix = PurePosixPath(entry['path']).suffix.lower()
            if not entry.get('junk') and suffix in OTHERS:
                skipped.append(f'{entry["path"]} ({OTHERS[suffix]})')
            if entry.get('junk') or suffix not in DOCUMENTS:
                continue
            try:
                for page in _iter_entry_pages(zip_path, entry, skipped):
                    if stop_flag:
                        page.release()
                        return
                    all_pages.append(page)
                    fut = asyncio.run_coroutine_threadsafe(queue.put(page), loop)
                    while not stop_flag:
                        try:
                            fut.result(timeout=0.1)
                            break
                        except TimeoutError:
                            continue
                    if stop_flag:
                        fut.cancel()
                        page.release()
                        return
            except Exception as error:  # noqa: BLE001
                skipped.append(f'{entry["path"]} ({type(error).__name__}: {error})'[:200])
        if not stop_flag:
            total_est = len(all_pages)

    async def producer() -> None:
        try:
            await asyncio.to_thread(producer_sync)
        finally:
            if not stop_flag:
                for _ in range(AT_ONCE):
                    await queue.put(None)

    async def worker() -> None:
        while True:
            page = await queue.get()
            if page is None:
                return
            await process_page(page)

    tasks = [asyncio.create_task(producer())] + [asyncio.create_task(worker()) for _ in range(AT_ONCE)]
    try:
        await asyncio.gather(*tasks)
    except BaseException:
        stop_flag = True
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise

    report()
    return all_pages, all_readings, skipped


async def ask(settings: Settings, page: Page, question: str) -> tuple[str, dict]:
    """One question about one page, answered in words; also returns what it cost."""
    where = f'{page.label} of {page.file}'
    prompt = QUESTION.format(where=where, question=question.strip())
    if page.text:
        prompt += WITH_TEXT.format(text=page.text)
    picture = page.load_picture()
    response = await _call(settings.client(), settings.model, prompt, picture, asyncio.Semaphore(1))
    return (response.output_text or '').strip(), _usage(response)


# What the lead gets ----------------------------------------------------------------------------------------------------


def bundle(found: Readings) -> bytes:
    """The readings as a zip: one Markdown file per packet file, at the packet path plus ".md", and index.md."""
    by_file: dict[str, list[Page]] = {}
    for page in found.pages:
        by_file.setdefault(page.file, []).append(page)
    index = [
        "# Readings of the packet's scans, pictures and PDF pages",
        '',
        'Each file below has a reading at its packet path plus ".md". "sure" means the reader rated the page high '
        "and listed nothing it could not read; settle every other page's doubts before you rely on them.",
        '',
    ]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for file, pages in by_file.items():
            parts, doubts = [f'# {file}', ''], []
            for page in pages:
                reading = found.readings[page.key]
                parts += [f'## {page.label.capitalize()}', '', reading.text or f'(not read: {reading.unsure})', '']
                if _doubt(reading):
                    doubts.append(f'{page.label} ({reading.confidence}): {reading.unsure or "no reason given"}')
            _add(archive, f'{file}.md', '\n'.join(parts))
            kind = 'picture' if pages[0].what == 'picture' else 'page'
            head = f'- {file}: {len(pages)} {kind}{"" if len(pages) == 1 else "s"}'
            index.append(head + (', all sure' if not doubts else '; doubts: ' + ' | '.join(doubts)))
        if found.skipped:
            index += ['', 'Not read (look at these yourself):'] + [f'- {s}' for s in found.skipped]
        _add(archive, 'index.md', '\n'.join(index) + '\n')
    return buffer.getvalue()


def _add(archive: zipfile.ZipFile, name: str, text: str) -> None:
    """One entry with a fixed date, so the same readings make the same zip and a follow-up need not upload it again."""
    archive.writestr(zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0)), text, zipfile.ZIP_DEFLATED)


def doubts(found: Readings) -> list[dict]:
    """Structured uncertainty records for every page where the reader was not sure, plus skipped files.
    Used by the workspace exception queue so low/medium-confidence OCR readings are never silently hidden."""
    items: list[dict] = []
    for page in found.pages:
        reading = found.readings.get(page.key)
        if reading is None:
            continue
        if _doubt(reading):
            items.append(
                {
                    'file': page.file,
                    'page': page.number,
                    'label': page.label,
                    'confidence': reading.confidence,
                    'unsure': reading.unsure or 'Reader marked this page uncertain without a specific note.',
                }
            )
    return items


def summary(found: Readings) -> dict:
    """For the run record and the Technical log."""
    unique = {p.key: found.readings[p.key] for p in found.pages}
    return {
        'pages': len(found.pages),
        'read_now': found.fresh,
        'sure': sum(not _doubt(r) for r in unique.values()),
        'doubts': sum(_doubt(r) for r in unique.values()),
        'not_read': sum(r.confidence == 'not read' for r in unique.values()),
        'seconds': round(found.seconds, 1),
        'skipped': found.skipped,
    }
