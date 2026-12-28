"""Lessons the agent takes from the user's comments, offered for approval before saving to the playbook or client notes.

While it acts on a round of comments, the agent may call its remember tool for a comment that shows a lasting rule
about how this user wants this kind of work done. The lesson is only noted then. When the run finishes with its
checks passing and the commented spot really changed, each eligible lesson is offered to the user to save or dismiss,
with a snapshot of the corrected output so a later round cannot alter the test's expected answer. When saved, it
becomes a new version (source "learned") with a test case (app/cases.py) and can be undone like any other.
"""

from __future__ import annotations

import json
import re
import shutil
import threading

from . import cases, clients, feedback

_IN_FLIGHT: set[tuple[str, int, int]] = set()
_IN_FLIGHT_GUARD = threading.Lock()

MAX_LESSON = 600  # characters; a lesson is one rule, not a report
MAX_PER_ROUND = 5


def _plain(text: str) -> str:
    return ' '.join(str(text or '').split())


def _playbook_id(job: dict) -> str:
    return (job.get('playbook') or {}).get('id') or ''


def _target(store, job: dict, scope: str):
    """Where a lesson of this scope is kept; see clients.where."""
    return clients.where(store, job, scope)


def note(store, job_id: str, comment: str, lesson: str, scope: str = 'playbook') -> str:
    """The agent's remember tool. Returns words for the agent: what was noted, or why not and what to do."""
    if scope not in clients.SCOPES:
        return 'The scope is "client" or "playbook".'
    job = store.get(job_id)
    open_rounds = {r['number'] for r in job.get('feedback') or [] if r['status'] == 'delivered'}
    if not open_rounds:
        return 'There is no open round of comments. Lessons are taken only from comments the user pinned to a file.'
    if not _playbook_id(job):
        return 'This run has no playbook to keep a lesson in.'
    label = re.fullmatch(r'\s*(\d+)\.(\d+)\s*', comment or '')
    records = {r['number']: r for r in feedback.rounds(store, job_id) if r['number'] in open_rounds}
    found = None
    if label:
        record = records.get(int(label[1]))
        found = next((c for c in (record or {}).get('comments', []) if c['n'] == int(label[2])), None)
    if not found:
        known = ', '.join(f'{r["number"]}.{c["n"]}' for r in records.values() for c in r['comments'])
        return f'There is no comment "{_plain(comment)}". The open comments are: {known}.'
    lesson = _plain(lesson)
    if not lesson:
        return 'The lesson is empty. Write the rule in a sentence or two.'
    if len(lesson) > MAX_LESSON:
        return f'The lesson is {len(lesson)} characters. Keep it to one rule, at most {MAX_LESSON} characters.'
    if found.get('remember'):
        return "The user already asked for this comment to be remembered. It is kept in the user's words."
    if found.get('note'):
        return 'This is the user answering your own note. They say on the note itself when it should be kept for next time.'
    scope = found.get('remember_to') or scope  # the place the user chose on the comment wins
    if not _target(store, job, scope):
        return 'This run has no client. Keep the rule in the playbook (scope "playbook"), or leave it.'
    key = {'round': int(label[1]), 'n': int(label[2])}
    reply = {}

    def keep(j):
        noted = [x for x in j.get('lessons') or [] if (x['round'], x['n']) != (key['round'], key['n'])]
        if sum(x['round'] == key['round'] and x['status'] == 'noted' for x in noted) >= MAX_PER_ROUND:
            reply['full'] = True
            return
        j['lessons'] = [*noted, {**key, 'lesson': lesson, 'status': 'noted', 'scope': scope}]

    store.mutate(job_id, keep)
    if reply.get('full'):
        return f'{MAX_PER_ROUND} lessons are already noted for this round. Keep the ones that matter most.'
    store.event(job_id, 'lesson.noted', f'The agent noted a lesson: {lesson}', type='engine', lesson=lesson, scope=scope, **key)  # fmt: skip
    where = f"{job['client']['name']}'s notes" if scope == 'client' else 'the playbook'
    return (
        f'Noted. It will be offered to the user to save into {where} when this run finishes with its checks passing '
        'and that spot changed. Calling remember again for the same comment replaces it.'
    )


def _drop(store, job_id: str, lesson: dict, reason: str) -> None:
    lesson.update(status='dropped', reason=reason)
    store.event(job_id, 'lesson.dropped', f'A lesson was not kept: {reason}', type='job', level='WARN',
                lesson=lesson['lesson'], round=lesson['round'], n=lesson['n'], reason=reason)  # fmt: skip


