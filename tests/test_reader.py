"""Scans and pictures read before the lead agent starts (app/engine/reader.py), and the lead's question tool."""

import asyncio
import io
import json
import zipfile
from types import SimpleNamespace

import httpx
from openai import APIStatusError
from PIL import Image, ImageDraw

from app.engine import agent as engine
from app.engine import reader
from app.engine.checks import inventory


def page_picture(text: str = 'TOTAL 65.00', size=(1200, 1700)) -> Image.Image:
    """A white page with a little dark print near its top left, like a short receipt."""
    image = Image.new('RGB', size, 'white')
    ImageDraw.Draw(image).text((100, 120), text, fill='black')
    return image


def packet(tmp_path):
    """A zip with a two-page PDF, a picture, a Word file holding one picture and one icon, and a workbook."""
    pdf = io.BytesIO()
    page_picture('PAGE ONE').save(pdf, 'PDF', save_all=True, append_images=[page_picture('PAGE TWO')])
    png = io.BytesIO()
    page_picture().save(png, 'PNG')
    word = io.BytesIO()
    big, icon = io.BytesIO(), io.BytesIO()
    page_picture('SCANNED').save(big, 'PNG')
    Image.new('RGB', (40, 40), 'red').save(icon, 'PNG')
    with zipfile.ZipFile(word, 'w') as docx:
        docx.writestr('word/document.xml', '<w:document/>')
        docx.writestr('word/media/image1.png', big.getvalue())
        docx.writestr('word/media/image2.png', icon.getvalue())
    path = tmp_path / 'packet.zip'
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('docs/claim.pdf', pdf.getvalue())
        archive.writestr('docs/receipt.png', png.getvalue())
        archive.writestr('docs/letter.docx', word.getvalue())
        archive.writestr('docs/sheet.xlsx', b'not read by eye')
    return path


class Responses:
    """Stands in for client.responses: answers each page, or fails as told, and counts the calls."""

    def __init__(self, answer='Text\nConfidence: high\nUnsure: none', fail=()):
        self.answer, self.fail, self.calls = answer, list(fail), []

    async def create(self, **request):
        self.calls.append(request)
        if self.fail:
            raise self.fail.pop(0)
        usage = SimpleNamespace(input_tokens=1000, output_tokens=200, input_tokens_details=None)
        return SimpleNamespace(output_text=self.answer, usage=usage)


def settings_with(responses):
    client = SimpleNamespace(responses=responses)
    return SimpleNamespace(client=lambda: client, model='reader-model')


def refused(status: int) -> APIStatusError:
    response = httpx.Response(status, request=httpx.Request('POST', 'https://example.test'))
    return APIStatusError('no', response=response, body=None)


def read_pages(settings, pages, keep, on_progress=None, budget=None, spent_log=None):
    """Feed synthetic Page objects through the production read_batched() pipeline."""
    orig_iter, orig_count = reader._iter_entry_pages, reader._count_document_pages
    reader._iter_entry_pages = lambda _z, _e, _s: iter(pages)
    reader._count_document_pages = lambda _z, _f: len(pages)
    try:
        _, readings, _ = asyncio.run(
            reader.read_batched(
                settings, keep, [{'path': 'fake.png', 'member': 'fake.png'}], keep, on_progress, budget, spent_log
            )
        )
        return readings
    finally:
        reader._iter_entry_pages, reader._count_document_pages = orig_iter, orig_count


def test_every_pdf_page_picture_and_word_picture_is_drawn_and_workbooks_are_left_to_code(tmp_path):
    zip_path = packet(tmp_path)
    pages, _, skipped = asyncio.run(reader.read_batched(settings_with(Responses()), zip_path, inventory(zip_path), tmp_path / 'kept'))
    assert skipped == []
    assert [(p.file, p.label) for p in pages] == [
        ('claim.pdf', 'page 1'), ('claim.pdf', 'page 2'),  # paths below the zip's one top folder, as listed
        ('letter.docx', 'picture 1'),  # the 40-pixel icon is left out
        ('receipt.png', 'page 1'),
    ]  # fmt: skip
    for page in pages:
        assert page.load_picture().startswith(b'\xff\xd8')  # JPEG
    # The margins are cut off: only the print and a little white around it are sent.
    receipt = Image.open(io.BytesIO(pages[-1].load_picture()))
    assert receipt.width < 300 and receipt.height < 150


def test_a_damaged_file_is_listed_as_not_read_and_the_rest_still_are(tmp_path):
    path = tmp_path / 'packet.zip'
    good = io.BytesIO()
    page_picture().save(good, 'PNG')
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('broken.pdf', b'%PDF-1.4 not really')
        archive.writestr('fine.png', good.getvalue())
    pages, _, skipped = asyncio.run(reader.read_batched(settings_with(Responses()), path, inventory(path), tmp_path / 'kept'))
    assert [p.file for p in pages] == ['fine.png']
    assert len(skipped) == 1 and skipped[0].startswith('broken.pdf (')


