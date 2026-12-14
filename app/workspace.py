"""Unified workspace view for a run: business records, bidirectional document links, substantiated progress,
and the "Needs attention" exception queue (including uncertain OCR/scan readings).

Data integrity rules:
- Counts are strictly substantiated from stored files, document_map.json, provenance.json, and reader metadata.
- AI-named record groups are marked `ai_suggested: True` and can be renamed by the user without losing the original.
- Marking a record or exception as `hold` keeps it open in exception counts and run status.
- User decisions are written atomically with a full history trail and support Undo.
"""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from . import files as file_rules
from . import preview
from .engine.checks import DOCUMENT_MAP, normal_decision, read_map

DECISIONS_FILE = 'workspace_decisions.json'
READINGS_META_FILE = 'readings_meta.json'

VALID_ACTIONS = {'approve', 'hold', 'exclude', 'dismiss', 'reopen', 'undo', 'rename'}
CLOSING_ACTIONS = {'approve', 'exclude', 'dismiss'}
RESOLVED_DOC_DECISIONS = {'used', 'reference', 'not_relevant'}

_LOCKS_GUARD = threading.Lock()
_JOB_LOCKS: dict[str, threading.Lock] = {}


def _job_lock(root: Path) -> threading.Lock:
    key = str(root.resolve())
    with _LOCKS_GUARD:
        lock = _JOB_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _JOB_LOCKS[key] = lock
        return lock


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _map_names(value) -> list[str]:
    items = value if isinstance(value, list) else [value]
    return [str(v).strip() for v in items if isinstance(v, (str, int)) and str(v).strip()]


def _load_decisions(root: Path) -> dict:
    path = root / DECISIONS_FILE
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if isinstance(data, dict):
            return {
                'decisions': data.get('decisions') if isinstance(data.get('decisions'), dict) else {},
                'renames': data.get('renames') if isinstance(data.get('renames'), dict) else {},
                'history': data.get('history') if isinstance(data.get('history'), list) else [],
            }
    except (OSError, ValueError):
        pass
    return {'decisions': {}, 'renames': {}, 'history': []}


def _save_decisions(root: Path, state: dict) -> None:
    payload = json.dumps(state, indent=2, ensure_ascii=False).encode('utf-8')
    file_rules.atomic_bytes(root / DECISIONS_FILE, payload)


def record_decision(
    root: Path,
    target_id: str,
    action: str,
    note: str = '',
    label: str = '',
    actor: str = 'user',
    valid_targets: set[str] | None = None,
) -> dict:
    """Atomically record, undo, or rename a user decision on a workspace record or exception."""
    target = (target_id or '').strip()
    if not target:
        raise ValueError('A target_id is required.')
    if action not in VALID_ACTIONS:
        raise ValueError(f'Unknown decision action: {action}')
    if valid_targets is not None and target not in valid_targets:
        raise ValueError('That item does not belong to this run.')

    with _job_lock(root):
        state = _load_decisions(root)
        decisions = state['decisions']
        renames = state['renames']
        history = state['history']

        if action == 'rename':
            clean_label = ' '.join((label or '').split())
            if not clean_label:
                raise ValueError('A new label is required to rename a group.')
            previous = renames.get(target)
            renames[target] = {'label': clean_label, 'updated_at': _now(), 'by': actor}
            history.append(
                {
                    'at': _now(),
                    'by': actor,
                    'target': target,
                    'action': 'rename',
                    'previous': previous,
                    'label': clean_label,
                }
            )
        elif action == 'undo':
            # Walk back through non-undo entries that have not already been undone, enabling multi-step Undo.
            prior = next(
                (
                    h
                    for h in reversed(history)
                    if h.get('target') == target and h.get('action') != 'undo' and not h.get('undone')
                ),
                None,
            )
            if prior is None:
                raise ValueError('Nothing to undo for this item.')
            prior['undone'] = True
            if prior.get('action') == 'rename':
                if prior.get('previous') is None:
                    renames.pop(target, None)
                else:
                    renames[target] = prior['previous']
            else:
                if prior.get('previous') is None:
                    decisions.pop(target, None)
                else:
                    decisions[target] = prior['previous']
            history.append({'at': _now(), 'by': actor, 'target': target, 'action': 'undo', 'reverted': prior.get('action')})
        elif action == 'reopen':
            previous = decisions.get(target)
            decisions.pop(target, None)
            history.append(
                {'at': _now(), 'by': actor, 'target': target, 'action': 'reopen', 'previous': previous, 'note': note.strip()}
            )
        else:
            previous = decisions.get(target)
            decisions[target] = {'action': action, 'note': note.strip(), 'updated_at': _now(), 'by': actor}
            history.append(
                {'at': _now(), 'by': actor, 'target': target, 'action': action, 'previous': previous, 'note': note.strip()}
            )

        _save_decisions(root, state)
        return state


