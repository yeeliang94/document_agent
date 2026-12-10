"""The steps before the agent starts: Pause, Stop and the time limit take effect there too, and what was done is kept."""

import asyncio
import contextlib
import json
import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_skill_engine import FakeBox, events, spec_with_skills

from app.engine import agent as engine
from app.engine import warm
from app.engine.control import Control
from app.engine.endpoint import Settings as Endpoint
from app.engine.service import resume_card
from app.store import Store

WEB = Path(__file__).resolve().parents[1] / 'web'


class Asks(Control):
    """Pauses (or stops) the run once told to, as the job record would."""

    def __init__(self):
        self.asked = None

    def stop_requested(self):
        return self.asked


class SlowBox(FakeBox):
    """Uploads the first file, then hangs on the next one until cut off."""

    async def upload_bytes(self, filename, data):
        if self.uploads:
            await asyncio.sleep(60)
        return await super().upload_bytes(filename, data)


def run(monkeypatch, tmp_path, box=SlowBox, control=None, **options):
    """The real run_job with a pretend sandbox. The agent is never meant to start: it fails the test if it does."""
    box.made = {}
    monkeypatch.setattr(engine, 'STOP_POLL_SECONDS', 0.01)
    monkeypatch.setattr(engine, 'Sandbox', box)

    async def drive(*_):
        raise AssertionError('the agent started')

    monkeypatch.setattr(engine, '_drive', drive)

    async def go():
        started = time.monotonic()
        store = await engine.run_job(spec_with_skills(tmp_path), Endpoint(api_key='unused'), tmp_path / 'runs',
                                     echo=lambda _: None, control=control, warm_key='job', **options)  # fmt: skip
        parked = warm.is_parked('job')
        held = await warm.take('job', '4g') if parked else None
        await warm.close_all()
        return store, held, time.monotonic() - started

    return asyncio.run(go())


def test_a_pause_while_the_files_go_up_stops_at_once_and_keeps_the_workspace_with_them(monkeypatch, tmp_path):
    control = Asks()
    original = SlowBox.upload_bytes

    async def upload(self, filename, data):
        if self.uploads:
            control.asked = 'paused'  # the person presses Pause while the second file goes up
        return await original(self, filename, data)

    monkeypatch.setattr(SlowBox, 'upload_bytes', upload)
    store, held, took = run(monkeypatch, tmp_path, control=control)
    assert took < 5 and store.record['status'] == 'paused' and store.record['agent_started'] is False
    # The workspace is kept with the file already in it, so Continue uploads only the rest.
    assert held is not None and list(held.uploads) == ['packet.zip']
    names = [e['event'] for e in events(store)]
    assert 'sandbox.opened' in names and 'files.uploading' in names and 'sandbox.ready' not in names


def test_a_stop_while_the_workspace_opens_ends_the_run_as_stopped(monkeypatch, tmp_path):
    control = Asks()

    class Opening(FakeBox):
        @classmethod
        async def create(cls, settings, name, memory='4g'):
            control.asked = 'cancelled'
            await asyncio.sleep(60)

    store, held, took = run(monkeypatch, tmp_path, box=Opening, control=control)
    assert took < 5 and store.record['status'] == 'cancelled' and held is None


def test_the_time_limit_counts_the_steps_before_the_agent_starts(monkeypatch, tmp_path):
    store, held, took = run(monkeypatch, tmp_path, timeout_seconds=0.3)
    assert took < 5 and store.record['status'] == 'stopped' and store.record['cut_short'] == 'time'
    assert held is None  # a run cut off by its limit does not keep the workspace


def test_a_run_paused_before_its_agent_started_is_continued_as_a_first_run(tmp_path):
    store = Store(tmp_path)
    job = store.create('payroll', '2026-10', 'x', 'y')
    folder = store.path(job['id']) / 'engine' / 'run-01'
    folder.mkdir(parents=True)
    (folder / 'run.json').write_text(json.dumps({'status': 'paused', 'agent_started': False}), encoding='utf-8')
    assert resume_card(store, job) is None
    assert resume_card(store, job, ['Use the July rates.']).startswith('Start the job.')
    # Once a run's agent started, the next run carries on from it, as before; older runs have no mark and count.
    (folder / 'run.json').write_text(json.dumps({'status': 'paused'}), encoding='utf-8')
    assert 'because the user paused it' in resume_card(store, job)