def test_pages_are_read_once_and_kept_so_a_later_run_reads_nothing_again(tmp_path):
    zip_path = packet(tmp_path)
    first = Responses()
    progress = []
    pages, readings, _ = asyncio.run(
        reader.read_batched(settings_with(first), zip_path, inventory(zip_path), tmp_path / 'kept', lambda *a: progress.append(a))
    )
    assert len(first.calls) == 4 and progress[0] == (0, 4, 0) and progress[-1] == (4, 4, 0)
    assert all(r.confidence == 'high' and r.unsure == '' and r.usage for r in readings.values())
    call = first.calls[0]
    assert call['model'] == 'reader-model' and call['store'] is False and call['reasoning'] == {'effort': 'low'}
    assert call['input'][0]['content'][1]['image_url'].startswith('data:image/jpeg;base64,')

    again = Responses()
    _, kept, _ = asyncio.run(reader.read_batched(settings_with(again), zip_path, inventory(zip_path), tmp_path / 'kept'))
    assert again.calls == [] and all(not r.usage for r in kept.values())
    assert {k: r.text for k, r in kept.items()} == {k: r.text for k, r in readings.items()}


def test_a_page_with_a_text_layer_goes_with_its_text(tmp_path):
    page = reader.Page('a.pdf', 1, b'\xff\xd8 picture', text='Invoice 42 total 10.00')
    responses = Responses()
    read_pages(settings_with(responses), [page], tmp_path)
    prompt = responses.calls[0]['input'][0]['content'][0]['text']
    assert 'text layer' in prompt and 'Invoice 42 total 10.00' in prompt


def test_a_busy_service_is_tried_again_and_a_refused_page_is_marked_not_read(tmp_path, monkeypatch):
    monkeypatch.setattr(reader, 'WAITS', (0, 0, 0))
    busy = Responses(fail=[refused(429), refused(503)])
    page = reader.Page('a.png', 1, b'\xff\xd8 one')
    readings = read_pages(settings_with(busy), [page], tmp_path / 'a')
    assert len(busy.calls) == 3 and readings[page.key].confidence == 'high'

    refusing = Responses(fail=[refused(400)])
    other = reader.Page('b.png', 1, b'\xff\xd8 two')
    readings = read_pages(settings_with(refusing), [other], tmp_path / 'b')
    assert len(refusing.calls) == 1 and readings[other.key].confidence == 'not read'
    assert not (tmp_path / 'b').exists()  # nothing kept, so the next run tries again


def test_the_reading_says_how_sure_it_is_and_what_it_could_not_read():
    sure = reader._parse('# Receipt\nTOTAL 65.00\n\nConfidence: high  \nUnsure: none')
    assert (sure.confidence, sure.unsure) == ('high', '')
    unsure = reader._parse('Text\n**Confidence:** medium\n**Unsure:** the total may be 65.00 or 85.00')
    assert (unsure.confidence, unsure.unsure) == ('medium', 'the total may be 65.00 or 85.00')
    assert reader._parse('no lines at the end').confidence == 'not given'


def test_the_lead_gets_one_reading_per_file_and_an_index_of_the_doubts(tmp_path):
    pages = [reader.Page('docs/claim.pdf', 1, b'1'), reader.Page('docs/claim.pdf', 2, b'2'),
             reader.Page('docs/receipt.png', 1, b'3')]  # fmt: skip
    readings = {
        pages[0].key: reader.Reading('PAGE ONE', 'high', ''),
        pages[1].key: reader.Reading('PAGE TWO 6?.00', 'medium', 'the total may be 65.00'),
        pages[2].key: reader.Reading('RECEIPT', 'high', ''),
    }
    found = reader.Readings(pages, readings, skipped=['broken.pdf (PdfiumError)'])
    with zipfile.ZipFile(io.BytesIO(reader.bundle(found))) as archive:
        claim = archive.read('docs/claim.pdf.md').decode()
        index = archive.read('index.md').decode()
    assert claim.index('## Page 1') < claim.index('PAGE ONE') < claim.index('## Page 2') < claim.index('PAGE TWO')
    assert '- docs/claim.pdf: 2 pages; doubts: page 2 (medium): the total may be 65.00' in index
    assert '- docs/receipt.png: 1 page, all sure' in index
    assert 'broken.pdf (PdfiumError)' in index
    assert reader.summary(found) | {'seconds': 0} == {
        'pages': 3, 'read_now': 0, 'sure': 2, 'doubts': 1, 'not_read': 0, 'seconds': 0,
        'skipped': ['broken.pdf (PdfiumError)'],
    }  # fmt: skip


