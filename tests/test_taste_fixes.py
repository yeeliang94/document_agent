"""Tests for cross-validated taste fixes: crash recovery, trace retention, search honesty, security,
opt-in test curation, offered lessons, reviewer doubt counts, and CSS token invariants."""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from test_feedback import CELL, ROUND, job_with_outputs, workbook

from app import cases, curator, lessons
from app.config import Settings
from app.engine import doc_index, runstore, service
from app.main import create_app
from app.runtime import Runner
from app.store import Store

from helpers import LOCAL


def test_recover_outputs_restores_interrupted_save_and_sweep_prunes_old_traces(tmp_path):
    outputs = tmp_path / 'outputs'
    previous = tmp_path / 'outputs.previous'
    staging = tmp_path / 'outputs.staging'
    previous.mkdir()
    (previous / 'report.xlsx').write_bytes(b'last-good-workbook')
    staging.mkdir()
    (staging / 'partial.xlsx').write_bytes(b'half-written')

    # Process crashed after renaming outputs -> outputs.previous and before staging -> outputs.
    assert runstore.recover_outputs(outputs) is True
    assert (outputs / 'report.xlsx').read_bytes() == b'last-good-workbook'
    assert not previous.exists()
    assert not staging.exists()

    # Subsequent replace_outputs on an unrecovered crash also restores rather than wiping .previous.
    outputs.rename(previous)
    rs = runstore.RunStore(tmp_path / 'runs', 'run-01', outputs=outputs)
    assert rs.replace_outputs({'report.xlsx': b'last-good-workbook'}) == ['report.xlsx']
    assert (outputs / 'report.xlsx').read_bytes() == b'last-good-workbook'

    # Runner.start() sweeps raw debug traces in job_dir/engine/ (including hidden replay jobs) older than 30 days.
    store = Store(tmp_path / 'appdata')
    job = store.create('payroll', '2026-11', 'Prepare payroll', 'Rules')
    store.update(job['id'], status='completed')
    old_run = store.path(job['id']) / 'engine' / 'run-01'
    (old_run / 'code').mkdir(parents=True)
    (old_run / 'scouts').mkdir(parents=True)
    (old_run / 'run.json').write_text('{}', encoding='utf-8')
    (old_run / 'events.jsonl').write_text('{}\n', encoding='utf-8')
    (old_run / 'transcript.json').write_text('[{"secret": "salary"}]', encoding='utf-8')
    (old_run / 'code' / '001-main.py').write_text('print("salary")', encoding='utf-8')
    (old_run / 'scouts' / 's1.json').write_text('{"raw": "salary"}', encoding='utf-8')
    old_ts = 1_700_000_000.0
    os.utime(old_run / 'run.json', (old_ts, old_ts))

    async def start_and_stop():
        runner = Runner(store, Settings(data_dir=tmp_path / 'appdata', api_key=''))
        await runner.start()
        await runner.close()

    asyncio.run(start_and_stop())
    assert (old_run / 'run.json').is_file()
    assert (old_run / 'events.jsonl').is_file()
    assert not (old_run / 'transcript.json').exists()
    assert not (old_run / 'code').exists()
    assert not (old_run / 'scouts').exists()


def test_doc_index_reports_unindexed_spreadsheets_word_and_unread_pdf_pages():
    from app.engine import reader

    manifest = [
        {'path': 'inputs/payroll.xlsx', 'bytes': 1200, 'type': '.xlsx'},
        {'path': 'inputs/memo.docx', 'bytes': 800, 'type': '.docx'},
        {'path': 'inputs/receipt.pdf', 'bytes': 500, 'type': '.pdf'},
    ]
    # Simulate a .docx with an embedded picture read, plus a PDF whose page was skipped ("not read").
    p_doc = reader.Page('inputs/memo.docx', 1, b'png-doc', 'memo.docx image 1', 'image')
    p_pdf = reader.Page('inputs/receipt.pdf', 1, b'png-pdf', 'receipt.pdf page 1', 'page')
    readings = reader.Readings(
        pages=[p_doc, p_pdf],
        readings={
            p_doc.key: reader.Reading('Logo text', 'high', ''),
            p_pdf.key: reader.Reading('', 'not read', 'budget reached'),
        },
        skipped=[],
    )
    idx = doc_index.DocumentIndex.build(manifest, readings=readings)
    res = idx.query(query='Ali')
    assert res['total_matches'] == 0
    assert res['unindexed_count'] == 3
    assert res['partial_pages_count'] == 1
    assert set(res['unindexed_types']) == {'.docx', '.pdf', '.xlsx'}
    assert 'unread/skipped pages' in res['note']


