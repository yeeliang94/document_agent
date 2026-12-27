"""Tests for proxy resilience, parallel downloads, local output looks, zipped restores, check caching and PNG size."""

from __future__ import annotations

import asyncio
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import httpx
from agents.tool_context import ToolContext
from openai import APIStatusError, Timeout
from openpyxl import Workbook
from PIL import Image

from app import sheet_picture
from app.engine import agent as engine
from app.engine import looking, reader
from app.engine.endpoint import Settings as Endpoint
from app.engine.runstore import RunStore


def test_endpoint_uses_split_timeout_for_proxy_connects():
    client = Endpoint(api_key='sk-test', base_url='https://proxy.example/v1').client()
    assert isinstance(client.timeout, Timeout)
    assert client.timeout.connect == 30.0
    assert client.timeout.write == 120.0
    assert client.timeout.read == 600.0


def test_reader_call_disables_sdk_retries_to_avoid_double_retrying():
    seen = []

    class FakeResponses:
        async def create(self, **kwargs):
            return SimpleNamespace(output_text='Confidence: high\nUnsure: none', usage=None)

    class FakeClient:
        def __init__(self):
            self.responses = FakeResponses()

        def with_options(self, **kwargs):
            seen.append(kwargs)
            return self

    asyncio.run(reader._call(FakeClient(), 'gpt-test', 'read', b'\xff\xd8\xff', asyncio.Semaphore(1)))
    assert seen == [{'max_retries': 0}]


def test_sync_outputs_downloads_in_parallel_and_keeps_list_order(tmp_path):
    active, peak = 0, 0

    class SlowBox:
        async def list_files(self):
            return [
                {'id': 'a1', 'path': '/mnt/data/outputs/a.txt'},
                {'id': 'b1', 'path': '/mnt/data/outputs/b.txt'},
                {'id': 'c1', 'path': '/mnt/data/outputs/c.txt'},
                {'id': 'a2', 'path': '/mnt/data/outputs/a.txt'},  # later entry for same path must win
            ]

        async def download_id(self, file_id):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.02)
            active -= 1
            return f'data-{file_id}'.encode()

    store = RunStore(tmp_path / 'runs')
    saved = asyncio.run(engine.sync_outputs(SlowBox(), store))
    assert saved == ['a.txt', 'b.txt', 'c.txt']
    assert peak >= 2  # concurrent, not sequential
    assert (store.outputs / 'a.txt').read_bytes() == b'data-a2'


def test_save_outputs_reuses_one_list_files_call_for_note_programs(tmp_path):
    lists = 0

    class Box:
        async def list_files(self):
            nonlocal lists
            lists += 1
            return [
                {'id': 'o1', 'path': '/mnt/data/outputs/notes.md'},
                {'id': 'r1', 'path': engine.RUN_LOG},
            ]

        async def download_id(self, file_id):
            return b'notes' if file_id == 'o1' else b'my-skill/run.py\n'

    store = RunStore(tmp_path / 'runs')
    spec = SimpleNamespace(
        deliverables=(), rules=(), skills=({'name': 'my-skill', 'programs': ('run.py',)},), context='', client_notes=''
    )
    job = SimpleNamespace(
        main=Box(),
        store=store,
        spec=spec,
        files=[],
        proof='none',
        saved=False,
        outputs_copied=False,
        deleted=set(),
        versions=None,
        control=engine.Control(),
        look_before_finish=False,
        looked_before_finish=False,
        skills_run=[],
        rules_given='',
        rules_held_before=None,
        usage=[],
        scout_usage=[],
        review_usage=[],
        reader_usage=[],
        max_tokens=1_000_000,
        turns_used=0,
        calls=0,
        stage='reading',
        clock=None,
        time_limit=0,
        waits=0,
        answerer=SimpleNamespace(answered=[]),
    )
    ctx = ToolContext(job, tool_name='save_outputs', tool_call_id='1', tool_arguments='{}')
    asyncio.run(engine.save_outputs.on_invoke_tool(ctx, '{}'))
    assert lists == 1
    assert job.skills_run == ['my-skill/run.py']


def test_look_at_file_reads_synced_outputs_locally_without_sandbox_download(tmp_path):
    store = RunStore(tmp_path / 'runs')
    wb = Workbook()
    wb.active['A1'] = 'Total'
    wb.active['B1'] = 42
    wb.save(store.outputs / 'result.xlsx')

    downloads = 0

    class Box:
        async def download(self, path):
            nonlocal downloads
            downloads += 1
            return (store.outputs / 'result.xlsx').read_bytes()

    job = SimpleNamespace(main=Box(), store=store, files=[], zip_path=None, outputs_copied=True)
    items = asyncio.run(looking.look(job, 'result.xlsx'))
    assert downloads == 0 and len(items) >= 2

    job.outputs_copied = False
    items = asyncio.run(looking.look(job, 'result.xlsx'))
    assert downloads == 1 and len(items) >= 2


