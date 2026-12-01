"""A file the document map marks "used" should feed some written row: people trust the word when they read the map.
The save lists such files for the agent to look at; it does not refuse the save, because a used file may feed only a
memo or another output without rows."""

import json

from app.engine.checks import PROVENANCE, check_provenance

FILES = [{'path': 'payroll.xlsx'}, {'path': 'draft_superseded.xlsx'}, {'path': 'fx_rates.xlsx'}]
WRITTEN = {('out.xlsx', 'Employees'): {2, 3}}
REAL = {'file': 'out.xlsx', 'sheet': 'Employees', 'rows': '2-3', 'sources': ['payroll.xlsx']}


def check(tmp_path, decisions, records=(REAL,)):
    (tmp_path / PROVENANCE).write_text(json.dumps(list(records)))
    entries = {path: {'path': path, 'decision': d, 'reason': 'x'} for path, d in decisions.items()}
    return check_provenance(tmp_path, WRITTEN, FILES, entries)


USED_DRAFT = {'payroll.xlsx': 'used', 'draft_superseded.xlsx': 'used', 'fx_rates.xlsx': 'reference'}


def test_a_used_file_no_row_cites_is_listed_without_failing_the_save(tmp_path):
    issues, counts = check(tmp_path, USED_DRAFT)
    assert issues == [] and counts['sourced'] == 2
    assert counts['used_not_cited'] == ['draft_superseded.xlsx']


def test_used_files_that_rows_cite_are_not_listed(tmp_path):
    _, counts = check(tmp_path, {**USED_DRAFT, 'draft_superseded.xlsx': 'not_relevant'})
    assert counts['used_not_cited'] == []


def test_a_record_for_rows_that_were_not_written_does_not_count_as_a_citation(tmp_path):
    ghost = [REAL, {'file': 'nowhere.xlsx', 'sheet': 'Ghost', 'rows': '2', 'sources': ['draft_superseded.xlsx']},
             {'file': 'out.xlsx', 'sheet': 'Employees', 'rows': '9999', 'sources': ['draft_superseded.xlsx']}]  # fmt: skip
    _, counts = check(tmp_path, USED_DRAFT, ghost)
    assert counts['used_not_cited'] == ['draft_superseded.xlsx']


def test_rows_on_a_sheet_the_agent_added_to_a_template_count_as_written(tmp_path):
    from openpyxl import Workbook, load_workbook

    from app.engine.checks import check_deliverable
    from app.engine.jobspec import Deliverable

    def listing(book, title, rows):
        sheet = book.create_sheet(title)
        sheet.append(['Name:', 'Institute'])
        sheet.append(['Date', 'Payee', 'Amount'])
        for row in rows:
            sheet.append(row)

    template = Workbook()
    template.remove(template.active)
    listing(template, 'Jun', [['06-21-26', 'PwC', 5572.8], ['06-21-26', 'TT dotCom', 120.0]])
    template.save(tmp_path / 'template.xlsx')
    template.create_sheet('Notes')  # a new sheet like nothing in the template is the agent's own: no row sources
    template['Notes'].append(['Heading'])
    template['Notes'].append(['A note'])
    # The agent copies June into a July tab and writes July's payments over it.
    listing(template, 'Jul', [['07-21-26', 'PwC', 6000.0], ['07-21-26', 'Boardroom', 30.0], ['07-21-26', 'TM', 9.0]])
    out = tmp_path / 'out'
    out.mkdir()
    template.save(out / 'listing.xlsx')
    found = check_deliverable(out, Deliverable('listing.xlsx', template=tmp_path / 'template.xlsx'), [])
    assert found.written == {'Jul': {3, 4, 5}}  # the copied headings are not the agent's rows
    assert found.issues == []
    # The job's rules still read every row of the added sheet, a row left exactly as June had it included.
    rule = {'type': 'allowed', 'sheet': 'Jul', 'column': 'Payee', 'header_row': 2, 'values': ['PwC', 'Boardroom', 'TM']}
    assert check_deliverable(out, Deliverable('listing.xlsx', template=tmp_path / 'template.xlsx'), [rule]).issues == []
    book = load_workbook(out / 'listing.xlsx')
    book['Jul'].append(['06-21-26', 'TT dotCom', 120.0])  # a leftover June row
    book.save(out / 'listing.xlsx')
    found = check_deliverable(out, Deliverable('listing.xlsx', template=tmp_path / 'template.xlsx'), [rule])
    assert found.written == {'Jul': {3, 4, 5}} and any('TT dotCom' in issue for issue in found.issues)
    # A sheet sharing only a title with the template, like a notes sheet headed "Name:", is the agent's own.
    book = load_workbook(out / 'listing.xlsx')
    notes = book.create_sheet('Review notes')
    notes.append(['Name:', 'Institute'])
    notes.append(['The July voucher numbers continue from June.'])
    book.save(out / 'listing.xlsx')
    found = check_deliverable(out, Deliverable('listing.xlsx', template=tmp_path / 'template.xlsx'), [])
    assert 'Review notes' not in found.written
