"""Workbooks read without holding their file open.

openpyxl's read-only mode reads rows lazily from the open file, and closing the workbook does not let go of the file
while any row reader is only partly read. On Windows a file held open cannot be moved, so a reader left half-read
(a preview that stops at its row limit, a calculator kept for later) locks the run's outputs folder until the
process ends. Reading the file into memory first lets go of it at once, whatever happens to the readers.

Every workbook the app opens goes through here, because each may come from outside: one that unpacks to far more than
any real workbook is refused before openpyxl loads it (zips.check_office).
"""

from __future__ import annotations

import functools
import io
from pathlib import Path

from openpyxl import load_workbook

from . import zips


@functools.lru_cache(maxsize=256)
def _checked(path: str, modified: int, size: int) -> None:
    zips.check_office(Path(path), Path(path).name)


def check(path: str | Path) -> None:
    """Raise ValueError when the workbook is not safe to load. A file that passed is not unpacked again until it changes."""
    info = Path(path).stat()
    _checked(str(path), info.st_mtime_ns, info.st_size)


def load(path: str | Path, **options):
    """load_workbook(path, ...) for a file from outside."""
    check(path)
    return load_workbook(path, **options)


def read_only(path: str | Path, **options):
    """load_workbook(path, read_only=True, ...) from a copy in memory: the file is closed before this returns."""
    check(path)
    return load_workbook(io.BytesIO(Path(path).read_bytes()), read_only=True, **options)
