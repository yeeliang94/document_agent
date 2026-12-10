"""A model call that goes quiet is put in words: each whole minute of silence is logged with what the call was doing,
so a long "Thinking" can be told apart from an AI service that has not answered at all."""

import asyncio
import time
from types import SimpleNamespace

import pytest

from app.engine import agent
from app.engine.agent import _log_stream, _waiting, _watch_quiet
from app.engine.service import MESSAGES


def _raw(kind):
    return SimpleNamespace(type='raw_response_event', data=SimpleNamespace(type=kind))


def _store(events):
    return SimpleNamespace(event=lambda name, **data: events.append((name, data)))


def test_the_stream_says_whether_the_call_is_waiting_thinking_or_running_a_script():
    events = []
    job = SimpleNamespace(wait={})
    _waiting(job, 'asked')
    assert job.wait['phase'] == 'asked'
    _log_stream(_raw('response.created'), _store(events), lambda *_: None, (), {}, job)
    assert job.wait['phase'] == 'thinking'
    _log_stream(_raw('response.code_interpreter_call.interpreting'), _store(events), lambda *_: None, (), {}, job)
    assert job.wait['phase'] == 'script'
    _log_stream(_raw('response.code_interpreter_call.completed'), _store(events), lambda *_: None, (), {}, job)
    assert job.wait['phase'] == 'thinking'


def test_a_logged_silence_is_ended_once_the_service_speaks_again():
    events = []
    job = SimpleNamespace(wait={}, store=_store(events))
    _waiting(job, 'asked')
    _log_stream(_raw('response.created'), _store([]), lambda *_: None, (), {}, job)
    assert events == []  # nothing was said about the silence, so nothing to take back
    job.wait['said'] = 2
    _log_stream(_raw('response.output_text.delta'), _store([]), lambda *_: None, (), {}, job)
    assert events == [('model.answering', {'phase': 'thinking'})]
    assert job.wait['said'] == 0


def test_no_call_under_way_changes_nothing():
    job = SimpleNamespace(wait={})
    _log_stream(_raw('response.created'), _store([]), lambda *_: None, (), {}, job)
    assert job.wait == {}


def test_each_whole_minute_of_silence_is_logged_once(monkeypatch):
    monkeypatch.setattr(agent, 'QUIET_CHECK_SECONDS', 0)
    events = []
    job = SimpleNamespace(wait={})
    _waiting(job, 'asked')
    job.wait['last'] = time.monotonic() - 125  # quiet for two minutes and a bit

    async def watch():
        task = asyncio.create_task(_watch_quiet(job, _store(events)))
        for _ in range(5):
            await asyncio.sleep(0)
        task.cancel()

    asyncio.run(watch())
    assert len(events) == 1
    name, data = events[0]
    assert name == 'model.no_answer' and data['minutes'] == 2  # sent and nothing back: a warning (service.py)
    said = 'No answer from the AI service for 2 min. It may be busy, or the connection may be slow'
    assert MESSAGES[name](data) == said
    assert data['since']  # the live line's clock counts from here


def test_a_long_think_or_script_is_said_as_the_agent_at_work():
    assert MESSAGES['model.quiet']({'phase': 'thinking', 'minutes': 3}).startswith('The agent has been thinking for 3 min')
    assert MESSAGES['model.quiet']({'phase': 'script', 'minutes': 4}) == 'A script has been running in the workspace for 4 min'


def test_setup_steps_are_said():
    assert MESSAGES['files.uploading']({'files': 132, 'size': 48.2 * 1024**2}) == 'Copying 132 files (48.2 MB) into the workspace'
    assert MESSAGES['files.uploading']({'files': 1, 'size': 2048}) == 'Copying 1 file (under 0.1 MB) into the workspace'
    assert MESSAGES['sandbox.opening']({}) == "Opening the agent's workspace"


