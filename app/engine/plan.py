"""The agent's plan: a short checklist it writes with the update_plan tool and ticks off as it goes.

The plan is kept with the run (plan.json in the run folder, and on the job by the app), not only in the conversation,
so it is still there after the older conversation is condensed and when a stopped run is picked up in a fresh sandbox.
The person sees it at the top of the run; when the agent changes it, the run says what changed and why.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from types import SimpleNamespace

STATUSES = ('pending', 'in_progress', 'done')
SIMILAR = 0.5  # how alike a step's old and new wording must be to count as the same step reworded


def clean(steps: list[dict]) -> tuple[list[dict], str]:
    """The plan as kept, or a sentence saying why it cannot be kept (then the list is empty)."""
    kept = []
    for number, step in enumerate(steps, 1):
        text = ' '.join(str(step.get('step') or '').split())
        status = step.get('status') if step.get('status') in STATUSES else 'pending'
        if not text:
            return [], f'Step {number} has no words. Give every step a few plain words.'
        # What the step came to, kept whole: the screen shortens a long one where space is short.
        result = ' '.join(str(step.get('result') or '').split()) if status != 'pending' else ''
        kept.append({'step': text, 'status': status, 'result': result})
    if not kept:
        return [], 'The plan has no steps. Send the whole plan, three to eight steps.'
    seen = set()
    for step in kept:
        key = step['step'].lower()
        if key in seen:
            return [], f'"{step["step"]}" is in the plan twice. Name each step once.'
        seen.add(key)
    return kept, ''


def changes(old: list[dict], new: list[dict]) -> dict:
    """What changed in the steps themselves (not their ticks): steps added, steps reworded (with what they said
    before) and steps dropped."""
    before, after = [s['step'] for s in old], [s['step'] for s in new]
    added, changed, removed = [], [], []
    matcher = SequenceMatcher(None, [s.lower() for s in before], [s.lower() for s in after], autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == 'insert':
            added += after[j1:j2]
        elif op == 'delete':
            removed += before[i1:i2]
        elif op == 'replace':
            olds, news = before[i1:i2], after[j1:j2]
            for k in range(max(len(olds), len(news))):
                was = olds[k] if k < len(olds) else None
                now = news[k] if k < len(news) else None
                if was and now and SequenceMatcher(None, was.lower(), now.lower()).ratio() >= SIMILAR:
                    changed.append({'step': now, 'was': was})
                    continue
                if now:
                    added.append(now)
                if was:
                    removed.append(was)
    moved = set(added) & set(removed)  # a step that only moved is neither new nor dropped
    return {
        'added': [s for s in added if s not in moved],
        'changed': changed,
        'removed': [s for s in removed if s not in moved],
    }


def counted(steps: list[dict]) -> str:
    done = sum(s['status'] == 'done' for s in steps)
    return f'all {len(steps)} done' if done == len(steps) else f'{done} of {len(steps)} done'


def as_text(steps: list[dict]) -> str:
    """The plan as the agent reads it back: one line per step, with its status."""
    marks = {'done': '[done]', 'in_progress': '[doing now]', 'pending': '[to do]'}
    lines = []
    for n, s in enumerate(steps, 1):
        result = f' ({s["result"]})' if s.get('result') else ''
        lines.append(f'{n}. {marks[s["status"]]} {s["step"]}{result}')
    return '\n'.join(lines)


def keep(job, steps: list[dict], why: str = '') -> str:
    """Keep the plan the agent sent, record it with the run, and say back what was kept."""
    new, problem = clean(steps)
    if problem:
        return f'The plan was not kept. {problem} Send the whole plan again.'
    old = list(getattr(job, 'plan', None) or [])
    why = ' '.join(str(why or '').split())[:300]
    if new == old:
        return f'No change: the plan is as it was ({counted(new)}).'
    moved = changes(old, new) if old else {'added': [], 'changed': [], 'removed': []}
    _record(job, new, why, first=not old, **moved)
    said = f'Plan kept ({counted(new)}). The person sees it at the top of the run.'
    if sum(s['status'] == 'in_progress' for s in new) > 1:
        said += ' More than one step is marked in_progress; mark only the step you are on.'
    if any(moved.values()) and not why:
        said += ' You changed the steps without saying why; when you change them, say why in one sentence in "why".'
    return said


def finish(job) -> None:
    """Tick the step the agent was on when it finished the job. It is told this is done for it: an update sent only
    to tick the last step cost the person a wait of about ten seconds before the report (Dec 2026)."""
    old = list(getattr(job, 'plan', None) or [])
    new = [{**s, 'status': 'done'} if s['status'] == 'in_progress' else s for s in old]
    if new != old:
        _record(job, new, '', first=False, added=[], changed=[], removed=[])


def _record(job, steps: list[dict], why: str, **moved) -> None:
    job.plan = steps
    job.store.event('plan.updated', steps=steps, why=why, **moved)
    job.store.write_json('plan.json', {'steps': steps, 'why': why})


def reminder(job) -> str:
    """The plan as it stands, for the agent after its history was condensed; empty when it has none."""
    steps = getattr(job, 'plan', None) or []
    return f' Your plan as it stands (keep it up to date with update_plan):\n{as_text(steps)}' if steps else ''


# --- Summaries of the agent's thinking -------------------------------------------------------------------------

# The Settings value, and what OpenAI is asked for. The run screen shows only each summary's heading, so "auto" is
# enough. 'short' and 'detailed' are the values the setting had before, for a run started then and continued now.
SUMMARY = {'off': None, 'on': 'auto', 'short': 'auto', 'detailed': 'detailed'}
HEADING = re.compile(r'^\s*\*\*(.+?)\*\*\s*')
TITLE_CHARS = 90


def thought_parts(item) -> list[dict]:
    """A reasoning item's summary as parts the screen shows: each a short heading and the text under it. OpenAI
    usually opens each part with a bold heading; a part without one is headed by its first sentence."""
    parts = []
    for entry in getattr(item, 'summary', None) or ():
        text = str(getattr(entry, 'text', '') if not isinstance(entry, dict) else entry.get('text', '')).strip()
        if not text:
            continue
        found = HEADING.match(text)
        if found:
            title, body = found.group(1).strip(), text[found.end() :].strip()
        else:
            first = re.split(r'(?<=[.!?])\s', text, maxsplit=1)[0]
            title, body = first, text
        if len(title) > TITLE_CHARS:
            title = title[: TITLE_CHARS - 1].rstrip() + '…'
        parts.append({'title': title, 'text': body})
    return parts


def first_heading(text: str, whole: bool = False) -> dict | None:
    """The heading of a summary still being written, once it is all there: its bold opening, or, for a part that is
    whole and has none, its first sentence. None until then."""
    if HEADING.match(text) or (whole and text.strip()):
        return {'title': thought_parts(SimpleNamespace(summary=[SimpleNamespace(text=text)]))[0]['title'], 'text': ''}
    return None


def summary_refused(error: Exception) -> bool:
    """True when the AI service refused the request as malformed (400 or 422), which a request for a summary of the
    model's thinking may be: gateways word that refusal in many ways. The run asks once more without the summary; a
    refusal that is about something else comes back then and ends the run as before."""
    return getattr(error, 'status_code', None) in (400, 422)