def ask_job(tmp_path, responses):
    page = reader.Page('docs/receipt.png', 1, b'\xff\xd8 receipt')
    found = reader.Readings([page], {page.key: reader.Reading('R', 'high', '')})
    events = []
    store = SimpleNamespace(event=lambda name, **data: events.append((name, data)))
    job = SimpleNamespace(files=[{'path': 'docs/receipt.png'}, {'path': 'docs/sheet.xlsx'}], readings=found,
                          settings=settings_with(responses), reader_usage=[], store=store)  # fmt: skip
    return job, events


def ask(job, **arguments):
    from agents.tool_context import ToolContext

    raw = json.dumps(arguments)
    context = ToolContext(job, tool_name='ask_about_page', tool_call_id='1', tool_arguments=raw)
    return asyncio.run(engine.ask_about_page.on_invoke_tool(context, raw))


def test_the_lead_asks_about_a_page_in_words_and_pays_for_it(tmp_path):
    responses = Responses(answer='The total is MYR 65.00, printed at the bottom.')
    job, events = ask_job(tmp_path, responses)
    said = ask(job, file='/mnt/data/packet/docs/receipt.png', page=1, question='What is the total?')
    assert said == 'The total is MYR 65.00, printed at the bottom.'
    assert 'What is the total?' in responses.calls[0]['input'][0]['content'][0]['text']
    assert job.reader_usage == [{'requests': 1, 'input_tokens': 1000, 'cached_input_tokens': 0, 'output_tokens': 200}]
    assert events == [('page.asked', {'file': 'docs/receipt.png', 'page': 1, 'question': 'What is the total?'})]


def test_asking_about_a_page_that_is_not_there_says_what_to_do_instead(tmp_path):
    job, _ = ask_job(tmp_path, Responses())
    assert 'pages 1 to 1' in ask(job, file='docs/receipt.png', page=3, question='?')
    assert 'Read it with code' in ask(job, file='docs/sheet.xlsx', page=1, question='?')
    assert 'not a packet file' in ask(job, file='summary.xlsx', page=1, question='?')


def jpeg_page(text='TOTAL 960.00'):
    out = io.BytesIO()
    page_picture(text, size=(400, 500)).save(out, 'JPEG')
    return out.getvalue()


class Answers(Responses):
    """Gives each call the next answer in turn."""

    def __init__(self, *answers):
        super().__init__()
        self.answers = list(answers)

    async def create(self, **request):
        self.answer = self.answers.pop(0)
        return await super().create(**request)


def test_a_page_the_reader_is_not_sure_of_is_read_again_and_each_disagreement_becomes_a_doubt(tmp_path):
    first = 'Invoice No: CP-3200\nTOTAL (RM): 960.00\nConfidence: medium\nUnsure: none'
    second = 'Invoice No: CP-3302\nTOTAL (RM): 980.00\nConfidence: medium\nUnsure: the number is blurred'
    page = reader.Page('scans/invoice.png', 1, jpeg_page())
    responses = Answers(first, second)
    reading = read_pages(settings_with(responses), [page], tmp_path)[page.key]
    assert len(responses.calls) == 2 and reading.confidence == 'low'
    again = responses.calls[1]['input'][0]['content']
    assert 'four overlapping enlarged quarters' in again[0]['text'] and len(again) == 5  # the prompt, four quarters
    assert 'the first reads 960.00, CP-3200, the second 980.00, CP-3302' in reading.unsure
    assert reading.usage == {'requests': 2, 'input_tokens': 2000, 'cached_input_tokens': 0, 'output_tokens': 400}

    agreeing = Answers('Total 12.50\nConfidence: medium\nUnsure: faint', 'Total 12.50\nConfidence: high\nUnsure: none')
    other = reader.Page('scans/other.png', 1, jpeg_page('faint'))
    reading = read_pages(settings_with(agreeing), [other], tmp_path)[other.key]
    assert (reading.confidence, reading.unsure) == ('medium', 'faint')  # two readings agree: as the first said

    sure = Responses()
    read_pages(settings_with(sure), [reader.Page('a.png', 1, b'\xff\xd8 clear')], tmp_path)
    assert len(sure.calls) == 1  # a page read with no doubt is read once


