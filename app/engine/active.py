"""Finds what could act by itself in the files the agent made: a program, a macro, or a formula that fetches from the
web, sends a cell's contents to an address or starts another program.

The agent copies text out of files from outside parties, and a supplier's name can be written as
=HYPERLINK("http://.../?x="&B2). Copied as it stands it becomes a live formula in a file the person trusts. The agent is
told, as with any other problem a save finds, and the person sees it on the file. What the template already held is the
user's own and is left alone.
"""

from __future__ import annotations

import csv
import re
from functools import lru_cache
from pathlib import Path

from .. import books, office

# What the agent may save on the person's computer: documents, tables and pictures, each of which can be checked here or
# holds nothing that acts. Not a ZIP: whatever is in it would go unchecked. The save refuses the rest (runstore.py).
DOCUMENTS = frozenset(
    '.xlsx .xlsm .docx .docm .pptx .pptm .pdf .csv .tsv .txt .md .json .xml .eml .log '
    '.png .jpg .jpeg .webp .gif .bmp .tif .tiff'.split()
)
WORKBOOKS = {'.xlsx', '.xlsm'}
OFFICE = WORKBOOKS | {'.docx', '.docm', '.pptx', '.pptm'}

MAX_FORMULA = 8192  # characters, as in Excel
# Text in "..." and sheet names in '...', which can hold any words. Only what kind of address a text starts as is kept:
# "#" inside the same workbook, "web" on the web. A sheet name can also start with a place on a network.
QUOTED = re.compile(r'"(?:(#)|(https?://|mailto:))?(?:[^"]|"")*"|\'(https?:|ftp:|file:|\\\\|//)?(?:[^\']|\'\')*\'', re.I)
NETWORK = "'network'"
CALLS = re.compile(r'\b(WEBSERVICE|IMAGE|RTD|CALL|REGISTER(?:\.ID)?|EXEC)\(', re.I)
LINK = re.compile(r'\bHYPERLINK\(', re.I)
# Within the workbook, or to one web address written out in full, which can carry no cell away with it.
SAFE_LINK = re.compile(r'\bHYPERLINK\(\s*(?:"#"|"web"\s*[,)])', re.I)
PROGRAM = re.compile(r'\|[\w"/\\]')  # =cmd|'/c calc'!A1, its quoted part already "": Excel uses | for nothing else
SHOWN = 5  # cells named per kind


def _kind(formula: str) -> str | None:
    """What a formula does beyond its own workbook, or None."""
    if len(formula) > MAX_FORMULA:
        return 'a formula longer than Excel allows'
    bare = QUOTED.sub(lambda m: '"#"' if m[1] else '"web"' if m[2] else NETWORK if m[3] else '""', formula)
    if NETWORK in bare:
        return 'a link to a workbook on a network'
    if found := CALLS.search(bare):
        return f'{found[1].upper()}, which reaches outside the file'
    if '|' in bare if formula.startswith('=') else PROGRAM.search(bare):
        return office.PROGRAM
    if len(LINK.findall(bare)) > len(SAFE_LINK.findall(bare)):
        return 'HYPERLINK to an address put together from cells, or to a file'
    return None


def _formulas(path: Path):
    """Every formula with its place. Text that only looks like one (data type "s") is text to Excel too."""
    book = books.read_only(path)
    try:
        for name, defined in book.defined_names.items():
            yield f'the name {name}', f'={defined.value or ""}'
        for sheet in book.worksheets:
            for name, defined in sheet.defined_names.items() if hasattr(sheet, 'defined_names') else ():
                yield f'the name {name}', f'={defined.value or ""}'
            sheet.reset_dimensions()  # only the rows it holds, not the size it states
            for row in sheet.iter_rows():
                for cell in row:
                    if getattr(cell, 'data_type', '') == 'f':
                        yield f'{sheet.title}!{cell.coordinate}', str(getattr(cell.value, 'text', cell.value))
    finally:
        book.close()