def settle(store, job_id: str, outcome: str) -> None:
    """Called once a job has settled, with how it really ended: "passed" (finished, checks passing, nothing from the
    user left unread), "later" (work the user asked for is still to come, so the question stays open) or "failed"
    (anything else: cancelled, failed, finished with problems). Decides the lessons noted for rounds of comments
    that are closed: keeps them, leaves them noted, or drops each with its reason. Never raises for a lesson: how
    a run ended does not depend on what could be remembered from it."""
    if outcome == 'later':
        return
    job = store.get(job_id)
    records = {r['number']: r for r in feedback.rounds(store, job_id) if r['status'] == 'done' and r.get('report')}
    closing = [x for x in job.get('lessons') or [] if x['status'] == 'noted' and x['round'] in records]
    if not closing:
        return
    playbook_id = _playbook_id(job)
    current = {}  # scope -> the latest text where its lessons go, or None when that place no longer exists
    for scope in ('playbook', 'client'):
        try:
            books, target = _target(store, job, scope) or (None, None)
            current[scope] = books.get(target)['text'].casefold() if books else None
        except KeyError:
            current[scope] = None
    for lesson in closing:
        lesson.setdefault('scope', 'playbook')  # noted before lessons had a scope
        record = records[lesson['round']]
        comment = next(c for c in record['comments'] if c['n'] == lesson['n'])
        lesson['comment'] = comment
        # Each round is judged by its own final report, made when the run that acted on it finished.
        changed = {(s['round'], s['n']) for s in record['report'].get('spots') or [] if s['changed']}
        on_output = comment['path'].startswith('outputs/')
        if outcome != 'passed':
            _drop(store, job_id, lesson, 'the run did not finish with its checks passing')
        elif current[lesson['scope']] is None:
            _drop(store, job_id, lesson, f"the run's {lesson['scope']} no longer exists")
        elif on_output and (lesson['round'], lesson['n']) not in changed:
            _drop(store, job_id, lesson, 'the commented spot did not change')
        elif lesson['lesson'].casefold() in current[lesson['scope']]:
            _drop(store, job_id, lesson, 'the instructions already say this' if lesson['scope'] == 'playbook' else 'the client notes already say this')  # fmt: skip
    for lesson in closing:
        if lesson['status'] == 'noted':
            lesson['status'] = 'offered'
            if lesson['scope'] == 'playbook':
                snap = cases.snapshot(store, job, lesson['round'], lesson['comment'])
                if snap:
                    lesson['snapshot'] = snap
            where = {'client': job['client']['id']} if lesson['scope'] == 'client' and job.get('client') else {'playbook': playbook_id}
            name = job['client']['name'] if lesson['scope'] == 'client' and job.get('client') else 'next time'
            store.event(
                job_id, 'lesson.offered', f'Suggested lesson for {name}: {lesson["lesson"]}', type='job',
                lesson=lesson['lesson'], round=lesson['round'], n=lesson['n'], scope=lesson['scope'], **where,
            )
    settled = {(x['round'], x['n']): {k: v for k, v in x.items() if k != 'comment'} for x in closing}

    def write(j):
        j['lessons'] = [settled.get((x['round'], x['n']), x) for x in j.get('lessons') or []]

    store.mutate(job_id, write)


def decide(store, job_id: str, round_number: int, n: int, action: str) -> dict:
    """Atomically accept ('save') or reject ('dismiss') an offered lesson. Idempotent on matching retries."""
    if action not in ('save', 'dismiss'):
        raise ValueError('Action must be save or dismiss.')
    key = (job_id, round_number, n)
    with _IN_FLIGHT_GUARD:
        if key in _IN_FLIGHT:
            raise ValueError('That lesson is already being saved.')
        _IN_FLIGHT.add(key)
    try:
        # Self-heal any orphaned 'saving' state on this lesson left by an earlier storage error before claiming.
        recover(store, store.get(job_id), only=(round_number, n))
        return _decide_claimed(store, job_id, round_number, n, action)
    finally:
        with _IN_FLIGHT_GUARD:
            _IN_FLIGHT.discard(key)


