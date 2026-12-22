"""What a run does when something around the agent goes wrong (app/engine/recovery.py). The real engine and the real
Agents SDK run against a pretend AI service on this machine, which fails in a different way for each job. They run at
once, so the whole file takes a few seconds."""

import asyncio
import io
import json
import socket
import zipfile
from types import SimpleNamespace

import pytest
import uvicorn
from agents import ModelBehaviorError
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from openpyxl import Workbook
from test_sandbox_engine import client_for

from app import plain_errors
from app.engine import agent, recovery, service, warm
from app.engine.endpoint import Settings
from app.engine.jobspec import Deliverable, JobSpec
from app.engine.runstore import RunStore

from helpers import create_job

OUT = '/mnt/data/outputs/o.xlsx'
REPORT = {'status': 'complete', 'headline': 'Done'}
SAVE = {'type': 'function_call', 'id': 'f1', 'call_id': 'c1', 'name': 'save_outputs',
        'arguments': '{"answers":null,"deleted":null}', 'status': 'completed'}  # fmt: skip


def workbook() -> bytes:
    data = io.BytesIO()
    Workbook().save(data)
    return data.getvalue()


GOOD = workbook()


def reply(status, output=(), **more):
    usage = {'input_tokens': 10, 'output_tokens': 5, 'total_tokens': 15, 'input_tokens_details': {'cached_tokens': 0},
             'output_tokens_details': {'reasoning_tokens': 0}}  # fmt: skip
    return {'id': 'r1', 'object': 'response', 'created_at': 1, 'model': 'm', 'status': status, 'output': list(output),
            'parallel_tool_calls': True, 'tool_choice': 'auto', 'tools': [], 'usage': usage, **more}  # fmt: skip


def done(*items):
    return [{'type': 'response.completed', 'response': reply('completed', items)}]


def message(text):
    part = {'type': 'output_text', 'text': text, 'annotations': []}
    return {'type': 'message', 'id': 'm1', 'role': 'assistant', 'status': 'completed', 'content': [part]}


def script(item='ci_1', code='# Append 10 rows\nappend()', box='box-1'):
    return {'type': 'code_interpreter_call', 'id': item, 'code': code, 'container_id': box, 'status': 'completed',
            'outputs': [{'type': 'logs', 'logs': 'appended 10'}]}  # fmt: skip


def started(item):
    return [{'type': 'response.code_interpreter_call.in_progress', 'item_id': item['id'], 'output_index': 0},
            {'type': 'response.code_interpreter_call_code.done', 'item_id': item['id'], 'output_index': 0,
             'code': item['code']}]  # fmt: skip


def finished(item):
    return [*started(item), {'type': 'response.output_item.done', 'output_index': 0, 'item': item}]


FAILED = [{'type': 'response.failed', 'response': reply('failed', error={'code': 'server_error', 'message': 'Sorry'})}]
NO_CREDIT = [{'type': 'response.failed',
              'response': reply('failed', error={'code': 'insufficient_quota', 'message': 'No credit'})}]  # fmt: skip
CUT = [{'type': 'response.incomplete',
        'response': reply('incomplete', incomplete_details={'reason': 'max_output_tokens'})}]  # fmt: skip
GONE = 'Container is expired.'
DROP, HANG = 'drop', 'hang'
END = done(message(json.dumps(REPORT)))
BAD = done(message('Here is the report: Ms Tan is paid 9,999'))
SCRIPT = [*finished(script()), *done(script())]  # a whole turn that ran a script