@pytest.mark.skipif(shutil.which('node') is None, reason='needs Node.js to run the screen code')
def test_the_screen_lists_the_start_up_steps_and_says_where_a_paused_or_failed_start_stopped():
    script = """
const store = () => { const m = new Map(); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)) }; };
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.window = { matchMedia: () => ({ matches: false }), addEventListener() {}, location: { hash: '' } };
globalThis.document = { addEventListener() {}, querySelector: () => null };
const { state } = await import('./core.js');
const { startUp, startUpCard, startedLine } = await import('./startup.js');
state.config = { statuses: { active: ['queued', 'running', 'pausing'] } };
let seq = 0;
const e = (name, setup = {}) => ({ seq: ++seq, type: 'engine', run: 1, name: 'engine.' + name, timestamp: new Date(seq * 1000).toISOString(), setup });
const begun = [e('run.preparing'), e('run.started', { files: 51 }), e('sandbox.opening'), e('sandbox.opened', { seconds: 13 }),
  e('scans.reading', { done: 19, pages: 43, before: 0 }), e('files.uploading', { size: 9437184, done: 4718592, files: 51 })];
const states = () => startUp(1).steps.map((s) => `${s.state} ${s.result}`.trim());
state.events = begun;
state.job = { id: 'j', status: 'running' };
const going = states();
state.job = { id: 'j', status: 'paused' };
const paused = states();
const card = startUpCard(startUp(1));
state.job = { id: 'j', status: 'failed' };
const failed = states();
const kept = startUpCard(startUp(1), 'OpenAI did not answer in time.');
state.events = [...begun, e('files.uploaded', { count: 6, size: 9437184 }), e('scans.read', { pages: 43, read_now: 43, sure: 36, doubts: 7 }),
  e('sandbox.ready'), e('stage.changed')];
state.job = { id: 'j', status: 'running' };
console.log(JSON.stringify({ going, paused, card, failed, kept, line: startedLine(1) }));
"""
    out = subprocess.run(['node', '--input-type=module', '-e', script], cwd=WEB, capture_output=True, text=True,
                         check=True)  # fmt: skip
    got = json.loads(out.stdout)
    assert got['going'] == [
        'done 51 files',
        'done Ready in 13s',
        'now 19 of 43 pages',
        'now 4.5 of 9.0 MB',
        'later',
    ]
    assert got['paused'][2:4] == ['stopped 19 of 43 pages', 'stopped 4.5 of 9.0 MB']
    assert got['card'] == {
        'head': 'Paused while reading the scans.',
        'text': '19 of the 43 pages are read and kept. Continue reads the other 24, then the agent starts.',
    }
    # Reading never fails a run by itself, so a failed start is put on the other step that had not finished.
    assert got['failed'][2:4] == ['stopped 19 of 43 pages', 'problem 4.5 of 9.0 MB']
    assert got['kept'] == {
        'head': 'Could not upload the files.',
        'text': 'OpenAI did not answer in time. Your files and the 19 pages read so far are kept.',
    }
    assert 'Started in 9s' in got['line'] and '51 files, 43 pages read: 36 sure, 7 with doubts' in got['line']


def test_a_start_over_or_chosen_version_survives_a_run_paused_before_its_agent_started(tmp_path):
    from app.config import Settings
    from app.engine import service

    store = Store(tmp_path)
    engine = service.SandboxEngine(store, Settings())
    choice = {'number': 3, 'step': 9, 'run': 'run 1', 'description': 'first draft'}
    for started, kept in ((False, True), (True, False)):
        job = store.create('payroll', '2026-10', 'x', 'y')
        (store.path(job['id']) / 'outputs').mkdir(parents=True, exist_ok=True)
        store.update(job['id'], status='running', start_over=True, resume_from=choice)
        engine.settle(job['id'], {'status': 'paused', 'agent_started': started}, waiting=False)
        after = store.get(job['id'])
        assert bool(after.get('start_over')) is kept and bool(after.get('resume_from')) is kept


def test_scan_reading_paid_for_before_a_pause_is_counted(monkeypatch, tmp_path):
    control = Asks()

    async def read_all(settings, pages, keep, on_progress=None, budget=None, spent_log=None):
        spent_log.append({'requests': 1, 'input_tokens': 900, 'cached_input_tokens': 0, 'output_tokens': 100})
        control.asked = 'paused'
        await asyncio.sleep(60)

    monkeypatch.setattr(engine.reader, 'collect', lambda zip_path, files: (['a page'], []))
    monkeypatch.setattr(engine.reader, 'read_all', read_all)
    store, held, took = run(monkeypatch, tmp_path, box=FakeBox, control=control)
    assert store.record['status'] == 'paused' and store.record['usage']['readers'][0]['input_tokens'] == 900