def test_upload_outputs_packs_into_one_zip(tmp_path):
    outputs = tmp_path / 'outputs'
    outputs.mkdir()
    (outputs / 'notes.md').write_text('hello', encoding='utf-8')
    (outputs / 'sub').mkdir()
    (outputs / 'sub' / 'data.json').write_text('{}', encoding='utf-8')

    uploaded = []

    class Box:
        async def upload_bytes(self, filename, data):
            uploaded.append((filename, data))
            return f'/mnt/data/{filename}'

    remote, as_zip = asyncio.run(engine._upload_outputs(Box(), outputs))
    assert as_zip is True
    assert remote == '/mnt/data/outputs.zip'
    assert len(uploaded) == 1
    with zipfile.ZipFile(io.BytesIO(uploaded[0][1])) as zf:
        assert sorted(zf.namelist()) == ['notes.md', 'sub/data.json']


def test_check_caches_by_outputs_fingerprint_and_invalidates_on_change(tmp_path, monkeypatch):
    calls = 0

    def fake_run_checks(*args, **kwargs):
        nonlocal calls
        calls += 1
        return {'passed': True, 'issues': [], 'summary': {}}

    monkeypatch.setattr(engine, 'run_checks', fake_run_checks)
    store = RunStore(tmp_path / 'runs')
    (store.outputs / 'notes.md').write_text('v1', encoding='utf-8')
    job = SimpleNamespace(
        store=store, spec=SimpleNamespace(), files=[], proof='none', answerer=SimpleNamespace(answered=[])
    )

    assert engine._check(job)['passed'] is True
    assert engine._check(job)['passed'] is True
    assert calls == 1

    (store.outputs / 'notes.md').write_text('v2', encoding='utf-8')
    assert engine._check(job)['passed'] is True
    assert calls == 2


def test_drive_falls_back_when_gateway_refuses_compaction(tmp_path, monkeypatch):
    calls = []

    def bad_request():
        resp = httpx.Response(400, request=httpx.Request('POST', 'https://gw.example/v1/responses'))
        return APIStatusError('context_management unsupported', response=resp, body=None)

    def fake_streamed(agent, prompt, **kwargs):
        calls.append(agent.model_settings.context_management)
        if agent.model_settings.context_management:
            async def fail():
                raise bad_request()
                yield  # pragma: no cover

            return SimpleNamespace(
                stream_events=fail,
                new_items=[],
                to_input_list=lambda: [],
                context_wrapper=SimpleNamespace(usage=SimpleNamespace(requests=0, input_tokens=0, output_tokens=0, input_tokens_details=None, output_tokens_details=None)),
                current_turn=0,
                final_output=None,
                cancel=lambda **_: None,
            )

        async def ok():
            if False:
                yield

        return SimpleNamespace(
            stream_events=ok,
            new_items=[],
            to_input_list=lambda: [],
            context_wrapper=SimpleNamespace(usage=SimpleNamespace(requests=1, input_tokens=10, output_tokens=5, input_tokens_details=None, output_tokens_details=None)),
            current_turn=1,
            final_output=engine.JobSummary(status='complete', headline='Done'),
            cancel=lambda **_: None,
        )

    monkeypatch.setattr(engine.Runner, 'run_streamed', staticmethod(fake_streamed))
    store = RunStore(tmp_path / 'runs')
    agent = SimpleNamespace(model_settings=engine._settings('medium', cache_key=None, condense_at=200_000, summary=None))
    job = SimpleNamespace(
        settings=Endpoint(api_key='k', base_url='https://gw.example/v1'),
        store=store,
        files=[],
        max_turns=10,
        turns_used=0,
        calls=0,
        tools_running=[],
        usage=[],
        scout_usage=[],
        review_usage=[],
        reader_usage=[],
        max_tokens=1_000_000,
        wait={},
        refused=set(),
        warned=set(),
        clock=None,
        time_limit=0,
        waits=0,
        stage='reading',
        plan=[],
    )
    res = asyncio.run(engine._drive(agent, 'Start', job, store, lambda _: None, engine.Control()))
    assert res.final_output.status == 'complete'
    assert calls == [[{'type': 'compaction', 'compact_threshold': 200_000}], None]
    events = [json.loads(line)['event'] for line in (store.dir / 'events.jsonl').read_text().splitlines()]
    assert 'condense.refused' in events