# Each job: what the service sends to each of the agent's calls, in order. The last is sent again to any later call.
PLANS = {
    'failed': [done(SAVE), FAILED, END],
    'incomplete': [done(SAVE), CUT, END],
    'keeps_failing': [done(SAVE), FAILED],
    'refused': [SCRIPT, NO_CREDIT],
    'refused_at_once': [NO_CREDIT],
    'bad_report': [done(SAVE), BAD, END],
    'bad_report_twice': [done(SAVE), BAD],
    'drop': [done(SAVE), [*finished(script()), *started(script('ci_2', '# Sort\nsort()')), DROP], done(SAVE), END],
    'drop_after_turn': [SCRIPT, [DROP], done(SAVE), END],
    'expired': [[*finished(script()), *done(script(), SAVE)], GONE, done(SAVE), END],
    'expired_unsaved': [SCRIPT, GONE, done(SAVE), END],
    'expired_no_restore': [done(SAVE), GONE, END],
    'expired_with_changes': [done(SAVE), SCRIPT, GONE, END],
    'expired_twice': [done(SAVE), GONE],
    'never_there': [GONE],
    'drop_then_look': [done(SAVE), [*started(script()), DROP], [*finished(script('ci_2', '# Look\nlook()')), HANG]],
    'drop_never_saved': [done(SAVE), [*started(script()), DROP], END],
    'time_limit_unsaved': [[*started(script()), HANG]],
    'time_limit': [done(SAVE), [*started(script()), HANG]],
    'time_limit_thinking': [done(SAVE), [*finished(script()), HANG]],
}
HALF_WRITTEN = {'time_limit', 'time_limit_unsaved', 'drop', 'drop_then_look', 'drop_never_saved'}  # the script under way when the reply ends leaves the output like this


class Box:
    """A sandbox. Its outputs folder holds the agent's workbook, or nothing when it replaced one that was lost."""

    made: dict = {}

    def __init__(self, job):
        boxes = self.made.setdefault(job, [])
        self.id, self.job, self.uploads, self.deleted = f'box-{len(boxes) + 1}', job, {}, False
        self.files = {} if boxes else {OUT: GOOD}
        self.client = SimpleNamespace(containers=SimpleNamespace(delete=self._delete))
        boxes.append(self)

    @classmethod
    async def create(cls, settings, name, memory='4g'):
        return cls(settings.base_url.split('/')[3])

    async def _delete(self, _id):
        self.deleted = True

    async def upload_bytes(self, name, data):
        self.uploads[name] = data
        return f'/mnt/data/{self.id}/{name}'

    async def upload_file(self, local, name=None):
        return await self.upload_bytes(name or local.name, local.read_bytes())

    async def list_files(self):
        return [{'id': path, 'path': path} for path in self.files]

    async def download_id(self, path):
        return self.files[path]

    async def status(self):
        return 'running'


def service_app(calls):
    api = FastAPI()

    @api.post('/{job}/v1/responses')
    async def responses(job: str, request: Request):
        calls.setdefault(job, []).append(await request.json())
        turns = PLANS[job]
        turn = turns[min(len(calls[job]), len(turns)) - 1]
        if turn == GONE:
            return JSONResponse({'error': {'message': GONE, 'type': 'invalid_request_error'}}, status_code=404)
        box = Box.made[job][-1]
        if turn is turns[-1] and job in ('expired', 'expired_unsaved') or (job.startswith('expired') and SAVE in _items(turn)):
            box.files.setdefault(OUT, GOOD)  # the agent put its work back, or wrote it again

        async def stream():
            for number, event in enumerate([{'type': 'response.created', 'response': reply('in_progress')}, *turn]):
                if event in (DROP, HANG):
                    if job in HALF_WRITTEN:
                        box.files[OUT] = b'HALF WRITTEN'
                    elif event == HANG:
                        box.files[OUT] = LATER
                    if event == DROP:
                        raise ConnectionResetError
                    await asyncio.sleep(60)
                yield f'event: {event["type"]}\ndata: {json.dumps({**event, "sequence_number": number})}\n\n'
            if job == 'drop':
                box.files[OUT] = GOOD  # the agent put right what the lost script left

        return StreamingResponse(stream(), media_type='text/event-stream')

    return api


def _items(turn):
    return [item for event in turn if isinstance(event, dict) for item in (event.get('response') or {}).get('output', ())]


LATER = b'a whole workbook, written after the last save'


