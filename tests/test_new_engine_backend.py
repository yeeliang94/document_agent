"""Unit and API tests for the new backend engine capabilities:
- Reusable compiled link matching (app/links.py)
- Paginated previews & provenance past row 500 + cached provenance index (app/preview.py)
- Paginated event history (app/store.py + /api/jobs/{id}/events)
- Batched scan reading with memory release & lazy redraw + structured doubts (app/engine/reader.py)
- Local pre-run intake analysis (app/intake.py + /api/intake/inspect + /api/jobs/{id}/intake)
- Unified workspace records, bidirectional links, OCR doubt queue, decisions & undo (app/workspace.py)
- Searchable document index for the lead agent (app/engine/doc_index.py)
"""

from __future__ import annotations

import asyncio
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import intake, links, preview, workspace
from app.config import Settings
from app.engine import doc_index, reader
from app.engine.checks import inventory
from app.main import create_app


def _make_png(color=(240, 240, 240)) -> bytes:
    buf = io.BytesIO()
    img = Image.new('RGB', (120, 80), color)
    img.save(buf, format='PNG')
    return buf.getvalue()


def _make_client(tmp_path: Path) -> TestClient:
    cfg = Settings(data_dir=tmp_path / 'data', api_key='test-key')
    app = create_app(cfg)
    return TestClient(app, base_url='http://127.0.0.1')


def test_links_find_many_matches_find_exactly(tmp_path: Path):
    paths = [f'inputs/folder_{i % 5}/INV-{1000 + i}.pdf' for i in range(150)]
    paths += ['inputs/dup/shared.pdf', 'inputs/other/shared.pdf']
    texts = [
        'Checked INV-1000.pdf and folder_2/INV-1002.pdf plus shared.pdf (ambiguous).',
        'No files mentioned here at all.',
        'Cross-checked INV-1149.pdf with INV-1010.pdf.',
    ]
    batch = links.find_many(tmp_path, paths, texts)
    single = [links.find(tmp_path, paths, t) for t in texts]
    assert batch == single
    # Ambiguous bare filename "shared.pdf" must not become a link.
    assert all(hit['path'] != 'inputs/dup/shared.pdf' for hit in batch[0])
    assert [h['path'] for h in batch[0]] == ['inputs/folder_0/INV-1000.pdf', 'inputs/folder_2/INV-1002.pdf']


