"""A new period added to a workbook of monthly tabs: which rows the agent wrote, and what may stand as their source.

A copied month is compared with the month it copies, not with an earlier one that happens to match as well. A copied
sign-off row whose old name and date were cleared holds only the template's label: the agent wrote nothing there, so it
needs no source. A figure carried over from the template, or a fact the user confirmed when asked, is a true source,
so a row may cite the template or the user's answer."""

import json

from openpyxl import Workbook, load_workbook

from app.engine.checks import PROVENANCE, check_provenance, check_template


def _month(ws, name, opening, description, lines, preparer='Aina', checker='Reviewed by:'):
    ws.title = name
    ws.append(['Petty cash'])
    ws.append(['Date', 'Ref', 'Description', 'Amount', 'Balance'])
    ws.append(['', '', 'Opening balance', '', opening])
    for i in range(lines):
        ws.append([f'{name}-{i + 1}', 'r', description, 10, f'=E{3 + i}-D{4 + i}'])
    ws.append(['', '', 'Closing balance', '', f'=E{3 + lines}'])
    if preparer:
        ws.append(['Prepared by:', preparer, '31 Jul 2025'])
        ws.append([checker, 'Lim', '31 Jul 2025'])
    else:
        ws.append(['Prepared by:'])
        ws.append(['Reviewed by:'])


def _workbooks(tmp_path, opening_label='Opening balance'):
    template = Workbook()
    _month(template.active, 'Feb', 12.5, 'Stationery', 20, checker='Approved by:')  # signed off differently then
    _month(template.create_sheet(), 'Jul', 8.3, 'Taxi', 5)
    template.save(tmp_path / 'template.xlsx')
    out = load_workbook(tmp_path / 'template.xlsx')
    _month(out.create_sheet(), 'Aug', 8.3, 'Toll', 4, preparer=None)
    out['Aug']['C3'] = opening_label
    out.save(tmp_path / 'out.xlsx')
    return load_workbook(tmp_path / 'out.xlsx'), tmp_path / 'template.xlsx'


def test_cleared_sign_off_rows_need_no_source(tmp_path):
    out, template = _workbooks(tmp_path)
    added = check_template(out, template).added['Aug']
    assert added == {4, 5, 6, 7}  # the four new lines; not the opening balance nor the cleared sign-off rows


def test_a_tie_between_months_compares_with_the_month_beside_the_new_one(tmp_path):
    # Restating the opening line leaves February and July sharing the same rows; the copy is of July, next to it.
    out, template = _workbooks(tmp_path, opening_label='Opening balance b/f')
    added = check_template(out, template).added['Aug']
    assert 10 not in added  # July's "Reviewed by:" row, cleared; February had no such row
    assert added == {3, 4, 5, 6, 7}


def test_the_month_beside_it_wins_when_the_newest_tab_comes_first(tmp_path):
    template = Workbook()
    _month(template.active, 'Jul', 8.3, 'Taxi', 5)
    _month(template.create_sheet(), 'Feb', 12.5, 'Stationery', 20, checker='Approved by:')
    template.save(tmp_path / 'template.xlsx')
    out = load_workbook(tmp_path / 'template.xlsx')
    _month(out.create_sheet('Aug', 0), 'Aug', 8.3, 'Toll', 4, preparer=None)
    out['Aug']['C3'] = 'Opening balance b/f'
    out.save(tmp_path / 'out.xlsx')
    added = check_template(load_workbook(tmp_path / 'out.xlsx'), tmp_path / 'template.xlsx').added['Aug']
    assert added == {3, 4, 5, 6, 7}


def test_a_copied_record_that_keeps_a_figure_is_still_written(tmp_path):
    template = Workbook()
    template.active.title = 'Jul'
    template.active.append(['Name', 'Salary', 'Allowance'])
    template.active.append(['Aina', 3000, 200])
    template.save(tmp_path / 'template.xlsx')
    out = load_workbook(tmp_path / 'template.xlsx')
    aug = out.create_sheet('Aug')
    aug.append(['Name', 'Salary', 'Allowance'])
    aug.append(['Aina', 3000])  # the allowance taken out: a record, not a cleared label row
    out.save(tmp_path / 'out.xlsx')
    added = check_template(load_workbook(tmp_path / 'out.xlsx'), tmp_path / 'template.xlsx').added['Aug']
    assert added == {2}