def test_a_failed_second_reading_keeps_the_first_with_its_doubt_and_is_not_kept_for_later(tmp_path):
    page = reader.Page('scans/invoice.png', 1, jpeg_page())
    responses = Responses('TOTAL 960.00\nConfidence: medium\nUnsure: none')
    first = responses.create

    async def second_fails(**request):
        if responses.calls:
            responses.calls.append(request)
            raise refused(400)
        return await first(**request)

    responses.create = second_fails
    reading = read_pages(settings_with(responses), [page], tmp_path)[page.key]
    assert reading.confidence == 'medium' and 'TOTAL 960.00' in reading.text
    assert 'A second reading failed (APIStatusError)' in reading.unsure and reading.usage['requests'] == 1
    assert not any(tmp_path.rglob('*.json'))  # tried again in full on the next run


def test_any_error_on_one_page_leaves_that_page_not_read_and_keeps_the_others(tmp_path):
    good, bad = reader.Page('a.png', 1, b'\xff\xd8 a'), reader.Page('b.png', 1, b'\xff\xd8 b')
    responses = Responses(fail=[ValueError('odd answer')])
    readings = read_pages(settings_with(responses), [bad, good], tmp_path)
    assert readings[bad.key].confidence == 'not read' and 'ValueError' in readings[bad.key].unsure
    assert readings[good.key].confidence == 'high'


def test_reading_stops_starting_pages_once_its_token_budget_is_used(tmp_path, monkeypatch):
    monkeypatch.setattr(reader, 'AT_ONCE', 1)
    pages = [reader.Page(f'{n}.png', 1, f'\xff\xd8 {n}'.encode()) for n in range(3)]
    responses = Responses()
    readings = read_pages(settings_with(responses), pages, tmp_path, budget=1500)
    assert len(responses.calls) == 2  # 1,200 tokens after the first page, 2,400 after the second
    assert sum(r.confidence == 'not read' for r in readings.values()) == 1
    assert any('token limit' in r.unsure for r in readings.values())


class SlowResponses(Responses):
    """Answers only after giving way to other tasks, as a real network call does."""

    async def create(self, **request):
        await asyncio.sleep(0)
        return await super().create(**request)


def test_the_budget_is_checked_as_each_call_starts_not_while_it_waits_its_turn(tmp_path, monkeypatch):
    monkeypatch.setattr(reader, 'AT_ONCE', 1)
    pages = [reader.Page(f'{n}.png', 1, f'\xff\xd8 {n}'.encode()) for n in range(10)]
    responses = SlowResponses()
    readings = read_pages(settings_with(responses), pages, tmp_path, budget=1500)
    assert len(responses.calls) == 2  # all ten pages queue at once; only the first two calls start under budget
    assert sum(r.confidence == 'not read' for r in readings.values()) == 8


def test_a_paid_first_reading_is_counted_even_when_the_second_is_cut_short(tmp_path):
    page = reader.Page('scans/invoice.png', 1, jpeg_page())
    spent = []

    class Stops(Responses):
        async def create(self, **request):
            if self.calls:  # the second reading: the run is stopped while it waits for the answer
                self.calls.append(request)
                raise asyncio.CancelledError()
            return await super().create(**request)

    responses = Stops(answer='Text\nConfidence: medium\nUnsure: a blurred total')
    try:
        read_pages(settings_with(responses), [page], tmp_path, spent_log=spent)
    except asyncio.CancelledError:
        pass
    assert len(responses.calls) == 2 and len(spent) == 1 and spent[0]['input_tokens'] == 1000


def test_readings_of_another_model_are_not_reused(tmp_path):
    page = reader.Page('a.png', 1, b'\xff\xd8 a')
    read_pages(settings_with(Responses()), [page], tmp_path)
    other = Responses()
    read_pages(SimpleNamespace(client=lambda: SimpleNamespace(responses=other), model='new'), [page], tmp_path)
    assert len(other.calls) == 1


def test_the_same_readings_make_the_same_zip_and_unreadable_pictures_are_listed(tmp_path):
    zip_path = packet(tmp_path)
    pages, readings, skipped = asyncio.run(
        reader.read_batched(settings_with(Responses()), zip_path, inventory(zip_path), tmp_path / 'kept')
    )
    found = reader.Readings(pages, readings, skipped)
    first = reader.bundle(found)
    import time as clock

    clock.sleep(2.1)  # a zip entry's time is kept to two seconds
    assert reader.bundle(found) == first

    word = io.BytesIO()
    with zipfile.ZipFile(word, 'w') as docx:
        docx.writestr('word/media/image1.emf', b'not a picture Pillow opens')
    path = tmp_path / 'other.zip'
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('letter.docx', word.getvalue())
        archive.writestr('old.doc', b'x')
        archive.writestr('inner.zip', b'x')
    pages, _, skipped = asyncio.run(
        reader.read_batched(settings_with(Responses()), path, inventory(path), tmp_path / 'kept2')
    )
    assert pages == [] and len(skipped) == 3
    assert any('image1.emf' in s for s in skipped) and any(s.startswith('old.doc') for s in skipped)
