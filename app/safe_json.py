"""Reading JSON the agent wrote. A page or a run must survive whatever is in it: numbers JSON does not have (NaN,
1e999), which read as missing; half of a two-part character, which reads as "?"; and nesting thousands deep or a file
far larger than any record of the work, which are refused with a ValueError."""

from __future__ import annotations

import json
import math
from pathlib import Path

MAX_BYTES = 50 * 1024**2


def _finite(text: str) -> float | None:
    number = float(text)
    return number if math.isfinite(number) else None


def loads(text: str):
    """The value, safe to store and to send to the page; ValueError for anything that is not plain JSON."""
    try:
        value = json.loads(text, parse_constant=_finite, parse_float=_finite)
        if '\\ud' in text.lower():  # an escaped half character cannot be written as UTF-8: it becomes "?"
            whole = json.dumps(value, ensure_ascii=False)
            try:
                whole.encode()
            except UnicodeEncodeError:
                value = json.loads(whole.encode('utf-8', 'replace'))
        return value
    except RecursionError:
        raise ValueError('it is nested too deeply') from None


def load(path: Path):
    if path.stat().st_size > MAX_BYTES:
        raise ValueError(f'it is over {MAX_BYTES // 1024**2} MB')
    return loads(path.read_text(encoding='utf-8-sig'))
