"""A row's source can say the page and the figures read there. The save checks each figure against the text of that
page of a PDF and lists the ones it cannot see for the agent to look at again; it never refuses the save for them,
since a figure can be written in more ways than a check can know. A scan or a picture has no text, so its figures are
not counted."""

import json
import zipfile

from app.engine.checks import PROVENANCE, check_provenance
from tests.test_preview import INVOICE

WRITTEN = {('out.xlsx', 'Payments'): {2, 3}}
FILES = [
    {'path': 'PV1/invoice.pdf', 'member': 'packet/PV1/invoice.pdf'},
    {'path': 'PV1/receipt.jpeg', 'member': 'packet/PV1/receipt.jpeg'},
    {'path': 'PV2/scan.pdf', 'member': 'packet/PV2/scan.pdf'},
]
USED = {f['path']: {'path': f['path'], 'decision': 'used', 'reason': 'x'} for f in FILES}


def packet(tmp_path):
    from pypdfium2 import PdfDocument

    scan = PdfDocument.new()
    scan.new_page(600, 800)  # a page with no text, as a scan has
    scan_path = tmp_path / 'scan.pdf'
    scan.save(scan_path)
    path = tmp_path / 'packet.zip'
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('packet/PV1/invoice.pdf', INVOICE)
        z.writestr('packet/PV1/receipt.jpeg', b'not a real picture')
        z.writestr('packet/PV2/scan.pdf', scan_path.read_bytes())
    return path


def check(tmp_path, sources):
    out = tmp_path / 'out'
    out.mkdir(exist_ok=True)
    records = [{'file': 'out.xlsx', 'sheet': 'Payments', 'rows': '2-3', 'sources': sources}]
    (out / PROVENANCE).write_text(json.dumps(records))
    return check_provenance(out, WRITTEN, FILES, USED, packet(tmp_path))


def test_figures_on_the_cited_page_are_found_in_any_usual_form(tmp_path):
    issues, counts = check(tmp_path, [{'file': 'PV1/invoice.pdf', 'page': 2, 'values': ['2500.85', 'RM 185.25', 'SC26100217']}])
    assert issues == [] and counts['sourced'] == 2
    assert counts['figures'] == {'checked': 3, 'found': 3, 'not_found': []}


def test_a_figure_not_on_its_page_is_listed_but_the_rows_still_count(tmp_path):
    issues, counts = check(tmp_path, [{'file': '/mnt/data/packet/PV1/invoice.pdf', 'page': 1, 'values': ['2,500.85', '7']}])
    # Page 1 is the cover letter; "7" is too short to tell apart, so it is not checked at all.
    assert issues == [] and counts['sourced'] == 2
    assert counts['figures'] == {'checked': 1, 'found': 0, 'not_found': ['2,500.85 on page 1 of PV1/invoice.pdf']}


def test_pictures_scans_and_plain_paths_are_not_checked(tmp_path):
    sources = [
        {'file': 'PV1/receipt.jpeg', 'page': 1, 'values': ['860.00']},
        {'file': 'PV2/scan.pdf', 'page': 1, 'values': ['447.50']},
        'PV1/invoice.pdf',
    ]
    issues, counts = check(tmp_path, sources)
    assert issues == [] and counts['sourced'] == 2
    assert counts['figures'] == {'checked': 0, 'found': 0, 'not_found': []}


def test_a_source_given_as_an_object_must_still_be_a_packet_file(tmp_path):
    issues, _ = check(tmp_path, [{'file': 'nowhere.pdf', 'page': 1, 'values': ['1,000.00']}])
    assert issues[0].startswith(f"{PROVENANCE} item 0 cites 'nowhere.pdf', which is not a file in the packet")


def test_the_save_lists_figures_not_found_and_counts_the_ones_checked(tmp_path):
    from openpyxl import Workbook

    from app.engine.checks import run_checks
    from app.engine.jobspec import JobSpec

    out = tmp_path / 'out'
    out.mkdir()
    book = Workbook()
    book.active.title = 'Payments'
    for row in (['Voucher', 'Amount'], ['PV1', 2500.85], ['PV1', 185.25]):
        book.active.append(row)
    book.save(out / 'out.xlsx')
    decided = {'files': [{'path': f['path'], 'decision': 'used', 'reason': 'r'} for f in FILES]}
    (out / 'document_map.json').write_text(json.dumps(decided))
    (out / 'notes.md').write_text('Two payments.')
    records = [{'file': 'out.xlsx', 'sheet': 'Payments', 'rows': '2-3',
                'sources': [{'file': 'PV1/invoice.pdf', 'page': 2, 'values': ['2,500.85', '999.99']}]}]  # fmt: skip
    (out / PROVENANCE).write_text(json.dumps(records))
    spec = JobSpec(id='j', module='m', goal='g', zip=packet(tmp_path), deliverables=())
    result = run_checks(out, spec, FILES, 'row')
    assert result['passed'] is True  # a figure not found is for the agent to look at, not a refusal
    assert result['figures_not_found'] == ['999.99 on page 2 of PV1/invoice.pdf']
    assert (result['summary']['figures_checked'], result['summary']['figures_found']) == (2, 1)


def test_a_page_past_the_end_of_the_file_is_reported(tmp_path):
    _, counts = check(tmp_path, [{'file': 'PV1/invoice.pdf', 'page': 5, 'values': ['2,500.85']}])
    assert counts['figures']['not_found'] == ['2,500.85 on page 5 of PV1/invoice.pdf, which has 2 pages']


def test_a_page_number_too_big_to_be_a_number_is_ignored(tmp_path):
    out = tmp_path / 'out'
    out.mkdir()
    (out / PROVENANCE).write_text('[{"file": "out.xlsx", "sheet": "Payments", "rows": "2-3", "sources": [{"file": "PV1/invoice.pdf", "page": 1e400, "values": ["2,500.85"]}]}]')
    issues, counts = check_provenance(out, WRITTEN, FILES, USED, packet(tmp_path))
    assert issues == [] and counts['sourced'] == 2 and 'figures' not in counts


def test_a_figure_inside_a_bigger_one_is_not_found(tmp_path):
    _, counts = check(tmp_path, [{'file': 'PV1/invoice.pdf', 'page': 2, 'values': ['500.85', '315.60']}])
    # The page says 2,500.85 and 2,315.60: the cited figures are only parts of them.
    assert counts['figures'] == {
        'checked': 2,
        'found': 0,
        'not_found': ['500.85 on page 2 of PV1/invoice.pdf', '315.60 on page 2 of PV1/invoice.pdf'],
    }


def test_every_recorded_figure_is_kept_whole():
    from app.engine.checks import source_values

    figures = [f'{n},000.00' for n in range(1, 81)] + ['A' * 300, ' ', None]
    assert source_values({'file': 'a.pdf', 'values': figures}) == figures[:81]
