"""The agent sees a file as a person would: the sheet picture, document pages, the look_at_file tool and the look
before finishing."""

import asyncio
import io
import zipfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from agents import ToolOutputImage, ToolOutputText
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from PIL import Image, ImageDraw, ImageFont

from app import page_picture
from app.engine import looking
from app.engine.jobspec import Deliverable, JobSpec
from app.engine.runstore import RunStore
from app.sheet_picture import draw, tokens

THIN = Side(style='thin', color='000000')


def sample(path: Path, border: bool = True, rows: int = 2) -> Path:
    book = Workbook()
    sheet = book.active
    sheet.title = 'Payroll'
    sheet['A1'] = 'Payroll register'
    sheet['A1'].font = Font(bold=True, size=14)
    sheet['A1'].alignment = Alignment(horizontal='center')
    sheet.merge_cells('A1:D1')
    for column, name in enumerate(['Employee', 'Start date', 'Salary', 'Annual'], 1):
        cell = sheet.cell(2, column, name)
        cell.font = Font(bold=True)
        cell.fill = PatternFill('solid', fgColor='D9E1F2')
        if border:
            cell.border = Border(bottom=THIN)
    for r in range(3, 3 + rows):
        sheet.cell(r, 1, f'EMP{r:03d}')
        sheet.cell(r, 2, datetime(2026, 10, 31)).number_format = 'dd/mm/yyyy'
        sheet.cell(r, 3, 4200.5).number_format = '#,##0.00'
        sheet.cell(r, 4, f'=C{r}*12').number_format = '#,##0.00'
    total = 3 + rows
    sheet.cell(total, 3, f'=SUM(C3:C{total - 1})').number_format = '#,##0.00'
    for letter, width in zip('ABCD', (12, 12, 12, 14), strict=True):
        sheet.column_dimensions[letter].width = width
    book.save(path)
    return path


def pixel(png: bytes, x: int, y: int):
    with Image.open(io.BytesIO(png)) as image:
        return image.convert('RGB').getpixel((x, y))


def test_a_sheet_is_drawn_with_its_merged_title_shaded_header_dates_and_totals(tmp_path):
    picture = draw(sample(tmp_path / 'pay.xlsx'))
    assert picture.sheet == 'Payroll' and picture.tiles == ['A1:D5'] and len(picture.images) == 1
    title = picture.cells['A1']
    assert (title.text, title.span, title.bold, title.align) == ('Payroll register', 'A1:D1', True, 'center')
    header = picture.cells['A2']
    assert (header.text, header.bold, header.fill, header.borders) == ('Employee', True, '#d9e1f2', {'bottom': '#000000'})
    assert picture.cells['B3'].text == '31/10/2026' and picture.cells['B3'].align == 'right'
    assert picture.cells['D3'].text == '50,406.00'  # a formula's result, in its number format
    assert picture.cells['C5'].text == '8,401.00'  # the total, worked out
    assert picture.notes == []
    # The header's shade is really painted: the right end of B2, past its text, has the fill colour.
    png = picture.images[0]
    assert Image.open(io.BytesIO(png)).format == 'PNG' and 85 < tokens(png) < 2000
    assert pixel(png, 265, 60) == (0xD9, 0xE1, 0xF2)


def test_a_number_too_wide_for_its_column_shows_hashes_and_text_spills_into_empty_cells(tmp_path):
    book = Workbook()
    sheet = book.active
    sheet['A1'] = 123456789.25
    sheet['A1'].number_format = '#,##0.00'
    sheet['A2'] = 'A long label that runs on'
    book.save(tmp_path / 'narrow.xlsx')
    picture = draw(tmp_path / 'narrow.xlsx')
    assert set(picture.cells['A1'].text) == {'#'}
    assert picture.cells['A2'].text == 'A long label that runs on'


def test_hidden_rows_and_what_cannot_be_drawn_are_named_not_guessed(tmp_path):
    path = sample(tmp_path / 'pay.xlsx', rows=4)
    from openpyxl import load_workbook

    book = load_workbook(path)
    sheet = book['Payroll']
    sheet.row_dimensions[4].hidden = True
    chart = BarChart()
    chart.add_data(Reference(sheet, min_col=3, min_row=2, max_row=6), titles_from_data=True)
    sheet.add_chart(chart, 'F2')
    book.save(path)
    picture = draw(path)
    assert 'A4' not in picture.cells and 'A5' in picture.cells
    assert picture.notes == ['Hidden rows left out: 4.', '1 chart(s) on this sheet are not drawn.']


