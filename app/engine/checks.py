"""Checks that run on this machine against what the agent saved.

They know only the job (zip, templates, formats, rules), never an answer key, and they apply to any job:
- a template deliverable keeps the template's sheets, their visibility, its formulas and its data-validation rules
  (dropdowns, number-only cells) and follows those rules; duplicate rows are listed to remove or explain. Template content may move down
  when the agent inserts rows; content that moved or is no longer there as it was is listed as a template change,
  which the agent explains rather than fixes
- a format deliverable has the specified sheets, headers, types and allowed values (rules.py)
- the job's rules hold (for example, a journal balances)
- document_map.json gives every file in the zip a decision (used, reference, not_relevant, unclear) and a reason
- with row-level proof on, provenance.json names the source files of every row the agent wrote, and those files are
  marked used or reference in the map. A source may also say the page and the figures read there; a figure cited on a
  PDF page whose text does not show it is listed for the agent to look at again, never refused

They are the feedback the agent gets when it saves, and the gate for a complete run.
"""

from __future__ import annotations

import hashlib
import re
import zipfile
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import range_boundaries
from openpyxl.worksheet.cell_range import CellRange

from .. import books, safe_json, zips
from . import active
from .jobspec import Deliverable, JobSpec
from .looks import warnings as look_warnings
from .rules import _key, blank, check_format, check_rules, filled_rows, table
from .totals import listed, template_faults, work_out

JUNK_NAMES = {'.DS_Store', 'Thumbs.db', 'desktop.ini'}
MAX_UNCOMPRESSED = 2 * 1024**3
WORKBOOKS = {'.xlsx', '.xlsm'}
DOCUMENT_MAP = 'document_map.json'
PROVENANCE = 'provenance.json'
# The agent's records of its work and the app's own summary: never the output the user asked for.
RECORD_FILES = frozenset({DOCUMENT_MAP, PROVENANCE, 'notes.md', 'processing_summary.txt'})
DECISIONS = ('used', 'reference', 'not_relevant', 'unclear')
MAX_ISSUES = 40
MAX_GAPS = 10  # gap lines per sheet
WIDE_RULE = 100  # columns


def top_folder(zip_path: Path) -> str | None:
    """The zip's single top folder, when every file sits inside one."""
    with zipfile.ZipFile(zip_path) as archive:
        names = [PurePosixPath(m.filename) for m in _members(archive)]
    tops = {n.parts[0] for n in names}
    return tops.pop() if len(tops) == 1 and all(len(n.parts) > 1 for n in names) else None


def _members(archive: zipfile.ZipFile):
    return [m for m in archive.infolist() if not m.is_dir() and not m.filename.startswith('__MACOSX/')]


def inventory(zip_path: Path) -> list[dict]:
    """Every file in the zip. "path" is relative to the zip's single top folder when there is one; "member" is
    the name inside the zip."""
    top = top_folder(zip_path)
    with zipfile.ZipFile(zip_path) as archive:
        members = _members(archive)
        if sum(m.file_size for m in members) > MAX_UNCOMPRESSED:
            raise ValueError('The zip expands to more than 2 GB; split the packet.')
        files = []
        for member in members:
            name = PurePosixPath(member.filename)
            relative = PurePosixPath(*name.parts[1:]) if top else name
            digest = hashlib.sha256()
            with archive.open(member) as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b''):
                    digest.update(chunk)
            files.append(
                {
                    'path': relative.as_posix(),
                    'member': member.filename,
                    'bytes': member.file_size,
                    'sha256': digest.hexdigest(),
                    'type': relative.suffix.lower().lstrip('.') or 'none',
                    'junk': relative.name in JUNK_NAMES,
                }
            )
    return sorted(files, key=lambda f: f['path'])


def _clean(path) -> str:
    return str(path or '').strip().replace('\\', '/').removeprefix('./')


def _list_values(formula: str, workbook) -> list | None:
    formula = (formula or '').lstrip('=')
    if formula.startswith('"') and formula.endswith('"'):
        return [v.strip() for v in formula[1:-1].split(',')]
    if '!' in formula:
        sheet, ref = formula.rsplit('!', 1)
        sheet = sheet.strip("'")
        if sheet in workbook.sheetnames:
            min_col, min_row, max_col, max_row = range_boundaries(ref.replace('$', ''))
            return [  # only cells that hold something, so a list that names a whole column stays cheap
                value
                for number, cells in sorted(filled_rows(workbook[sheet]).items())
                if (min_row or 1) <= number <= (max_row or number)  # "A:A" has no row limits
                for column, value in sorted(cells.items())
                if (min_col or 1) <= column <= (max_col or column)
            ]
    return None


MAX_ROW = 1_048_576  # Excel's last row
FORMULA = '='  # index key for "a formula sits in this column"
MAX_CHANGES = 20  # per sheet
TABLE_HEADING = 3  # filled cells in a row shared with a template sheet that make an added sheet a copy of its table


def _formula(value) -> bool:
    return isinstance(value, str) and value.startswith('=')


@dataclass
class Alignment:
    """Where the template's rows ended up in the output. The agent may insert rows, so template content can move
    down; it counts as kept when every row it held is still there, in the same order, with the same values (a formula
    may change, for example to cover inserted rows)."""

    rows: dict[int, int]  # template row -> output row, for template rows that hold something
    written: set[int]  # output rows the agent wrote into: new rows, or template rows where it filled a blank cell
    missing: list[int]  # template rows that are no longer in the output as they were
    before: dict  # filled_rows of the template sheet
    after: dict  # filled_rows of the output sheet
    cleared: set[int] = field(default_factory=set)  # output rows that are a template row with values taken out only

    def __post_init__(self):
        self._anchors = sorted(self.rows.items())
        self._tops = [t for t, _ in self._anchors]
        self._source = {o: t for t, o in self.rows.items()}
        self._filled = sorted(self.before)

    def start(self, row: int) -> int:
        """The output row where template row `row` sits now: it moves with the nearest kept template row above it."""
        i = bisect_right(self._tops, row) - 1
        return row + (self._anchors[i][1] - self._anchors[i][0] if i >= 0 else 0)

    def end(self, row: int) -> int:
        """Like start, but measured from the next filled template row at or below `row` when that row was kept, so
        rows inserted above it (even across blank spacer rows) count as before it."""
        below = next((t for t in self._filled[bisect_left(self._filled, row) :]), None)
        if below in self.rows:
            return self.rows[below] - (below - row)
        return self.start(row)

    def window(self, row: int) -> tuple[int, int]:
        """The output rows where template row `row` could be now: between the kept template rows around it."""
        i = bisect_left(self._tops, row)
        low = self._anchors[i - 1][1] + 1 if i > 0 else 1
        high = self._anchors[i][1] - 1 if i < len(self._anchors) else MAX_ROW
        return low, high

    def span(self, top: int, bottom: int) -> tuple[int, int]:
        """Template rows top..bottom in the output, including any rows inserted among them or below them before the
        next kept template row. When the agent removed all of them, bottom is top - 1: an empty span."""
        first = min(self.start(top), MAX_ROW)
        return first, max(min(self.end(bottom + 1) - 1, MAX_ROW), first - 1)

    def template_cells(self, row: int) -> dict:
        """What the template held on the row that is now this output row; empty for a row the agent inserted."""
        source = self._source.get(row)
        return self.before.get(source, {}) if source else {}

    def template_value(self, row: int, column: int):
        """What the template held in the cell that is now at this output row and column."""
        source = self._source.get(row)
        return self.before.get(source, {}).get(column) if source else None