@pytest.fixture(scope='module')
def runs(tmp_path_factory):
    patch, calls, Box.made = pytest.MonkeyPatch(), {}, {}
    patch.setattr(agent, 'Sandbox', Box)
    patch.setattr(agent, 'RETRY_WAITS', (0.01, 0.01, 0.01))
    patch.setattr(agent, '_check', lambda job: {'passed': True, 'issues': [], 'template_changes': [], 'summary': {}})

    async def one(name, port):
        folder = tmp_path_factory.mktemp(name)
        with zipfile.ZipFile(folder / 'p.zip', 'w') as archive:
            archive.writestr('a.csv', 'x')
        (folder / 't.xlsx').write_bytes(GOOD)
        spec = JobSpec(id=name, module='payroll', goal='g', zip=folder / 'p.zip',
                       deliverables=(Deliverable('o.xlsx', template=folder / 't.xlsx'),))  # fmt: skip
        settings = Settings(api_key='unused', base_url=f'http://127.0.0.1:{port}/{name}/v1', model='m')
        limit = 5 if name.startswith('time_limit') or name == 'drop_then_look' else 60
        store = await agent.run_job(spec, settings, folder / 'runs', echo=lambda _: None, warm_key=name,
                                    look_before_finish=False, timeout_seconds=limit)  # fmt: skip
        lines = (store.dir / 'events.jsonl').read_text(encoding='utf-8').splitlines()
        saved = store.outputs / 'o.xlsx'
        return SimpleNamespace(
            record=store.record, calls=calls[name], boxes=Box.made[name], kept=warm._parked.get(name),
            events=[json.loads(line) for line in lines], saved=saved.read_bytes() if saved.exists() else None,
        )  # fmt: skip

    async def every():
        with socket.socket() as free:
            free.bind(('127.0.0.1', 0))
            port = free.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(service_app(calls), port=port, log_level='critical'))
        serving = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.02)
        try:
            return dict(zip(PLANS, await asyncio.gather(*(one(name, port) for name in PLANS)), strict=True))
        finally:
            await warm.close_all()
            server.should_exit = server.force_exit = True
            await asyncio.wait({serving}, timeout=3)

    try:
        yield asyncio.run(asyncio.wait_for(every(), 60))
    finally:
        patch.undo()


def names(run):
    return [event['event'] for event in run.events]


def told(call) -> str:
    """The words of the messages in one request, as the agent reads them."""
    said = [item['content'] for item in call['input'] if item.get('role') == 'user']
    return '\n'.join(c if isinstance(c, str) else ' '.join(p.get('text', '') for p in c) for c in said)


@pytest.mark.parametrize('fault', ['failed', 'incomplete'])
def test_a_reply_the_service_fails_part_way_is_asked_for_again(runs, fault):
    run = runs[fault]
    assert run.record['status'] == 'complete' and run.record['error'] is None
    assert names(run).count('model.retry') == 1 and len(run.calls) == 3
    assert run.saved == GOOD and run.kept


def test_a_service_that_keeps_failing_stops_the_run_with_its_work_kept(runs):
    run = runs['keeps_failing']
    assert (run.record['status'], run.record['cut_short']) == ('stopped', 'service')
    assert names(run).count('model.retry') == 3 and run.saved == GOOD and run.kept


def test_a_request_refused_part_way_through_a_reply_is_not_tried_again(runs):
    run = runs['refused']
    assert run.record['status'] == 'stopped' and 'model.retry' not in names(run) and len(run.calls) == 2
    # What the agent had written is kept, though it had not saved, and the person is told the real reason.
    assert run.saved == GOOD and run.kept and 'run out of credit' in plain_errors.sentence(run.record['error'])
    assert runs['refused_at_once'].record['status'] == 'failed'  # nothing was ever done: a set-up fault


def test_a_badly_formed_report_is_asked_for_once_more(runs):
    run = runs['bad_report']
    assert run.record['status'] == 'complete' and run.record['summary']['headline'] == 'Done'
    assert recovery.ASK_REPORT_AGAIN in told(run.calls[2])
    again = runs['bad_report_twice']
    assert (again.record['status'], again.record['cut_short']) == ('stopped', 'report') and len(again.calls) == 3
    assert again.saved == GOOD and again.kept
    # The answer that could not be read holds the documents' contents: it is quoted nowhere in the record.
    assert '9,999' not in json.dumps([again.record, again.events])
    assert 'could not be read' in plain_errors.sentence(again.record['error'])


