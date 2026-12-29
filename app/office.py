"""What an Office file reaches for by itself when it is opened: a picture, template or data kept somewhere on a
network. Opening such a file sends a request from the computer it is opened on, which can carry the person's sign-in
or the document's contents with it. The parts are read as XML, the way Word and Excel read them, so an unusual way of
writing one does not hide it. An ordinary web link is not fetched until someone clicks it.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

from . import zips

# Word field codes that fetch or start something as the document opens. LINK is a word of its own, not HYPERLINK.
FETCHES = re.compile(r'\b(?:INCLUDEPICTURE|INCLUDETEXT|DDEAUTO|DDE|LINK|IMPORT)\b', re.I)
# The same in the older formats, whose parts cannot be told apart here; .rtf also names its template in the text.
OLD_FETCHES = re.compile(r'INCLUDEPICTURE|INCLUDETEXT|DDEAUTO|\\\*\\template|\\objautlink|\\objupdate', re.I)
DRIVE = re.compile(r'[a-z][:|]')


class Unreadable(ValueError):
    """The file does not open as what it says it is, so what it reaches for cannot be known."""


def on_network(target: str) -> bool:
    """Whether an address leaves this computer. A path on one of its own drives, or beside the file, does not."""
    address = unquote(target).strip().lower()
    if match := re.match(r'file:(/*)(.*)', address, re.S):
        slashes, rest = match.groups()
        return not (DRIVE.match(rest) or (len(slashes) in (1, 3) and not rest.startswith('\\')))
    return address.startswith(('\\\\', '//')) or bool(re.match(r'[a-z][a-z0-9+.-]+:', address))


def _elements(archive: zipfile.ZipFile, info: zipfile.ZipInfo):
    """The elements of one XML part by their plain names, read a piece at a time and let go of as they pass."""
    parser = ElementTree.XMLPullParser(['start', 'end'])
    try:
        for piece in zips.pieces(archive, info):
            parser.feed(piece)
            for event, element in parser.read_events():
                yield event, element.tag.rpartition('}')[2], element
                if event == 'end':
                    element.clear()
        parser.close()
    except (ElementTree.ParseError, zips.Refused, ValueError, LookupError) as error:
        raise Unreadable(f'{info.filename} cannot be read') from error


def _fetched_part(archive, info) -> bool:
    """A relationship to something on a network that is loaded with the file."""
    for event, name, element in _elements(archive, info):
        if event == 'end' and name == 'Relationship' and (element.get('TargetMode') or '').lower() == 'external':
            if not (element.get('Type') or '').endswith('/hyperlink') and on_network(element.get('Target') or ''):
                return True
    return False


def _fetching_field(archive, info) -> bool:
    """A Word field that fetches. Its code may be cut over several runs, so each field's pieces are put together."""
    code: list[str] = []
    for event, name, element in _elements(archive, info):
        if event == 'start' and name == 'fldChar':
            code.append(' ')
        elif event == 'end' and name in ('instrText', 'delInstrText'):
            code.append(element.text or '')
        elif event == 'end' and name == 'fldSimple':
            code.append(' ' + next((v for k, v in element.attrib.items() if k.endswith('instr')), '') + ' ')
    return bool(FETCHES.search(''.join(code)))


def reaches_out(source: bytes | Path) -> bool:
    """Whether opening this .docx, .xlsx or other modern Office file fetches something from a network or starts
    another program. Raises Unreadable when that cannot be told."""
    try:
        with zips.opened(source) as archive:
            for info in archive.infolist():
                name = info.filename.lower()
                if name.endswith('.rels'):
                    found = _fetched_part(archive, info)
                elif name.startswith('word/') and name.endswith('.xml'):
                    found = _fetching_field(archive, info)
                elif name.startswith('xl/externallinks/') and name.endswith('.xml'):
                    found = any(tag in ('ddeLink', 'oleLink') for _, tag, _ in _elements(archive, info))
                else:
                    continue
                if found:
                    return True
        return False
    except (zipfile.BadZipFile, zips.Refused) as error:
        raise Unreadable('it does not open as an Office file') from error


def old_word_reaches_out(data: bytes) -> bool:
    """The same for .doc and .rtf, as far as their text shows it: these formats have ways to hide a field that only
    Word itself undoes. Anything else under those names, such as a web page, is Unreadable."""
    if data.startswith(b'\xd0\xcf\x11\xe0'):
        texts = (data.decode('latin-1'), data[::2].decode('latin-1'), data[1::2].decode('latin-1'))  # 1 or 2 bytes a letter
    elif data.lstrip()[:4].lower() == b'{\\rt':
        plain = re.sub(rb"\\'([0-9a-fA-F]{2})", lambda m: bytes([int(m[1], 16)]), data)
        texts = (re.sub(r'[{}\r\n]', '', plain.decode('latin-1')),)
    else:
        raise Unreadable('it is not a Word document')
    return any(OLD_FETCHES.search(text) for text in texts)
