"""The agent's notes on its files: where they point, what the person answers, what is sent back as one round, and
what later runs make of them."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from test_feedback import ROUND, job_with_outputs, workbook
from test_sandbox_engine import FakeRun, client_for, finished, start_sandbox_job, wait_for_runner_idle

from app import feedback, notes
from app.engine import service
from app.engine.agent import JobSummary

from helpers import wait_for_job

OUT = 'template_output.xlsx'
ASK = {'kind': 'question', 'title': 'Raj Kumar: pay hard to read', 'text': 'I read 4,200.', 'file': OUT, 'cell': 'Employees!C2',
       'sources': [{'file': 'HR/Reports/employees.txt', 'where': 'line 1', 'page': None, 'quote': '4200'}],
       'answers': [{'label': '1960', 'in_file': False}, {'label': '4200', 'in_file': True}]}  # fmt: skip
CHOICE = {'kind': 'decision', 'title': 'Nur Aisyah: two rates', 'text': 'I used the later.', 'file': OUT, 'cell': 'Employees!C3', 'answers': []}
BLANK = {'kind': 'blank', 'title': 'Prepared by is empty', 'text': 'No name in your files.', 'file': OUT, 'cell': 'Nowhere!B9'}


def summary(*left, points=(), closed=()):
    return {'status': 'complete', 'headline': 'Filled 2 employees.', 'done': [], 'notes': [dict(n) for n in left],
            'smaller_points': list(points), 'closed_notes': list(closed)}  # fmt: skip


def listed(*names):
    return [{'path': f'outputs/{n}', 'name': n} for n in sorted(names)]


def left(tmp_path, *items, job=None, points=(), closed=()):
    """Notes brought into a job as the end of a run brings them."""
    store, made = job_with_outputs(tmp_path) if job is None else job
    root = store.path(made['id'])
    workbook(root / 'outputs' / OUT)
    found = notes.read(root, [f'outputs/{OUT}', 'outputs/upload.xlsx', 'outputs/notes.md'], summary(*items, points=points, closed=closed))
    store.mutate(made['id'], lambda j: (notes.merge(j, found), j.update(artifacts=listed(OUT, 'document_map.json'))))
    return store, store.get(made['id'])


# --- Where a note points ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('file', 'cell', 'spot'),
    [
        (OUT, 'Employees!C2', {'path': f'outputs/{OUT}', 'sheet': 'Employees', 'cell': 'C2'}),
        (f'outputs/{OUT}', "'Employees'!$C$2:$D$3", {'path': f'outputs/{OUT}', 'sheet': 'Employees', 'cell': 'C2:D3'}),
        ('', 'Employees!C2', {}),  # two workbooks have that sheet and none was named
        (OUT, 'Payroll!C2', {'path': f'outputs/{OUT}'}),  # no such sheet: the file, without a place in it
        (OUT, 'Employees!C900', {'path': f'outputs/{OUT}'}),
        (OUT, '', {'path': f'outputs/{OUT}'}),
        ('../../etc/passwd', 'Employees!C2', {}),
        ('made up.xlsx', 'Employees!C2', {}),
    ],
)
def test_a_note_points_only_at_a_cell_that_is_there(tmp_path, file, cell, spot):
    store, job = left(tmp_path, {**ASK, 'file': file, 'cell': cell})
    assert job['notes'][0]['spot'] == spot and job['notes'][0]['title'] == ASK['title']  # kept either way


def test_a_note_on_a_file_that_is_not_there_is_not_moved_to_another(tmp_path):
    (tmp_path / 'outputs').mkdir()
    workbook(tmp_path / 'outputs' / OUT)
    spots = notes._Spots(tmp_path, [f'outputs/{OUT}'])
    assert spots.find('', 'Employees!C2')['cell'] == 'C2'  # no file named, and only one has it
    assert spots.find('made up.xlsx', 'Employees!C2') == {}


def test_each_kind_of_note_has_an_answer_that_changes_nothing(tmp_path):
    other = {**CHOICE, 'title': 'Other', 'answers': [{'label': 'Use the earlier', 'in_file': False}, {'label': 'The later', 'in_file': True}]}
    unsure = {**ASK, 'title': 'Nothing filled in', 'answers': [{'label': 'A'}, {'label': 'a'}, {'label': ' '}]}
    _, job = left(tmp_path, ASK, CHOICE, BLANK, other, unsure)
    given = [[(c['label'], c['keeps']) for c in n['choices']] for n in job['notes']]
    assert given == [
        [('4200', True), ('1960', False)],  # what the file holds comes first
        [('A', False)],
        [('Looks right', True)],
        [('Looks right', True), ('Use the earlier', False)],
        [('Leave empty', True)],
    ]
    assert [n['n'] for n in job['notes']] == [1, 2, 3, 4, 5]


def test_two_figures_on_one_page_are_one_place_to_look(tmp_path):
    at = lambda page, quote: {'file': 'a.pdf', 'where': '', 'page': page, 'quote': quote}  # noqa: E731
    _, job = left(tmp_path, {**ASK, 'sources': [at(1, 'Due 142.60'), at(1, '858.20')]}, {**CHOICE, 'sources': [at(1, 'x'), at(2, 'y')]},
                  {**BLANK, 'sources': [{**at(None, 'p'), 'where': 'sheet May, row 4'}, {**at(None, 'q'), 'where': 'sheet June, row 9'}]})
    assert [[s['quote'] for s in n['sources']] for n in job['notes']] == [['Due 142.60'], ['x', 'y'], ['p', 'q']]


def test_the_agent_is_asked_for_notes_in_place_of_the_lists_that_overlapped():
    fields = JobSummary.model_json_schema()['properties']
    assert {'notes', 'smaller_points', 'closed_notes'} <= set(fields)
    assert not {'decisions', 'to_check', 'open_questions'} & set(fields)


# --- What the person answers -------------------------------------------------------------------------------------------


def test_an_answer_is_kept_and_can_be_changed_or_taken_back_until_it_is_sent(tmp_path):
    store, job = left(tmp_path, ASK, CHOICE)
    get = lambda n: next(x for x in store.get(job['id'])['notes'] if x['n'] == n)  # noqa: E731
    notes.answer(store, job['id'], 1, choice=0)
    assert (get(1)['turns'][0]['label'], get(1)['turns'][0]['change']) == ('4200', False)
    with pytest.raises(ValueError, match='no changes to send'):
        notes.send(store, job['id'], ROUND)  # agreeing sends nothing
    notes.answer(store, job['id'], 1, text=' 1,960 for half the month ')
    (turn,) = get(1)['turns']  # the new answer takes the place of the old
    assert turn['label'] == '1,960 for half the month' and turn['change'] and turn['own']
    notes.undo(store, job['id'], 1)
    assert get(1)['turns'] == []
    for bad in ({}, {'choice': 9}, {'text': '  '}):
        with pytest.raises(ValueError):
            notes.answer(store, job['id'], 1, **bad)
    with pytest.raises(ValueError, match='no such note'):
        notes.answer(store, job['id'], 7, choice=0)


def test_every_change_goes_as_one_round_with_the_note_it_answers(tmp_path):
    store, job = left(tmp_path, ASK, CHOICE, BLANK)
    notes.answer(store, job['id'], 1, choice=1)
    notes.answer(store, job['id'], 2, choice=0)
    notes.answer(store, job['id'], 3, text='Alex Example')
    entry = notes.send(store, job['id'], ROUND)
    assert entry['comments'] == 2 and entry['status'] == 'sent'
    (message,) = store.get(job['id'])['pending_messages']
    assert f'1.1 file: outputs/{OUT} | spot: sheet "Employees", cell C2 | there now: "4200"' in message['text']
    assert 'your note 1: "Raj Kumar: pay hard to read: I read 4,200." | comment: "1960"' in message['text']
    assert f'1.2 file: outputs/{OUT} | spot: the file as a whole | your note 3 (about Nowhere!B9):' in message['text']  # it has no place
    assert 'answers to notes you left' in message['text'] and 'call remember' not in message['text']
    turns = {n['n']: n['turns'][-1].get('comment') for n in store.get(job['id'])['notes']}
    assert turns == {1: '1.1', 2: None, 3: '1.2'}
    with pytest.raises(ValueError, match='already sent'):
        notes.undo(store, job['id'], 1)
    with pytest.raises(ValueError, match='no changes'):
        notes.send(store, job['id'], 'round-0002-abcd')


def test_a_round_that_is_refused_leaves_the_answers_waiting(tmp_path):
    store, job = left(tmp_path, ASK)
    notes.answer(store, job['id'], 1, choice=1)
    (store.path(job['id']) / 'outputs' / OUT).unlink()
    with pytest.raises(ValueError):
        notes.send(store, job['id'], ROUND)
    (turn,) = store.get(job['id'])['notes'][0]['turns']
    assert 'comment' not in turn and not store.get(job['id']).get('pending_messages')


def test_an_answer_after_the_agent_replied_goes_as_a_reply(tmp_path):
    store, job = left(tmp_path, ASK)
    notes.answer(store, job['id'], 1, choice=1)
    notes.send(store, job['id'], ROUND)
    store.mutate(job['id'], lambda j: j['feedback'][0].update(status='delivered'))
    feedback.answer(store, job['id'], [{'comment': '1.1', 'answer': 'I changed it to 1,960.'}])
    notes.answer(store, job['id'], 1, text='No, 2,100')
    notes.send(store, job['id'], 'round-0002-abcd')
    assert [t['comment'] for t in store.get(job['id'])['notes'][0]['turns']] == ['1.1', '2.1']
    assert 'a reply to comment 1.1: "1960", which you answered: "I changed it to 1,960."' in store.get(job['id'])['pending_messages'][-1]['text']


# --- What a later run makes of them --------------------------------------------------------------------------------------


def test_a_question_is_never_lost_because_a_later_run_did_not_repeat_it(tmp_path):
    made = left(tmp_path, ASK, CHOICE, BLANK, points=['Page 2 is cut off.'])
    store, job = made
    notes.answer(store, job['id'], 2, choice=0)
    new = {**ASK, 'title': 'Nur Aisyah: no start date', 'cell': 'Employees!B3'}
    moved = {**CHOICE, 'earlier': 2, 'cell': 'Employees!C2'}
    _, job = left(tmp_path, new, moved, {**ASK, 'text': 'I read 4,200 twice.'}, job=made, closed=[3, 2])
    by = {n['n']: n for n in notes.shown(job)}
    assert list(by) == [1, 2, 4]  # 3 was closed by the agent; 2 was answered, so it cannot be closed
    assert by[1]['text'] == 'I read 4,200 twice.' and by[4]['title'] == 'Nur Aisyah: no start date'
    assert by[2]['spot']['cell'] == 'C2' and by[2]['text'] == 'I used the later.' and by[2]['turns']
    assert job['note_points'] == []


def test_a_later_run_is_told_what_is_settled_and_what_is_still_open(tmp_path):
    store, job = left(tmp_path, ASK, CHOICE)
    notes.answer(store, job['id'], 2, choice=0)
    settled, waiting = notes.card(store.get(job['id']))
    assert 'note 2, "Nur Aisyah: two rates: I used the later." (Employees!C3): "Looks right"' in settled
    assert 'do not raise them again' in settled and 'note 1' in waiting and 'note 2' not in waiting
    store.mutate(job['id'], notes.set_aside)  # starting over
    assert notes.shown(store.get(job['id'])) == []
    for _ in range(2):  # every run after it is told, not only the first
        (still,) = notes.card(store.get(job['id']))
        assert 'Looks right' in still and 'note 1' not in still
        left(tmp_path, job=(store, job))


def test_an_answer_not_sent_yet_is_not_told_as_settled(tmp_path):
    store, job = left(tmp_path, ASK, CHOICE, points=['Page 2 is cut off.'])
    notes.answer(store, job['id'], 1, choice=1)
    unsent, waiting, points = notes.card(store.get(job['id']))
    assert 'still answering' in unsent and 'note 1' in unsent and '1960' not in unsent and 'note 1' not in waiting
    assert 'Page 2 is cut off.' in points
    assert notes.settled(store.get(job['id'])) == []
    notes.send(store, job['id'], ROUND)
    assert '"1960"' in notes.settled(store.get(job['id']))[0]
    notes.answer(store, job['id'], 1, text='No, 2,100')  # a reply still waiting: what was sent before it stands
    assert '"1960"' in notes.settled(store.get(job['id']))[0]
    store.mutate(job['id'], notes.set_aside)  # it can no longer be sent, so the agent starting over is told
    assert '2,100' in notes.settled(store.get(job['id']))[0]


def test_something_new_about_an_answered_note_is_a_note_of_its_own(tmp_path):
    made = left(tmp_path, ASK)
    store, job = made
    notes.answer(store, job['id'], 1, choice=0)
    _, job = left(tmp_path, {**ASK, 'earlier': 1, 'text': 'The contract says 2,100.'}, job=made)
    first, second = notes.shown(job)
    assert first['text'] == ASK['text'] and first['turns'] and second['text'] == 'The contract says 2,100.' and not second['turns']


def test_a_renamed_file_does_not_hold_back_the_other_answers(tmp_path):
    store, job = left(tmp_path, ASK, CHOICE)
    notes.answer(store, job['id'], 1, choice=1)
    outputs = store.path(job['id']) / 'outputs'
    (outputs / OUT).rename(outputs / 'renamed.xlsx')
    store.mutate(job['id'], lambda j: j.update(artifacts=listed('renamed.xlsx', 'document_map.json')))
    assert notes.send(store, job['id'], ROUND)['comments'] == 1
    (message,) = store.get(job['id'])['pending_messages']
    assert 'file: outputs/renamed.xlsx | spot: the file as a whole | your note 1 (about Employees!C2)' in message['text']


def test_a_note_that_names_no_file_is_not_pinned_on_one_of_several(tmp_path):
    store, job = left(tmp_path, {**ASK, 'file': '', 'cell': ''})
    store.mutate(job['id'], lambda j: j.update(artifacts=listed(OUT, 'upload.xlsx', 'notes.md')))
    notes.answer(store, job['id'], 1, choice=1)
    notes.send(store, job['id'], ROUND)
    assert '1.1 file: outputs | spot: no one file or cell | your note 1' in store.get(job['id'])['pending_messages'][0]['text']
    store.mutate(job['id'], lambda j: j['feedback'][0].update(status='delivered'))
    same = feedback.change_report(store, job['id'])
    assert 'your outputs are as they were' in same['not_changed_where_asked'][0]
    assert not same['unverified']
    assert same['spots'] == [{'round': 1, 'n': 1, 'changed': False}]
    workbook(store.path(job['id']) / 'outputs' / 'upload.xlsx', basic=1960)
    report = feedback.close_rounds(store, job['id'])
    event = store.events(job['id'])[-1]
    assert (event['changed'], event['unchanged'], event['unverified']) == (0, 0, 1)
    assert not report['not_changed_where_asked']
    assert report['spots'][0]['changed'] is False
    assert report['spots'][0]['unverified']
    assert 'upload.xlsx' in report['unverified'][0]
    assert not report['changed_where_asked']


def test_a_reply_that_changed_nothing_can_be_left_as_it_is(tmp_path):
    store, job = left(tmp_path, BLANK, ASK)
    assert [n['title'] for n in job['notes']] == [ASK['title'], BLANK['title']]  # numbered as the screen lists them
    with pytest.raises(ValueError):
        notes.answer(store, job['id'], 1, leave=True)  # nothing was sent, so there is no reply to accept
    notes.answer(store, job['id'], 1, choice=1)
    notes.send(store, job['id'], ROUND)
    notes.answer(store, job['id'], 1, leave=True)
    turn = store.get(job['id'])['notes'][0]['turns'][-1]
    assert (turn['label'], turn['change']) == ('Leave it as it is', False)
    with pytest.raises(ValueError, match='no changes'):
        notes.send(store, job['id'], 'round-0002-abcd')


def test_two_tabs_sending_at_once_send_each_answer_once(tmp_path):
    store, job = left(tmp_path, ASK)
    notes.answer(store, job['id'], 1, choice=1)

    def send(name):
        try:
            return notes.send(store, job['id'], name)['status']
        except ValueError as error:
            return str(error)

    with ThreadPoolExecutor(2) as pool:
        results = sorted(pool.map(send, ['round-0001-aaaa', 'round-0002-bbbb']))
    assert results == ['There are no changes to send', 'sent'] and len(store.get(job['id'])['feedback']) == 1


def test_a_reply_points_where_the_note_is_now(tmp_path):
    made = left(tmp_path, ASK)
    store, job = made
    notes.answer(store, job['id'], 1, choice=1)
    notes.send(store, job['id'], ROUND)
    store.mutate(job['id'], lambda j: j['feedback'][0].update(status='delivered'))
    left(tmp_path, {**ASK, 'earlier': 1, 'cell': 'Employees!C3'}, job=made)
    notes.answer(store, job['id'], 1, text='No, 2,100')
    notes.send(store, job['id'], 'round-0002-abcd')
    assert 'cell C3' in store.get(job['id'])['pending_messages'][-1]['text']


def test_an_answer_changed_while_the_round_is_written_waits_as_a_reply(tmp_path, monkeypatch):
    store, job = left(tmp_path, ASK)
    notes.answer(store, job['id'], 1, choice=1)
    real = feedback.create_round

    def slow(*args, **kwargs):
        notes.answer(store, job['id'], 1, text='2,100')
        return real(*args, **kwargs)

    monkeypatch.setattr(feedback, 'create_round', slow)
    notes.send(store, job['id'], ROUND)
    assert [(t['label'], t.get('comment')) for t in store.get(job['id'])['notes'][0]['turns']] == [('1960', '1.1'), ('2,100', None)]


# --- Through the app ---------------------------------------------------------------------------------------------------


def test_answers_go_back_to_the_agent_and_its_replies_come_with_the_next_result(tmp_path, monkeypatch):
    async def first(outputs, **_):
        workbook(outputs / OUT)
        return {**finished(), 'summary': summary(ASK, CHOICE, points=['The office address is old.'])}

    async def second(outputs, control, **_):
        workbook(outputs / OUT, basic=1960)
        seen.update(control.answer([{'comment': '1.1', 'answer': 'I changed Employees!C2 to 1,960.'}]), **control.after_save())
        return {**finished(), 'summary': summary()}

    seen, runs = {}, iter([first, second])

    async def behaviour(**kwargs):
        return await next(runs)(**kwargs)

    fake = FakeRun(behaviour)
    monkeypatch.setattr(service, 'run_job', fake)
    monkeypatch.setattr(service, 'POLL_SECONDS', 0)
    with client_for(tmp_path) as client:
        job = start_sandbox_job(client)
        done = wait_for_job(client, job['id'])
        wait_for_runner_idle(client)
        assert done['summary'] == 'Filled 2 employees. 2 notes to review.' and done['note_points'] == ['The office address is old.']
        at = f'/api/jobs/{job["id"]}/notes'
        assert client.post(f'{at}/send', json={'round_id': ROUND}).status_code == 400
        assert client.post(f'{at}/2/answer', json={'revision': 0, 'choice': 0}).json()['notes'][1]['turns'][0]['label'] == 'Looks right'
        assert client.post(f'{at}/1/answer', json={'revision': 0, 'choice': 1}).status_code == 200
        assert client.post(f'{at}/1/answer', json={'revision': 0, 'choice': 0}).status_code == 409
        assert client.post(f'{at}/1/undo', json={'revision': 0}).status_code == 409
        assert client.post(f'{at}/1/undo', json={'revision': 1}).json()['notes'][0]['turns'] == []
        assert client.post(f'{at}/9/answer', json={'revision': 0, 'choice': 0}).status_code == 400
        assert client.post(f'{at}/1/answer', json={'revision': 2, 'choice': 1}).status_code == 200
        assert client.post(f'{at}/send', json={'round_id': ROUND}).status_code == 201
        assert client.post(f'{at}/send', json={'round_id': ROUND}).json()['round']['duplicate'] is True  # sent twice, one round
        again = wait_for_job(client, job['id'])
        assert len(again['feedback']) == 1 and again['feedback'][0]['answers'] == {'1': 'I changed Employees!C2 to 1,960.'}
        assert seen['kept'] == ['1.1'] and len(seen['comment_changes']['changed_where_asked']) == 1
        assert '"Looks right"' in fake.calls[1].resume and 'comment: "1960"' in fake.calls[1].resume
        (round_,) = client.get(f'/api/jobs/{job["id"]}/comments').json()
        assert round_['report']['spots'] == [{'round': 1, 'n': 1, 'changed': True}]
        assert round_['comments'][0]['note'] == {'n': 1, 'title': ASK['title'], 'text': ASK['text']}


def test_a_run_from_before_notes_keeps_its_report(tmp_path, monkeypatch):
    async def behaviour(outputs, **_):
        workbook(outputs / OUT)
        return finished()

    monkeypatch.setattr(service, 'run_job', FakeRun(behaviour))
    with client_for(tmp_path) as client:
        job = start_sandbox_job(client)
        assert 'notes' not in wait_for_job(client, job['id'])


def test_old_choice_cannot_select_a_different_amount(tmp_path):
    store, job = left(tmp_path, ASK)
    revised = {**ASK, 'earlier': 1, 'answers': [{'label': '3000', 'in_file': True}, {'label': '2700'}]}
    left(tmp_path, revised, job=(store, job))
    with pytest.raises(notes.StaleNote):
        notes.answer(store, job['id'], 1, choice=1, revision=0)
    assert not store.get(job['id'])['notes'][0]['turns']


def test_old_undo_cannot_remove_a_replacement_answer(tmp_path):
    store, job = left(tmp_path, ASK)
    notes.answer(store, job['id'], 1, choice=1, revision=0)
    notes.answer(store, job['id'], 1, text='2100', revision=1)
    with pytest.raises(notes.StaleNote):
        notes.undo(store, job['id'], 1, revision=1)
    assert store.get(job['id'])['notes'][0]['turns'][-1]['label'] == '2100'