def test_the_agent_is_shown_the_scripts_of_a_dropped_reply(runs):
    run = runs['drop']
    said = told(run.calls[2])
    assert recovery.CUT_OFF in said and 'append()' in said and 'appended 10' in said and 'sort()' in said
    assert said.index('This one finished.') < said.index('append()') < said.index('may be half done') < said.index('sort()')
    assert run.record['status'] == 'complete' and run.saved == GOOD


def test_scripts_of_finished_replies_are_not_told_twice(runs):
    run = runs['drop_after_turn']
    assert names(run).count('model.retry') == 1 and run.record['status'] == 'complete'
    assert recovery.CUT_OFF not in told(run.calls[2])
    assert [i['id'] for i in run.calls[2]['input'] if i.get('type') == 'code_interpreter_call'] == ['ci_1']


def test_a_lost_sandbox_is_replaced_once_and_the_run_carries_on(runs):
    run = runs['expired']
    old, new = run.boxes
    assert run.record['status'] == 'complete' and run.record['container'] == 'box-2'
    assert old.deleted and {'p.zip', 'kit.zip', 'outputs.zip'} <= set(new.uploads)
    after = run.calls[2]
    assert '/mnt/data/box-2/outputs.zip' in told(after) and '/mnt/data/box-2/p.zip' in after['instructions']
    assert 'box-1' not in after['instructions']
    # Nothing sent from then on names the sandbox that is gone: its scripts go as notes.
    assert 'box-1' not in json.dumps(after['tools']) and 'box-2' in json.dumps(after['tools'])
    assert not [i for i in after['input'] if i.get('type') == 'code_interpreter_call'] and 'append()' in told(after)


def test_the_agent_is_told_when_nothing_was_saved_before_its_sandbox_went(runs):
    run = runs['expired_unsaved']
    assert run.record['status'] == 'complete' and 'outputs.zip' not in run.boxes[1].uploads
    assert 'Nothing had been saved yet' in told(run.calls[2])


def test_an_empty_new_sandbox_never_replaces_the_saved_work(runs):
    run = runs['expired_no_restore']  # the agent finished without putting its outputs back
    assert run.record['status'] == 'complete' and run.boxes[1].files == {} and run.saved == GOOD
    # Nor does the next run, which carries on in that sandbox: it is told to put the saved work back first.
    assert run.kept and run.kept.outputs == ''


def test_a_sandbox_lost_again_stops_the_run_with_its_work_kept(runs):
    run = runs['expired_twice']
    assert (run.record['status'], run.record['cut_short']) == ('stopped', 'service') and len(run.boxes) == 2
    assert run.saved == GOOD and not run.kept and run.boxes[1].deleted
    assert 'expired' in plain_errors.sentence(run.record['error'])


def test_a_sandbox_that_was_never_there_is_a_set_up_fault(runs):
    run = runs['never_there']
    assert run.record['status'] == 'failed' and GONE in run.record['error'] and len(run.boxes) == 2


def test_the_time_limit_keeps_the_last_save_when_a_script_was_cut_off(runs):
    run = runs['time_limit']
    assert (run.record['status'], run.record['cut_short']) == ('stopped', 'time')
    assert run.boxes[0].files[OUT] == b'HALF WRITTEN' and run.saved == GOOD
    assert 'outputs.not_taken' in names(run)
    # With no script under way the files are whole, so what was written after the last save is kept too.
    assert runs['time_limit_thinking'].saved == LATER


def test_a_look_after_a_cut_off_script_does_not_make_its_files_whole(runs):
    run = runs['drop_then_look']
    assert run.record['cut_short'] == 'time' and run.boxes[0].files[OUT] == b'HALF WRITTEN' and run.saved == GOOD


def test_with_nothing_saved_yet_what_there_is_is_kept(runs):
    assert runs['time_limit_unsaved'].saved == b'HALF WRITTEN' and runs['time_limit_unsaved'].kept