def test_docs_and_openapi_require_access_token_when_configured(tmp_path):
    settings = Settings(data_dir=tmp_path, api_key='', access_token='s3cret')
    with TestClient(create_app(settings), base_url=LOCAL) as client:
        for route in ('/docs', '/redoc', '/openapi.json'):
            assert client.get(route).status_code == 401
            assert client.get(route, headers={'Authorization': 'Bearer s3cret'}).status_code == 200


def test_playbook_save_does_not_run_paid_curator_when_replay_never_or_manual_edit(tmp_path, monkeypatch):
    store = Store(tmp_path)
    store.save_settings({'replay_tests': 'never'})
    # Seed a case so curation would have run under the old logic.
    monkeypatch.setattr(cases, 'cases', lambda _s, _pid: [{'id': 'c1', 'lesson': 'Rule'}])
    called = []

    async def fake_curate(*_a, **_kw):
        called.append(True)
        return {'retired': [], 'kept': 1}

    monkeypatch.setattr(curator, 'curate', fake_curate)
    runner = Runner(store, Settings(data_dir=tmp_path, api_key='sk-test'))

    asyncio.run(runner.after_change('payroll', 'edited'))
    assert called == []

    # Even under 'large', an ordinary manual edit must not silently trigger paid curation.
    store.save_settings({'replay_tests': 'large'})
    asyncio.run(runner.after_change('payroll', 'edited'))
    assert called == []


def test_lessons_are_offered_for_explicit_save_or_dismiss_via_api(tmp_path):
    store, job = job_with_outputs(tmp_path)
    from app import feedback

    feedback.create_round(store, job['id'], ROUND, [CELL])
    service.AppControl(store, job['id']).new_messages()
    lessons.note(store, job['id'], '1.1', 'Pro-rate joiners from signed start date.')
    workbook(store.path(job['id']) / 'outputs' / 'upload.xlsx', basic=1960)
    record = {'status': 'complete', 'final_check': {'passed': True, 'issues': []}}
    service.SandboxEngine(store, SimpleNamespace(api_key='', base_url='', model='m')).settle(job['id'], record, False)

    # Not auto-saved yet: offered and playbook still version 1.
    done = store.get(job['id'])
    assert done['lessons'][0]['status'] == 'offered'
    assert store.playbooks.get('payroll')['version'] == 1

    # Even if a later edit changes the output workbook AND adds a new source file before Save is clicked,
    # the test captures the offered output snapshot (1960) and the offer-time input manifest.
    workbook(store.path(job['id']) / 'outputs' / 'upload.xlsx', basic=9999)
    extra = store.path(job['id']) / 'inputs' / 'later_revision.txt'
    extra.write_text('later revision', encoding='utf-8')
    store.mutate(job['id'], lambda j: j['files'].append({'path': 'inputs/later_revision.txt', 'role': 'inputs', 'bytes': 14}))

    with TestClient(create_app(Settings(data_dir=tmp_path, api_key='')), base_url=LOCAL) as client:
        resp = client.post(f'/api/jobs/{job["id"]}/lessons/1/1', json={'action': 'save'})
        assert resp.status_code == 200
        assert resp.json()['lesson']['status'] == 'saved'
        # Idempotent retry of Save succeeds; Dismiss after Save is refused (cannot both save and dismiss).
        assert client.post(f'/api/jobs/{job["id"]}/lessons/1/1', json={'action': 'save'}).status_code == 200
        assert client.post(f'/api/jobs/{job["id"]}/lessons/1/1', json={'action': 'dismiss'}).status_code == 400
    assert store.playbooks.get('payroll')['version'] == 2
    saved_case = cases.cases(store, 'payroll')[0]
    assert saved_case['expected'] == '1960'
    assert all(f['path'] != 'inputs/later_revision.txt' for f in saved_case['files'])

    # Dismissing an offered lesson uses event type 'job' (never a user chat bubble) and blocks subsequent Save.
    store2, job2 = job_with_outputs(tmp_path / 'dismiss_case')
    feedback.create_round(store2, job2['id'], ROUND, [CELL])
    service.AppControl(store2, job2['id']).new_messages()
    lessons.note(store2, job2['id'], '1.1', 'Pro-rate joiners from signed start date.')
    workbook(store2.path(job2['id']) / 'outputs' / 'upload.xlsx', basic=1960)
    service.SandboxEngine(store2, SimpleNamespace(api_key='', base_url='', model='m')).settle(job2['id'], record, False)
    with TestClient(create_app(Settings(data_dir=tmp_path / 'dismiss_case', api_key='')), base_url=LOCAL) as client:
        resp = client.post(f'/api/jobs/{job2["id"]}/lessons/1/1', json={'action': 'dismiss'})
        assert resp.status_code == 200
        assert resp.json()['lesson']['status'] == 'dismissed'
        assert client.post(f'/api/jobs/{job2["id"]}/lessons/1/1', json={'action': 'save'}).status_code == 400
    ev = [e for e in store2.events(job2['id']) if e['name'] == 'lesson.dismissed']
    assert len(ev) == 1 and ev[0]['type'] == 'job'


