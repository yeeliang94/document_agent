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
from pathlib import Path, PurePosixPath

from .. import books, office, zips

# What the agent may save on the person's computer: documents, tables and pictures. Everything else could run, or load
# something, when it is opened. The save itself refuses the rest (runstore.py).
DOCUMENTS = frozenset(
    '.xlsx .xlsm .docx .docm .pptx .pptm .pdf .csv .tsv .txt .md .json .xml .eml .log .zip '
    '.png .jpg .jpeg .webp .gif .bmp .tif .tiff'.split()
)
WORKBOOKS = {'.xlsx', '.xlsm'}
OFFICE = WORKBOOKS | {'.docx', '.docm', '.pptx', '.pptm'}
MACROS = re.compile(r'vbaProject\.bin$|/macrosheets/|/activeX/', re.I)
CONNECTIONS = re.compile(r'/connections\.xml$|/queryTables/', re.I)

MAX_FORMULA = 8192  # characters, as in Excel
# Text in "..." and sheet names in '...', which can hold any words. Only what kind of address a text starts as is kept:
# "#" inside the same workbook, "web" on the web. A sheet name can also start with a place on a network.
QUOTED = re.compile(r'"(?:(#)|(https?://|mailto:))?(?:[^"]|"")*"|\'(https?:|ftp:|file:|\\\\|//)?(?:[^\']|\'\')*\'', re.I)
NETWORK = "'network'"
CALLS = re.compile(r'\b(WEBSERVICE|IMAGE|RTD|CALL|REGISTER(?:\.ID)?|EXEC)\(', re.I)
LINK = re.compile(r'\bHYPERLINK\(', re.I)
# Within the workbook, or to one web address written out in full, which can carry no cell away with it.
SAFE_LINK = re.compile(r'\bHYPERLINK\(\s*(?:"#"|"web"\s*[,)])', re.I)
PROGRAM = re.compile(r"\|[\w'/\\]")  # =cmd|'/c calc'!A1: Excel uses | for nothing else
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
        return 'a call to another program'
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
    """A formula without its row numbers, so one the template holds is known again further down its column."""
    return re.sub(r'(?<=[A-Za-z$])\d+', '', formula)


def found_in(path: Path, own: frozenset = frozenset()) -> dict[str, list[str]]:
    """What acts in one file, each kind with the places it is in (none for the file as a whole). own: the shapes of
    the formulas, and the kinds of part, that its template already held."""
    suffix = path.suffix.lower()
    found: dict[str, list[str]] = {}
    if suffix in OFFICE | {'.zip'}:
        with zips.opened(path) as archive:
            names = ['/' + name for name in archive.namelist() if not name.endswith('/')]
        if suffix == '.zip':
            if any(PurePosixPath(name).suffix.lower() not in DOCUMENTS | {''} for name in names):
                found['a file that is not a document'] = []
        else:
            for pattern, what in ((MACROS, 'macros'), (CONNECTIONS, 'a connection to data outside it')):
                if any(pattern.search(name) for name in names):
                    found[what] = []
            if office.reaches_out(path):
                found['a link that loads something from a network'] = []
    if suffix in WORKBOOKS | {'.csv', '.tsv'}:
        for place, formula in _formulas(path) if suffix in WORKBOOKS else _csv_formulas(path):
            if (kind := _kind(formula)) and _shape(formula) not in own:
                found.setdefault(kind, []).append(place)
    return {kind: places for kind, places in found.items() if places or kind not in own}


def _held_by(template: Path) -> frozenset:
    parts = {kind for kind, places in found_in(template).items() if not places}
    return frozenset(parts | {_shape(formula) for _, formula in _formulas(template) if _kind(formula)})


def check(outputs: Path, templates: dict[str, Path], told: list[str] = ()) -> tuple[list[str], dict[str, str]]:
    """What acts in the outputs: one line per file and kind for the agent, and one sentence per file for the person.
    templates: the workbook each named output was filled from. told: the problems already listed, each beginning with its
    file's name, so a file that does not open is not listed twice."""
    lines, acts = [], {}
    for path in sorted(p for p in outputs.rglob('*') if p.is_file() and not p.name.endswith('.pending')):
        name, suffix = path.relative_to(outputs).as_posix(), path.suffix.lower()
        try:
            found = found_in(path)
            if found and name in templates:
                found = found_in(path, _held_by(templates[name]))
        except Exception:  # whatever a damaged file makes a library raise, it was not checked, and that is said
            if not any(line.startswith(name) for line in told):
                lines.append(f'{name} could not be checked for formulas and macros: it does not open. Write it again.')
            continue
        for kind, places in found.items():
            where = f' in {", ".join(places[:SHOWN])}' + (f' and {len(places) - SHOWN} more' if len(places) > SHOWN else '') if places else ''
            if not places:
                what = 'Save it without'
            elif suffix in WORKBOOKS:
                what = "Save the value it comes to, or keep it as text: set cell.value, then cell.data_type = 's'"
            else:
                what = "Save the value it comes to, or keep it as text by putting a ' in front of it"
            lines.append(f'{name} holds {kind}{where}. It would act when the person opens the file. {what}.')
        if found:
            acts[name] = f'Holds {", ".join(found)}. Open it only if you expect that.'
    return lines, acts