def test_a_file_the_workspace_still_lists_but_no_longer_holds_never_fails_the_save(tmp_path):
    import httpx
    from openai import NotFoundError

    from app.engine.agent import OUTPUT_DIR, sync_outputs
    from app.plain_errors import explain

    request = httpx.Request('GET', 'https://example.test/v1/containers/c/files/f/content')
    missing = NotFoundError('Container file not found', response=httpx.Response(404, request=request), body=None)

    class Box:
        async def list_files(self):
            return [{'id': 'a', 'path': f'{OUTPUT_DIR}/listing.xlsx'}, {'id': 'b', 'path': f'{OUTPUT_DIR}/temp.xlsx'}]

        async def download_id(self, file_id):
            if file_id == 'b':
                raise missing
            return b'workbook'

    events, kept = [], {}
    store = SimpleNamespace(event=lambda name, **data: events.append((name, data)), outputs=tmp_path,
                            replace_outputs=lambda files: kept.update(files) or sorted(files))  # fmt: skip

    # A listed file that cannot be copied fails the save, naming it, and nothing saved changes: it may be a new
    # deliverable, and only the agent knows whether it deleted it.
    with pytest.raises(FileNotFoundError, match='temp.xlsx'):
        asyncio.run(sync_outputs(Box(), store))
    assert kept == {} and events == []

    # Once the agent says it deleted the file on purpose, the save goes ahead without it.
    assert asyncio.run(sync_outputs(Box(), store, {'temp.xlsx'})) == ['listing.xlsx']
    assert events == [('outputs.gone', {'files': ['temp.xlsx']})]

    # An old entry for a file that was written again is passed over: the new copy is the one saved.
    class Rewritten(Box):
        async def list_files(self):
            return [{'id': 'b', 'path': f'{OUTPUT_DIR}/listing.xlsx'}, {'id': 'a', 'path': f'{OUTPUT_DIR}/listing.xlsx'}]

    kept.clear()
    assert asyncio.run(sync_outputs(Rewritten(), store)) == ['listing.xlsx'] and kept == {'listing.xlsx': b'workbook'}

    # The agent's word covers the file it deleted, not one written again under the same name later.
    deleted = {'temp.xlsx'}

    class Again(Box):
        async def download_id(self, file_id):
            return b'new copy'

    kept.clear()
    asyncio.run(sync_outputs(Again(), store, deleted))
    assert kept['temp.xlsx'] == b'new copy' and deleted == set()
    with pytest.raises(FileNotFoundError, match='temp.xlsx'):
        asyncio.run(sync_outputs(Box(), store, deleted))

    # Said as a missing file, not as a missing workspace (which points at regions and aliases).
    assert explain('NotFoundError: Error code: 404 - Container file not found').message.startswith('A file in')


def test_stop_ends_the_step_at_once_but_never_in_the_middle_of_a_save(monkeypatch):
    """Stop used to wait for the step under way to finish, which can be minutes of a script the person no longer wants."""
    from app.engine import agent as engine

    monkeypatch.setattr(engine, 'INTERRUPT_POLL_SECONDS', 0)
    cancelled, fired = [], []
    result = SimpleNamespace(cancel=lambda mode: cancelled.append(mode))
    job = SimpleNamespace(tools_running=['save_outputs'])
    asked = {'stop': 'cancelled'}
    control = SimpleNamespace(stop_requested=lambda: asked['stop'], interrupt_requested=lambda: False)

    async def watch(ticks):
        task = asyncio.create_task(engine._watch_for_interrupt(result, job, control, fired))
        for _ in range(ticks):
            await asyncio.sleep(0)
        task.cancel()

    asyncio.run(watch(5))
    assert cancelled == []  # the agent's own tool (a save) is at work: it is let finish
    job.tools_running.clear()
    asyncio.run(watch(5))
    assert cancelled == ['immediate'] and fired == ['cancelled']
    # A pause still ends with its step, so the run carries on from a whole one.
    cancelled.clear()
    asked['stop'] = 'paused'
    asyncio.run(watch(5))
    assert cancelled == []
    # A script cut off part way may have left an output half written: the run is told, and copies nothing back.
    assert engine.RunStopped('cancelled', None, torn=True).torn and not engine.RunStopped('paused', None).torn
