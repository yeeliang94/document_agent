"""Unpacking ZIP files (and the Office files that are ZIPs inside) from people the app cannot trust.

A ZIP states how large each file in it is, but nothing makes that true, and a few hundred bytes can hold gigabytes.
Everything here counts what really comes out, a piece at a time, and stops at the limit it was given. Python's own
ZipFile.read unpacks a whole file into memory before it looks at the size, so nothing in the app calls it on a file
from outside.
"""

from __future__ import annotations

import copy
import io
import zipfile
import zlib
from pathlib import Path

PIECE = 1024**2  # bytes unpacked at a time
MAX_DIRECTORY = 16 * 1024**2  # bytes of a ZIP's own list of files: well past 2,000 long names, far short of millions


class Refused(ValueError):
    """The ZIP, or a file in it, cannot be used; the message ends a sentence that names it."""


class TooLarge(Refused):
    """It holds more than it was allowed."""


def opened(source: bytes | str | Path) -> zipfile.ZipFile:
    """The ZIP, once its list of files is known to be a reasonable size: opening a ZIP reads the whole list."""
    stream = io.BytesIO(source if isinstance(source, bytes) else Path(source).read_bytes())
    end = zipfile._EndRecData(stream)  # the record ZipFile itself opens a ZIP by
    if end and end[zipfile._ECD_SIZE] > MAX_DIRECTORY:
        raise TooLarge('holds too many files')
    return zipfile.ZipFile(stream)


def pieces(archive: zipfile.ZipFile, info: zipfile.ZipInfo):
    """One file's real contents, at most PIECE bytes at a time. Raises Refused when it is locked, packed in an unusual
    way, or does not match what the ZIP says about it."""
    if info.flag_bits & 0x1:
        raise Refused('is password-protected')
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise Refused('is packed in an unusual way. Pack it again as an ordinary ZIP')
    # Opened as if it were not compressed, to read its packed bytes and unpack them here under our own limit.
    packed = copy.copy(info)
    packed.compress_type, packed.file_size, packed.CRC = zipfile.ZIP_STORED, info.compress_size, None
    inflate = zlib.decompressobj(-zlib.MAX_WBITS) if info.compress_type == zipfile.ZIP_DEFLATED else None
    size = check = 0
    try:
        with archive.open(packed) as stream:
            while data := stream.read(PIECE):
                while data:
                    piece, data = (inflate.decompress(data, PIECE), inflate.unconsumed_tail) if inflate else (data, b'')
                    size, check = size + len(piece), zlib.crc32(piece, check)
                    if size > info.file_size:  # more than it says it holds: no need to see how much more
                        raise Refused('is damaged and cannot be unpacked')
                    if piece:
                        yield piece
            rest = inflate.flush() if inflate else b''
            size, check = size + len(rest), zlib.crc32(rest, check)
            if rest:
                yield rest
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError):
        raise Refused('is damaged and cannot be unpacked') from None
    if size != info.file_size or check != info.CRC:
        raise Refused('is damaged and cannot be unpacked')


def read(archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    """One file's contents, or TooLarge as soon as more than `limit` bytes have come out."""
    held, size = [], 0
    for piece in pieces(archive, info):
        size += len(piece)
        if size > limit:
            raise TooLarge('is too large once unpacked')
        held.append(piece)
    return b''.join(held)


class Allowance:
    """What one upload may still unpack to, shared by every ZIP inside it however deep. ZIPs inside ZIPs count on
    their own, as many and as large as the files may be, so an honest one is not counted twice against the files."""

    def __init__(self, files: int, size: int):
        self.files = self.archives = files
        self.size = self.archive_size = size

    def read(self, archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
        inner = info.filename.lower().endswith('.zip')
        if inner:
            self.archives -= 1
            if self.archives < 0:
                raise TooLarge('holds too many files')
        else:
            self.take(0)
        held = []
        for piece in pieces(archive, info):  # counted as it comes out, so a file that turns out damaged counts too
            if inner:
                self.archive_size -= len(piece)
            else:
                self.size -= len(piece)
            if min(self.size, self.archive_size) < 0:
                raise TooLarge('is too large once unpacked')
            held.append(piece)
        return b''.join(held)

    def take(self, size: int) -> None:
        """Count one file that did not come through read."""
        if self.files <= 0:
            raise TooLarge('holds too many files')
        if size > self.size:
            raise TooLarge('is too large once unpacked')
        self.files -= 1
        self.size -= size


# Office files --------------------------------------------------------------------------------------------------------

MAX_UNPACKED = 500 * 1024**2  # the most a workbook or Word file may unpack to
ALWAYS_FINE = 50 * 1024**2  # up to here, how tightly it is packed does not matter
MAX_RATIO = 100  # real sheets pack 5 to 40 times smaller; files made to exhaust memory pack 500 times or more


def check_office(source: bytes | Path, name: str = 'The file') -> None:
    """Raise a plain ValueError when a workbook or Word file unpacks to far more than any real one, before a library
    that would load all of it is let near it. A file that is not a ZIP is left for that library to refuse."""
    packed = len(source) if isinstance(source, bytes) else source.stat().st_size
    limit = min(MAX_UNPACKED, max(ALWAYS_FINE, packed * MAX_RATIO))
    size = 0
    try:
        with opened(source) as archive:
            for info in archive.infolist():
                for piece in pieces(archive, info):
                    size += len(piece)
                    if size > limit:
                        raise ValueError(f'{name} unpacks to far more than its size, so it was not opened.')
    except zipfile.BadZipFile:
        return
    except Refused as error:
        raise ValueError(f'{name} {error}.') from None