def _matches(template_cells: dict, output_cells: dict) -> bool:
    return all(
        _formula(output_cells.get(column)) if _formula(value) else output_cells.get(column) == value
        for column, value in template_cells.items()
    )


def align(template_sheet, output_sheet) -> Alignment:
    """Find each template row in the output, in order. Rows the agent inserted are allowed anywhere."""
    before, after = filled_rows(template_sheet), filled_rows(output_sheet)
    by_cell = defaultdict(list)
    for number in sorted(after):
        for column, value in after[number].items():
            by_cell[(column, FORMULA if _formula(value) else value)].append(number)
    rows, pointer, failed = {}, 0, {}
    for number in sorted(before):
        cells = before[number]
        signature = tuple(sorted((c, FORMULA if _formula(v) else v) for c, v in cells.items()))
        if failed.get(signature, MAX_ROW + 1) <= pointer:
            continue  # an identical row already found no match from an earlier point, so this one cannot either
        # Look the row up by its rarest cell: a plain value, or a formula in that column.
        candidates = min((by_cell.get(k, []) for k in signature), key=len)
        for found in candidates[bisect_right(candidates, pointer) :]:
            if _matches(cells, after[found]):
                rows[number] = pointer = found
                break
        else:
            failed[signature] = pointer
    kept = set(rows.values())
    written = {n for n in after if n not in kept}
    written |= {o for t, o in rows.items() if any(c not in before[t] for c in after[o])}
    missing = [n for n in sorted(before) if n not in rows]
    alignment = Alignment(rows, written, missing, before, after)
    alignment.cleared = _cleared(alignment)
    return alignment


def _sourced(alignment: Alignment) -> set[int]:
    """The written rows that need sources: all but rows of formulas only (a total, a balance carried down), which are
    worked out from other rows rather than taken from a document, and template rows that only had values taken out,
    which hold nothing the agent put in."""
    rows = alignment.written - alignment.cleared
    return {o for o in rows if not _formulas_only(alignment.after[o].values())}


def _formulas_only(values) -> bool:
    values = [v for v in values if v is not None]
    return bool(values) and all(_formula(v) for v in values)


def _label(value) -> bool:
    """Whether a cell is structure rather than a figure: a formula, or text that is not a number or a date."""
    if _formula(value):
        return True
    return isinstance(value, str) and not re.fullmatch(r'[\s\d.,()/:+-]*', value)


def _cleared(alignment: Alignment) -> set[int]:
    """Output rows that are a template row with some of its values taken out, nothing put in, and only labels left,
    such as a copied "Prepared by:" row whose old name and date were cleared. Clearing writes nothing, so these rows
    need no sources; that the template row is no longer as it was is still listed as a template change. They stay rows
    the agent wrote for everything else: a data row whose figure was cleared is an incomplete record, which the job's
    rules and the template's own cell rules still read."""
    found, pointer = set(), 0
    candidates = sorted(o for o in alignment.written if all(_label(v) for v in alignment.after[o].values()))
    for t in alignment.missing:
        low, high = alignment.window(t)
        cells = alignment.before[t]
        for o in candidates[bisect_left(candidates, max(low, pointer + 1)) :]:
            if o > high:
                break
            now = alignment.after[o]
            if len(now) < len(cells) and _matches(now, cells):
                found.add(o)
                pointer = o
                break
    return found


def _shown(cells: dict) -> str:
    values = [repr(v)[:40] for _, v in sorted(cells.items())]
    return ', '.join(values[:4]) + (', ...' if len(values) > 4 else '')


def _template_changes(sheet, alignment: Alignment) -> list[str]:
    """Template content that moved or is no longer there as it was. Allowed when deliberate; the agent says why."""
    changes = [
        f'Sheet "{sheet.title}": template row {n} ({_shown(alignment.before[n])}) is no longer in the output as it was.'
        for n in alignment.missing
    ]
    run = []  # kept template rows that moved by the same number of rows
    for t, o in [*sorted(alignment.rows.items()), (None, None)]:
        if run and (t is None or o - t != run[0][1] - run[0][0]):
            shift = run[0][1] - run[0][0]
            if shift:
                (first, now_first), (last, now_last) = run[0], run[-1]
                rows = f'rows {first}-{last}' if last != first else f'row {first}'
                now = f'{now_first}-{now_last}' if last != first else str(now_first)
                way = f'{abs(shift)} row{"s" if abs(shift) > 1 else ""} {"down" if shift > 0 else "up"}'
                changes.append(f'Sheet "{sheet.title}": template {rows} moved {way} (now {now}).')
            run = []
        if t is not None:
            run.append((t, o))
    if len(changes) > MAX_CHANGES:
        changes = changes[:MAX_CHANGES] + [f'Sheet "{sheet.title}": ... and {len(changes) - MAX_CHANGES} more.']
    return changes


