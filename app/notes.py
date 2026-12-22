"""The points the agent leaves on its files for the person to look at before they send the work on, and the answers.

The agent ends a run with notes (engine/agent.py, Note): a question it could not settle, a decision it made where the
files left room, or a blank only the person can fill in. Each points at an output cell and names the files behind it.
Nothing it says about a spot is trusted: a cell is kept only when that sheet is in one of the run's own outputs, and a
note that cannot be placed is kept without a spot rather than dropped.

Notes live on the job as "notes", numbered in the order they were left (numbers are never reused):

  n, kind, title, text, at (the agent's own words for the spot), spot ({path, sheet, cell}, {path} or {}), sources,
  choices ([{label, keeps}], "keeps" for an answer the file already holds) and turns, the person's answers in order.

A turn is {at, label, change, own, remember, remember_to}, plus "comment" ("2.1") once it was sent. An answer the file
already holds is a decision by the person and goes nowhere. Any other is a change: it waits until the person sends
them all, as one round of comments (app/feedback.py), and the agent's reply is read from that round.

What a later run does to the notes (merge): an answered note stays as it is, and new words about its point are a new
note. An open one stays too, unless the agent gives it again under its number or says it no longer applies, so a
question is never lost because a run forgot it.
"""

from __future__ import annotations

import threading
from pathlib import Path, PurePosixPath

from . import feedback, links
from .cleaning import now

KINDS = ('question', 'decision', 'blank')
KEEP_AS_IS = {'question': '', 'decision': 'Looks right', 'blank': 'Leave empty'}  # the answer that changes nothing
MAX_SOURCES = 2
_SENDING = threading.Lock()  # one send at a time, so two open tabs cannot both send the same answers


def _line(value) -> str:
    return ' '.join(str(value or '').split())


# --- What the agent left ------------------------------------------------------------------------------------------


class _Spots:
    """Finds the output cell a note names, among the files the run made."""

    def __init__(self, root: Path, outputs: list[str]):
        self.books = links.Matcher(root, outputs).books
        self.outputs = outputs

    def _file(self, name: str) -> str | None:
        name = name.replace('\\', '/').strip('/').removeprefix('outputs/')
        exact = [p for p in self.outputs if p.removeprefix('outputs/') == name]
        same = exact or [p for p in self.outputs if PurePosixPath(p).name == PurePosixPath(name).name]
        return same[0] if len(same) == 1 else None

    def find(self, file: str, cell: str) -> dict:
        path = self._file(file) if file else None
        if file and not path:
            return {}  # it named a file that is not here: another that happens to have the cell is not what it meant
        books = {path: self.books[path]} if path in self.books else {} if path else self.books
        sheet, _, at = cell.strip().rpartition('!')
        sheet, at = sheet.strip().strip("'").replace("''", "'"), at.replace('$', '').upper()
        if not sheet and len(books) == 1 and len(next(iter(books.values()))) == 1:
            sheet = next(iter(next(iter(books.values()))))  # the only sheet there is needs no name
        holders = [p for p, sheets in books.items() if sheet in sheets]
        if len(holders) == 1 and feedback.CELLS.fullmatch(at) and links.inside(at, books[holders[0]][sheet]):
            try:
                at = feedback.cells_spot({'cell': at})
            except ValueError:  # more cells than one comment can cover: the first stands for them
                at = at.partition(':')[0]
            return {'path': holders[0], 'sheet': sheet, 'cell': at}
        return {'path': path} if path else {}

    def again(self, spot: dict) -> dict:
        """A spot found earlier, as it stands in the files now: a later run may have renamed its file or sheet."""
        if spot.get('cell'):
            return self.find(spot['path'], f'{spot["sheet"]}!{spot["cell"]}')
        return self.find(spot['path'], '') if spot.get('path') else {}


def _choices(kind: str, answers) -> list[dict]:
    """What the person can pick. A decision can always be kept and a blank always left; a question is kept by the
    answer the agent put in the file, if it put one there."""
    labels: dict[str, tuple[str, bool]] = {}
    for item in answers or ():
        if label := _line(item.get('label')):
            labels.setdefault(label.casefold(), (label, bool(item.get('in_file'))))
    held = next((label for label, in_file in labels.values() if in_file), None)
    keep = KEEP_AS_IS[kind] or held  # for a decision or a blank, what the file holds now is what keeping it means
    rest = [label for label, _ in labels.values() if label != held and label.casefold() != (keep or '').casefold()]
    return ([{'label': keep, 'keeps': True}] if keep else []) + [{'label': label, 'keeps': False} for label in rest]