@pytest.mark.parametrize(('fault', 'said'), [('drop_never_saved', recovery.NOT_TAKEN),
                                              ('expired_with_changes', recovery.NOT_RESTORED)])  # fmt: skip
def test_a_run_whose_last_changes_were_lost_is_not_called_finished(runs, fault, said):
    run = runs[fault]  # told once to look and save, the agent reports again without doing so
    assert said in told(run.calls[-1]) and run.saved == GOOD
    assert run.record['status'] == 'partial' and 'before they were saved' in plain_errors.sentence(run.record['error'])


def test_a_sandbox_found_gone_while_a_file_goes_in_is_replaced_and_the_message_still_arrives(tmp_path):
    (tmp_path / 'rates.csv').write_bytes(b'MYR,4.4')

    class Gone(Box):
        async def upload_file(self, local, name=None):
            error = agent.APIError(GONE, None, body=None)
            error.status_code = 404
            raise error

    async def rebuild():
        job.main = Box('placed')
        return 'A new sandbox.'

    job = SimpleNamespace(main=Gone('placed'), files=[], added=[], store=RunStore(tmp_path / 'runs'), rebuild=rebuild,
                          rebuilt=False, refused=set())  # fmt: skip
    sent = {'text': 'Use these rates.', 'files': [{'packet': 'Added/rates.csv', 'local': tmp_path / 'rates.csv'}]}
    base = [{'role': 'user', 'content': 'go'}]
    prompt = asyncio.run(agent._carry_on(job, job.store, lambda _: None, None, base, [sent], ''))
    assert [m['content'] for m in prompt[:2]] == ['go', 'A new sandbox.'] and 'Use these rates.' in prompt[2]['content']
    assert '/added__rates.csv' in prompt[2]['content'] and job.added[0]['packet'] == 'Added/rates.csv'


def test_an_empty_save_is_refused_until_the_earlier_outputs_are_put_back():
    job = SimpleNamespace(restoring=True, saved=False)
    assert agent._not_put_back(job, [{'path': '/mnt/data/outputs.zip'}])
    assert not agent._not_put_back(job, [{'path': OUT}])
    assert not agent._not_put_back(SimpleNamespace(restoring=True, saved=True), [])


@pytest.mark.parametrize('code', ['invalid_prompt', 'context_length_exceeded', 'insufficient_quota'])
def test_a_fault_that_would_come_back_is_not_tried_again(code):
    error = ModelBehaviorError(f"Responses stream ended. error=ResponseError(code='{code}', message='x').")
    assert recovery.refused(error) and not recovery.refused(ModelBehaviorError("error=ResponseError(code='server_error')"))


def test_which_faults_mean_the_sandbox_is_gone():
    def fault(text, status=404):
        error = agent.APIError(text, None, body=None)
        error.status_code = status
        return error

    assert recovery.sandbox_gone(fault("Error code: 404 - Container with id 'cntr_1' not found."))
    assert recovery.sandbox_gone(fault(GONE, 400))
    assert not recovery.sandbox_gone(fault("Container file with id 'cfile_1' not found in container 'cntr_1'."))
    assert not recovery.sandbox_gone(fault("Item with id 'ci_1' not found"))
    assert not recovery.sandbox_gone(fault('Container is expired.', 500))
    assert not recovery.sandbox_gone(ModelBehaviorError('Invalid JSON when parsing the container was not found for x'))


def test_a_review_that_could_not_finish_is_said_on_the_run():
    assert 'could not finish' in service.MESSAGES['review.failed']({}) and 'review.failed' in service.WARNINGS


def test_a_run_whose_review_failed_says_so_beside_its_checks(tmp_path):
    with client_for(tmp_path) as client:
        store, job = client.app.state.store, create_job(client)
        record = {'status': 'complete', 'summary': REPORT, 'review_failed': True,
                  'final_check': {'passed': True, 'issues': [], 'summary': {}}}  # fmt: skip
        service.SandboxEngine(store, SimpleNamespace(api_key='', base_url='', model='m')).settle(job['id'], record, False)
        settled = store.get(job['id'])
        assert settled['status'] == 'completed' and settled['engine_check']['review_failed'] is True