def _validation_issues(template, sheet, alignment: Alignment) -> list[str]:
    """The template's dropdowns and number rules, checked on the output cells they now cover: their own cells, moved
    with the template, plus any rows inserted among them."""
    issues = []
    filled, before = alignment.after, alignment.before
    width = max([c for cells in (*filled.values(), *before.values()) for c in cells], default=0)
    numbers = sorted(filled)
    for rule in sheet.data_validations.dataValidation:
        allowed = _list_values(rule.formula1, template) if rule.type == 'list' else None
        allowed_keys = {_key(a) for a in allowed or []}
        for cell_range in rule.sqref.ranges:
            min_col, min_row, max_col, max_row = cell_range.bounds
            top, bottom = alignment.span(min_row, max_row)
            # A rule that spans a whole row is checked only as far as the sheets hold values.
            last = max_col if max_col - min_col < WIDE_RULE else min(max_col, max(width, min_col))
            for number in numbers[bisect_left(numbers, top) : bisect_right(numbers, bottom)]:
                for column in range(min_col, last + 1):
                    value = filled[number].get(column)
                    where = f'{sheet.title}!{get_column_letter(column)}{number}'
                    if value is None:
                        if not rule.allow_blank and number in alignment.written:
                            issues.append(f'{where} is blank; the template requires a value.')
                    elif _formula(value):
                        # A formula's result is not known here. One the template put there stands; a new one
                        # could hide any value, so the agent is asked for the value itself.
                        if not _formula(alignment.template_value(number, column)):
                            issues.append(
                                f"{where} = {value!r} is a formula, so the template's rule for this cell cannot "
                                'be checked. Write the value itself.'
                            )
                    elif allowed is not None and _key(value) not in allowed_keys:
                        issues.append(f'{where} = {value!r} is not in its dropdown {allowed}.')
                    elif rule.type in ('decimal', 'whole'):
                        problem = _number_problem(rule, value)
                        if problem:
                            issues.append(f'{where} = {value!r} {problem}.')
    return issues


def _rule_key(rule) -> tuple:
    return rule.type, rule.operator, rule.formula1, rule.formula2, bool(rule.allow_blank)


def _covered(cell_range, others) -> bool:
    """Every cell of the range lies in one of the others, however they are split up."""
    left, top, right, bottom = cell_range.bounds
    columns = {left, *(v for o in others for v in (o.min_col, o.max_col + 1) if left < v <= right)}
    rows = {top, *(v for o in others for v in (o.min_row, o.max_row + 1) if top < v <= bottom)}
    return all(
        any(o.min_col <= column <= o.max_col and o.min_row <= row <= o.max_row for o in others)
        for column in columns
        for row in rows
    )


def _lost_rules(sheet, target, alignment: Alignment) -> list[str]:
    """Template entry rules (dropdowns, number-only cells) that no longer cover their cells in the output: where the
    template had them, moved down with inserted rows and stretched over rows inserted among them. One line per
    sheet, so a workbook rebuilt without its rules does not crowd out every other problem."""
    kept = defaultdict(list)
    for rule in target.data_validations.dataValidation:
        kept[_rule_key(rule)] += rule.sqref.ranges
    lost = []
    for rule in sheet.data_validations.dataValidation:
        for cell_range in rule.sqref.ranges:
            top, bottom = alignment.span(cell_range.min_row, cell_range.max_row)
            if bottom < top:
                continue  # the agent removed every row the rule covered, such as an unused example row
            wanted = CellRange(min_col=cell_range.min_col, min_row=top, max_col=cell_range.max_col, max_row=bottom)
            if not _covered(wanted, kept[_rule_key(rule)]):
                lost.append(f'{wanted.coord} ({"dropdown" if rule.type == "list" else f"{rule.type} rule"})')
    if not lost:
        return []
    return [
        f'Sheet "{sheet.title}": {len(lost)} of the template\'s entry rules do not cover their cells, e.g. '
        f"{', '.join(lost[:3])}. Keep the template's dropdowns and number rules, and stretch them over any rows you "
        "insert among them (openpyxl's insert_rows does not move or stretch them)."
    ]


def _bound(formula):
    """A validation limit as a number, or None when it is a cell reference or formula the check cannot evaluate."""
    try:
        return float(str(formula).lstrip('='))
    except (TypeError, ValueError):
        return None


NUMBER_RULES = {
    'between': (lambda v, a, b: a <= v <= b, 'must be between {a} and {b}'),
    'notBetween': (lambda v, a, b: not a <= v <= b, 'must not be between {a} and {b}'),
    'equal': (lambda v, a, b: v == a, 'must equal {a}'),
    'notEqual': (lambda v, a, b: v != a, 'must not equal {a}'),
    'greaterThan': (lambda v, a, b: v > a, 'must be greater than {a}'),
    'lessThan': (lambda v, a, b: v < a, 'must be less than {a}'),
    'greaterThanOrEqual': (lambda v, a, b: v >= a, 'must be {a} or more'),
    'lessThanOrEqual': (lambda v, a, b: v <= a, 'must be {a} or less'),
}


