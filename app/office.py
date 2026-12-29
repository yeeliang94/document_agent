"""What an Office file loads or starts by itself when it is opened: a picture, template or data kept outside it, a
macro, another program. Opening such a file can send a request from the computer it is opened on, with the person's
sign-in or the document's contents, or bring one of that computer's own files into the document.

The parts are read as XML and found by what the file says they are, the way Word and Excel find them, so an unusual
way of writing or naming one does not hide it. An ordinary web link is not followed until someone clicks it.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import unquote
from xml.etree import ElementTree

from . import zips

OUTSIDE = 'something it loads from outside itself'
MACROS = 'macros'
DATA = 'a connection to data outside itself'
PROGRAM = 'a call to another program'
# Relationship types by the last word of their address, which both editions of the format share.
PARTS = {
    'vbaproject': MACROS, 'xlmacrosheet': MACROS, 'xlintlmacrosheet': MACROS, 'control': MACROS,
    'connections': DATA, 'querytable': DATA,
}  # fmt: skip
# Word field codes that fetch or start something as the document opens. LINK is a word of its own, not HYPERLINK.
FETCHES = re.compile(r'\b(?:INCLUDEPICTURE|INCLUDETEXT|DDEAUTO|DDE|LINK|IMPORT)\b', re.I)
XML_STARTS = (b'<', b'\xef\xbb\xbf', b'\xff\xfe', b'\xfe\xff', b'\0<')


class Unreadable(ValueError):
    """The file does not open as what it says it is, so what it holds cannot be known."""


def on_network(target: str) -> bool:
    """Whether an address leaves this computer. A path on one of its own drives, or beside the file, does not."""
    address = unquote(target).strip().lower()
    if match := re.match(r'file:(/*)(.*)', address, re.S):
        slashes, rest = match.groups()
        return not (re.match(r'[a-z][:|]', rest) or (len(slashes) in (1, 3) and not rest.startswith('\\')))
    return address.startswith(('\\\\', '//')) or bool(re.match(r'[a-z][a-z0-9+.-]+:', address))


def _elements(archive: zipfile.ZipFile, info: zipfile.ZipInfo):
    """The elements of one part by their plain names, read a piece at a time and let go of as they pass; none for a
    part that is not XML, such as a picture."""
    parser, began = ElementTree.XMLPullParser(['start', 'end']), False
    try:
        for piece in zips.pieces(archive, info):
            if not began and not piece.lstrip().startswith(XML_STARTS):
                return
            began = True
            parser.feed(piece)
            for event, element in parser.read_events():
                yield event, element.tag.rpartition('}')[2], element
                if event == 'end':
                    element.clear()
        if began:
            parser.close()
    except (ElementTree.ParseError, zips.Refused, ValueError, LookupError) as error:
        raise Unreadable(f'{info.filename} cannot be read') from error


def _related(archive, info, word: bool):
    """What the relationships in one .rels part bring in."""
    for event, name, element in _elements(archive, info):
        if event != 'end' or name != 'Relationship':
            continue
        kind, target = (element.get('Type') or '').rpartition('/')[2].lower(), element.get('Target') or ''
        if (element.get('TargetMode') or '').lower() == 'external':
            own_template = kind == 'attachedtemplate' and target.lower().endswith(('.dot', '.dotx', '.dotm'))
            own_workbook = kind.startswith('externallink') and not word  # Excel asks before it reads another workbook
            if kind != 'hyperlink' and (on_network(target) or not (own_template or own_workbook)):
                yield OUTSIDE, target
            continue
        part = next((i for i in archive.infolist() if PurePosixPath(i.filename).name == PurePosixPath(target).name), None)
        if kind in PARTS:
            yield PARTS[kind], str(part and part.CRC)
        elif kind == 'externallink' and part:
            for _, tag, found in _elements(archive, part):
                if tag in ('ddeLink', 'oleLink'):
                    yield PROGRAM, f'{found.get("ddeService")}|{found.get("ddeTopic")}|{found.get("progId")}'


def _fields(archive, info) -> str:
    """The codes of the Word fields in one part. A code may be cut over several runs, so its pieces are put together."""
    code: list[str] = []
    for event, name, element in _elements(archive, info):
        if event == 'start' and name == 'fldChar':
            code.append(' ')
        elif event == 'end' and name in ('instrText', 'delInstrText'):
            code.append(element.text or '')
        elif event == 'end' and name == 'fldSimple':
            code.append(' ' + next((v for k, v in element.attrib.items() if k.endswith('instr')), '') + ' ')
    return ''.join(code)


def brings_in(source: bytes | Path, word: bool) -> set[tuple[str, str]]:
    """What opening this .docx, .xlsx or other modern Office file loads or starts, as (which kind, which one). Raises
    Unreadable when that cannot be told."""
    found = set()
    try:
        zips.check_office(source)
        with zips.opened(source) as archive:
            for info in archive.infolist():
                if info.filename.lower().endswith('.rels'):
                    found.update(_related(archive, info, word))
                elif word and (match := FETCHES.search(codes := _fields(archive, info))):
                    found.add((OUTSIDE, codes[match.start() : match.start() + 200]))
    except Unreadable:
        raise
    except (zipfile.BadZipFile, ValueError) as error:
        raise Unreadable('it does not open as an Office file') from error
    return found


def fetches(data: bytes) -> bool:
    """Whether opening this Word document fetches something. An old .doc is searched as text, as far as that shows it;
    anything else, .rtf included, can hide a fetch in ways only Word undoes, so it is Unreadable here."""
    if data.startswith(b'PK'):
        return any(kind in (OUTSIDE, PROGRAM) for kind, _ in brings_in(data, word=True))
    if data.startswith(b'\xd0\xcf\x11\xe0'):  # one or two bytes a letter
        return any(FETCHES.search(half.decode('latin-1')) for half in (data, data[::2], data[1::2]))
    raise Unreadable('only .docx, .docm and .doc files can be checked first')