def test_preview_pagination_and_provenance_past_500_rows(tmp_path: Path):
    outputs = tmp_path / 'outputs'
    outputs.mkdir(parents=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Payments'
    ws.append(['Ref', 'Amount'])
    for i in range(1, 650):
        ws.append([f'PV{i:04d}', float(i * 10)])
    wb.save(outputs / 'report.xlsx')

    (outputs / 'provenance.json').write_text(
        json.dumps(
            [
                {'file': 'report.xlsx', 'sheet': 'Payments', 'rows': '600-605', 'sources': [{'file': 'invoices/INV-600.pdf', 'page': 2, 'values': ['6000.00']}]},
                {'file': 'report.xlsx', 'sheet': 'Payments', 'rows': 2, 'sources': ['invoices/INV-001.pdf']},
            ]
        ),
        encoding='utf-8',
    )
    paths = ['inputs/invoices/INV-600.pdf', 'inputs/invoices/INV-001.pdf']

    page1 = preview.preview(tmp_path, 'outputs/report.xlsx', paths=paths)
    assert page1['start_row'] == 1
    assert len(page1['rows']) == 500
    assert page1['more'] is True
    assert page1['total_rows'] == 650
    assert '2' in page1['row_sources']
    assert '600' not in page1['row_sources']

    page2 = preview.preview(tmp_path, 'outputs/report.xlsx', paths=paths, start_row=501, max_rows=200)
    assert page2['start_row'] == 501
    assert len(page2['rows']) == 150
    assert page2['more'] is False
    assert page2['headers'] == ['Ref', 'Amount']
    assert page2['rows'][0][0] == 'PV0500'
    assert '600' in page2['row_sources']
    assert page2['row_sources']['600'][0]['path'] == 'inputs/invoices/INV-600.pdf'
    assert page2['row_sources']['600'][0]['page'] == 2

    idx = preview.provenance_index(outputs, paths)
    assert 'inputs/invoices/INV-600.pdf' in idx['by_source']
    assert idx['by_source']['inputs/invoices/INV-600.pdf'][0]['ranges'] == [[600, 605]]


def test_csv_pagination_past_500_rows(tmp_path: Path):
    inputs = tmp_path / 'inputs'
    inputs.mkdir(parents=True)
    lines = ['id,val'] + [f'{i},{i * 2}' for i in range(1, 560)]
    (inputs / 'big.csv').write_text('\n'.join(lines), encoding='utf-8')

    first = preview.preview(tmp_path, 'inputs/big.csv')
    assert len(first['rows']) == 500
    assert first['more'] is True
    assert first['total_rows'] is None  # stops early without scanning large CSV to EOF
    assert first['headers'] == ['id', 'val']

    second = preview.preview(tmp_path, 'inputs/big.csv', start_row=501, max_rows=100)
    assert second['start_row'] == 501
    assert len(second['rows']) == 60
    assert second['more'] is False
    assert second['total_rows'] == 560
    assert second['headers'] == ['id', 'val']
    assert second['rows'][0][0] == '500'


def test_events_pagination_before_and_limit(tmp_path: Path):
    client = _make_client(tmp_path)
    store = client.app.state.store
    job = store.create('general', '', 'Test', 'Context', {'id': 'general', 'name': 'General', 'version': 1})
    seqs = [store.event(job['id'], 'test.step', f'Step {i}')['seq'] for i in range(1, 16)]

    # Default after=0 returns all 15
    r_all = client.get(f'/api/jobs/{job["id"]}/events')
    assert r_all.status_code == 200
    assert [e['seq'] for e in r_all.json()] == seqs

    # Older slice before seqs[10], limit 5 -> seqs[5:10] in ascending order
    r_old = client.get(f'/api/jobs/{job["id"]}/events', params={'before': seqs[10], 'limit': 5})
    assert r_old.status_code == 200
    assert [e['seq'] for e in r_old.json()] == seqs[5:10]


def test_reader_batched_releases_memory_and_lazily_redraws(tmp_path: Path):
    zip_path = tmp_path / 'packet.zip'
    with zipfile.ZipFile(zip_path, 'w') as zf:
        for i in range(5):
            zf.writestr(f'scans/page_{i}.png', _make_png((200 + i * 5, 200, 200)))

    calls = {'n': 0}

    class FakeResponses:
        async def create(self, **kwargs):
            calls['n'] += 1
            text = (
                '# Invoice\nAmount 100.00\nConfidence: medium\nUnsure: date is blurred'
                if calls['n'] == 2
                else '# Invoice\nAmount 100.00\nConfidence: high\nUnsure: none'
            )
            usage = SimpleNamespace(input_tokens=100, output_tokens=20, input_tokens_details=None)
            return SimpleNamespace(output_text=text, usage=usage)

    fake_settings = SimpleNamespace(client=lambda: SimpleNamespace(responses=FakeResponses()), model='test-model')
    files = inventory(zip_path)
    pages, readings, skipped = asyncio.run(
        reader.read_batched(fake_settings, zip_path, files, tmp_path / 'keep', batch_size=2)
    )
    assert len(pages) == 5
    assert not skipped
    # All JPEG byte buffers released after batched reading
    assert all(p.picture == b'' for p in pages)
    # Keys remain cached and valid; bundle works cleanly
    found = reader.Readings(pages, readings, skipped)
    bundled = reader.bundle(found)
    assert bundled
    # Doubts surfaced cleanly
    found_doubts = reader.doubts(found)
    assert len(found_doubts) == 1
    assert 'blurred' in found_doubts[0]['unsure']
    # Lazy redraw works when ask_about_page needs the picture again
    redrawn = pages[0].load_picture()
    assert redrawn.startswith(b'\xff\xd8')


def test_intake_inspect_uploads_and_endpoint(tmp_path: Path):
    client = _make_client(tmp_path)
    png = _make_png()
    nested_zip = io.BytesIO()
    with zipfile.ZipFile(nested_zip, 'w') as zf:
        zf.writestr('Invoices/INV-8841-v1.png', png)
        zf.writestr('Invoices/INV-8841-v2.png', png)  # exact duplicate + repeated filename ref
        zf.writestr('Scans/IMG_1234.png', _make_png((100, 120, 140)))  # common scan prefix, must be ignored
        zf.writestr('Scans/IMG_1234-b.png', _make_png((110, 120, 140)))
        zf.writestr('Bank/Oct_2026.txt', b'stmt 1')  # year-named file, must be ignored
        zf.writestr('Bank/Oct_2026_v2.txt', b'stmt 2')
        zf.writestr('Broken/bad.pdf', b'not-a-real-pdf')
        zf.writestr('Other/notes.xyz', b'unsupported')

    resp = client.post(
        '/api/intake/inspect',
        files=[('files', ('packet.zip', nested_zip.getvalue(), 'application/zip'))],
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data['total_files'] == 8
    assert data['summary']['duplicate_groups'] == 1
    assert data['summary']['unreadable'] == 1
    assert data['summary']['unsupported'] == 1
    assert data['summary']['filename_reference_groups'] == 1
    assert data['filename_references'][0]['reference'] == 'INV-8841'
    # Honesty check: note explicitly states contents were not read yet
    assert 'not read yet' in data['filename_references'][0]['note']


def test_workspace_records_bidirectional_doubts_and_decisions(tmp_path: Path):
    client = _make_client(tmp_path)
    store = client.app.state.store
    job = store.create('general', '2026-10', 'Reconcile payments', 'Context', {'id': 'general', 'name': 'General', 'version': 1})
    jid = job['id']
    root = store.path(jid)
    (root / 'outputs').mkdir(parents=True, exist_ok=True)

    manifest = [
        {'path': 'inputs/vouchers/PV0042.pdf', 'size': 100, 'sha256': 'a1', 'role': 'inputs', 'supported': True},
        {'path': 'inputs/invoices/INV-8841.pdf', 'size': 120, 'sha256': 'b1', 'role': 'inputs', 'supported': True},
        {'path': 'inputs/invoices/INV-8842.pdf', 'size': 130, 'sha256': 'c1', 'role': 'inputs', 'supported': True},
        {'path': 'inputs/bank/statement.pdf', 'size': 500, 'sha256': 'd1', 'role': 'inputs', 'supported': True},
        {'path': 'inputs/invoices/INV-8841-copy.pdf', 'size': 120, 'sha256': 'b1', 'role': 'inputs', 'supported': True, 'duplicate_of': 'inputs/invoices/INV-8841.pdf'},
    ]
    store.update(jid, files=manifest, status='completed')

    (root / 'outputs' / 'document_map.json').write_text(
        json.dumps(
            {
                'item_kind': 'payment',
                'files': [
                    {'path': 'vouchers/PV0042.pdf', 'decision': 'used', 'reason': 'Voucher', 'item': 'PV0042 Acme', 'part': 'voucher'},
                    {'path': 'invoices/INV-8841.pdf', 'decision': 'used', 'reason': 'Invoice 1', 'item': 'PV0042 Acme', 'part': 'invoice'},
                    {'path': 'invoices/INV-8842.pdf', 'decision': 'unclear', 'reason': 'Invoice total differs by RM 250', 'item': 'PV0042 Acme', 'part': 'invoice'},
                    {'path': 'bank/statement.pdf', 'decision': 'used', 'reason': 'Bank lines', 'item': ['PV0042 Acme', 'PV0043 Beta'], 'part': 'bank statement'},
                    {'path': 'invoices/INV-8841-copy.pdf', 'decision': 'not_relevant', 'reason': 'Duplicate copy', 'item': 'PV0042 Acme', 'part': 'invoice'},
                ],
            }
        ),
        encoding='utf-8',
    )
    (root / 'outputs' / 'provenance.json').write_text(
        json.dumps(
            [
                {'file': 'recon.xlsx', 'sheet': 'Summary', 'rows': 4, 'sources': ['vouchers/PV0042.pdf', 'bank/statement.pdf']},
            ]
        ),
        encoding='utf-8',
    )
    (root / 'readings_meta.json').write_text(
        json.dumps(
            {
                'summary': {'pages': 4, 'doubts': 1},
                'doubts': [{'file': 'invoices/INV-8842.pdf', 'page': 1, 'label': 'page 1', 'confidence': 'medium', 'unsure': 'Invoice date is blurred'}],
                'skipped': [],
                'files_read': ['vouchers/PV0042.pdf', 'invoices/INV-8841.pdf', 'invoices/INV-8842.pdf', 'bank/statement.pdf'],
            }
        ),
        encoding='utf-8',
    )

    ws = client.get(f'/api/jobs/{jid}/workspace').json()
    assert ws['item_kind'] == 'payment'
    assert ws['progress']['records_identified'] == 2
    assert ws['progress']['documents_total'] == 5
    # Shared bank statement links bidirectionally to both PV0042 and PV0043
    bank_doc = next(d for d in ws['documents'] if d['path'] == 'inputs/bank/statement.pdf')
    assert bank_doc['records'] == ['PV0042 Acme', 'PV0043 Beta']
    assert bank_doc['workbook_rows'][0]['file'] == 'recon.xlsx'

    # OCR doubt is surfaced in the exception queue; not_relevant file must NOT open a document_issue!
    doc_issues = [e for e in ws['exceptions'] if e['kind'] == 'document_issue']
    assert [e['files'] for e in doc_issues] == [['inputs/invoices/INV-8842.pdf']]
    ocr_exc = next(e for e in ws['exceptions'] if e['kind'] == 'ocr_doubt')
    assert ocr_exc['confidence'] == 'medium'
    assert 'blurred' in ocr_exc['reason']
    assert ocr_exc['is_open'] is True
    initial_open = ws['progress']['exceptions_open']
    assert initial_open == 3  # ocr_doubt + unclear INV-8842 + duplicate (NOT not_relevant!)

    # Unknown target_id must be rejected with 400
    bad_dec = client.post(
        f'/api/jobs/{jid}/workspace/decision',
        json={'target_id': 'ocr:does-not-exist:1', 'action': 'approve'},
    )
    assert bad_dec.status_code == 400

    # Holding an exception MUST keep it open
    held = client.post(
        f'/api/jobs/{jid}/workspace/decision',
        json={'target_id': ocr_exc['id'], 'action': 'hold', 'note': 'Waiting on vendor'},
    ).json()
    assert held['progress']['exceptions_open'] == initial_open
    held_item = next(e for e in held['exceptions'] if e['id'] == ocr_exc['id'])
    assert held_item['decision'] == 'hold'
    assert held_item['is_open'] is True

    # Approving resolves it; first Undo restores 'hold'; second Undo restores 'open' (multi-step Undo)
    approved = client.post(
        f'/api/jobs/{jid}/workspace/decision',
        json={'target_id': ocr_exc['id'], 'action': 'approve', 'note': 'Verified date 14 Oct'},
    ).json()
    assert approved['progress']['exceptions_open'] == initial_open - 1

    undone1 = client.post(
        f'/api/jobs/{jid}/workspace/decision',
        json={'target_id': ocr_exc['id'], 'action': 'undo'},
    ).json()
    assert undone1['progress']['exceptions_open'] == initial_open
    assert next(e for e in undone1['exceptions'] if e['id'] == ocr_exc['id'])['decision'] == 'hold'

    undone2 = client.post(
        f'/api/jobs/{jid}/workspace/decision',
        json={'target_id': ocr_exc['id'], 'action': 'undo'},
    ).json()
    assert next(e for e in undone2['exceptions'] if e['id'] == ocr_exc['id'])['decision'] == 'open'

    # Renaming an AI-suggested record group works and preserves ai_name
    rec_id = 'record:PV0042 Acme'
    renamed = client.post(
        f'/api/jobs/{jid}/workspace/decision',
        json={'target_id': rec_id, 'action': 'rename', 'label': 'PV0042 — Acme Supplies Sdn Bhd'},
    ).json()
    rec = next(r for r in renamed['records'] if r['id'] == rec_id)
    assert rec['name'] == 'PV0042 — Acme Supplies Sdn Bhd'
    assert rec['ai_name'] == 'PV0042 Acme'
    assert rec['ai_suggested'] is False


def test_doc_index_build_and_queries():
    p1 = reader.Page('invoices/INV-8841.pdf', 1, b'1')
    p2 = reader.Page('invoices/INV-8842.pdf', 1, b'2')
    p3 = reader.Page('bank/Oct-statement.pdf', 1, b'3')
    readings = reader.Readings(
        pages=[p1, p2, p3],
        readings={
            p1.key: reader.Reading('Acme Supplies Invoice INV-8841 Total 8,000.00 Date 14 Oct 2026', 'high', ''),
            p2.key: reader.Reading('Acme Supplies Invoice INV-8842 Total 4,750.00 Date ?? Oct 2026', 'medium', 'Blurred day'),
            p3.key: reader.Reading('Payment PV0042 Acme Supplies 12,500.00 on 2026-10-14', 'high', ''),
        },
    )
    files = [
        {'path': 'invoices/INV-8841.pdf', 'bytes': 100, 'type': '.pdf'},
        {'path': 'invoices/INV-8842.pdf', 'bytes': 120, 'type': '.pdf'},
        {'path': 'bank/Oct-statement.pdf', 'bytes': 400, 'type': '.pdf'},
    ]
    idx = doc_index.DocumentIndex.build(files, readings)

    by_ref = idx.query(reference='PV0042')
    assert [m['path'] for m in by_ref['matches']] == ['bank/Oct-statement.pdf']
    # Slash/hash/underscore variants normalize cleanly
    assert [m['path'] for m in idx.query(reference='INV/8841')['matches']] == ['invoices/INV-8841.pdf']

    by_amt = idx.query(amount='12500')
    assert [m['path'] for m in by_amt['matches']] == ['bank/Oct-statement.pdf']

    uncertain = idx.query(only_uncertain=True)
    assert [m['path'] for m in uncertain['matches']] == ['invoices/INV-8842.pdf']

    by_kw = idx.query(query='Acme', folder='invoices')
    assert len(by_kw['matches']) == 2
    assert 'snippet' in by_kw['matches'][0]

    exported = json.loads(idx.to_json_bytes().decode('utf-8'))
    assert exported['total_documents'] == 3
    assert exported['documents_with_doubts'] == 1


def test_intake_nested_zip_enforces_aggregate_limits():
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, 'w') as zf:
        zf.writestr('a.txt', b'x' * 600)
        zf.writestr('b.txt', b'y' * 600)
    outer = io.BytesIO()
    with zipfile.ZipFile(outer, 'w') as zf:
        zf.writestr('nested.zip', inner.getvalue())
        zf.writestr('c.txt', b'z' * 550)
        zf.writestr('d.txt', b'w' * 100)

    # Byte limit check: nested expanded bytes + siblings must not exceed 1000
    res_bytes = intake.inspect_uploads([('outer.zip', outer.getvalue())], max_files=10, max_bytes=1000)
    assert res_bytes['summary']['limit_issues'] >= 1
    assert res_bytes['total_bytes'] <= 1000

    # File limit check: nested files + siblings must not exceed 3
    res_files = intake.inspect_uploads([('outer.zip', outer.getvalue())], max_files=3, max_bytes=100_000)
    assert res_files['summary']['limit_issues'] >= 1
    assert res_files['total_files'] <= 3

    # Top-level loose file after a ZIP must also respect the remaining expanded byte budget
    zip800 = io.BytesIO()
    with zipfile.ZipFile(zip800, 'w') as zf:
        zf.writestr('big.txt', b'a' * 800)
    res_mixed = intake.inspect_uploads(
        [('part.zip', zip800.getvalue()), ('extra.txt', b'b' * 500)],
        max_files=10,
        max_bytes=1000,
    )
    assert res_mixed['summary']['limit_issues'] == 1
    assert res_mixed['total_bytes'] == 800


def test_shared_document_exception_stays_open_while_any_linked_record_active(tmp_path: Path):
    client = _make_client(tmp_path)
    store = client.app.state.store
    job = store.create('general', '2026-10', 'Test', 'Context', {'id': 'general', 'name': 'General', 'version': 1})
    jid = job['id']
    root = store.path(jid)
    (root / 'outputs').mkdir(parents=True, exist_ok=True)
    store.update(
        jid,
        files=[{'path': 'inputs/bank/statement.pdf', 'size': 200, 'sha256': 's1', 'role': 'inputs', 'supported': True}],
        status='completed',
    )
    (root / 'outputs' / 'document_map.json').write_text(
        json.dumps(
            {
                'item_kind': 'payment',
                'files': [
                    {'path': 'bank/statement.pdf', 'decision': 'unclear', 'reason': 'Blurred line', 'item': ['PV1', 'PV2']},
                ],
            }
        ),
        encoding='utf-8',
    )
    ws0 = client.get(f'/api/jobs/{jid}/workspace').json()
    assert ws0['progress']['exceptions_open'] == 1
    assert ws0['exceptions'][0]['record_ids'] == ['record:PV1', 'record:PV2']

    # Excluding PV1 alone MUST keep the shared exception open for PV2
    ws1 = client.post(f'/api/jobs/{jid}/workspace/decision', json={'target_id': 'record:PV1', 'action': 'exclude'}).json()
    assert ws1['progress']['exceptions_open'] == 1

    # Excluding PV2 as well means no active record needs it
    ws2 = client.post(f'/api/jobs/{jid}/workspace/decision', json={'target_id': 'record:PV2', 'action': 'exclude'}).json()
    assert ws2['progress']['exceptions_open'] == 0


def test_doc_index_keeps_year_like_document_refs_and_filters_period_labels():
    files = [{'path': 'orders/order.pdf', 'bytes': 100, 'type': '.pdf'}]
    p1 = reader.Page('orders/order.pdf', 1, b'x', text='Purchase order PO-2025 and invoice INV-2026 for TAX-2025 OCT-2026')
    readings = reader.Readings(pages=[p1], readings={p1.key: reader.Reading(p1.text, 'high', '')})
    idx = doc_index.DocumentIndex.build(files, readings)

    assert [m['path'] for m in idx.query(reference='PO-2025')['matches']] == ['orders/order.pdf']
    assert [m['path'] for m in idx.query(reference='INV-2026')['matches']] == ['orders/order.pdf']
    refs = idx.by_path['orders/order.pdf'].references
    assert 'PO-2025' in refs
    assert 'INV-2026' in refs
    assert 'TAX-2025' not in refs
    assert 'OCT-2026' not in refs


def test_doc_index_searches_amounts_and_refs_past_summary_cap():
    files = [{'path': 'bank/long-statement.pdf', 'bytes': 5000, 'type': '.pdf'}]
    lines = ['Bank fee 5.00 and adjustment 0.50'] + [f'Line {i}: INV-{1000 + i} amount {100 + i}.00' for i in range(65)]
    p1 = reader.Page('bank/long-statement.pdf', 1, b'x', text='\n'.join(lines))
    readings = reader.Readings(pages=[p1], readings={p1.key: reader.Reading(p1.text, 'high', '')})
    idx = doc_index.DocumentIndex.build(files, readings)

    doc = idx.by_path['bank/long-statement.pdf']
    assert len(doc.amounts) == 50
    assert len(doc.references) == 50
    # Single-digit amounts and amounts/references beyond the 50-item summary cap remain searchable
    assert [m['path'] for m in idx.query(amount='5.00')['matches']] == ['bank/long-statement.pdf']
    assert [m['path'] for m in idx.query(amount='0.50')['matches']] == ['bank/long-statement.pdf']
    assert [m['path'] for m in idx.query(amount='159.00')['matches']] == ['bank/long-statement.pdf']
    assert [m['path'] for m in idx.query(reference='INV-1064')['matches']] == ['bank/long-statement.pdf']


def test_intake_collapses_loose_file_limit_issues():
    items = [(f'f_{i}.txt', b'hello') for i in range(20)]
    res = intake.inspect_uploads(items, max_files=5, max_bytes=100_000)
    assert res['total_files'] == 5
    assert res['summary']['limit_issues'] == 1
    assert '15 extra files skipped' in res['limit_issues'][0]['reason']

    big_items = [(f'b_{i}.txt', b'x' * 400) for i in range(6)]
    res_b = intake.inspect_uploads(big_items, max_files=20, max_bytes=1000)
    assert res_b['total_files'] == 2
    assert res_b['summary']['limit_issues'] == 1
    assert '4 extra files skipped' in res_b['limit_issues'][0]['reason']


def test_reader_counts_skip_small_docx_media_and_duplicates(tmp_path: Path, monkeypatch):
    # Word file with one tiny icon (< SMALLEST), one .emf drawing, and one real picture
    tiny = io.BytesIO()
    Image.new('RGB', (32, 32), (200, 200, 200)).save(tiny, format='PNG')
    large = io.BytesIO()
    Image.new('RGB', (400, 300), (240, 240, 240)).save(large, format='PNG')
    docx_buf = io.BytesIO()
    with zipfile.ZipFile(docx_buf, 'w') as dz:
        dz.writestr('word/media/icon.png', tiny.getvalue())
        dz.writestr('word/media/drawing.emf', b'not-a-raster-image')
        dz.writestr('word/media/scan.png', large.getvalue())

    # Duplicate PNGs + the docx inside one packet zip
    same_png = _make_png((220, 220, 220))
    zip_path = tmp_path / 'packet.zip'
    with zipfile.ZipFile(zip_path, 'w') as zf:
        zf.writestr('inputs/a.png', same_png)
        zf.writestr('inputs/b.png', same_png)
        zf.writestr('inputs/memo.docx', docx_buf.getvalue())
    files = inventory(zip_path)

    # _count_document_pages should count only 1 image in memo.docx (+ 2 pngs = 3 total)
    assert reader._count_document_pages(zip_path, files) == 3

    async def fake_call(_client, _model, _prompt, _pic, _gate, within_budget=None):
        return SimpleNamespace(
            output_text='Confidence: high\nText: ok',
            usage=SimpleNamespace(input_tokens=10, output_tokens=5, input_tokens_details=None),
        )

    monkeypatch.setattr(reader, '_call', fake_call)
    fake_settings = SimpleNamespace(model='test-model', client=lambda: object())
    progress: list[tuple[int, int, int]] = []
    pages, readings, _skipped = asyncio.run(
        reader.read_batched(fake_settings, zip_path, files, tmp_path / 'keep', on_progress=lambda d, t, b: progress.append((d, t, b)))
    )
    assert len(pages) == 3
    assert len(readings) == 2  # a.png and b.png share the same content key
    # Final progress must settle with done == to_read (2 of 2), not 2 of 3
    assert progress[-1][0] == 2
    assert progress[-1][1] == 2


def test_reader_cancels_sibling_workers_on_unexpected_error(tmp_path: Path, monkeypatch):
    zip2 = tmp_path / 'packet2.zip'
    with zipfile.ZipFile(zip2, 'w') as zf:
        zf.writestr('inputs/p1.png', _make_png((10, 10, 10)))
        zf.writestr('inputs/p2.png', _make_png((20, 20, 20)))
        zf.writestr('inputs/p3.png', _make_png((30, 30, 30)))
    files2 = inventory(zip2)

    fake_settings = SimpleNamespace(model='test-model', client=lambda: object())
    cancelled: list[bool] = []

    async def run():
        slow_started = asyncio.Event()
        calls = 0

        async def boom_on_first(_client, _model, _prompt, _pic, _gate, within_budget=None):
            nonlocal calls
            calls += 1
            if calls == 1:
                await slow_started.wait()
                return SimpleNamespace(
                    output_text='Confidence: high\nText: ok',
                    usage=SimpleNamespace(input_tokens=10, output_tokens=5, input_tokens_details=None),
                )
            slow_started.set()
            try:
                await asyncio.sleep(5)
            except asyncio.CancelledError:
                cancelled.append(True)
                raise
            return SimpleNamespace(
                output_text='Confidence: high\nText: ok',
                usage=SimpleNamespace(input_tokens=10, output_tokens=5, input_tokens_details=None),
            )

        def explode_progress(done, _total, _before):
            if done >= 1:
                raise RuntimeError('unexpected callback error')

        monkeypatch.setattr(reader, '_call', boom_on_first)
        await reader.read_batched(fake_settings, zip2, files2, tmp_path / 'keep2', on_progress=explode_progress)

    with pytest.raises(RuntimeError, match='unexpected callback error'):
        asyncio.run(run())
    assert cancelled, 'Sibling reader workers should be cancelled on unexpected error'

