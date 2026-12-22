"""Faults around the agent: which one it is, and what the agent is told.

The agent loop (agent.py, _drive) asks here, then acts. Every fault gets one of four answers:
- ask again: a reply the AI service dropped, cut short or failed part way;
- ask for the report again: a final report that does not follow its form, once;
- a new sandbox: the one in use expired or is gone, once per run;
- stop: a request the service refuses outright, or a fault that comes back. Saved work stands.

A retried conversation holds only finished replies. Scripts in the lost reply still ran, so the agent is shown them:
without that it may run one again, and a script that adds rows would add them twice.
"""

from __future__ import annotations

import re

from agents import ModelBehaviorError
from openai import APIError

from .model_input import script_text

REFUSED = (400, 401, 403, 404)  # a request the service refuses outright; trying again changes nothing
# The same, said part way through a reply, where there is no status: the reason the service gives for the failure.
REFUSED_REASONS = re.compile(r"\bcode='?(?:invalid_|unsupported_|empty_image|image_|context_length|insufficient_quota)")
# "Container is expired", "Container with id 'cntr_1' not found"; not "Container file ... not found", which is one file.
SANDBOX_GONE = re.compile(r"\bcontainer\b(?! file)[^\n]{0,160}?\b(?:expired|not found|deleted|does not exist)", re.I)
# How the SDK words a final answer that does not follow its form. Its message holds the whole answer.
BAD_REPORT = ('Invalid JSON when parsing', 'Expected a dict', 'Could not find key')

ASK_REPORT_AGAIN = (
    'Your final report could not be read, because it did not follow the form asked for. Your files are as you left '
    'them. Give the whole report again, following the form.'
)
CUT_OFF = (
    'The AI service did not finish sending your last reply, so that reply is not in the conversation. These '
    'scripts from it had already started in your sandbox, and what they changed is still there. Look at the files '
    'before you run any of them again: a script that adds rows would add them twice.'
)
NOT_TAKEN = (
    'Your last script was cut off, so the files in /mnt/data/outputs may be half written and were not taken. Check '
    'them, put right what is not whole, then save.'
)
NOT_RESTORED = (
    'Nothing was saved: /mnt/data/outputs is empty, while the user still has the outputs saved earlier. Put those '
    'back first (you were told where they are in this sandbox), do again anything you changed after that save, then '
    'save.'
)


def bad_report(error: Exception) -> bool:
    return isinstance(error, ModelBehaviorError) and str(error).startswith(BAD_REPORT)


def sandbox_gone(error: Exception) -> bool:
    if bad_report(error) or not isinstance(error, APIError | ModelBehaviorError):
        return False
    return getattr(error, 'status_code', None) in (None, 400, 404, 410) and bool(SANDBOX_GONE.search(str(error)))


def refused(error: Exception) -> bool:
    return getattr(error, 'status_code', None) in REFUSED or bool(
        isinstance(error, ModelBehaviorError) and REFUSED_REASONS.search(str(error))
    )


def said(error: Exception) -> str:
    """The fault for the run record. A badly formed report is not quoted: it holds the documents' contents."""
    if bad_report(error):
        return 'The final report did not follow its form.'
    return f'{type(error).__name__}: {error}'[:300]


def lost_scripts(live: dict, conversation) -> str:
    """The scripts of a dropped reply, as the agent is told of them; '' when none had started. live: every script of
    the stream (agent.py, _log_stream). Those of finished replies are in the conversation already."""
    known = {i.get('id') for i in conversation if isinstance(i, dict)} if isinstance(conversation, list) else set()
    told = []
    for item, script in live.items():
        if item in known or not script.get('code') or not (script.get('running') or script.get('shown')):
            continue
        state = 'This one finished.' if script.get('shown') else 'This one was still running, so it may be half done.'
        told.append(f'{state}{script_text(script["code"], script.get("printed", "") if script.get("shown") else None)}')
    return '\n\n'.join([CUT_OFF, *told]) if told else ''


def sandbox_steps(conversation) -> set[str]:
    """The ids of the scripts in a conversation. They name the sandbox they ran in, so once it is gone they are sent
    as notes (model_input.py)."""
    items = conversation if isinstance(conversation, list) else ()
    return {i['id'] for i in items if isinstance(i, dict) and i.get('type') == 'code_interpreter_call' and i.get('id')}


def new_sandbox(packet: str, kit: str, kit_dir: str, added: list[tuple[str, str]], saved: str | None, zipped: bool) -> str:
    """What the agent is told once its sandbox was replaced. added: files the user sent during the run, as (packet
    path, where it is now). saved: where the last saved outputs are, None when nothing was saved yet."""
    lines = [
        'The sandbox you were working in is gone and has been replaced by a new, empty one. This conversation is kept, '
        'but the files you made under /mnt/data are not, and paths named earlier may no longer hold. In the new sandbox:',
        f'- the packet: {packet}',
        f"- the job's own files, as one zip: {kit}. Extract it into {kit_dir}.",
        *(f'- a file the user added (packet path {path}): {there}' for path, there in added),
    ]
    if saved and zipped:
        lines.append(f'- your last saved outputs, a zip: {saved}. Extract it into /mnt/data/outputs/ before anything else.')
    elif saved:
        lines.append(f'- your last saved outputs, under {saved} with "/" in their names replaced by "__". Copy them '
                     'back into /mnt/data/outputs/ before anything else.')  # fmt: skip
    lines.append(
        'Extract again what you still need, do again what you changed after that save, and carry on.'
        if saved
        else 'Nothing had been saved yet, so write your outputs again, and save as soon as you have something whole.'
    )
    return '\n'.join(lines)
