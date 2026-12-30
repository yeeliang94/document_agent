"""The run folder: the local record of everything a run received, did and produced.

runs/<run id>/
  input/          the uploaded zip and template, byte for byte
  inventory.json  every file in the zip with its size and SHA-256, made here, not by the model
  outputs/        every file the agent saved under /mnt/data/outputs in its sandbox
  scouts/         each parallel scout's file profiles
  code/           every script the model ran, with its printed output
  events.jsonl    one line per step: model calls, tool calls, saves, checks, errors
  transcript.json the full conversation, for replay and debugging
  run.json        status, model, timings, token use, containers and the final check result
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ..cleaning import redact, without_secrets
from ..files import relative_name, same_name
from .active import DOCUMENTS


def _text(value) -> str:
    return redact(str(value))


def _helper(path: Path) -> bool:
    """A file Windows or Excel puts beside the user's files on its own: Excel's ~$ owner file, thumbnails, folder
    settings. Not part of the outputs."""
    return path.name.startswith('~$') or path.name.lower() in ('thumbs.db', 'desktop.ini')


def _name_problems(files) -> str:
    """Why these files cannot be saved under their names on the user's computer, all of them at once; '' if they can."""
    problems, names = [], {}
    for relative in files:
        try:
            if '\\' in relative:
                raise ValueError('a file name cannot hold a backslash')
            path = relative_name(relative)
            if path.suffix.lower() not in DOCUMENTS:
                what = f'its ending, {path.suffix}, is' if path.suffix else 'it has no ending, such as .xlsx or .txt, so it is'
                raise ValueError(f'{what} not known as a document, table or picture')
        except ValueError as error:
            problems.append(f'"{relative}": {error}')
            continue
        twin = names.setdefault(same_name(path.as_posix()), relative)  # a/./b.txt is a/b.txt
        if twin != relative:
            problems.append(f'"{relative}": the same name as "{twin}" on the user\'s computer')
    more = len(problems) - 10
    said = '; '.join(problems[:10]) + (f'; and {more} more' if more > 0 else '')
    return f'Not saved, because of these files: {said}. Rename them or move them out of the folder, then save again.' if said else ''


_SAVING: dict[str, threading.Lock] = {}
_SAVING_GUARD = threading.Lock()


def _saving(outputs: Path) -> threading.Lock:
    """The lock for one outputs folder: one save at a time, also across runs of the same job. A save left running
    in its thread when a run is cut short, or the next run starts, shares the staging folders with the next save."""
    with _SAVING_GUARD:
        return _SAVING.setdefault(str(outputs.resolve()), threading.Lock())