def _load_readings_meta(root: Path) -> dict:
    """Load persisted reader summary and per-page doubts (from root/readings_meta.json)."""
    path = root / READINGS_META_FILE
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {'summary': {}, 'doubts': [], 'skipped': [], 'files_read': []}


def _normalize_doc_key(path: str) -> str:
    return path.replace('\\', '/').removeprefix('inputs/').lstrip('/')


def _match_stored(cited: str, by_norm: dict[str, str]) -> str:
    norm = _normalize_doc_key(cited)
    if norm in by_norm:
        return by_norm[norm]
    parts = norm.split('/')
    for i in range(1, len(parts)):
        tail = '/'.join(parts[i:])
        if tail in by_norm:
            return by_norm[tail]
    return cited


def build(root: Path, job: dict) -> dict:
    """Build the unified workspace payload for one job."""
    outputs = root / 'outputs'
    manifest = [f for f in job.get('files') or [] if f.get('role') == 'inputs']
    paths = [f['path'] for f in job.get('files') or []]
    by_norm: dict[str, str] = {}
    for entry in manifest:
        stored = entry['path']
        norm = _normalize_doc_key(stored)
        by_norm[norm] = stored
        parts = norm.split('/')
        for i in range(1, len(parts)):
            by_norm.setdefault('/'.join(parts[i:]), stored)

    entries, map_error = read_map(outputs)
    entries = entries or {}
    item_kind = ''
    try:
        top = json.loads((outputs / DOCUMENT_MAP).read_text(encoding='utf-8'))
        if isinstance(top, dict):
            item_kind = (_map_names(top.get('item_kind')) or [''])[0]
    except (OSError, ValueError):
        pass

    prov = preview.provenance_index(outputs, paths)
    by_source = prov['by_source']
    readings_meta = _load_readings_meta(root)
    dec_state = _load_decisions(root)
    decisions = dec_state['decisions']
    renames = dec_state['renames']

    # Map normalized document paths to their document_map entry.
    map_by_stored: dict[str, dict] = {}
    for raw_path, raw_entry in entries.items():
        stored = _match_stored(raw_path, by_norm)
        map_by_stored[stored] = {
            'decision': normal_decision(raw_entry.get('decision')),
            'reason': str(raw_entry.get('reason') or ''),
            'items': _map_names(raw_entry.get('item')),
            'part': (_map_names(raw_entry.get('part')) or [''])[0],
        }

    # Index reader doubts by stored path.
    doubts_by_stored: dict[str, list[dict]] = {}
    for item in readings_meta.get('doubts') or []:
        stored = _match_stored(str(item.get('file') or ''), by_norm)
        doubts_by_stored.setdefault(stored, []).append(item)

    files_read_set = {_match_stored(str(p), by_norm) for p in readings_meta.get('files_read') or []}

    # Build documents list (bidirectional: doc -> records, workbook_rows, ocr_doubts) and collect records.
    records_acc: dict[str, dict] = {}
    documents: list[dict] = []
    exceptions: list[dict] = []

    for entry in manifest:
        stored = entry['path']
        dm = map_by_stored.get(stored, {})
        rec_names = dm.get('items') or []
        wb_rows = by_source.get(stored, [])
        doc_doubts = doubts_by_stored.get(stored, [])
        doc_decision = dm.get('decision', '')
        doc_reason = dm.get('reason', '')

        documents.append(
            {
                'path': stored,
                'name': PurePosixPath(stored).name,
                'size': entry.get('size', 0),
                'duplicate_of': entry.get('duplicate_of'),
                'decision': doc_decision,
                'reason': doc_reason,
                'part': dm.get('part', ''),
                'records': rec_names,
                'workbook_rows': wb_rows,
                'ocr_doubts': doc_doubts,
            }
        )

        # Register this document under every business record it supports (many-to-many supported).
        for rec_name in rec_names:
            rec_id = f'record:{rec_name}'
            rec = records_acc.setdefault(
                rec_id,
                {
                    'id': rec_id,
                    'ai_name': rec_name,
                    'name': renames[rec_id]['label'] if rec_id in renames else rec_name,
                    'ai_suggested': rec_id not in renames,
                    'kind': item_kind or 'record',
                    'documents': [],
                    'workbook_rows': [],
                    'exceptions': [],
                },
            )
            rec['documents'].append(
                {
                    'path': stored,
                    'name': PurePosixPath(stored).name,
                    'part': dm.get('part', ''),
                    'decision': doc_decision,
                    'reason': doc_reason,
                    'workbook_rows': wb_rows,
                    'ocr_doubts': doc_doubts,
                }
            )
            for row_ref in wb_rows:
                if row_ref not in rec['workbook_rows']:
                    rec['workbook_rows'].append(row_ref)

        # Exception source 1: OCR / reader doubts (confidence != high or unsure text).
        for idx, d in enumerate(doc_doubts):
            exc_id = f'ocr:{stored}:{d.get("page", idx + 1)}'
            user_dec = decisions.get(exc_id)
            action = user_dec['action'] if user_dec else 'open'
            is_open = action not in CLOSING_ACTIONS
            linked_recs = [f'record:{r}' for r in rec_names]
            primary_rec = linked_recs[0] if linked_recs else None
            exc = {
                'id': exc_id,
                'kind': 'ocr_doubt',
                'severity': 'high' if d.get('confidence') in ('low', 'not read') else 'medium',
                'confidence': d.get('confidence') or 'uncertain',
                'reason': d.get('unsure') or 'Reader marked this page uncertain.',
                'record_id': primary_rec,
                'record_ids': linked_recs,
                'files': [stored],
                'page': d.get('page'),
                'workbook_rows': wb_rows,
                'decision': action,
                'note': user_dec.get('note', '') if user_dec else '',
                'is_open': is_open,
            }
            exceptions.append(exc)
            for rname in rec_names:
                records_acc[f'record:{rname}']['exceptions'].append(exc_id)

        # Exception source 2: document_map unresolved / unclear / conflict items.
        if doc_decision and doc_decision not in RESOLVED_DOC_DECISIONS:
            exc_id = f'doc:{stored}'
            user_dec = decisions.get(exc_id)
            action = user_dec['action'] if user_dec else 'open'
            is_open = action not in CLOSING_ACTIONS
            linked_recs = [f'record:{r}' for r in rec_names]
            primary_rec = linked_recs[0] if linked_recs else None
            exc = {
                'id': exc_id,
                'kind': 'document_issue',
                'severity': 'high',
                'confidence': 'agent',
                'reason': doc_reason or f'Document marked "{doc_decision}" by the agent.',
                'record_id': primary_rec,
                'record_ids': linked_recs,
                'files': [stored],
                'page': None,
                'workbook_rows': wb_rows,
                'decision': action,
                'note': user_dec.get('note', '') if user_dec else '',
                'is_open': is_open,
            }
            exceptions.append(exc)
            for rname in rec_names:
                records_acc[f'record:{rname}']['exceptions'].append(exc_id)

        # Exception source 3: exact duplicate files flagged in manifest.
        if entry.get('duplicate_of'):
            exc_id = f'dup:{stored}'
            user_dec = decisions.get(exc_id)
            action = user_dec['action'] if user_dec else 'open'
            is_open = action not in CLOSING_ACTIONS
            linked_recs = [f'record:{r}' for r in rec_names]
            primary_rec = linked_recs[0] if linked_recs else None
            exc = {
                'id': exc_id,
                'kind': 'duplicate',
                'severity': 'low',
                'confidence': 'exact',
                'reason': f'Identical copy of {entry["duplicate_of"]}.',
                'record_id': primary_rec,
                'record_ids': linked_recs,
                'files': [entry['duplicate_of'], stored],
                'page': None,
                'workbook_rows': wb_rows,
                'decision': action,
                'note': user_dec.get('note', '') if user_dec else '',
                'is_open': is_open,
            }
            exceptions.append(exc)
            for rname in rec_names:
                records_acc[f'record:{rname}']['exceptions'].append(exc_id)

    # Exception source 4: unreadable / skipped files from reader (content-hashed stable ID).
    for skipped_text in readings_meta.get('skipped') or []:
        text = str(skipped_text)
        digest = hashlib.sha256(text.encode('utf-8')).hexdigest()[:12]
        exc_id = f'skipped:{digest}'
        user_dec = decisions.get(exc_id)
        action = user_dec['action'] if user_dec else 'open'
        is_open = action not in CLOSING_ACTIONS
        exceptions.append(
            {
                'id': exc_id,
                'kind': 'unreadable',
                'severity': 'high',
                'confidence': 'exact',
                'reason': text,
                'record_id': None,
                'files': [],
                'page': None,
                'workbook_rows': [],
                'decision': action,
                'note': user_dec.get('note', '') if user_dec else '',
                'is_open': is_open,
            }
        )

    exc_by_id = {e['id']: e for e in exceptions}

    # Finalize record statuses (held items and records with open exceptions remain needing attention).
    records: list[dict] = []
    for rec in sorted(records_acc.values(), key=lambda r: r['name'].lower()):
        user_dec = decisions.get(rec['id'])
        rec_action = user_dec['action'] if user_dec else 'open'
        open_exc = [eid for eid in rec['exceptions'] if exc_by_id.get(eid, {}).get('is_open')]
        if rec_action == 'hold':
            rec_status = 'held'
        elif rec_action == 'exclude':
            rec_status = 'excluded'
        elif open_exc:
            rec_status = 'needs_attention'
        elif rec_action == 'approve':
            rec_status = 'approved'
        else:
            rec_status = 'clean'
        rec['decision'] = rec_action
        rec['note'] = user_dec.get('note', '') if user_dec else ''
        rec['open_exceptions_count'] = len(open_exc)
        rec['status'] = rec_status
        records.append(rec)

    excluded_record_ids = {r['id'] for r in records if r['status'] == 'excluded'}

    def _exc_excluded(exc: dict) -> bool:
        rids = exc.get('record_ids') or ([exc['record_id']] if exc.get('record_id') else [])
        return bool(rids) and all(rid in excluded_record_ids for rid in rids)

    # Substantiated progress counts only.
    docs_read = sum(1 for d in documents if d['decision'] or d['path'] in files_read_set)
    open_exceptions = sum(1 for e in exceptions if e['is_open'] and not _exc_excluded(e))
    resolved_exceptions = len(exceptions) - open_exceptions
    held_records = sum(1 for r in records if r['status'] == 'held')
    needs_attention_records = sum(1 for r in records if r['status'] in ('needs_attention', 'held'))
    clean_records = sum(1 for r in records if r['status'] in ('clean', 'approved'))

    return {
        'job_id': job.get('id'),
        'status': job.get('status'),
        'item_kind': item_kind or 'record',
        'map_error': None if not map_error or map_error.endswith('not been saved yet.') else map_error,
        'progress': {
            'documents_total': len(documents),
            'documents_read': docs_read,
            'records_identified': len(records),
            'records_clean': clean_records,
            'records_needing_attention': needs_attention_records,
            'records_held': held_records,
            'exceptions_open': open_exceptions,
            'exceptions_resolved': resolved_exceptions,
            'exceptions_total': len(exceptions),
        },
        'records': records,
        'exceptions': exceptions,
        'documents': documents,
        'history_count': len(dec_state['history']),
    }