def _number_problem(rule, value) -> str | None:
    """What is wrong with a value under a template's number rule, as Excel would judge it, or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 'must be a number'
    if rule.type == 'whole' and not float(value).is_integer():
        return 'must be a whole number'
    test, words = NUMBER_RULES.get(rule.operator or 'between', (None, None))
    low, high = _bound(rule.formula1), _bound(rule.formula2)
    if test is None or low is None or ('between' in (rule.operator or 'between').lower() and high is None):
        return None  # a limit given by a cell or formula is not evaluated here
    if not test(value, low, high):
        show = lambda n: f'{n:g}'  # noqa: E731
        return words.format(a=show(low), b=show(high) if high is not None else '')
    return None


def _duplicate_rows(title: str, alignment: Alignment) -> list[str]:
    issues, seen = [], {}
    for number in sorted(alignment.written):
        key = tuple(sorted(alignment.after[number].items()))
        if key in seen:
            issues.append(
                f'{title} row {number} duplicates row {seen[key]}. Remove one, or if both are real records, keep both '
                'and say why in notes.md.'
            )
        seen.setdefault(key, number)
    return issues


_CELL_ROW = re.compile(r'(\$?[A-Z]{1,3}\$?)\d+')


def _shape(formula: str) -> str:
    """A formula with its row numbers taken out: =SUM(B5:B7) and =SUM(B5:B9) have the same shape."""
    return _CELL_ROW.sub(r'\1', formula.upper())


def _lost_formulas(title: str, alignment: Alignment) -> list[str]:
    """Template formulas that are gone: on a kept row, or on a row that changed. A changed row may have moved
    anywhere between the kept rows around it, so its formula counts as kept when a formula of the same shape sits
    in that column there."""
    issues = []
    shapes = defaultdict(list)  # (column, shape) -> output rows, in order
    for number in sorted(alignment.after):
        for column, value in alignment.after[number].items():
            if _formula(value):
                shapes[(column, _shape(value))].append(number)
    places = [(t, o, None) for t, o in sorted(alignment.rows.items())]
    places += [(t, alignment.start(t), alignment.window(t)) for t in alignment.missing]
    for t, o, window in places:
        for column, value in alignment.before[t].items():
            if not _formula(value):
                continue
            now = alignment.after.get(o, {}).get(column)
            if window is None and _formula(now):
                continue  # a kept row: its formula may change, for example to cover inserted rows
            found = shapes.get((column, _shape(value)), [])
            if window and bisect_left(found, window[0]) < bisect_right(found, window[1]):
                continue
            issues.append(
                f'{title}!{get_column_letter(column)}{o} held the template formula {value!r} and is now {now!r}. '
                "Keep the template's formulas; adjust their ranges if you insert rows."
            )
    return issues


def _spans(columns) -> str:
    """Column numbers as letters in runs: {1, 2, 3, 10} reads "A-C, J"."""
    runs = []
    for c in sorted(columns):
        if runs and c == runs[-1][1] + 1:
            runs[-1][1] = c
        else:
            runs.append([c, c])
    return ', '.join(
        get_column_letter(a) if a == b else f'{get_column_letter(a)}-{get_column_letter(b)}' for a, b in runs
    )


def _gaps(title: str, alignment: Alignment) -> list[str]:
    """Rows left empty among the agent's records, as facts the agent fills or explains, not faults.

    A record is a row where the agent filled at least two cells: a new row, or a template row it filled in. A single
    filled cell (a "Company:" field, a sign-off line) is not a record. The table's columns are the ones most records
    fill, so a remark the agent adds beside one record does not count. A gap is a row with nothing in those columns
    that sits between a record and the row above it that anchors it: the previous record, or the nearest row with
    two or more values in those columns (a heading, a total, the next table's headings). Spacers between tables and
    unused rows above a total are therefore not gaps; a row skipped because of a note beside the table is."""
    after = alignment.after
    new = {o: after[o].keys() - alignment.template_cells(o).keys() for o in alignment.written}
    records = sorted(o for o, cells in new.items() if len(cells) >= 2)
    if not records:
        return []
    counts = defaultdict(int)
    for o in records:
        for c in new[o]:
            counts[c] += 1
    columns = {c for c, n in counts.items() if n * 2 >= len(records)}
    taken = set(records)
    anchors = sorted(r for r in after if r not in taken and len(columns & after[r].keys()) >= 2)
    lines, previous = [], None
    for record in records:
        i = bisect_left(anchors, record)
        above = [a for a in (previous, anchors[i - 1] if i else None) if a is not None]
        anchor = max(above) if above else None
        previous = record
        if anchor is None:
            continue
        empty = [r for r in range(anchor + 1, record) if not columns & after.get(r, {}).keys()]
        if not empty:
            continue
        held = {r: ', '.join(f'{get_column_letter(c)}: "{str(v)[:40]}"' for c, v in sorted(after.get(r, {}).items()))
                for r in empty}  # fmt: skip
        for group in _runs(empty, held):
            one = len(group) == 1
            rows = f'Row {group[0]} sits' if one else f'Rows {group[0]}-{group[-1]} sit'
            beside = held[group[0]]
            what = (f'it holds only {beside}' if one else f'each holds only {beside}') if beside else 'otherwise blank'
            lines.append(
                f'Sheet "{title}": {rows} between row {anchor} and your record at row {record}, with nothing in the '
                f'columns your records fill ({_spans(columns)}); {what}.'
            )
    more = len(lines) - MAX_GAPS
    return lines[:MAX_GAPS] + ([f'Sheet "{title}": ... and {more} more.'] if more > 0 else [])


def _runs(rows: list[int], held: dict) -> list[list[int]]:
    """Consecutive rows that hold the same thing, together."""
    groups = []
    for r in rows:
        if groups and r == groups[-1][-1] + 1 and held[r] == held[groups[-1][-1]]:
            groups[-1].append(r)
        else:
            groups.append([r])
    return groups


@dataclass
class TemplateCheck:
    issues: list[str]  # must be fixed
    changes: list[str]  # allowed when deliberate; the agent explains them in notes.md
    alignments: dict[str, Alignment]  # per sheet
    gaps: list[str]  # rows left empty among the agent's records: fill them or say why they stay empty
    duplicates: list[str]  # rows the same as another: remove one, or keep both and say why
    added: dict[str, set[int]] = field(default_factory=dict)  # per sheet the agent added, the rows it wrote there


def check_template(out, template: Path) -> TemplateCheck:
    tpl = books.load(template)
    issues, changes, alignments, gaps, duplicates = [], [], {}, [], []
    for sheet in tpl.worksheets:
        if sheet.title not in out.sheetnames:
            issues.append(f'Template sheet "{sheet.title}" is missing.')
            continue
        target = out[sheet.title]
        if target.sheet_state != sheet.sheet_state:
            issues.append(f'Sheet "{sheet.title}" visibility changed from {sheet.sheet_state} to {target.sheet_state}.')
        alignment = alignments[sheet.title] = align(sheet, target)
        changes += _template_changes(sheet, alignment)
        issues += _lost_formulas(sheet.title, alignment)
        issues += _lost_rules(sheet, target, alignment)
        issues += _validation_issues(tpl, sheet, alignment)
        duplicates += _duplicate_rows(sheet.title, alignment)
        gaps += _gaps(sheet.title, alignment)
    added = {}
    for target in out.worksheets:
        if target.title in tpl.sheetnames or target.sheet_state != 'visible':
            continue
        # A sheet the agent added as a copy of one it follows (the next month after the last) shares a table's
        # heading row with it: the rows that are not as they were on that sheet are the rows it wrote, which need
        # their sources. A sheet like none in the template (workings, notes), or one sharing only a title, is the
        # agent's own and is not held to row sources. Either way the job's rules still read every row of it.
        # The sheet it copies is the one whose rows it keeps most of, cleared sign-off rows included; on a tie, the
        # one next to it in the workbook, as a new month sits beside the last whichever way the tabs run.
        place = {title: i for i, title in enumerate(out.sheetnames)}
        best = max(
            ((sheet, align(sheet, target)) for sheet in tpl.worksheets),
            key=lambda p: (
                len(p[1].rows) + len(p[1].cleared),
                -abs(place.get(p[0].title, MAX_ROW) - place[target.title]),
            ),
        )[1]
        if (rows := _sourced(best)) and any(len(best.before[t]) >= TABLE_HEADING for t in best.rows):
            added[target.title] = rows
    return TemplateCheck(issues, changes, alignments, gaps, duplicates, added)


def _open(path: Path):
    try:
        return books.load(path), None
    except Exception as error:
        return None, f'{path.name} does not open as an Excel workbook: {error}'


@dataclass
class DeliverableCheck:
    issues: list[str]  # must be fixed
    changes: list[str]  # template changes the agent explains
    written: dict[str, set[int]]  # per sheet, the rows the agent wrote, which need sources
    gaps: list[str] = field(default_factory=list)  # rows left empty among the agent's records
    duplicates: list[str] = field(default_factory=list)  # rows the same as another, kept or explained


def check_deliverable(outputs: Path, deliverable: Deliverable, job_rules) -> DeliverableCheck:
    path = outputs / deliverable.name
    if not path.exists():
        return DeliverableCheck([f'{deliverable.name} has not been saved yet.'], [], {})
    wb, error = _open(path)
    if error:
        return DeliverableCheck([error], [], {})
    rules = list((deliverable.format or {}).get('rules', [])) + [
        r for r in job_rules if r.get('file') in (None, deliverable.name)
    ]
    if deliverable.template:
        template = check_template(wb, deliverable.template)
        issues, changes, alignments = template.issues, template.changes, template.alignments
        written = {title: rows for title, a in alignments.items() if (rows := _sourced(a))} | template.added
        # The template's own rows (instructions, labels, totals) are not records, so the job's rules skip them, and a
        # rule's header row is wherever the template's header row now sits.
        skip = {title: set(a.rows.values()) - a.written for title, a in alignments.items()}
        rules = [
            {**r, 'header_row': alignments[r['sheet']].start(r.get('header_row', 1))} if r.get('sheet') in alignments
            else r
            for r in rules
        ]  # fmt: skip
        return DeliverableCheck(
            issues + check_rules(wb, rules, deliverable.name, skip),
            changes,
            written,
            template.gaps,
            template.duplicates,
        )
    issues = check_format(wb, deliverable.format, deliverable.name)
    written = {}
    for sheet in deliverable.format.get('sheets', []):
        if sheet['name'] in wb.sheetnames:
            _, rows = table(wb[sheet['name']], sheet.get('header_row', 1))
            # A row of formulas only (a total) is worked out from the other rows, so it needs no source.
            if found := {n for n, cells in rows if not _formulas_only(cells.values())}:
                written[sheet['name']] = found
    return DeliverableCheck(issues + check_rules(wb, rules, deliverable.name), [], written)


def normal_decision(value) -> str:
    return str(value or '').strip().lower().replace(' ', '_').replace('-', '_')


class DocumentMap(dict):
    """Map entries by cleaned path, also found by any trailing part of the path (so "/mnt/data/packet/a/b.xlsx"
    answers for "a/b.xlsx"). The lookup is built once, so checking thousands of files stays quick."""

    def find(self, wanted: str) -> dict | None:
        if not hasattr(self, '_tails'):
            self._tails = {}
            for path, entry in self.items():
                parts = path.split('/')
                for start in range(len(parts)):
                    self._tails.setdefault('/'.join(parts[start:]), entry)
            self._tails.update(self)  # an exact path always wins
        return self._tails.get(wanted)


def packet_path(source: str, paths: set[str]) -> str | None:
    """The packet file a cited path refers to: the path itself or the longest packet path it ends with."""
    parts = source.split('/')
    return next(('/'.join(parts[i:]) for i in range(len(parts)) if '/'.join(parts[i:]) in paths), None)


def map_entries(tree) -> DocumentMap:
    """Every object in the map that carries a "path", by its cleaned path. Flat lists and nested trees both work."""
    found = DocumentMap()

    def walk(node):
        if isinstance(node, dict):
            for key in ('path', 'relative_path'):
                if isinstance(node.get(key), str):
                    found[_clean(node[key])] = node
                    break
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(tree)
    return found


def entry_for(entries: dict[str, dict], wanted: str) -> dict | None:
    if isinstance(entries, DocumentMap):
        return entries.find(wanted)
    return next((e for p, e in entries.items() if p == wanted or p.endswith('/' + wanted)), None)


def read_map(outputs: Path) -> tuple[dict[str, dict] | None, str | None]:
    path = outputs / DOCUMENT_MAP
    if not path.exists():
        return None, f'{DOCUMENT_MAP} has not been saved yet.'
    try:
        return map_entries(safe_json.load(path)), None
    except Exception as error:
        return None, f'{DOCUMENT_MAP} is not valid JSON: {error}'


def some(items: list, limit: int = 10) -> str:
    """The first `limit` items, and how many were left out: 'a, b, c ... and 4 more'."""
    shown = ', '.join(str(i) for i in items[:limit])
    return shown + (f' ... and {len(items) - limit} more' if len(items) > limit else '')


def check_map(entries: dict[str, dict], files: list[dict]) -> tuple[list[str], int]:
    """Problems with the map, and how many files that need a decision have a valid one."""
    missing, bad, unexplained, decided = [], [], [], 0
    for f in files:
        entry = entry_for(entries, f['path'])
        if entry is None:
            if not f.get('junk'):  # system clutter such as Thumbs.db needs no decision
                missing.append(f['path'])
        elif normal_decision(entry.get('decision')) not in DECISIONS:
            bad.append(f'{f["path"]} ({entry.get("decision")!r})')
        else:
            decided += not f.get('junk')
            if blank(entry.get('reason')):
                unexplained.append(f['path'])
    issues = []
    if missing:
        issues.append(f'{DOCUMENT_MAP} has no entry with "path" for {len(missing)} file(s): {some(missing)}')
    if bad:
        issues.append(f'{DOCUMENT_MAP}: "decision" must be one of {list(DECISIONS)} for {some(bad)}')
    if unexplained:
        issues.append(f'{DOCUMENT_MAP}: give a one-line "reason" for {some(unexplained)}')
    return issues, decided


def row_ranges(rows) -> list[tuple[int, int]]:
    """Rows as 7, [7, 8], "7-12" or "7-12, 15", as (first, last) ranges from row 1 up, never expanded."""
    if isinstance(rows, int):
        return [(rows, rows)] if rows >= 1 else []
    if isinstance(rows, list):
        return [r for item in rows for r in row_ranges(item)]
    found = []
    for part in str(rows).split(','):
        low, dash, high = part.strip().partition('-')
        if dash and not (low and high):
            raise ValueError(f'Not a row range: {part!r}')
        if low and int(high or low) >= 1:
            found.append((max(int(low), 1), int(high or low)))
    return found


def parse_rows(rows, top: int) -> set[int]:
    """Rows as 7, [7, 8], "7-12" or "7-12, 15", keeping rows 1 to top. Ranges are clipped before they are expanded,
    so a record that names billions of rows costs nothing."""
    return {n for low, high in row_ranges(rows) for n in range(low, min(high, top) + 1)}


def _ranges(numbers: set[int]) -> str:
    ordered, parts = sorted(numbers), []
    start = prev = ordered[0]
    for n in ordered[1:] + [None]:
        if n is not None and n == prev + 1:
            prev = n
            continue
        parts.append(f'{start}-{prev}' if prev != start else str(start))
        if n is not None:
            start = prev = n
    return ', '.join(parts[:8]) + (' ...' if len(parts) > 8 else '')


def source_file(source) -> str:
    """The file a provenance source names: a plain path, or {"file", "page", "values"}."""
    if isinstance(source, dict):
        return str(source.get('file') or source.get('path') or '')
    return str(source)


def source_values(source) -> list[str]:
    """The figures a source says were read from it, as text, the blank ones left out."""
    values = source.get('values') if isinstance(source, dict) else None
    if not isinstance(values, list):
        return []
    return [str(v).strip() for v in values if v is not None and str(v).strip()]


def source_page(source) -> int | None:
    """The page a source says its figures are on, when it gives a whole number."""
    page = source.get('page') if isinstance(source, dict) else None
    try:
        page = int(page)
    except (TypeError, ValueError, OverflowError):
        return None
    return page if page >= 1 else None


def check_figures(packet: Path, files: list[dict], claims: list[tuple[str, int, list[str]]]) -> dict:
    """Whether each figure cited on a page of a PDF is on that page's text, written in any of the usual ways (2,500.85
    or 2500.85). A scanned page has no text, so its figures cannot be checked here and are not counted; a page past
    the end of the file is reported. Returns how many were checked and found, and the ones not found as
    "860.00 on page 2 of a/b.pdf". Each PDF is opened once, however many of its pages are cited."""
    from ..preview import PDF_LOCK, value_forms  # preview reads this module, so it is imported where it is used

    result = {'checked': 0, 'found': 0, 'not_found': []}
    members = {f['path']: f['member'] for f in files}
    by_file: dict[str, list[tuple[int, list[str]]]] = {}
    for path, page, values in claims:
        if path.lower().endswith('.pdf') and path in members:
            by_file.setdefault(path, []).append((page, values))
    if not by_file or not packet.exists():
        return result
    import pypdfium2 as pdfium

    with zipfile.ZipFile(packet) as archive:
        for path, cited in by_file.items():
            texts: dict[int, str] = {}
            try:
                data = archive.read(members[path])
                with PDF_LOCK:
                    document = pdfium.PdfDocument(data)
                    try:
                        pages = len(document)
                        for page in sorted({p for p, _ in cited if p <= pages}):
                            texts[page] = ' '.join(document[page - 1].get_textpage().get_text_range().lower().split())
                    finally:
                        document.close()
            except Exception:
                continue
            for page, values in cited:
                forms = [(v, value_forms(v)) for v in values]
                forms = [(v, f) for v, f in forms if f]  # too short to tell apart (7, 40.00): found anywhere
                if page > pages:
                    result['checked'] += len(forms)
                    result['not_found'] += [f'{v} on page {page} of {path}, which has {pages} pages' for v, _ in forms]
                    continue
                text = texts.get(page)
                if not text:
                    continue  # a scan: no text to check against
                for value, ways in forms:
                    result['checked'] += 1
                    # A whole figure, as the screen's search finds it: 500.85 is not found inside 2,500.85.
                    whole = re.compile(r'(?<![\w.,])(?:' + '|'.join(re.escape(' '.join(w.lower().split())) for w in ways) + r')(?![\w]|[.,]\d)')
                    if whole.search(text):
                        result['found'] += 1
                    else:
                        result['not_found'].append(f'{value} on page {page} of {path}')
    return result


def _same_name(a: str, b: str) -> bool:
    """Whether two file names are the same file: the sandbox may write spaces and dashes in a name as underscores."""

    def norm(name: str) -> str:
        return re.sub(r'[\s_-]+', '_', name.rsplit('/', 1)[-1].strip().casefold())

    return norm(a) == norm(b)


class _TemplateRows:
    """The templates a row may cite, each read once: a citation names the template, its sheet and a filled row."""

    def __init__(self, templates: list[Path]):
        self.templates, self._filled = templates, {}

    def named(self, source: str) -> Path | None:
        return next((t for t in self.templates if _same_name(source, t.name)), None)

    def problem(self, template: Path, given) -> str | None:
        sheet, row = (given.get('sheet'), given.get('row')) if isinstance(given, dict) else (None, None)
        if not isinstance(sheet, str) or isinstance(row, bool) or not isinstance(row, int):
            return (
                f'cites the template {template.name} without its place: give it as {{"file": "{template.name}", '
                '"sheet": ..., "row": n}, the template row the figure or label comes from.'
            )
        if template not in self._filled:
            self._filled[template] = {ws.title: filled_rows(ws) for ws in books.load(template).worksheets}
        sheets = self._filled[template]
        if sheet not in sheets:
            return f'cites sheet {sheet!r} of the template {template.name}, which has no such sheet.'
        if row not in sheets[sheet]:
            return f'cites row {row} of "{sheet}" in the template {template.name}, which is empty there.'
        return None


def check_provenance(
    outputs: Path,
    written: dict[tuple[str, str], set[int]],
    files: list[dict],
    entries: dict[str, dict] | None,
    packet: Path | None = None,
    templates: list[Path] | None = None,
    answers: int = 0,
) -> tuple[list[str], dict]:
    """Problems with the row sources, and how many written rows have valid sources. A source is a packet file marked
    used or reference; a row of the template a deliverable was filled from, as {"file", "sheet", "row"} (a figure
    carried over from an earlier period, a label it holds); or the user's answer to a question the agent asked, as
    {"question": n}, n as ask_user gave it. With the packet, also how many figures cited on a PDF page are there."""
    counts = {'written': sum(len(rows) for rows in written.values()), 'sourced': 0}
    path = outputs / PROVENANCE
    if not path.exists():
        return [f'{PROVENANCE} has not been saved yet.'], counts
    try:
        records = safe_json.load(path)
        if not isinstance(records, list):
            raise ValueError('it is not a list')
    except (OSError, ValueError) as error:
        return [f'{PROVENANCE} must be a JSON list of {{"file", "sheet", "rows", "sources"}} objects ({error}).'], counts
    issues, covered_rows, cited, claims = [], {}, set(), []
    paths = {f['path'] for f in files}
    template_rows = _TemplateRows(templates or [])
    last = max((max(rows) for rows in written.values()), default=0)  # rows past the last written one prove nothing
    for number, record in enumerate(records):
        try:
            rows = parse_rows(record['rows'], last)
            raw = list(record['sources'])
            sources = [_clean(source_file(s)) for s in raw]
            key = (record['file'], record['sheet'])
        except Exception:
            issues.append(f'{PROVENANCE} item {number} needs "file", "sheet", "rows" (e.g. "2-40") and "sources".')
            continue
        valid, matched = bool(sources), []
        if not sources:
            issues.append(f'{PROVENANCE} item {number} ({key[0]} {key[1]} rows {record["rows"]}) names no sources.')
        for source, given in zip(sources, raw, strict=True):
            if isinstance(given, dict) and 'question' in given:
                asked = given['question']
                if isinstance(asked, bool) or not (isinstance(asked, int) and 1 <= asked <= answers):
                    valid = False
                    issues.append(
                        f'{PROVENANCE} item {number} cites question {asked!r}, but the user has answered '
                        f'{answers} question{"" if answers == 1 else "s"}: give its number, counting from 1.'
                    )
                continue
            match = packet_path(source, paths)
            if match is None and (template := template_rows.named(source)):
                if problem := template_rows.problem(template, given):
                    valid = False
                    issues.append(f'{PROVENANCE} item {number} {problem}')
                continue
            if match is None:
                valid = False
                also = ''.join(f', the template {t.name} (with "sheet" and "row")' for t in templates or ())
                issues.append(
                    f'{PROVENANCE} item {number} cites {source!r}, which is not a file in the packet{also}, '
                    'or {"question": n} for an answer the user gave.'
                )
                continue
            matched.append(match)
            if (page := source_page(given)) and (values := source_values(given)):
                claims.append((match, page, values))
            entry = entry_for(entries or {}, match)
            if entry is not None and normal_decision(entry.get('decision')) not in ('used', 'reference'):
                valid = False
                issues.append(
                    f'{PROVENANCE} item {number} cites {match}, but {DOCUMENT_MAP} marks it '
                    f'{entry.get("decision")!r}. Mark it used or reference, or cite the right file.'
                )
        if valid:
            covered_rows.setdefault(key, set()).update(rows)
            if rows & written.get(key, set()):  # a record for rows that were written counts as a citation
                cited.update(matched)
    for (name, sheet), rows in written.items():
        left = rows - covered_rows.get((name, sheet), set())
        counts['sourced'] += len(rows) - len(left)
        if left:
            issues.append(f'{PROVENANCE} gives no sources for {name} "{sheet}" rows {_ranges(left)}.')
    # "used" means the deliverable takes data from the file, and people reading the map trust that word. A used file no
    # written row cites is listed for the agent to look at, not refused: it may feed only a memo or another output
    # without rows.
    uncited = sorted(
        f['path'] for f in files
        if f['path'] not in cited and normal_decision((entry_for(entries or {}, f['path']) or {}).get('decision')) == 'used'
    )  # fmt: skip
    counts['used_not_cited'] = uncited[:10]
    counts['used_not_cited_more'] = max(0, len(uncited) - 10)  # how many more, kept apart so the list is only paths
    if packet is not None and claims:
        counts['figures'] = check_figures(packet, files, list(dict.fromkeys((p, n, tuple(v)) for p, n, v in claims)))
    return issues, counts


def free_form_file(path: Path) -> tuple[str | None, dict[str, set[int]]]:
    """One output of a run that had no template and no format: a problem with the file if it cannot be used (empty,
    or it does not open as what its name says), and for a workbook the rows the agent wrote: on each visible sheet,
    every filled row below the first, which holds the headings."""
    kind = path.suffix.lower()
    if path.stat().st_size == 0:
        return 'the file is empty.', {}
    try:
        if kind == '.xlsx':
            book = books.load(path)
            rows = {}
            for sheet in book.worksheets:
                filled = sorted(filled_rows(sheet))
                if sheet.sheet_state == 'visible' and len(filled) > 1:
                    rows[sheet.title] = set(filled[1:])
            return None, rows
        if kind == '.docx':
            zips.check_office(path)
            with zips.opened(path) as archive:
                archive.getinfo('word/document.xml')
        elif kind == '.pdf':
            with path.open('rb') as handle:
                if handle.read(5) != b'%PDF-':
                    raise ValueError
        elif kind == '.json':
            safe_json.load(path)
        elif kind in ('.csv', '.txt', '.md'):
            path.read_text(encoding='utf-8-sig')
    except ValueError as error:
        return f'the file does not open as a {kind.lstrip(".")} file. Write it again.' + (f' ({error})' if str(error) else ''), {}
    except Exception:
        return f'the file does not open as a {kind.lstrip(".")} file. Write it again.', {}
    return None, {}


def run_checks(outputs: Path, job: JobSpec, files: list[dict], proof: str = 'row', answers: int = 0) -> dict:
    """Every check, plus a summary per area for people: deliverable problems, files decided, rows with sources.
    answers: how many questions the user has answered in this job, which rows may cite as their source."""
    deliverable_issues, changes, written, gaps, duplicates = [], [], {}, [], []
    # The workbooks whose totals and look are checked: (name, path, template, format)
    workbooks = [(d.name, outputs / d.name, d.template, d.format) for d in job.deliverables]
    for deliverable in job.deliverables:
        result = check_deliverable(outputs, deliverable, job.rules)
        deliverable_issues += result.issues
        changes += [f'{deliverable.name}: {line}' for line in result.changes]
        gaps += [f'{deliverable.name}: {line}' for line in result.gaps]
        duplicates += [f'{deliverable.name}: {line}' for line in result.duplicates]
        written |= {(deliverable.name, sheet): rows for sheet, rows in result.written.items()}
    if not job.deliverables:
        # No template and no format: the form of the output is the agent's choice. What can be checked is that
        # there is an output, that each file opens, and (below) that a workbook's rows name their sources.
        made = sorted(
            p
            for p in outputs.rglob('*')
            if p.is_file() and p.name not in RECORD_FILES and not p.name.endswith('.pending')
        )
        if not made:
            deliverable_issues.append(
                'No output file has been saved yet. Save what the goal calls for under /mnt/data/outputs/.'
            )
        for path in made:
            name = path.relative_to(outputs).as_posix()
            problem, rows = free_form_file(path)
            if problem:
                deliverable_issues.append(f'{name}: {problem}')
            written |= {(name, sheet): numbers for sheet, numbers in rows.items()}
            if path.suffix.lower() in WORKBOOKS and not problem:
                workbooks.append((name, path, None, None))
    totals_issues, totals_lines, unsupported, looks = [], [], [], []
    for name, path, template, format_spec in workbooks:
        if not path.exists():
            continue
        try:
            found = work_out(path, template_faults(template) if template else frozenset())
        except Exception:
            continue
        totals_issues += [f'{name}: {line}' for line in found.problems]
        totals_lines += listed(name, found)
        unsupported += [f'{name}: {place}' for place in found.unsupported_at]
        rows = {sheet: numbers for (book, sheet), numbers in written.items() if book == name}
        try:
            looks += [f'{name}: {line}' for line in look_warnings(path, rows, format_spec)]
        except Exception:
            pass
    active_issues, acts = active.check(outputs, {d.name: d.template for d in job.deliverables if d.template}, deliverable_issues)
    entries, error = read_map(outputs)
    map_issues, decided = ([error], 0) if error else check_map(entries, files)
    summary = {
        'deliverable_problems': len(deliverable_issues) + len(active_issues),
        'files_decided': decided,
        'files': sum(not f.get('junk') for f in files),
        'totals': len(totals_lines),
        'totals_problems': len(totals_issues),
        'looks_right': not looks,
    }
    provenance_issues, used_not_cited, uncited_more, figures = [], [], 0, {}
    if proof == 'row':
        templates = [d.template for d in job.deliverables if d.template]
        provenance_issues, counts = check_provenance(outputs, written, files, entries, job.zip, templates, answers)
        summary |= {'rows_sourced': counts['sourced'], 'rows_written': counts['written']}
        figures = counts.get('figures') or {}
        if figures.get('checked'):
            summary |= {'figures_checked': figures['checked'], 'figures_found': figures['found']}
        used_not_cited = counts.get('used_not_cited', [])
        uncited_more = counts.get('used_not_cited_more', 0)
    issues = deliverable_issues + active_issues + totals_issues + map_issues + provenance_issues
    shown = issues[:MAX_ISSUES] + ([f'... and {len(issues) - MAX_ISSUES} more.'] if len(issues) > MAX_ISSUES else [])
    doubles = duplicates[:MAX_ISSUES] + (
        [f'... and {len(duplicates) - MAX_ISSUES} more.'] if len(duplicates) > MAX_ISSUES else []
    )
    result = {'passed': not issues, 'issues': shown, 'template_changes': changes, 'empty_rows': gaps, 'duplicate_rows': doubles,
              'totals': totals_lines, 'looks': looks, 'summary': summary, 'issue_count': len(issues)}  # fmt: skip
    # The sheet of each workbook the agent wrote most rows on: the one a picture of its work should show, which in a
    # workbook of monthly tabs is the new month, not the first tab. For the app; the agent is not sent it.
    most = {}
    for (book, sheet), rows in written.items():
        if len(rows) > len(written.get((book, most.get(book)), ())):
            most[book] = sheet
    result['main_sheets'] = most
    result['acts'] = acts  # said to the person on the file itself, so for the app as well
    if used_not_cited:
        result['used_not_cited'] = used_not_cited
    if uncited_more:
        result['used_not_cited_more'] = uncited_more
    missed = figures.get('not_found') or []
    if missed:
        # Every one: the agent leaves the right ones in place, so a short list would hide the rest on every save.
        result['figures_not_found'] = missed
    if unsupported:
        result['totals_not_worked_out'] = (
            f'{len(unsupported)} formula(s) use something this machine cannot work out: {some(unsupported)}. Check '
            'those cells in the sandbox.'
        )
    return result


MAX_LAYOUT = 12  # row groups per sheet in the template outline


def _layout(filled: dict) -> list[str]:
    """Which columns each run of rows uses, so content beside a table (a note, a source remark) stands out from the
    table itself: "rows 4-40: A-I" reads differently from "row 5: A-I, J" or "row 41: J"."""
    groups = []  # [first row, last row, column spans]
    for row in sorted(filled):
        spans = _spans(filled[row])
        if groups and groups[-1][1] == row - 1 and groups[-1][2] == spans:
            groups[-1][1] = row
        else:
            groups.append([row, row, spans])
    lines = [f'  {f"rows {a}-{b}" if a != b else f"row {a}"}: {spans}' for a, b, spans in groups]
    more = len(lines) - MAX_LAYOUT
    return lines[:MAX_LAYOUT] + ([f'  ... and {more} more row groups'] if more > 0 else [])


def describe_template(path: Path) -> str:
    """The template in outline, for the agent's goal card: sheets, where content sits and in which columns,
    formulas and entry rules. It names no header row or table: the agent reads the template and decides its layout
    itself."""
    wb = books.load(path)
    lines = []
    for ws in wb.worksheets:
        filled = filled_rows(ws)
        formulas = sum(_formula(v) for cells in filled.values() for v in cells.values())
        state = '' if ws.sheet_state == 'visible' else f' ({ws.sheet_state})'
        where = f'content in rows {_ranges(set(filled))}' if filled else 'empty'
        lines.append(f'Sheet "{ws.title}"{state}: {where}' + (f', {formulas} formula cells' if formulas else ''))
        if filled and ws.sheet_state == 'visible':  # lookup tabs are read, not filled
            lines += _layout(filled)
        for rule in ws.data_validations.dataValidation:
            what = f'dropdown from {rule.formula1}' if rule.type == 'list' else f'{rule.type} only'
            lines.append(f'  - {rule.sqref}: {what}' + ('' if rule.allow_blank else ', required on used rows'))
    return '\n'.join(lines)
