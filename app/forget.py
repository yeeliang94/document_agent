"""Removing a run for good, wherever its contents were kept: its record and events, its folder, the copies later runs
took of its files to look back at, and the readings of its pages that no other run uses.

A test a playbook kept from one of the run's comments (app/cases.py) stays: it belongs to the playbook, and the
delete box says so.
"""

from __future__ import annotations

import shutil

READINGS_USED = 'readings_used.txt'  # in each run's folder, one kept reading per line (app/engine/reader.py)


def _readings(store, job_id: str) -> set[str]:
    found = set()
    for listed in (store.path(job_id) / 'engine').glob(f'run-*/{READINGS_USED}'):
        found |= set(listed.read_text(encoding='utf-8').split())
    return found


def forget(store, job_id: str) -> None:
    readings = _readings(store, job_id)
    store.delete(job_id)
    shutil.rmtree(store.path(job_id), ignore_errors=True)
    for other in store.jobs():
        for earlier in other.get('past_runs') or []:
            if earlier.get('id') == job_id:
                shutil.rmtree(store.path(other['id']) / 'past' / earlier['label'], ignore_errors=True)
        if readings:
            readings -= _readings(store, other['id'])
    for name in readings:
        (store.root / 'readings' / name[:2] / name).unlink(missing_ok=True)