def test_a_big_sheet_is_drawn_as_tiles_with_their_own_labels(tmp_path):
    book = Workbook()
    for r in range(1, 151):
        book.active.cell(r, 1, r)
    book.save(tmp_path / 'long.xlsx')
    picture = draw(tmp_path / 'long.xlsx')
    assert len(picture.images) == 4 and picture.tiles[0].startswith('A1:A') and picture.tiles[-1].endswith(':A150')
    assert picture.notes == []
    for r in range(151, 301):
        book.active.cell(r, 1, r)
    book.save(tmp_path / 'long.xlsx')
    longer = draw(tmp_path / 'long.xlsx')
    assert longer.notes[0] == 'Rows 201-300 are not drawn; ask for them with cells.'
    assert longer.notes[1].startswith('Drawn as 4 of 5 pictures, up to row ')
    part = draw(tmp_path / 'long.xlsx', cells='A140:A150')
    assert part.tiles == ['A140:A150'] and 'A139' not in part.cells


class FakeBox:
    def __init__(self, files: dict[str, bytes]):
        self.files = files

    async def download(self, path: str) -> bytes:
        if path not in self.files:
            raise FileNotFoundError(path)
        return self.files[path]


def job_for(tmp_path, files, **extra):
    store = RunStore(tmp_path / 'runs')
    spec = JobSpec(id='j', module='payroll', goal='g', zip=tmp_path / 'p.zip',
                   deliverables=(Deliverable('pay.xlsx', template=tmp_path / 't.xlsx'),))  # fmt: skip
    return SimpleNamespace(main=FakeBox(files), store=store, spec=spec, look_before_finish=True,
                           looked_before_finish=False, **extra)  # fmt: skip


def test_look_at_file_returns_pictures_of_an_output_in_the_sandbox(tmp_path):
    data = sample(tmp_path / 'pay.xlsx').read_bytes()
    job = job_for(tmp_path, {'/mnt/data/outputs/pay.xlsx': data})
    items = asyncio.run(looking.look(job, '/mnt/data/outputs/pay.xlsx'))
    assert isinstance(items[0], ToolOutputText) and isinstance(items[1], ToolOutputImage) and len(items) == 2
    assert items[0].text.startswith('pay.xlsx, sheet "Payroll" (A1:D5).')
    assert items[1].image_url.startswith('data:image/png;base64,')
    assert 'Sheets in this workbook: Payroll.' in items[0].text
    events = (job.store.dir / 'events.jsonl').read_text(encoding='utf-8')
    assert '"file.looked"' in events and '"pictures": 1' in events
    # A wrong sheet or a file that is not a workbook gets a plain answer, not a failure.
    wrong = asyncio.run(looking.look(job, 'pay.xlsx', sheet='Nope'))
    assert wrong[0].text == 'pay.xlsx has no sheet "Nope". Its sheets: Payroll.'
    assert 'Read this one with code' in asyncio.run(looking.look(job, 'notes.md'))[0].text
    assert 'is not in the sandbox' in asyncio.run(looking.look(job, 'missing.xlsx'))[0].text
    assert 'detail is one of' in asyncio.run(looking.look(job, 'pay.xlsx', detail='huge'))[0].text