def test_a_row_of_formulas_only_needs_no_source(tmp_path):
    out, template = _workbooks(tmp_path)
    out['Aug'].insert_rows(9)
    out['Aug']['E9'] = '=SUM(D4:D7)'  # a total the agent added
    added = check_template(out, template).added['Aug']
    assert 9 not in added and added == {4, 5, 6, 7}


def test_clearing_a_template_row_is_still_a_listed_change(tmp_path):
    template = Workbook()
    _month(template.active, 'Jul', 8.3, 'Taxi', 3)
    template.save(tmp_path / 'template.xlsx')
    out = load_workbook(tmp_path / 'template.xlsx')
    out['Jul']['B8'] = None  # the preparer's name taken out
    out.save(tmp_path / 'out.xlsx')
    result = check_template(load_workbook(tmp_path / 'out.xlsx'), tmp_path / 'template.xlsx')
    assert result.alignments['Jul'].written == set()
    assert any('template row 8' in line for line in result.changes)


def _provenance(tmp_path, sources, answers=0):
    template = Workbook()
    _month(template.active, 'Jul', 8.3, 'Taxi', 5)
    template.save(tmp_path / 'output template.xlsx')
    record = {'file': 'out.xlsx', 'sheet': 'Aug', 'rows': '3', 'sources': sources}
    (tmp_path / PROVENANCE).write_text(json.dumps([record]))
    written = {('out.xlsx', 'Aug'): {3}}
    templates = [tmp_path / 'output template.xlsx']
    return check_provenance(tmp_path, written, [{'path': 'inv1.pdf'}], {}, None, templates, answers)


def test_a_row_may_cite_a_template_row_by_the_name_the_sandbox_gives_it(tmp_path):
    issues, counts = _provenance(tmp_path, [{'file': '/mnt/data/output_template.xlsx', 'sheet': 'Jul', 'row': 9}])
    assert issues == [] and counts['sourced'] == 1


def test_a_template_citation_needs_a_filled_row_on_a_real_sheet(tmp_path):
    for source, words in (
        ('output template.xlsx', 'without its place'),
        ({'file': 'output template.xlsx', 'sheet': 'Sep', 'row': 9}, 'has no such sheet'),
        ({'file': 'output template.xlsx', 'sheet': 'Jul', 'row': 50}, 'which is empty there'),
    ):
        issues, counts = _provenance(tmp_path, [source])
        assert counts['sourced'] == 0 and any(words in i for i in issues), source


def test_a_row_may_cite_an_answer_the_user_gave(tmp_path):
    issues, counts = _provenance(tmp_path, [{'question': 2}], answers=2)
    assert issues == [] and counts['sourced'] == 1


def test_a_question_the_user_has_not_answered_is_refused(tmp_path):
    for asked in (3, 0, '1', True):
        issues, counts = _provenance(tmp_path, [{'question': asked}], answers=2)
        assert counts['sourced'] == 0 and any('has answered 2 questions' in i for i in issues)


def test_a_made_up_source_is_refused_and_told_the_template_name(tmp_path):
    issues, _ = _provenance(tmp_path, ['user confirmation'])
    assert any("cites 'user confirmation', which is not a file in the packet, the template output template.xlsx" in i
               for i in issues)  # fmt: skip


def test_only_real_answers_are_numbered():
    import asyncio

    from app.engine.jobspec import Answerer, NotAnswered

    replies = iter([NotAnswered('The user has not answered yet.'), 'March'])

    async def ask(question, details):
        return next(replies)

    answerer = Answerer(ask=ask, log=[{'question': 'Which entity?', 'answer': 'MY01'}])  # from an earlier run
    asyncio.run(answerer.answer('Which month?'))
    asyncio.run(answerer.answer('Which month, again?'))
    assert [q['answer'] for q in answerer.answered] == ['MY01', 'March']