class RunStore:
    def __init__(self, root: Path, run_id: str | None = None, outputs: Path | None = None, on_event=None):
        """outputs: where saved outputs live, when not in the run folder (the app keeps them in the job folder).
        on_event(name, data): also receives every event (the app shows them in its activity feed)."""
        self.id = run_id or datetime.now().strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:6]
        self.dir = root / self.id
        self._outputs = outputs or self.dir / 'outputs'
        self.on_event = on_event
        for folder in (self.dir / 'input', self._outputs, self.dir / 'scouts', self.dir / 'code'):
            folder.mkdir(parents=True, exist_ok=True)
        self.started = time.monotonic()
        self._code_count = 0
        self.record: dict = {'id': self.id, 'status': 'running', 'started_at': _now()}
        self.save_record()

    @property
    def outputs(self) -> Path:
        return self._outputs

    def add_input(self, source: Path) -> Path:
        """Keep the exact input with the run. A hard link costs no space; a copy is the fallback across drives."""
        target = self.dir / 'input' / source.name
        try:
            os.link(source, target)
        except OSError:
            shutil.copy2(source, target)
        return target

    def event(self, name: str, **data):
        line = {'t': round(time.monotonic() - self.started, 2), 'at': _now(), 'event': name, **data}
        with open(self.dir / 'events.jsonl', 'a', encoding='utf-8') as handle:
            handle.write(json.dumps(without_secrets(line), default=_text) + '\n')
        if self.on_event is not None:
            self.on_event(name, data)

    def write_json(self, relative: str, data) -> Path:
        path = self.dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(without_secrets(data), indent=2, default=_text), encoding='utf-8')
        return path

    def save_code(self, who: str, code: str, outputs: list) -> str:
        self._code_count += 1
        name = f'{self._code_count:03d}-{who}.py'
        printed = '\n'.join(str(o.get('logs', '')) if isinstance(o, dict) else str(o) for o in outputs or [])
        body = code + (
            OUTPUT_MARK + '\n'.join('# ' + line for line in printed.splitlines()) if printed else ''
        )
        (self.dir / 'code' / name).write_text(redact(body), encoding='utf-8', errors='replace')
        return name

    def replace_outputs(self, files: dict[str, bytes]) -> list[str]:
        """Make outputs/ exactly this set of files. Writes to a staging folder first, so a failure leaves the
        previous outputs untouched, and files the agent deleted do not linger. Files that are already there, byte for
        byte, are left alone: replacing them would gain nothing, and on Windows it fails while anything holds one open."""
        with _saving(self.outputs):
            return self._replace(files)

    def _replace(self, files: dict[str, bytes]) -> list[str]:
        if self._holds(files):
            return sorted(files)
        inside = {name: data for name, data in files.items() if '..' not in Path(name).parts and not name.startswith('/')}
        if problem := _name_problems(inside):  # a path outside the folder is refused below, as it always was
            raise ValueError(problem)
        staging = self.outputs.with_name(self.outputs.name + '.staging')
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir()
        for relative, data in files.items():
            target = (staging / relative).resolve()
            if staging.resolve() not in target.parents:
                shutil.rmtree(staging, ignore_errors=True)
                raise ValueError(f'Refusing to save outside the outputs folder: {relative}')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        previous = self.outputs.with_name(self.outputs.name + '.previous')
        shutil.rmtree(previous, ignore_errors=True)
        try:
            _rename(self.outputs, previous)
        except PermissionError as error:  # Windows: a file in outputs/ is open, usually in Excel
            shutil.rmtree(staging, ignore_errors=True)
            raise PermissionError(
                f'Could not replace {self.outputs}: a file in it is open in another program, usually Excel. '
                'Close it and save again.'
            ) from error
        try:
            _rename(staging, self.outputs)
        except OSError:
            _rename(previous, self.outputs)  # put the last good copy back
            raise
        shutil.rmtree(previous, ignore_errors=True)
        return sorted(files)

    def _holds(self, files: dict[str, bytes]) -> bool:
        """True when outputs/ is exactly these files, byte for byte."""
        try:
            now = {
                p.relative_to(self.outputs).as_posix(): p
                for p in self.outputs.rglob('*')
                if p.is_file() and not _helper(p)
            }
            return set(now) == set(files) and all(
                now[name].stat().st_size == len(data) and now[name].read_bytes() == data for name, data in files.items()
            )
        except OSError:
            return False

    def save_record(self, **updates):
        self.record.update(updates)
        self.record['elapsed_seconds'] = round(time.monotonic() - self.started, 1)
        self.write_json('run.json', self.record)


OUTPUT_MARK = '\n\n# ---- output ----\n'
CODE_NAME = re.compile(r'\d{3}-[A-Za-z0-9_.-]+\.py')


def read_code(folder: Path, name: str) -> dict:
    """One saved script as save_code wrote it, split back into its code and what it printed. folder is the run's
    code/ folder. Raises KeyError for a name that is not a saved script."""
    path = folder / name
    if not CODE_NAME.fullmatch(name) or not path.is_file():
        raise KeyError(name)
    text = path.read_text(encoding='utf-8', errors='replace')
    code, _, printed = text.partition(OUTPUT_MARK)
    output = '\n'.join(line[2:] if line.startswith('# ') else line.lstrip('#') for line in printed.splitlines())
    return {'name': name, 'code': code.rstrip(), 'output': output.rstrip()}


def lead_scripts(folder: Path) -> list[str]:
    """The lead agent's saved scripts, in the order they ran."""
    return sorted(p.name for p in folder.glob('*-main.py')) if folder.is_dir() else []


RENAME_WAITS = (0.25, 0.5, 1, 2, 3, 3)  # seconds; about ten in all


def _rename(source: Path, target: Path):
    """Rename, retrying for about ten seconds: on Windows, antivirus, OneDrive or a File Explorer preview can hold a
    file it just saw being written, and a scan of a workbook can take seconds."""
    for wait in (*RENAME_WAITS, None):
        try:
            source.rename(target)
            return
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')
