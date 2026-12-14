"""Fast, local pre-run intake analysis for uploaded document collections (no AI calls).

Inspects files before a run starts so the user can see folder totals, ZIP contents, exact duplicate files,
unreadable or password-protected documents, and repeated reference numbers visible in filenames.

Honesty rule: intake only reports what local inspection can actually verify. Missing supporting documents
and amount differences require reading and matching during the run, never at intake.
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from pathlib import Path, PurePosixPath

from PIL import Image

from . import files as file_rules
from . import preview

# Reference-like tokens in filenames (e.g. PV0042, INV-8841, PO_1023, CN/009).
# Excludes 4-digit years (1900-2099) and common camera/scan/date prefixes (IMG, SCAN, OCT, FY, etc.).
_FILENAME_REF = re.compile(r'(?<![A-Za-z0-9])([A-Za-z]{2,5})[-_/#]?(\d{3,10})(?![A-Za-z0-9])')
_IGNORED_REF_PREFIXES = {
    'IMG', 'SCAN', 'DSC', 'DCIM', 'PAGE', 'DOC', 'FILE', 'COPY', 'PART', 'REV', 'VER',
    'FY', 'BANK', 'STMT', 'JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'SEPT', 'OCT', 'NOV', 'DEC',
}
_OFFICE_ZIPS = {'.xlsx', '.xlsm', '.docx', '.docm'}
_IMAGES = {'.png', '.jpg', '.jpeg', '.webp', '.gif'}


def _check_bytes(path: str, data: bytes) -> dict:
    """Verify locally whether one file can be opened, and count PDF pages when applicable."""
    suffix = PurePosixPath(path).suffix.lower()
    supported = suffix in file_rules.SUPPORTED
    info: dict = {'supported': supported, 'status': 'ok', 'issue': '', 'pages': None}
    if not supported:
        info['status'] = 'unsupported'
        info['issue'] = f'Unsupported file type ({suffix or "no extension"}).'
        return info
    if not data:
        info['status'] = 'unreadable'
        info['issue'] = 'File is empty (0 bytes).'
        return info
    if suffix == '.pdf':
        try:
            import pypdfium2 as pdfium

            with preview.PDF_LOCK, pdfium.PdfDocument(data) as doc:
                info['pages'] = len(doc)
        except Exception as error:  # noqa: BLE001 - corrupt or encrypted PDF
            msg = str(error).lower()
            if 'password' in msg or 'encrypt' in msg:
                info['status'] = 'password_protected'
                info['issue'] = 'PDF is password-protected.'
            else:
                info['status'] = 'unreadable'
                info['issue'] = f'PDF could not be opened ({type(error).__name__}).'
    elif suffix in _OFFICE_ZIPS:
        if not zipfile.is_zipfile(io.BytesIO(data)):
            # Encrypted Office files and legacy binary .xls/.doc files both use OLE2 compound storage (D0 CF 11 E0).
            if data[:4] == b'\xd0\xcf\x11\xe0':
                info['status'] = 'password_protected'
                info['issue'] = 'Office file is password-protected or saved in a legacy binary format.'
            else:
                info['status'] = 'unreadable'
                info['issue'] = 'Office file is damaged or not a valid workbook/document.'
    elif suffix in _IMAGES:
        try:
            with Image.open(io.BytesIO(data)) as img:
                img.verify()
        except Image.DecompressionBombError:
            # Very large high-resolution scan; readable, not corrupt.
            pass
        except Exception as error:  # noqa: BLE001
            info['status'] = 'unreadable'
            info['issue'] = f'Image could not be opened ({type(error).__name__}).'
    return info


def _folder_of(path: str) -> str:
    parts = PurePosixPath(path).parts
    if parts and parts[0] == 'inputs':
        parts = parts[1:]
    if len(parts) <= 1:
        return '(Top level)'
    # If every file sits under a single root packet folder, use the next level when present.
    return '/'.join(parts[:-1])


def _extract_refs(path: str) -> list[str]:
    stem = PurePosixPath(path).stem
    found = []
    for match in _FILENAME_REF.finditer(stem):
        prefix = match.group(1).upper()
        digits = match.group(2)
        if prefix in _IGNORED_REF_PREFIXES:
            continue
        if len(digits) == 4 and 1900 <= int(digits) <= 2099:
            continue
        token = f'{prefix}-{digits}'
        if token not in found:
            found.append(token)
    return found


def _expand_zip(
    name: str,
    data: bytes,
    out: list[dict],
    issues: list[dict],
    max_files: int,
    remaining_bytes: int,
    depth: int = 0,
) -> int:
    """Inspect a ZIP archive in memory without writing to disk. Returns total expanded bytes added."""
    if depth > 5:
        issues.append({'path': name, 'kind': 'unreadable', 'reason': 'Archive nesting exceeds five levels.'})
        return 0
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        issues.append({'path': name, 'kind': 'unreadable', 'reason': 'ZIP archive is damaged and cannot be opened.'})
        return 0
    added_bytes = 0
    with zf:
        entries = [i for i in zf.infolist() if not i.is_dir() and not file_rules.is_junk(i.filename)]
        if len(out) + len(entries) > max_files:
            issues.append({'path': name, 'kind': 'limit', 'reason': f'Archive exceeds the {max_files}-file upload limit.'})
            return 0
        if sum(i.file_size for i in entries) > remaining_bytes:
            issues.append({'path': name, 'kind': 'limit', 'reason': 'Archive exceeds the expanded upload size limit.'})
            return 0
        prefix = PurePosixPath(name).with_suffix('')
        for info in entries:
            member_path = (prefix / info.filename.replace('\\', '/')).as_posix()
            if len(out) >= max_files:
                issues.append({'path': name, 'kind': 'limit', 'reason': f'Archive exceeds the {max_files}-file upload limit.'})
                break
            if info.flag_bits & 0x1:
                if added_bytes + info.file_size > remaining_bytes:
                    issues.append({'path': name, 'kind': 'limit', 'reason': 'Archive exceeds the expanded upload size limit.'})
                    break
                added_bytes += info.file_size
                out.append(
                    {
                        'path': member_path,
                        'name': PurePosixPath(member_path).name,
                        'folder': _folder_of(member_path),
                        'size': info.file_size,
                        'sha256': '',
                        'supported': PurePosixPath(member_path).suffix.lower() in file_rules.SUPPORTED,
                        'status': 'password_protected',
                        'issue': 'File inside ZIP is password-protected.',
                        'pages': None,
                        'from_zip': name,
                    }
                )
                continue
            try:
                payload = zf.read(info)
            except RuntimeError as error:
                issues.append({'path': member_path, 'kind': 'password_protected', 'reason': str(error)})
                continue
            except Exception as error:  # noqa: BLE001
                issues.append({'path': member_path, 'kind': 'unreadable', 'reason': f'Could not unpack ({type(error).__name__}).'})
                continue
            if PurePosixPath(member_path).suffix.lower() == '.zip':
                added_bytes += _expand_zip(
                    member_path, payload, out, issues, max_files, max(0, remaining_bytes - added_bytes), depth + 1
                )
            else:
                if added_bytes + len(payload) > remaining_bytes:
                    issues.append({'path': name, 'kind': 'limit', 'reason': 'Archive exceeds the expanded upload size limit.'})
                    break
                if len(out) >= max_files:
                    issues.append({'path': name, 'kind': 'limit', 'reason': f'Archive exceeds the {max_files}-file upload limit.'})
                    break
                added_bytes += len(payload)
                checked = _check_bytes(member_path, payload)
                out.append(
                    {
                        'path': member_path,
                        'name': PurePosixPath(member_path).name,
                        'folder': _folder_of(member_path),
                        'size': len(payload),
                        'sha256': hashlib.sha256(payload).hexdigest(),
                        'from_zip': name,
                        **checked,
                    }
                )
            if len(out) > max_files or added_bytes > remaining_bytes:
                issues.append({'path': name, 'kind': 'limit', 'reason': 'A ZIP inside the upload holds more than a run can take.'})
                break
    return added_bytes


def _summarise(records: list[dict], extra_issues: list[dict]) -> dict:
    """Build folder counts, exact duplicate groups, unreadable list, and filename-reference leads."""
    # Collapse a single shared top-level folder so folder counts are meaningful (e.g. "Invoices" instead of "Oct/Invoices").
    all_parts = [PurePosixPath(r['path']).parts for r in records]
    stripped_parts = [p[1:] if p and p[0] == 'inputs' else p for p in all_parts]
    tops = {p[0] for p in stripped_parts if len(p) > 1}
    shared_top = next(iter(tops)) if len(tops) == 1 and all(len(p) > 1 for p in stripped_parts) else None

    folders_map: dict[str, dict] = {}
    by_hash: dict[str, list[str]] = {}
    by_ref: dict[str, list[str]] = {}
    unreadable: list[dict] = [u for u in extra_issues if u.get('kind') != 'limit']
    limit_issues: list[dict] = [u for u in extra_issues if u.get('kind') == 'limit']

    for rec, parts in zip(records, stripped_parts, strict=True):
        display_parts = parts[1:] if (shared_top and len(parts) > 1 and parts[0] == shared_top) else parts
        folder = '/'.join(display_parts[:-1]) if len(display_parts) > 1 else '(Top level)'
        rec['folder'] = folder
        bucket = folders_map.setdefault(folder, {'folder': folder, 'count': 0, 'size': 0, 'files': []})
        bucket['count'] += 1
        bucket['size'] += rec['size']
        bucket['files'].append(rec)

        if rec['sha256']:
            by_hash.setdefault(rec['sha256'], []).append(rec['path'])
        if rec['status'] in ('unreadable', 'password_protected', 'unsupported'):
            unreadable.append({'path': rec['path'], 'kind': rec['status'], 'reason': rec['issue']})
        for ref in _extract_refs(rec['path']):
            by_ref.setdefault(ref, []).append(rec['path'])

    duplicates = [
        {
            'sha256': digest,
            'paths': paths,
            'count': len(paths),
            'reason': 'Identical file contents (exact SHA-256 match).',
        }
        for digest, paths in by_hash.items()
        if len(paths) > 1
    ]
    filename_references = [
        {
            'reference': ref,
            'paths': paths,
            'count': len(paths),
            'note': 'Repeated reference visible in filenames (document contents not read yet).',
        }
        for ref, paths in sorted(by_ref.items())
        if len(paths) > 1
    ]
    folders = sorted(folders_map.values(), key=lambda f: (f['folder'] == '(Top level)', f['folder'].lower()))
    return {
        'total_files': len(records),
        'total_bytes': sum(r['size'] for r in records),
        'folders': folders,
        'duplicates': duplicates,
        'unreadable': unreadable,
        'limit_issues': limit_issues,
        'filename_references': filename_references,
        'summary': {
            'files': len(records),
            'bytes': sum(r['size'] for r in records),
            'folders': len(folders),
            'duplicate_groups': len(duplicates),
            'unreadable': sum(1 for u in unreadable if u['kind'] in ('unreadable', 'password_protected')),
            'unsupported': sum(1 for u in unreadable if u['kind'] == 'unsupported'),
            'limit_issues': len(limit_issues),
            'filename_reference_groups': len(filename_references),
        },
    }


def inspect_uploads(items: list[tuple[str, bytes]], max_files: int = 2000, max_bytes: int = 500 * 1024**2) -> dict:
    """Inspect a list of (relative_name, raw_bytes) pairs before a run is created."""
    records: list[dict] = []
    issues: list[dict] = []
    used_bytes = 0
    over_files = 0
    first_over_file = ''
    over_bytes = 0
    first_over_bytes = ''
    for raw_name, data in items:
        clean_name = (raw_name or '').replace('\\', '/').lstrip('/')
        if not clean_name or file_rules.is_junk(clean_name):
            continue
        if PurePosixPath(clean_name).suffix.lower() == '.zip':
            used_bytes += _expand_zip(clean_name, data, records, issues, max_files, max(0, max_bytes - used_bytes))
            continue
        if len(records) >= max_files:
            over_files += 1
            if not first_over_file:
                first_over_file = clean_name
            continue
        if used_bytes + len(data) > max_bytes:
            over_bytes += 1
            if not first_over_bytes:
                first_over_bytes = clean_name
            continue
        used_bytes += len(data)
        checked = _check_bytes(clean_name, data)
        records.append(
            {
                'path': clean_name,
                'name': PurePosixPath(clean_name).name,
                'folder': _folder_of(clean_name),
                'size': len(data),
                'sha256': hashlib.sha256(data).hexdigest(),
                'from_zip': None,
                **checked,
            }
        )
    if over_files:
        extra = f' ({over_files} extra files skipped)' if over_files > 1 else ''
        issues.append({'path': first_over_file, 'kind': 'limit', 'reason': f'Upload exceeds the {max_files}-file limit{extra}.'})
    if over_bytes:
        extra = f' ({over_bytes} extra files skipped)' if over_bytes > 1 else ''
        issues.append({'path': first_over_bytes, 'kind': 'limit', 'reason': f'Upload exceeds the expanded upload size limit{extra}.'})
    return _summarise(records, issues)


def inspect_job(root: Path, manifest: list[dict]) -> dict:
    """Build the same intake overview for a job whose input files are already stored under root/inputs/."""
    records: list[dict] = []
    issues: list[dict] = []
    for entry in manifest:
        if entry.get('role') != 'inputs':
            continue
        rel = entry['path']
        try:
            full = file_rules.within(root, rel)
            data = full.read_bytes()
        except Exception as error:  # noqa: BLE001
            issues.append({'path': rel, 'kind': 'unreadable', 'reason': f'File could not be read ({type(error).__name__}).'})
            continue
        checked = _check_bytes(rel, data)
        records.append(
            {
                'path': rel,
                'name': PurePosixPath(rel).name,
                'folder': _folder_of(rel),
                'size': entry.get('size', len(data)),
                'sha256': entry.get('sha256') or hashlib.sha256(data).hexdigest(),
                'from_zip': None,
                **checked,
            }
        )
    return _summarise(records, issues)