def test_settle_splits_serious_minor_and_unresolved_reviewer_doubts(tmp_path):
    store, job = job_with_outputs(tmp_path)
    record = {
        'status': 'partial',
        'final_check': {'passed': False, 'issues': [], 'summary': {}},
        'review_unresolved': True,
        'reviews': [
            {
                'verdict': 'doubts',
                'doubts': [
                    {'severity': 'high', 'issue': 'Wrong total'},
                    {'severity': 'low', 'issue': 'Minor label'},
                    {'severity': 'low', 'issue': 'Spacing'},
                ],
            }
        ],
    }
    service.SandboxEngine(store, SimpleNamespace(api_key='', base_url='', model='m')).settle(job['id'], record, False)
    chk = store.get(job['id'])['engine_check']
    assert chk['doubts'] == 3
    assert chk['serious_doubts'] == 1
    assert chk['minor_doubts'] == 2
    assert chk['review_unresolved'] is True


def test_css_has_no_side_width_collision_or_legacy_8px_12px_corners():
    root = Path(__file__).resolve().parents[1]
    css = (root / 'web' / 'styles.css').read_text(encoding='utf-8')
    panels = (root / 'web' / 'panels.js').read_text(encoding='utf-8')
    assert "setProperty('--side'," not in panels
    assert 'var(--side-width' in css
    assert not re.search(r'border-radius\s*:\s*(?:8px|12px)\b', css)


def test_every_change_replays_saved_lessons_when_no_tidy_is_due(tmp_path, monkeypatch):
    store = Store(tmp_path)
    store.save_settings({'replay_tests': 'every'})
    monkeypatch.setattr(cases, 'cases', lambda _s, _pid: [{'id': 'c1', 'lesson': 'Rule'}])
    replayed = []

    async def fake_start_check(self, playbook_id, reason, **candidate):
        replayed.append((playbook_id, reason))
        return {'id': 'chk-1', 'cases': []}

    monkeypatch.setattr(Runner, 'start_check', fake_start_check)
    runner = Runner(store, Settings(data_dir=tmp_path, api_key='sk-test'))

    # No tidy is due (only 1 lesson), so 'learned' under 'every' must fall through to ordinary replay.
    asyncio.run(runner.after_change('payroll', 'learned'))
    assert replayed == [('payroll', 'learned')]