def test_drive_resets_retry_counter_after_progress(tmp_path, monkeypatch):
    drops = 0

    def transient_error():
        resp = httpx.Response(502, request=httpx.Request('POST', 'https://gw.example/v1/responses'))
        return APIStatusError('bad gateway', response=resp, body=None)

    def fake_streamed(agent, prompt, **kwargs):
        nonlocal drops
        drops += 1
        if drops <= 5:  # more than len(RETRY_WAITS) == 3, but each stream makes progress before dropping
            async def fail_after_work():
                raise transient_error()
                yield  # pragma: no cover

            return SimpleNamespace(
                stream_events=fail_after_work,
                new_items=[{'type': 'message', 'role': 'assistant', 'content': f'step {drops}'}],
                to_input_list=lambda: [{'role': 'user', 'content': f'progress {drops}'}],
                context_wrapper=SimpleNamespace(usage=SimpleNamespace(requests=1, input_tokens=10, output_tokens=5, input_tokens_details=None, output_tokens_details=None)),
                current_turn=1,
                final_output=None,
                cancel=lambda **_: None,
            )

        async def ok():
            if False:
                yield

        return SimpleNamespace(
            stream_events=ok,
            new_items=[],
            to_input_list=lambda: [],
            context_wrapper=SimpleNamespace(usage=SimpleNamespace(requests=1, input_tokens=10, output_tokens=5, input_tokens_details=None, output_tokens_details=None)),
            current_turn=1,
            final_output=engine.JobSummary(status='complete', headline='Done'),
            cancel=lambda **_: None,
        )

    monkeypatch.setattr(engine, 'RETRY_WAITS', (0, 0, 0))
    monkeypatch.setattr(engine.Runner, 'run_streamed', staticmethod(fake_streamed))
    store = RunStore(tmp_path / 'runs')
    agent = SimpleNamespace(model_settings=engine._settings('medium'))
    job = SimpleNamespace(
        settings=Endpoint(api_key='k', base_url='https://gw.example/v1'),
        store=store,
        files=[],
        max_turns=20,
        turns_used=0,
        calls=0,
        tools_running=[],
        usage=[],
        scout_usage=[],
        review_usage=[],
        reader_usage=[],
        max_tokens=1_000_000,
        wait={},
        refused=set(),
        warned=set(),
        clock=None,
        time_limit=0,
        waits=0,
        stage='reading',
        plan=[],
    )
    res = asyncio.run(engine._drive(agent, 'Start', job, store, lambda _: None, engine.Control()))
    assert res.final_output.status == 'complete'
    assert drops == 6