def test_the_picture_shows_a_missing_border(tmp_path):
    """A border the agent was asked for and left out is visible in the picture, so it can see and fix it."""
    with_border = draw(sample(tmp_path / 'a.xlsx', border=True)).images[0]
    without = draw(sample(tmp_path / 'b.xlsx', border=False)).images[0]
    # The bottom edge of the header row, at the right end of column A, past its text.
    assert pixel(with_border, 155, 75) == (0, 0, 0)
    assert pixel(without, 155, 75) != (0, 0, 0)
    # No gridlines: away from the row and column labels, the grey of a gridline appears nowhere, so any line is real.
    with Image.open(io.BytesIO(without)) as image:
        image = image.convert('RGB')
        w, h = image.size
        grey = sum(image.getpixel((x, y)) == (0xDA, 0xDC, 0xE0) for x in range(w // 2, w) for y in range(h // 2, h))
    assert grey == 0


def test_a_close_up_is_enlarged_so_a_thin_border_is_easy_to_see(tmp_path):
    """The model shrinks big pictures before reading them, which can blur a thin border into the gridlines. A small
    block asked for with cells comes back enlarged pixel for pixel, so the same border is several pixels thick."""

    def dark_rows(png: bytes) -> int:
        with Image.open(io.BytesIO(png)) as image:
            image = image.convert('RGB')
            x = image.width - 6  # the right end of column A, past its left-aligned text
            return sum(image.getpixel((x, y)) == (0, 0, 0) for y in range(image.height))

    with_border = draw(sample(tmp_path / 'a.xlsx', border=True), cells='A2:A3', zoom=True)
    without = draw(sample(tmp_path / 'b.xlsx', border=False), cells='A2:A3', zoom=True)
    assert with_border.zoom == 3 and without.zoom == 3
    assert dark_rows(with_border.images[0]) >= 3  # the 1-pixel border, three times over
    assert dark_rows(without.images[0]) == 0
    # Only a close-up the agent asks for is enlarged: not the pictures the app sends itself before a finish.
    assert draw(tmp_path / 'a.xlsx', cells='A2:A3').zoom == 1
    assert 'enlarged' not in looking._items(tmp_path / 'a.xlsx', 'pay.xlsx', None, '1:30', 1)[0][0].text
    # The agent is told when a picture is enlarged.
    job = job_for(tmp_path, {'/mnt/data/outputs/pay.xlsx': (tmp_path / 'a.xlsx').read_bytes()})
    items = asyncio.run(looking.look(job, 'pay.xlsx', part='A2:A3', detail='close'))
    assert items[0].text.startswith('pay.xlsx, sheet "Payroll" (A2:A3), enlarged 3 times.')
    assert 'enlarged' not in asyncio.run(looking.look(job, 'pay.xlsx', part='A2:A3'))[0].text  # only when asked


def test_the_first_passing_save_shows_the_deliverables_once_and_only_when_switched_on(tmp_path):
    job = job_for(tmp_path, {})
    sample(job.store.outputs / 'pay.xlsx', rows=40)
    assert asyncio.run(looking.before_finish(job, {'passed': False})) == []
    shown = asyncio.run(looking.before_finish(job, {'passed': True}))
    texts = [i.text for i in shown if isinstance(i, ToolOutputText)]
    assert texts[0].startswith('The checks passed. Before you finish, look at these pictures')
    assert any(t.startswith('pay.xlsx, top, sheet "Payroll"') for t in texts)
    assert any(t.startswith('pay.xlsx, around its totals') for t in texts)  # the total is on row 43
    assert sum(isinstance(i, ToolOutputImage) for i in shown) == 2
    events = (job.store.dir / 'events.jsonl').read_text(encoding='utf-8')
    assert '"outputs.pictured"' in events and '"tokens"' in events
    assert asyncio.run(looking.before_finish(job, {'passed': True})) == []  # once per run
    off = job_for(tmp_path / 'off', {})
    off.look_before_finish = False
    sample(off.store.outputs / 'pay.xlsx')
    assert asyncio.run(looking.before_finish(off, {'passed': True})) == []


def test_any_file_in_the_sandbox_can_be_looked_at_not_only_outputs(tmp_path):
    """Last year's workbook in the packet is drawn like an output; a path outside /mnt/data or climbing out is not."""
    data = sample(tmp_path / 'old.xlsx').read_bytes()
    job = job_for(tmp_path, {'/mnt/data/packet/2025/old payroll.xlsx': data})
    items = asyncio.run(looking.look(job, '/mnt/data/packet/2025/old payroll.xlsx'))
    assert items[0].text.startswith('/mnt/data/packet/2025/old payroll.xlsx, sheet "Payroll"') and len(items) == 2
    assert looking._sandbox_path('pay.xlsx') == '/mnt/data/outputs/pay.xlsx'
    assert looking._sandbox_path('packet/2025/old.xlsx') == '/mnt/data/packet/2025/old.xlsx'  # as the code sees it
    for bad in ('', '/mnt/data/packet/../../etc/passwd', '../x.xlsx'):
        try:
            looking._sandbox_path(bad)
            raise AssertionError(bad)
        except ValueError:
            pass


def pdf_of(path: Path, pages: int) -> Path:
    """A PDF whose pages are numbered in big digits, with a thin line across page 1."""
    drawn = []
    for n in range(1, pages + 1):
        page = Image.new('RGB', (595, 842), 'white')
        pen = ImageDraw.Draw(page)
        pen.text((40, 40), f'Page {n}', fill='black', font=ImageFont.load_default(size=40))
        if n == 1:
            pen.line((0, 600, 595, 600), fill='black', width=1)
        drawn.append(page)
    drawn[0].save(path, save_all=True, append_images=drawn[1:])
    return path


def test_a_pdf_is_shown_page_by_page_small_for_an_overview_or_in_close_quarters(tmp_path):
    path = pdf_of(tmp_path / 'memo.pdf', 6)
    normal = page_picture.pdf(path)
    assert len(normal.images) == 4 and normal.shown == 'pages 1-4 of 6'
    assert normal.notes == ['Pages 5-6 are not shown; ask for them with pages.']
    with Image.open(io.BytesIO(normal.images[0])) as first:
        assert min(first.size) == page_picture.MODEL_SHORT_SIDE  # as sharp as the model reads, no sharper
    assert page_picture.pdf(path, '5-6').shown == 'pages 5-6 of 6'
    overview = page_picture.pdf(path, detail='overview')
    assert len(overview.images) == 1 and overview.shown.startswith('pages 1-6 of 6, small') and overview.notes == []
    close = page_picture.pdf(path, '1', 'close')
    assert len(close.images) == 4 and close.shown.startswith('page 1 of 6, enlarged, in four quarters')
    with Image.open(io.BytesIO(close.images[2])) as quarter:
        assert min(quarter.size) >= page_picture.MODEL_SHORT_SIDE  # each quarter is read at full size
    past = page_picture.pdf(path, '1, 99')
    assert len(past.images) == 1 and past.notes == ['This document has 6 page(s), so 99 reached past the end.']
    for bad in ('x', '3-1', '9', '2-'):
        try:
            page_picture.pdf(path, bad)
            raise AssertionError(bad)
        except ValueError:
            pass


def test_the_tool_draws_a_packet_pdf_and_a_picture_file(tmp_path):
    Image.new('RGB', (3000, 2000), 'white').save(tmp_path / 'scan.png')
    job = job_for(tmp_path, {'/mnt/data/packet/memo.pdf': pdf_of(tmp_path / 'memo.pdf', 2).read_bytes(),
                             '/mnt/data/packet/scan.png': (tmp_path / 'scan.png').read_bytes()})  # fmt: skip
    items = asyncio.run(looking.look(job, '/mnt/data/packet/memo.pdf', part='2'))
    assert items[0].text == '/mnt/data/packet/memo.pdf, page 2 of 2.' and len(items) == 2
    picture = asyncio.run(looking.look(job, '/mnt/data/packet/scan.png'))
    assert picture[0].text == '/mnt/data/packet/scan.png, 3000x2000 pixels.' and len(picture) == 2
    assert len(asyncio.run(looking.look(job, '/mnt/data/packet/scan.png', detail='close'))) == 5
    events = (job.store.dir / 'events.jsonl').read_text(encoding='utf-8')
    assert '"file.looked"' in events and '"detail": "close"' in events


def test_a_word_document_is_turned_into_a_pdf_once_or_named_as_not_drawable(tmp_path, monkeypatch):
    word = tmp_path / 'letter.docx'
    with zipfile.ZipFile(word, 'w') as archive:
        archive.writestr('word/document.xml', '<document/>')
    made = []

    def fake_libreoffice(program, source, target):
        made.append(source)
        pdf_of(target, 1)

    monkeypatch.setattr(page_picture, '_soffice', lambda: 'soffice')
    monkeypatch.setattr(page_picture, '_with_libreoffice', fake_libreoffice)
    first = page_picture.word_to_pdf(word, tmp_path / 'pdfs')
    assert page_picture.word_to_pdf(word, tmp_path / 'pdfs') == first and len(made) == 1  # converted once
    job = job_for(tmp_path, {'/mnt/data/packet/letter.docx': word.read_bytes()})
    items = asyncio.run(looking.look(job, '/mnt/data/packet/letter.docx'))
    assert items[0].text == '/mnt/data/packet/letter.docx, page 1 of 1.' and len(items) == 2
    # A machine with neither LibreOffice nor Word says so, and points to reading the text instead.
    monkeypatch.setattr(page_picture, '_soffice', lambda: None)
    monkeypatch.setattr(page_picture, '_word_installed', lambda: False)
    with zipfile.ZipFile(word, 'w') as archive:
        archive.writestr('word/document.xml', '<another-version/>')
    told = asyncio.run(looking.look(job, '/mnt/data/packet/letter.docx'))
    assert len(told) == 2  # the sandbox still holds the first version, already converted
    job.main.files['/mnt/data/packet/letter.docx'] = word.read_bytes()
    told = asyncio.run(looking.look(job, '/mnt/data/packet/letter.docx'))
    assert len(told) == 1 and 'neither Microsoft Word nor LibreOffice' in told[0].text


def test_a_scanned_tiff_shows_each_frame_as_a_page_and_pages_go_as_jpeg(tmp_path):
    frames = [Image.new('RGB', (1200, 1700), 'white') for _ in range(3)]
    frames[0].save(tmp_path / 'fax.tiff', save_all=True, append_images=frames[1:])
    shown = page_picture.image(tmp_path / 'fax.tiff')
    assert len(shown.images) == 3 and shown.shown == 'pages 1-3 of 3'
    assert page_picture.image(tmp_path / 'fax.tiff', '3').shown == 'page 3 of 3'
    noise = Image.effect_noise((2000, 2000), 80).convert('RGB')  # a photo-like picture that compresses badly
    noise.save(tmp_path / 'photo.png')
    big = page_picture.image(tmp_path / 'photo.png').images[0]
    assert big.startswith(b'\xff\xd8') and looking._url(big).startswith('data:image/jpeg;base64,')
    assert looking._url(page_picture.image(tmp_path / 'fax.tiff').images[0]).startswith('data:image/jpeg;base64,')


def test_the_agent_is_told_when_a_sheet_cannot_be_enlarged_or_has_no_overview(tmp_path):
    data = sample(tmp_path / 'pay.xlsx', rows=150).read_bytes()
    job = job_for(tmp_path, {'/mnt/data/outputs/pay.xlsx': data})
    close = asyncio.run(looking.look(job, 'pay.xlsx', detail='close'))[0].text
    assert 'Too large to enlarge; ask for a smaller block of cells' in close
    overview = asyncio.run(looking.look(job, 'pay.xlsx', detail='overview'))[0].text
    assert 'A sheet has no overview of its own' in overview and 'Sheets in this workbook: Payroll.' in overview


def test_the_picture_before_finishing_shows_the_sheet_the_agent_worked_on(tmp_path):
    """In a workbook of monthly tabs, the new month is the one to look at, not the first tab."""
    from openpyxl import load_workbook

    job = job_for(tmp_path, {})
    path = sample(job.store.outputs / 'pay.xlsx')
    book = load_workbook(path)
    book.create_sheet('Jul').append(['July rows'])
    book.save(path)
    shown = asyncio.run(looking.before_finish(job, {'passed': True, 'main_sheets': {'pay.xlsx': 'Jul'}}))
    assert any(i.text.startswith('pay.xlsx, top, sheet "Jul"') for i in shown if isinstance(i, ToolOutputText))


def test_the_checks_name_the_sheet_with_most_written_rows(tmp_path):
    from openpyxl import Workbook

    from app.engine.checks import run_checks

    template = Workbook()
    template.active.title = 'Jun'
    template.active.append(['Date', 'Payee', 'Amount'])
    template.save(tmp_path / 't.xlsx')
    template.create_sheet('Jul')
    for row in (['Date', 'Payee', 'Amount'], ['07-21-26', 'PwC', 6000], ['07-21-26', 'TM', 9]):
        template['Jul'].append(row)
    (tmp_path / 'out').mkdir()
    template.save(tmp_path / 'out' / 'pay.xlsx')
    spec = job_for(tmp_path, {}).spec
    assert run_checks(tmp_path / 'out', spec, [], proof='file')['main_sheets'] == {'pay.xlsx': 'Jul'}


def test_a_see_through_picture_is_shown_on_white_and_same_named_files_never_share_a_copy(tmp_path):
    clear = Image.new('RGBA', (900, 900), (0, 0, 0, 0))  # black but fully see-through, with black text on it
    ImageDraw.Draw(clear).rectangle((100, 100, 300, 140), fill=(0, 0, 0, 255))
    clear.save(tmp_path / 'logo.png')
    shown = page_picture.image(tmp_path / 'logo.png').images[0]
    assert pixel(shown, 5, 5) == (255, 255, 255) and pixel(shown, 150, 100) == (0, 0, 0)
    a, b = sample(tmp_path / 'a.xlsx', rows=2).read_bytes(), sample(tmp_path / 'b.xlsx', rows=5).read_bytes()
    job = job_for(tmp_path, {'/mnt/data/packet/a/b/pay.xlsx': a, '/mnt/data/packet/a_b/pay.xlsx': b})
    first = asyncio.run(looking.look(job, '/mnt/data/packet/a/b/pay.xlsx'))[0].text
    second = asyncio.run(looking.look(job, '/mnt/data/packet/a_b/pay.xlsx'))[0].text
    assert '(A1:D5)' in first and '(A1:D8)' in second
    assert len({p.parent for p in (job.store.dir / 'looks').rglob('pay.xlsx')}) == 2