def test_interrupted_lesson_save_recovers_on_startup_both_before_and_after_version_write(tmp_path):
    from app import feedback

    # Case 1: crashed while 'saving' BEFORE playbook version was written -> reopened as 'offered', snapshot kept.
    store1, job1 = job_with_outputs(tmp_path / 'before_write')
    feedback.create_round(store1, job1['id'], ROUND, [CELL])
    service.AppControl(store1, job1['id']).new_messages()
    lessons.note(store1, job1['id'], '1.1', 'Pro-rate joiners from signed start date.')
    workbook(store1.path(job1['id']) / 'outputs' / 'upload.xlsx', basic=1960)
    record = {'status': 'complete', 'final_check': {'passed': True, 'issues': []}}
    service.SandboxEngine(store1, SimpleNamespace(api_key='', base_url='', model='m')).settle(job1['id'], record, False)
    store1.mutate(job1['id'], lambda j: j['lessons'][0].update(status='saving'))

    lessons.recover(store1, store1.get(job1['id']))
    assert store1.get(job1['id'])['lessons'][0]['status'] == 'offered'
    assert lessons.decide(store1, job1['id'], 1, 1, 'save')['status'] == 'saved'
    assert cases.cases(store1, 'payroll')[0]['expected'] == '1960'

    # Case 2: crashed while 'saving' AFTER playbook version was written -> finishes recording 'saved' + captures test.
    store2, job2 = job_with_outputs(tmp_path / 'after_write')
    feedback.create_round(store2, job2['id'], ROUND, [CELL])
    service.AppControl(store2, job2['id']).new_messages()
    lessons.note(store2, job2['id'], '1.1', 'Pro-rate joiners from signed start date.')
    workbook(store2.path(job2['id']) / 'outputs' / 'upload.xlsx', basic=1960)
    service.SandboxEngine(store2, SimpleNamespace(api_key='', base_url='', model='m')).settle(job2['id'], record, False)
    store2.playbooks.save(
        'payroll',
        'Pro-rate joiners from signed start date.',
        'learned',
        'Pro-rate joiners from signed start date.',
        append=True,
        announce=False,
        job_id=job2['id'],
        round=1,
        round_id=ROUND,
        learned=True,
        n=1,
    )
    store2.mutate(job2['id'], lambda j: j['lessons'][0].update(status='saving'))
    announced = []
    store2.playbooks.on_change = lambda pid, ver, src: announced.append((pid, ver, src))

    lessons.recover(store2, store2.get(job2['id']))
    done2 = store2.get(job2['id'])
    assert done2['lessons'][0]['status'] == 'saved'
    assert done2['lessons'][0]['version'] == 2
    assert announced == [('payroll', 2, 'learned')]
    assert cases.cases(store2, 'payroll')[0]['expected'] == '1960'
    assert not (store2.path(job2['id']) / 'working' / 'lesson_snapshots' / '1-1').exists()

    # Case 3: recovery skips a lesson actively in-flight in this process so concurrent decisions cannot race.
    store3, job3 = job_with_outputs(tmp_path / 'in_flight')
    feedback.create_round(store3, job3['id'], ROUND, [CELL])
    service.AppControl(store3, job3['id']).new_messages()
    lessons.note(store3, job3['id'], '1.1', 'Pro-rate joiners from signed start date.')
    workbook(store3.path(job3['id']) / 'outputs' / 'upload.xlsx', basic=1960)
    service.SandboxEngine(store3, SimpleNamespace(api_key='', base_url='', model='m')).settle(job3['id'], record, False)
    store3.mutate(job3['id'], lambda j: j['lessons'][0].update(status='saving'))
    lessons._IN_FLIGHT.add((job3['id'], 1, 1))
    try:
        lessons.recover(store3, store3.get(job3['id']))
        assert store3.get(job3['id'])['lessons'][0]['status'] == 'saving'
    finally:
        lessons._IN_FLIGHT.discard((job3['id'], 1, 1))
