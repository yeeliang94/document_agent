"""Cells and files named in what the agent writes, found so the screen can turn them into links to that spot.

The agent is asked to name cells as Sheet!B4 (or 'Sheet name'!B4, or a block such as Sheet!B4:D9) and files by their
name. Nothing it writes is trusted: a name becomes a link only when that sheet is in exactly one of the run's
workbooks and the cell is inside the sheet, or when the file is one of the run's own. Anything else stays plain text.
"""

from __future__ import annotations

import functools
import re
from pathlib import Path, PurePosixPath

from openpyxl.utils.cell import column_index_from_string, coordinate_from_string

from . import books, preview

CELL = re.compile(
    r"(?:'(?P<quoted>[^'\n]{1,100})'|(?P<plain>[A-Za-z0-9_][A-Za-z0-9_.\-]{0,99}))!"
    r'(?P<cell>\$?[A-Z]{1,3}\$?[1-9]\d{0,6}(?::\$?[A-Z]{1,3}\$?[1-9]\d{0,6})?)\b'
)
WORKBOOKS = ('.xlsx', '.xlsm')
MAX_TEXT = 20_000  # characters looked at in one text
MAX_BLOCK = 1000  # cells a link rings, as for a comment on a block; a larger block opens at its first cell


@functools.lru_cache(maxsize=32)
def _sheets(path: str, modified: int, size: int) -> dict[str, tuple[int, int]]:
    """Each sheet of a workbook with its used size (rows, columns). Kept while the file is unchanged."""
    book = books.read_only(path)
    try:
        return {ws.title: (ws.max_row or 0, ws.max_column or 0) for ws in book.worksheets}
    finally:
        book.close()


def _sheets_of(root: Path, relative: str) -> dict[str, tuple[int, int]]:
    try:
        path = preview.job_file(root, relative)
        info = path.stat()
        return _sheets(str(path), info.st_mtime_ns, info.st_size)
    except Exception:
        return {}


def inside(cell: str, size: tuple[int, int]) -> bool:
    rows, columns = size
    for part in cell.replace('$', '').split(':'):
        try:
            letters, row = coordinate_from_string(part)
            column = column_index_from_string(letters)
        except ValueError:  # openpyxl's address errors are ValueErrors: no such cell, so no link
            return False
        if not 1 <= row <= max(rows, 1) or column > max(columns, 1):
            return False
    return True


def opens_at(cell: str) -> str:
    """The block a link rings, or its first cell when it is too large to ring: a whole sheet is billions of cells."""
    first, _, last = cell.partition(':')
    if not last:
        return cell
    (c1, r1), (c2, r2) = (coordinate_from_string(part) for part in (first, last))
    size = (abs(r2 - r1) + 1) * (abs(column_index_from_string(c2) - column_index_from_string(c1)) + 1)
    return cell if size <= MAX_BLOCK else first


class Matcher:
    """Reusable link matcher for one run's files. Compiles file-name patterns once across many texts."""

    def __init__(self, root: Path, paths: list[str]):
        self.books = {p: _sheets_of(root, p) for p in paths if p.startswith('outputs/') and p.lower().endswith(WORKBOOKS)}
        names: dict[str, list[str]] = {}
        for path in paths:
            inner = path.split('/', 1)[1] if '/' in path else path
            for name in {inner, PurePosixPath(inner).name}:
                names.setdefault(name, []).append(path)
        self.unique = {name: hits[0] for name, hits in names.items() if len(hits) == 1 and len(name) >= 3}
        # Longest first in the alternation so a full relative path always wins over its bare filename.
        ordered = sorted(self.unique, key=len, reverse=True)
        self.file_pattern = (
            re.compile(r'(?<![\w/.-])(?:' + '|'.join(re.escape(n) for n in ordered) + r')(?![\w/-]|\.\w)')
            if ordered
            else None
        )

    def find(self, text: str) -> list[dict]:
        """The links in one text, in order: {"start", "end", "path"} for a file, plus "sheet" and "cell" for a cell."""
        text = (text or '')[:MAX_TEXT]
        found: list[dict] = []
        for match in CELL.finditer(text):
            sheet, cell = match['quoted'] or match['plain'], match['cell']
            holders = [p for p, sheets in self.books.items() if sheet in sheets]
            if len(holders) == 1 and inside(cell, self.books[holders[0]][sheet]):
                found.append({'start': match.start(), 'end': match.end(), 'path': holders[0], 'sheet': sheet,
                              'cell': opens_at(cell.replace('$', ''))})  # fmt: skip
        if self.file_pattern is not None:
            taken = [(f['start'], f['end']) for f in found]
            for match in self.file_pattern.finditer(text):
                start, end = match.start(), match.end()
                if any(start < te and ts < end for ts, te in taken):
                    continue
                taken.append((start, end))
                found.append({'start': start, 'end': end, 'path': self.unique[match.group(0)]})
        return sorted(found, key=lambda f: f['start'])


def find(root: Path, paths: list[str], text: str) -> list[dict]:
    """The links in one text, in order: {"start", "end", "path"} for a file, plus "sheet" and "cell" for a cell.
    paths are the run's files as the app lists them ("inputs/...", "outputs/...")."""
    return Matcher(root, paths).find(text)


def find_many(root: Path, paths: list[str], texts: list[str]) -> list[list[dict]]:
    """Find links across a batch of texts, compiling file patterns once."""
    matcher = Matcher(root, paths)
    return [matcher.find(text) for text in texts]
