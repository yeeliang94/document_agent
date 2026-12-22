"""What each model call of a run sends: the conversation, made fit to send.

OpenAI keeps no copy of a run's steps (store=False), so every call sends the conversation again, and OpenAI accepts a
step it made only as it made it. Two things are done before each call:
- a sandbox step OpenAI has refused ("Item with id ... not found") is replaced by a note to the agent that keeps its code and
  what it printed. The agent loses only that step's pictures, and the run carries on (removing the step, or putting a
  note in its place, are both accepted: tried against the live API);
- a picture a tool returned goes in a message of its own, right after the tool results, instead of inside the result;
- every picture is made small enough to send (pictures.py).

Why the pictures move: once the agent has run sandbox code, a picture inside a tool result makes OpenAI's next call
miss the prompt cache back to the fixed instructions, so the whole conversation is read again at full price (tried
against the live API, Dec 2026: a picture in a tool result fell back every time; the same picture in a message right
after a text result kept the cache). The move is made the same way on every call, so the conversation sent stays the
same from one call to the next.
"""

from __future__ import annotations

import re

from agents.run_config import CallModelData, ModelInputData

from .pictures import fit_input

MISSING = re.compile(r"Item with id '([^']+)' not found")


def refused_item(error: Exception) -> str | None:
    """The id of the step OpenAI says it cannot find, when that is why it refused the request."""
    if getattr(error, 'status_code', None) != 404:
        return None
    found = MISSING.search(str(error))
    return found.group(1) if found else None


def is_sandbox_step(items, item_id: str) -> bool:
    """Whether the conversation holds this id as a sandbox step: the only kind a note can stand in for. Anything else
    (a tool call with its result, a reply, reasoning) has no faithful note, so a refusal of it still ends the run."""
    return isinstance(items, list) and any(_is_step(i) and i.get('id') == item_id for i in items)


def _is_step(item) -> bool:
    return isinstance(item, dict) and item.get('type') == 'code_interpreter_call'


def note_for(item: dict) -> dict:
    """A refused step as a note the agent reads: what the code was and what it printed."""
    text = (
        'One of your earlier sandbox steps could not be sent back to you, so it is shown here as a note. '
        'Any picture it showed is left out; show it again if you still need it.'
    )
    return {'role': 'user', 'content': text + script_text(item.get('code'), printed(item.get('outputs')))}


def printed(outputs) -> str:
    """What a script printed, from the outputs of its step (dicts, or the SDK's own objects)."""
    logs = ((o.get('type'), o.get('logs')) if isinstance(o, dict) else (getattr(o, 'type', ''), getattr(o, 'logs', ''))
            for o in outputs or ())  # fmt: skip
    return '\n'.join(text or '' for kind, text in logs if kind == 'logs').strip()


def script_text(code: str | None, output: str | None) -> str:
    """A script in words the agent can read: its code, then what it printed (None: it is not known)."""
    text = f'\nIts code:\n{code.strip()}' if (code or '').strip() else ''
    return text if output is None else text + f'\nWhat it printed:\n{output or "(nothing)"}'


def without_refused(items: list, refused) -> list:
    if not refused or not any(_is_step(i) and i.get('id') in refused for i in items):
        return items
    return [note_for(i) if _is_step(i) and i.get('id') in refused else i for i in items]


SHOWN_BELOW = 'Its pictures follow in the next message.'


def _pictures_in(item) -> bool:
    return (
        isinstance(item, dict)
        and item.get('type') == 'function_call_output'
        and isinstance(item.get('output'), list)
        and any(isinstance(p, dict) and p.get('type') == 'input_image' for p in item['output'])
    )


def pictures_after_results(items: list) -> list:
    """The same items, with the pictures of each run of tool results moved into one message after that run. A tool
    result keeps its words and says its pictures follow. Unchanged when no tool result holds a picture."""
    if not isinstance(items, list) or not any(map(_pictures_in, items)):
        return items
    names = {i.get('call_id'): i.get('name') for i in items if isinstance(i, dict) and i.get('type') == 'function_call'}
    out, shown = [], []
    for item in items:
        is_result = isinstance(item, dict) and item.get('type') == 'function_call_output'
        if shown and not is_result:
            out.append(_pictures_message(shown))
            shown = []
        if not _pictures_in(item):
            out.append(item)
            continue
        words = [p for p in item['output'] if not (isinstance(p, dict) and p.get('type') == 'input_image')]
        out.append({**item, 'output': [*words, {'type': 'input_text', 'text': SHOWN_BELOW}]})
        said = ' '.join(p.get('text', '') for p in words if isinstance(p, dict)).strip()
        label = f'From {names.get(item.get("call_id")) or "the tool"}' + (f' ({said[:200]})' if said else '') + ':'
        shown.append((label, [p for p in item['output'] if isinstance(p, dict) and p.get('type') == 'input_image']))
    if shown:
        out.append(_pictures_message(shown))
    return out


def _pictures_message(shown: list) -> dict:
    content = [{'type': 'input_text', 'text': 'The pictures from the tool results above.'}]
    for label, images in shown:
        content += [{'type': 'input_text', 'text': label}, *images]
    return {'role': 'user', 'content': content}


async def model_input(data: CallModelData) -> ModelInputData:
    """The run's call_model_input_filter. The job (the run's context) holds the ids OpenAI refused."""
    refused = getattr(data.context, 'refused', None)
    model = data.model_data
    items = pictures_after_results(without_refused(model.input, refused))
    if items is not model.input:
        model = ModelInputData(input=items, instructions=model.instructions)
    return await fit_input(CallModelData(model_data=model, agent=data.agent, context=data.context))