def _decide_claimed(store, job_id: str, round_number: int, n: int, action: str) -> dict:
    claimed = {}

    def claim(j):
        found = next(
            (dict(x) for x in j.get('lessons') or [] if x.get('round') == round_number and x.get('n') == n),
            None,
        )
        if not found:
            claimed['error'] = 'That lesson was not found.'
            return
        status = found.get('status')
        if action == 'dismiss' and status == 'dismissed':
            claimed['already'] = found
            return
        if action == 'save' and status == 'saved':
            claimed['already'] = found
            return
        if status != 'offered':
            claimed['error'] = 'That lesson is no longer awaiting a decision.'
            return
        claimed['lesson'] = dict(found)
        next_status = 'dismissed' if action == 'dismiss' else 'saving'
        updated = {**found, 'status': next_status}
        if action == 'dismiss':
            updated.pop('snapshot', None)
        j['lessons'] = [updated if (x.get('round'), x.get('n')) == (round_number, n) else x for x in j.get('lessons') or []]

    job = store.mutate(job_id, claim)
    if claimed.get('already'):
        return claimed['already']
    if claimed.get('error'):
        raise ValueError(claimed['error'])

    found = claimed['lesson']
    scope = found.get('scope') or 'playbook'
    snap_dir = store.path(job_id) / 'working' / 'lesson_snapshots' / f'{round_number}-{n}'
    if action == 'dismiss':
        if snap_dir.is_dir():
            shutil.rmtree(snap_dir, ignore_errors=True)
        store.event(job_id, 'lesson.dismissed', f'Dismissed suggested lesson: {found["lesson"]}', type='job',
                    lesson=found['lesson'], round=round_number, n=n, scope=scope)  # fmt: skip
        return {k: v for k, v in {**found, 'status': 'dismissed'}.items() if k != 'snapshot'}

    def revert_offer():
        def put_back(j):
            j['lessons'] = [
                found if (x.get('round'), x.get('n')) == (round_number, n) and x.get('status') == 'saving' else x
                for x in j.get('lessons') or []
            ]

        store.mutate(job_id, put_back)

    try:
        record = next((r for r in feedback.rounds(store, job_id) if r['number'] == round_number), None)
        if not record:
            raise ValueError('The comment round for this lesson is missing.')
        comment = next((c for c in record.get('comments') or [] if c['n'] == n), None)
        if not comment:
            raise ValueError('The comment for this lesson is missing.')
        item = {**found, 'comment': comment}
        _save_round(store, job, record, scope, [item], log_drop=False)
        if item.get('status') != 'saved':
            raise ValueError(item.get('reason') or 'The lesson could not be saved.')
        saved_item = {k: v for k, v in item.items() if k not in ('comment', 'snapshot')}

        def write(j):
            j['lessons'] = [saved_item if (x.get('round'), x.get('n')) == (round_number, n) else x for x in j.get('lessons') or []]
            for entry in j.get('feedback') or []:
                if entry['number'] != round_number:
                    continue
                key = 'learned_client_version' if scope == 'client' else 'learned_version'
                entry[key] = saved_item['version']
                existing = [x for x in entry.get('learned') or [] if x.get('n') != n]
                entry['learned'] = [*existing, {'n': n, 'lesson': saved_item['lesson'], 'scope': scope}]

        store.mutate(job_id, write)
    except Exception:
        # Only reopen if no playbook/client version was written; otherwise finish recovery on next startup or retry.
        if not _version_written(store, job, round_number, n, scope):
            revert_offer()
        raise
    # Keep the snapshot on disk until the saved decision is durably written to the job record.
    if snap_dir.is_dir():
        shutil.rmtree(snap_dir, ignore_errors=True)
    playbook_id = _playbook_id(job)
    if scope == 'playbook' and playbook_id and store.playbooks.on_change:
        store.playbooks.on_change(playbook_id, saved_item['version'], 'learned')
    return saved_item


def _version_written(store, job: dict, round_number: int, n: int, scope: str) -> dict | None:
    """Return the playbook/client version record if this lesson was already written, else None."""
    target_pair = _target(store, job, scope)
    if not target_pair:
        return None
    books, target = target_pair
    record = next((r for r in feedback.rounds(store, job['id']) if r['number'] == round_number), None)
    if not record:
        return None
    detail = {'job_id': job['id'], 'round': round_number, 'round_id': record['id'], 'learned': True, 'n': n}
    try:
        return next((v for v in books.versions(target) if v['detail'] == detail), None)
    except KeyError:
        return None


