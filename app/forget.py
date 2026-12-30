"""Removing runs for good, wherever their contents were kept: record and events, folder, the copies later runs took of
their files to look back at, the sandbox kept open for them, and the readings of pages no run uses any more.

A test a playbook kept from one of a run's comments (app/cases.py) stays: it belongs to the playbook, and the delete
box says so.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from .engine import reader, warm


def _remove(folder: Path) -> None:
    if folder.exists():
        shutil.rmtree(folder)


def _remove_copies(store, gone: set[str]) -> None:
    """Remove what later runs took of these runs to look back at."""
    for other in store.jobs():
        copies = [r for r in other.get('past_runs') or [] if r.get('id') in gone]
        if copies and other['id'] not in gone:
            warm.drop(other['id'])  # its sandbox may hold them too
            for copy in copies:
                _remove(store.path(other['id']) / 'past' / copy['label'])
            store.mutate(other['id'], lambda j: j.update(past_runs=[r for r in j['past_runs'] if r.get('id') not in gone]))


def forget(store, job_ids: list[str]) -> None:
    """Raises OSError when a file cannot be removed, on Windows because it is open. The run it belongs to is still
    listed then, so it can be deleted again."""
    _remove_copies(store, set(job_ids))
    for job_id in job_ids:  # each run's own record last, so what could not be removed can be tried again
        warm.drop(job_id)
        _remove(store.path(job_id))
        store.delete(job_id)
    _remove_copies(store, set(job_ids))  # a run that began meanwhile may have taken one
    sweep(store)


def sweep(store) -> None:
    """Remove the page readings no run lists as its own. Also done as the app starts: readings made before runs kept
    such a list can never be used again, because the reader has changed since."""
    reader.keep_only(store.root / 'readings', store.root / 'jobs')