def read(root: Path, outputs: list[str], answer: dict | None) -> dict | None:
    """The notes in the agent's final answer, each with its spot checked: {"notes", "points", "closed"}. None when
    the run ended without an answer, or with one from before notes."""
    if not answer or 'notes' not in answer:
        return None
    spots, found = _Spots(root, outputs), []
    for item in answer.get('notes') or ():
        title, text = _line(item.get('title')), _line(item.get('text'))
        if not title and not text:
            continue
        kind = item.get('kind') if item.get('kind') in KINDS else 'question'
        sources = [
            {'file': _line(s.get('file')), 'where': _line(s.get('where')), 'page': s.get('page'), 'quote': _line(s.get('quote'))}
            for s in item.get('sources') or () if _line(s.get('file'))
        ]  # fmt: skip
        # One place in a file is shown once: the same page given for two of its figures is still one page to look at.
        sources = list({(s['file'], s['page'] or s['where']): s for s in reversed(sources)}.values())[::-1]
        found.append({
            'earlier': item.get('earlier'),
            'kind': kind,
            'title': title or text,
            'text': text if title else '',
            'at': _line(item.get('cell')) or _line(item.get('file')),
            'spot': spots.find(_line(item.get('file')), _line(item.get('cell'))),
            'sources': sources[:MAX_SOURCES],
            'choices': _choices(kind, item.get('answers')),
        })  # fmt: skip
    points = [p for p in map(_line, answer.get('smaller_points') or ()) if p]
    return {'notes': found, 'points': points, 'closed': list(answer.get('closed_notes') or ()), 'spots': spots}


def shown(job: dict) -> list[dict]:
    """The notes on the person's screen: not those closed by the agent or left behind by starting over."""
    return [n for n in job.get('notes') or [] if not n.get('closed')]


def unanswered(job: dict) -> list[dict]:
    return [n for n in shown(job) if not n['turns']]


def _words(note: dict) -> tuple[str, str]:
    return note['title'].casefold(), note['text'].casefold()


def merge(job: dict, found: dict) -> None:
    """Bring a finished run's notes into the job's (see the module's note on what a later run does)."""
    notes = job.setdefault('notes', [])
    for number in found['closed']:
        for note in notes:
            if note['n'] == number and not note['turns'] and not note.get('closed'):
                note['closed'] = now()
    here = [n for n in notes if not n.get('closed')]
    previous = {n['n']: n.copy() for n in here}
    for note in here:
        note['spot'] = found['spots'].again(note['spot'])
    taken = set()
    # Numbered in the order the screen lists them: questions, then decisions, then blanks.
    for item in sorted(found['notes'], key=lambda item: KINDS.index(item['kind'])):
        number = item.pop('earlier', None)
        same = next((n for n in here if n['n'] == number and n['n'] not in taken), None)
        # The same point left again without its number is still the same point.
        same = same or next((n for n in here if n['n'] not in taken and n['title'].casefold() == item['title'].casefold()
                             and n['spot'] == item['spot']), None)  # fmt: skip
        if same and same['turns'] and _words(same) == _words(item):  # answered, and only its cell has moved
            taken.add(same['n'])
            same.update({'spot': item['spot'] or same['spot'], 'at': item['at']})
        elif same is None or same['turns']:  # a new point, or something new about one the person already answered
            job['notes_made'] = job.get('notes_made', 0) + 1
            notes.append({'n': job['notes_made'], **item, 'turns': []})
        else:
            taken.add(same['n'])
            same.update(item)
    for note in here:
        if note != previous[note['n']]:
            _advance(note)
    job['note_points'] = found['points']


def set_aside(job: dict) -> None:
    """Starting over leaves the notes behind with the work they were on. What the person answered is still true."""
    for note in job.get('notes') or []:
        note['closed'] = note.get('closed') or now()
    job.pop('note_points', None)


# --- What a later run is told ---------------------------------------------------------------------------------------


def settled(job: dict) -> list[str]:
    """The notes the person answered, one line each, from before a start-over too. An answer still waiting to be sent
    is not settled: the files do not hold it yet. One left behind by starting over can no longer be sent, so it counts."""
    lines = []
    for note in job.get('notes') or []:
        turns = note['turns'] if note.get('closed') or not _pending(note) else note['turns'][:-1]
        if turns:
            lines.append(f'- note {note["n"]}, {_named(note)}: {feedback.quoted(turns[-1]["label"])}')
    return lines


def card(job: dict) -> list[str]:
    """The notes for an agent that carries the job on: what the person settled, what they chose and have not sent, what
    they have not looked at, and the smaller points."""
    parts = []
    if answered := settled(job):
        parts.append(
            "Notes you left on your files and the user's answers. These are settled: keep them as answered, and do not "
            'raise them again. If something new contradicts one, leave it as a new note that says what is new:\n'
            + '\n'.join(answered)
        )
    if unsent := [n for n in shown(job) if _pending(n)]:
        parts.append(
            'Notes the user is still answering. Their answers will come to you when they send them, so leave these '
            'points as they are and do not write the notes again:\n' + '\n'.join(f'- note {n["n"]}, {_named(n)}' for n in unsent)
        )
    waiting = unanswered(job)
    if waiting:
        parts.append(
            'Notes you left that the user has not looked at yet. They stay on their screen as they are, so do not '
            'write them again. Give one again, with its number as "earlier", only when your changes moved its cell or '
            'changed what it says, and list in closed_notes the numbers of those that no longer apply:\n'
            + '\n'.join(f'- note {n["n"]}, {_named(n)}' for n in waiting)
        )
    if job.get('note_points'):
        parts.append(
            'The smaller points of your last report. Your next report replaces them, so give again those that still '
            'hold:\n' + '\n'.join(f'- {p}' for p in job['note_points'])
        )
    return parts


