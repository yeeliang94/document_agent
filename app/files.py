import hashlib
import json
import re
import unicodedata
import uuid
from pathlib import Path, PurePosixPath

from . import zips

SUPPORTED = {'.xlsx', '.pdf', '.png', '.jpg', '.jpeg', '.webp', '.txt', '.csv', '.json', '.docx', '.eml'}
JUNK = {'.ds_store', 'thumbs.db', 'desktop.ini'}


def is_junk(name: str) -> bool:
    """Operating-system clutter that zips and folder pickers pick up."""
    parts = name.replace('\\', '/').split('/')
    return '__MACOSX' in parts or parts[-1].lower() in JUNK or parts[-1].startswith('._')


def relative_name(name: str) -> Path:
    name = name.replace('\\', '/')
    p = PurePosixPath(name)
    if not name or p.is_absolute() or any(part in ('..', '') for part in p.parts):
        raise ValueError('Invalid relative file path')
    for part in p.parts:
        if re.search(r'[\x00-\x1f<>:"|?*]', part) or part.endswith((' ', '.')):
            raise ValueError('File name is not Windows-compatible')
        if part.split('.')[0].upper() in {
            'CON',
            'PRN',
            'AUX',
            'NUL',
            *(f'COM{i}' for i in range(1, 10)),
            *(f'LPT{i}' for i in range(1, 10)),
        }:
            raise ValueError('Reserved Windows file name')
    return Path(*p.parts)


def within(root: Path, name: str) -> Path:
    p = root / relative_name(name)
    if not p.resolve().is_relative_to(root.resolve()):
        raise ValueError("That file is outside this run's folder.")
    return p


def atomic_bytes(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    # A name of its own, so it can never be the name of another file being kept.
    temp = path.with_name(f'.{uuid.uuid4().hex}.pending')
    try:
        temp.write_bytes(data)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def atomic_json(path: Path, data) -> None:
    atomic_bytes(path, json.dumps(data, indent=2, ensure_ascii=False).encode('utf-8'))


def same_name(name: str) -> str:
    """A path as a disk that ignores case and accent spelling sees it: two files that agree here are one on it."""
    return unicodedata.normalize('NFC', name).casefold()


def add_file(root, role, name, data, manifest):
    path = within(root / role, unicodedata.normalize('NFC', name))
    # Retain duplicate content under different paths, but reject colliding filenames.
    wanted = same_name(path.relative_to(root).as_posix())
    if any(same_name(f['path']) == wanted for f in manifest):
        raise ValueError('Duplicate or case-colliding relative path')
    atomic_bytes(path, data)
    manifest.append(
        {
            'path': path.relative_to(root).as_posix(),
            'size': len(data),
            'sha256': hashlib.sha256(data).hexdigest(),
            'role': role,
            'supported': path.suffix.lower() in SUPPORTED,
        }
    )


def add_zip(root, name, data, manifest, max_files, remaining_bytes, depth=0, allowance=None):
    """Unpack a ZIP into the inputs. The ZIPs inside it share its allowance (zips.Allowance), so nesting them never
    makes room for more."""
    if depth > 5:
        raise ValueError('Archive nesting exceeds five levels')
    allowance = allowance or zips.Allowance(max_files - len(manifest), remaining_bytes)
    with zips.opened(data) as z:
        entries = [i for i in z.infolist() if not i.is_dir() and not is_junk(i.filename)]
        if len(manifest) + len(entries) > max_files:
            raise ValueError('Too many files in archive')
        prefix = relative_name(name).with_suffix('')
        for info in entries:
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError('Archive links are unsupported')
            rel = relative_name(info.filename)
            try:
                payload = allowance.read(z, info)
            except zips.TooLarge:
                raise ValueError('The upload holds more than a run can take once its ZIPs are expanded.') from None
            except zips.Refused as error:
                raise ValueError(f'{rel.name} in {PurePosixPath(name).name} {error}.') from None
            if rel.suffix.lower() == '.zip':
                add_zip(root, (prefix / rel).as_posix(), payload, manifest, max_files, remaining_bytes, depth + 1, allowance)
            else:
                add_file(root, 'inputs', (prefix / rel).as_posix(), payload, manifest)


ADDED = 'Added'  # the packet folder for files the user adds to a run after it was created


def added_name(manifest: list[dict], name: str) -> tuple[str, str]:
    """Where a file the user adds to a running job goes: (its name under inputs/, its path in the packet).

    It sits in the packet's own top folder when the packet has one, so every earlier packet path stays as it was: the
    packet's paths are counted from that folder. A name already taken gets " (2)", " (3)" and so on."""
    inputs = [PurePosixPath(e['path']).parts[1:] for e in manifest if e['role'] == 'inputs']
    tops = {parts[0] for parts in inputs}
    top = tops.pop() if len(tops) == 1 and all(len(parts) > 1 for parts in inputs) else None
    base = PurePosixPath(relative_name(name).name)
    taken = {same_name(e['path']) for e in manifest}
    for n in range(1, 1000):
        candidate = base.name if n == 1 else f'{base.stem} ({n}){base.suffix}'
        packet = f'{ADDED}/{candidate}'
        stored = f'{top}/{packet}' if top else packet
        if same_name(f'inputs/{stored}') not in taken:
            return stored, packet
    raise ValueError('Too many files with this name')