def _csv_formulas(path: Path):
    """Cells Excel would read as formulas: a CSV has no types, so it goes by how each begins."""
    csv.field_size_limit(max(csv.field_size_limit(), path.stat().st_size + 1))
    with path.open(encoding='utf-8-sig', errors='replace', newline='') as handle:
        for number, row in enumerate(csv.reader(handle, delimiter='\t' if path.suffix.lower() == '.tsv' else ','), 1):
            for value in row:
                text = value.lstrip()
                if text.startswith(('=', '+', '-', '@')):
                    yield f'row {number}', text


def _shape(formula: str) -> str:
    """A formula without the row numbers of its cells, so one the template holds is known again further down its column.
    What is written in quotes, an address above all, stays exactly as it is."""
    return re.sub(r'("(?:[^"]|"")*"|\'(?:[^\']|\'\')*\')|(?<=[A-Za-z$])\d+', lambda m: m[1] or '', formula)


@lru_cache(maxsize=512)
def _held(path: str, _modified: int, _size: int) -> tuple[tuple[str, str, str], ...]:
    """Everything that acts in one file as it is now: (its kind, which one, the place it is in or '')."""
    file, suffix, held = Path(path), Path(path).suffix.lower(), []
    if suffix in OFFICE:
        held += [(kind, which, '') for kind, which in sorted(office.brings_in(file, word=suffix in ('.docx', '.docm')))]
    if suffix in WORKBOOKS | {'.csv', '.tsv'}:
        for place, formula in _formulas(file) if suffix in WORKBOOKS else _csv_formulas(file):
            if kind := _kind(formula):
                held.append((kind, _shape(formula), place))
    return tuple(held)


def found_in(path: Path, template: Path | None = None) -> dict[str, list[str]]:
    """What acts in a file and was not in the template it was filled from: each kind, with the places it is in. Any
    error means the file could not be checked. Worked out once per file until it changes."""

    def held(file: Path):
        info = file.stat()
        return _held(str(file), info.st_mtime_ns, info.st_size)

    found: dict[str, list[str]] = {}
    acting = held(path)
    own = {(kind, which) for kind, which, _ in held(template)} if acting and template else set()
    for kind, which, place in acting:
        if (kind, which) not in own:
            found.setdefault(kind, []).extend([place] if place else [])
    return found


def warning(path: Path, template: Path | None = None) -> str:
    """One sentence for the person about to open a file the agent made, or ''."""
    try:
        found = found_in(path, template)
    except Exception:
        return 'Could not be checked for macros and formulas that act by themselves. Open it with care.'
    return f'Holds {", ".join(found)}. Open it only if you expect that.' if found else ''


def problems(outputs: Path, templates: dict[str, Path], told: list[str] = ()) -> list[str]:
    """What acts in the outputs, one line per file and kind for the agent. templates: the workbook each named output was
    filled from. told: the problems already listed, each beginning with its file's name, so a file that does not open
    is not listed twice."""
    lines = []
    for path in sorted(p for p in outputs.rglob('*') if p.is_file() and not p.name.endswith('.pending')):
        name = path.relative_to(outputs).as_posix()
        try:
            found = found_in(path, templates.get(name))
        except Exception:  # whatever a damaged file makes a library raise, it was not checked, and that is said
            if not any(line.startswith(name) for line in told):
                lines.append(f'{name} could not be checked for formulas and macros: it does not open. Write it again.')
            continue
        for kind, places in found.items():
            where = f' in {", ".join(places[:SHOWN])}' + (f' and {len(places) - SHOWN} more' if len(places) > SHOWN else '') if places else ''
            if not places:
                what = 'Save it without'
            elif path.suffix.lower() in WORKBOOKS:
                what = "Save the value it comes to, or keep it as text: set cell.value, then cell.data_type = 's'"
            else:
                what = "Save the value it comes to, or keep it as text by putting a ' in front of it"
            lines.append(f'{name} holds {kind}{where}. It would act when the person opens the file. {what}.')
    return lines