def test_an_input_changed_before_a_pause_is_still_named_to_the_agent_that_carries_on(monkeypatch, tmp_path):
    """A workspace an agent worked in gets a changed packet; the run pauses before its agent starts. The next run
    finds the packet already there, but its agent is still told to extract it again."""
    FakeBox.made = {}
    monkeypatch.setattr(engine, 'STOP_POLL_SECONDS', 0.01)
    monkeypatch.setattr(engine, 'Sandbox', SlowBox)
    seen = {}

    async def drive(agent, prompt, job, store, echo, control):
        seen['prompt'] = prompt
        raise engine.RunStopped('paused', None)

    monkeypatch.setattr(engine, '_drive', drive)
    spec = spec_with_skills(tmp_path)
    resume = f'{engine.FRESH_LINE} Continue from where the work stands.'

    async def go():
        box = SlowBox()
        warm.park('job', warm.Parked(box, '4g', {'packet.zip': ('old', '/mnt/data/packet.zip')}, worked=True))
        control = Asks()
        original = SlowBox.upload_bytes

        async def upload(self, filename, data):
            if self.uploads:
                control.asked = 'paused'
            return await original(self, filename, data)

        monkeypatch.setattr(SlowBox, 'upload_bytes', upload)
        options = dict(echo=lambda _: None, warm_key='job', reuse_warm=True, resume=resume)
        await engine.run_job(spec, Endpoint(api_key='unused'), tmp_path / 'runs', control=control, **options)
        changed = list(warm._parked['job'].changed)
        monkeypatch.setattr(SlowBox, 'upload_bytes', FakeBox.upload_bytes)
        await engine.run_job(spec, Endpoint(api_key='unused'), tmp_path / 'runs2', control=Asks(), **options)
        await warm.close_all()
        return changed

    changed = asyncio.run(go())
    assert [c.split(' at ')[0] for c in changed] == ['packet.zip']
    assert 'These inputs changed since the earlier run' in seen['prompt'] and 'packet.zip' in seen['prompt']


def test_a_pause_while_a_kept_workspace_is_checked_leaves_it_kept():
    class Checking(FakeBox):
        async def status(self):
            await asyncio.sleep(60)

    async def go():
        warm.park('job', warm.Parked(Checking(), '4g'))
        taking = asyncio.create_task(warm.take('job', '4g'))
        await asyncio.sleep(0.01)
        taking.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await taking
        kept = warm.is_parked('job')
        await warm.close_all()
        return kept

    assert asyncio.run(go())


def test_a_kept_workspace_is_sent_the_kit_only_when_it_changed_and_told_which_file_did(monkeypatch, tmp_path):
    """The job's small files go up as one zip. A follow-up in the same workspace sends it again only when one of them
    changed, and names that file, so the agent knows what to read again."""
    FakeBox.made = {}
    monkeypatch.setattr(engine, 'Sandbox', FakeBox)
    prompts = []

    async def drive(agent, prompt, job, store, echo, control):
        prompts.append(prompt)
        output = SimpleNamespace(status='partial', model_dump=lambda: {'status': 'partial', 'summary': '', 'open_questions': []})
        return SimpleNamespace(final_output=output, to_input_list=lambda: [])

    monkeypatch.setattr(engine, '_drive', drive)
    spec = spec_with_skills(tmp_path)
    resume = f'{engine.FRESH_LINE} Continue from where the work stands.'

    async def go():
        sent = []
        original = FakeBox.upload_bytes

        async def upload(self, filename, data):
            sent.append(filename)
            return await original(self, filename, data)

        monkeypatch.setattr(FakeBox, 'upload_bytes', upload)
        options = dict(echo=lambda _: None, warm_key='job', reuse_warm=True)
        await engine.run_job(spec, Endpoint(api_key='unused'), tmp_path / 'runs', **options)
        first = list(sent)
        sent.clear()
        await engine.run_job(spec, Endpoint(api_key='unused'), tmp_path / 'runs2', resume=resume, **options)
        same = list(sent)
        sent.clear()
        spec.inputs[0].write_bytes(spec.inputs[0].read_bytes() + b' ')  # the template was replaced
        await engine.run_job(spec, Endpoint(api_key='unused'), tmp_path / 'runs3', resume=resume, **options)
        await warm.close_all()
        return first, same, list(sent)

    first, same, changed = asyncio.run(go())
    assert first == ['packet.zip', 'kit.zip'] and same == [] and changed == ['kit.zip']
    assert 'These inputs changed' not in prompts[1]
    assert 'kit.zip at /mnt/data/kit.zip (changed in it: t.xlsx)' in prompts[2]