def _named(note: dict) -> str:
    where = f' ({note["at"]})' if note['at'] else ''
    return feedback.quoted(': '.join(filter(None, (note['title'], note['text'])))) + where


# --- What the person answers ----------------------------------------------------------------------------------------


def _advance(note: dict) -> None:
    note['revision'] = note.get('revision', 0) + 1


class StaleNote(ValueError):
    pass


def _note(job: dict, number: int, revision: int | None) -> dict:
    note = next((n for n in shown(job) if n['n'] == number), None)
    if note is None:
        raise ValueError('This run has no such note')
    if revision is not None and revision != note.get('revision', 0):
        raise StaleNote('This note changed. Refresh and check the latest answer before trying again.')
    return note


def _pending(note: dict) -> dict | None:
    """The answer that waits to be sent, if there is one."""
    last = note['turns'][-1] if note['turns'] else None
    return last if last and last['change'] and not last.get('comment') else None


def answer(store, job_id: str, number: int, choice: int | None = None, text: str = '',
           remember: bool = False, remember_to: str | None = None, leave: bool = False,
           revision: int | None = None) -> dict:  # fmt: skip
    """Keep the person's answer to one note: a choice by its place in the list, or their own words. A new answer
    replaces one not yet sent; after one that was sent it is a reply to what the agent did. leave settles a note the
    agent answered without changing the file: it stays as it is, and nothing is sent."""
    text = text.strip()

    def keep(job):
        note = _note(job, number, revision)
        _advance(note)
        if text:
            turn = {'label': text, 'change': True, 'own': True, 'remember': remember, 'remember_to': remember_to}
        elif leave and any(t.get('comment') for t in note['turns']):
            turn = {'label': 'Leave it as it is', 'change': False, 'own': False}
        elif choice is not None and 0 <= choice < len(note['choices']):
            picked = note['choices'][choice]
            turn = {'label': picked['label'], 'change': not picked['keeps'], 'own': False}
        else:
            raise ValueError('Pick one of the answers, or write your own')
        if note['turns'] and not note['turns'][-1].get('comment'):
            note['turns'].pop()
        note['turns'].append({'at': now(), **turn})

    return store.mutate(job_id, keep)


def undo(store, job_id: str, number: int, revision: int | None = None) -> dict:
    """Take back the last answer to a note, unless it was sent."""

    def take(job):
        note = _note(job, number, revision)
        _advance(note)
        if not note['turns'] or note['turns'][-1].get('comment'):
            raise ValueError('That answer was already sent')
        note['turns'].pop()

    return store.mutate(job_id, take)


def send(store, job_id: str, round_id: str) -> dict:
    """Send every waiting change to the agent as one round of comments, and mark each answer with the comment it
    became. Raises ValueError, with words for the screen, when there is nothing to send or the round is refused."""
    with _SENDING:
        return _send(store, job_id, round_id)


def _send(store, job_id: str, round_id: str) -> dict:
    job = store.get(job_id)
    waiting = [(n, turn) for n in shown(job) if (turn := _pending(n))]
    if not waiting:
        raise ValueError('There are no changes to send')
    files = [a['path'] for a in job.get('artifacts') or [] if a['name'] not in (*feedback.RECORDS, *feedback.NOT_COMPARED)]
    unplaced = files[0] if len(files) == 1 else 'outputs'  # a note that names no file: the only one, or none in particular
    spots = _Spots(store.path(job_id), files)
    comments = []
    for note, turn in waiting:
        before = next((t['comment'] for t in reversed(note['turns']) if t.get('comment')), None)
        spot = spots.again(note['spot'])
        if not spot.get('cell'):  # the agent's own words for the place go with it
            spot = {'path': spot.get('path') or unplaced, 'whole': True}
        comments.append({
            **spot,
            'text': turn['label'],
            'remember': bool(turn.get('remember')),
            'remember_to': turn.get('remember_to'),
            'reply_to': before,
            'note': {'n': note['n'], 'title': note['title'], 'text': note['text'], **({'at': note['at']} if spot.get('whole') else {})},
        })  # fmt: skip

    def mark(job, round_number):
        """In the same write that queues the round, so an answer can never be both sent and still waiting."""
        for n, (note, turn) in enumerate(waiting, 1):
            here = next(x for x in job['notes'] if x['n'] == note['n'])
            _advance(here)
            name = {'comment': f'{round_number}.{n}'}
            held = next((t for t in here['turns'] if t['at'] == turn['at'] and not t.get('comment')), None)
            if held is not None and held['label'] == turn['label']:
                held.update(name)
            else:  # changed on another screen while the round was being written: a newer change waits as a reply
                newer = [t for t in here['turns'] if not t.get('comment') and t['change']]
                here['turns'] = [t for t in here['turns'] if t.get('comment')] + [{**turn, **name}] + newer

    return feedback.create_round(store, job_id, round_id, comments, also=mark)