def recover(store, job: dict, only: tuple[int, int] | None = None) -> None:
    """Recover any lesson left in 'saving' after a crash or temporary storage error: finish recording it if its
    playbook/client version was already written, or reopen it as 'offered' if nothing was written.
    Skips lessons actively being saved in this process."""
    job_id = job['id']
    with _IN_FLIGHT_GUARD:
        active = {k for k in _IN_FLIGHT if k[0] == job_id}
    stuck = [
        dict(x)
        for x in job.get('lessons') or []
        if x.get('status') == 'saving'
        and (only is None or (x.get('round'), x.get('n')) == only)
        and (only is not None or (job_id, x.get('round'), x.get('n')) not in active)
    ]
    if not stuck:
        return
    rounds_by_num = {r['number']: r for r in feedback.rounds(store, job_id)}
    for entry in stuck:
        round_number, n = entry['round'], entry['n']
        scope = entry.get('scope') or 'playbook'
        written = _version_written(store, job, round_number, n, scope)
        record = rounds_by_num.get(round_number)
        comment = next((c for c in (record or {}).get('comments') or [] if c['n'] == n), None)
        if written and record and comment:
            item = {**entry, 'comment': comment}
            _save_round(store, job, record, scope, [item], log_drop=False)
            if item.get('status') == 'saved':
                saved_item = {k: v for k, v in item.items() if k not in ('comment', 'snapshot')}

                def finish_write(j, rn=round_number, num=n, sc=scope, si=saved_item):
                    j['lessons'] = [si if (x.get('round'), x.get('n')) == (rn, num) else x for x in j.get('lessons') or []]
                    for fb in j.get('feedback') or []:
                        if fb['number'] != rn:
                            continue
                        key = 'learned_client_version' if sc == 'client' else 'learned_version'
                        fb[key] = si['version']
                        existing = [x for x in fb.get('learned') or [] if x.get('n') != num]
                        fb['learned'] = [*existing, {'n': num, 'lesson': si['lesson'], 'scope': sc}]

                store.mutate(job_id, finish_write)
                snap_dir = store.path(job_id) / 'working' / 'lesson_snapshots' / f'{round_number}-{n}'
                if snap_dir.is_dir():
                    shutil.rmtree(snap_dir, ignore_errors=True)
                playbook_id = _playbook_id(job)
                if scope == 'playbook' and playbook_id and store.playbooks.on_change:
                    store.playbooks.on_change(playbook_id, saved_item['version'], 'learned')
                continue

        # No version written: reopen as offered so Save and Dismiss are available again.
        reopened = {**entry, 'status': 'offered'}

        def reopen(j, rn=round_number, num=n, rep=reopened):
            j['lessons'] = [
                rep if (x.get('round'), x.get('n')) == (rn, num) and x.get('status') == 'saving' else x
                for x in j.get('lessons') or []
            ]

        store.mutate(job_id, reopen)


def _save_round(store, job: dict, record: dict, scope: str, kept: list[dict], log_drop: bool = True) -> None:
    """Add one round's lessons of one scope as one new version of the playbook or the client's notes."""
    job_id, number = job['id'], record['number']
    books, target = _target(store, job, scope)
    detail = {'job_id': job_id, 'round': number, 'round_id': record['id'], 'learned': True}
    if len(kept) == 1:
        detail['n'] = kept[0]['n']
    text = '\n\n'.join(x['lesson'] for x in kept)
    try:
        earlier = next((v for v in books.versions(target) if v['detail'] == detail), None)
        version = (
            earlier['version']
            if earlier
            else books.save(target, text, 'learned', ' '.join(x['lesson'] for x in kept), append=True, announce=False, **detail)['version']
        )  # fmt: skip
    except (KeyError, ValueError) as error:
        reason = _plain(error) if isinstance(error, ValueError) else f"the run's {scope} no longer exists"
        for x in kept:
            if log_drop:
                _drop(store, job_id, x, reason)
            else:
                x.update(status='dropped', reason=reason)
        return
    where = {'client': target} if scope == 'client' else {'playbook': target}
    name = job['client']['name'] if scope == 'client' else 'next time'
    for x in kept:
        x.update(status='saved', version=version)
        store.event(job_id, 'lesson.saved', f'Learned for {name}: {x["lesson"]}', type='job', lesson=x['lesson'],
                    round=number, n=x['n'], version=version, scope=scope, **where)  # fmt: skip
        if scope != 'playbook':
            continue  # a test replays a playbook's instructions; a client's notes have none yet
        existing_case = next(
            (c for c in cases.cases(store, target, None) if c.get('job_id') == job_id and c.get('round') == number and c.get('n') == x['n']),
            None,
        )
        if existing_case:
            x['case'] = existing_case['id']
            continue
        try:
            case = cases.capture(
                store, job, record, x['comment'], x['lesson'], version, snap=x.get('snapshot'), require_snapshot=True
            )
            x['case'] = case['id'] if case else None
        except Exception as error:
            store.playbooks.event(target, 'case.skipped', f'No test kept ({type(error).__name__})', 'WARN', job_id=job_id, round=number, n=x['n'])  # fmt: skip


def describe(job: dict) -> str:
    """For the export: every lesson of a job and what became of it."""
    return json.dumps(job.get('lessons') or [], ensure_ascii=False)
