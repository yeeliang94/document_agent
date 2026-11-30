"""Workbooks read without holding their file open.

openpyxl's read-only mode reads rows lazily from the open file, and closing the workbook does not let go of the file
while any row reader is only partly read. On Windows a file held open cannot be moved, so a reader left half-read
(a preview that stops at its row limit, a calculator kept for later) locks the run's outputs folder until the
process ends. Reading the file into memory first lets go of it at once, whatever happens to the readers.
"""

from __future__ import annotations

import io
from pathlib import Path

from openpyxl import load_workbook


def read_only(path: str | Path, **options):
    """load_workbook(path, read_only=True, ...) from a copy in memory: the file is closed before this returns."""
    return load_workbook(io.BytesIO(Path(path).read_bytes()), read_only=True, **options)