def test_sheet_picture_encodes_palette_png(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(['Name', 'Amount', 'Date'])
    for i in range(1, 20):
        ws.append([f'Item {i}', i * 100.5, '2026-12-01'])
    path = Path(tmp_path / 'sheet.xlsx')
    wb.save(path)

    pic = sheet_picture.draw(path)
    png = pic.images[0]
    with Image.open(io.BytesIO(png)) as im:
        assert im.format == 'PNG'
        assert im.mode == 'P'
        raw = io.BytesIO()
        im.convert('RGB').save(raw, 'PNG', optimize=True)
    assert len(png) < len(raw.getvalue()) * 0.5


def test_encode_png_keeps_full_rgb_when_sheet_has_over_256_colours():
    # More than 256 unique colours (e.g. colour-scale columns) plus a rare bright-red border.
    im = Image.new('RGB', (300, 10), (255, 255, 255))
    for x in range(260):
        im.putpixel((x, 0), (x % 256, (x * 3) % 256, (x * 7) % 256))
    im.putpixel((290, 5), (255, 0, 0))
    png = sheet_picture._encode_png(im)
    with Image.open(io.BytesIO(png)) as opened:
        assert opened.mode == 'RGB'
        assert opened.getpixel((290, 5)) == (255, 0, 0)


def test_unrelated_400_does_not_disable_condensing(tmp_path, monkeypatch):
    def fake_streamed(agent, prompt, **kwargs):
        async def fail():
            resp = httpx.Response(400, request=httpx.Request('POST', 'https://gw.example/v1/responses'))
            raise APIStatusError('image_url exceeds maximum length', response=resp, body=None)
            yield  # pragma: no cover

        return SimpleNamespace(
            stream_events=fail,
            new_items=[],
            to_input_list=lambda: [],
            context_wrapper=SimpleNamespace(
                usage=SimpleNamespace(
                    requests=0, input_tokens=0, output_tokens=0, input_tokens_details=None, output_tokens_details=None
                )
            ),
            current_turn=0,
            final_output=None,
            cancel=lambda **_: None,
        )

    monkeypatch.setattr(engine.Runner, 'run_streamed', staticmethod(fake_streamed))
    store = RunStore(tmp_path / 'runs')
    agent = SimpleNamespace(model_settings=engine._settings('medium', cache_key=None, condense_at=200_000, summary=None))
    job = SimpleNamespace(
        settings=Endpoint(api_key='k', base_url='https://gw.example/v1'),
        store=store,
        files=[],
        max_turns=10,
        turns_used=0,
        calls=0,
        tools_running=[],
        usage=[],
        scout_usage=[],
        review_usage=[],
        reader_usage=[],
        max_tokens=1_000_000,
        wait={},
        refused=set(),
        warned=set(),
        clock=None,
        time_limit=0,
        waits=0,
        stage='reading',
        plan=[],
    )
    import pytest

    with pytest.raises(APIStatusError):
        asyncio.run(engine._drive(agent, 'Start', job, store, lambda _: None, engine.Control()))
    assert agent.model_settings.context_management is not None


def test_upload_outputs_falls_back_to_individual_files_over_limit(tmp_path, monkeypatch):
    outputs = tmp_path / 'outputs'
    outputs.mkdir()
    (outputs / 'a.txt').write_text('one', encoding='utf-8')
    (outputs / 'b.txt').write_text('two', encoding='utf-8')
    monkeypatch.setattr(engine, 'UPLOAD_LIMIT', 10)  # smaller than any zip

    uploaded = []

    class Box:
        async def upload_bytes(self, filename, data):
            uploaded.append(filename)
            return f'/mnt/data/{filename}'

    remote, as_zip = asyncio.run(engine._upload_outputs(Box(), outputs))
    assert as_zip is False
    assert remote == '/mnt/data'
    assert uploaded == ['a.txt', 'b.txt']


def test_reader_call_retries_408_and_409(monkeypatch):
    attempts = 0

    class FakeResponses:
        async def create(self, **kwargs):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                resp = httpx.Response(408, request=httpx.Request('POST', 'https://gw.example/v1/responses'))
                raise APIStatusError('timeout', response=resp, body=None)
            if attempts == 2:
                resp = httpx.Response(409, request=httpx.Request('POST', 'https://gw.example/v1/responses'))
                raise APIStatusError('conflict', response=resp, body=None)
            return SimpleNamespace(output_text='Confidence: high\nUnsure: none', usage=None)

    monkeypatch.setattr(reader, 'WAITS', (0, 0, 0))
    client = SimpleNamespace(responses=FakeResponses())
    res = asyncio.run(reader._call(client, 'gpt-test', 'read', b'\xff\xd8\xff', asyncio.Semaphore(1)))
    assert attempts == 3 and 'high' in res.output_text


def test_sync_outputs_unwraps_api_error_and_cancels_siblings(tmp_path):
    cancelled = False

    class FailingBox:
        async def list_files(self):
            return [
                {'id': 'bad', 'path': '/mnt/data/outputs/a.txt'},
                {'id': 'slow', 'path': '/mnt/data/outputs/b.txt'},
            ]

        async def download_id(self, file_id):
            nonlocal cancelled
            if file_id == 'bad':
                await asyncio.sleep(0.01)
                resp = httpx.Response(503, request=httpx.Request('GET', 'https://gw.example/v1/containers/c/files/bad'))
                raise APIStatusError('service unavailable', response=resp, body=None)
            try:
                await asyncio.sleep(5)
            except asyncio.CancelledError:
                cancelled = True
                raise

    import pytest

    store = RunStore(tmp_path / 'runs')
    with pytest.raises(APIStatusError):  # unwrapped, not ExceptionGroup
        asyncio.run(engine.sync_outputs(FailingBox(), store))
    assert cancelled is True


def test_check_catches_outputs_fingerprint_error_as_crashed(tmp_path, monkeypatch):
    def locked(_folder):
        raise PermissionError('locked by Excel')

    monkeypatch.setattr(engine.warm, 'outputs_fingerprint', locked)
    store = RunStore(tmp_path / 'runs')
    job = SimpleNamespace(
        store=store, spec=SimpleNamespace(), files=[], proof='none', answerer=SimpleNamespace(answered=[])
    )
    res = engine._check(job)
    assert res['passed'] is False and res.get('crashed') is True
    assert 'locked by Excel' in res['issues'][0]


