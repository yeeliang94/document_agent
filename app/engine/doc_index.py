"""Searchable, deterministic document index built from the packet inventory and scan readings.

Gives the lead agent a fast way to locate documents by reference number, amount, folder, keyword, or
reader uncertainty without loading every file into its conversation.

Honesty rule: an index match is a lead, never proof of a relationship or figure. The agent is still
expected to verify exact figures against the source document or reading before writing them.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from . import reader

_REF_RE = re.compile(r'(?<![A-Za-z0-9])([A-Za-z]{2,5})[-_/#]?(\d{3,10})(?![A-Za-z0-9])')
_IGNORED_REF_PREFIXES = {
    'IMG', 'SCAN', 'DSC', 'DCIM', 'PAGE', 'DOC', 'FILE', 'COPY', 'PART', 'REV', 'VER',
    'FY', 'BANK', 'STMT', 'JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'SEPT', 'OCT', 'NOV', 'DEC',
}
# Explicit document/voucher prefixes whose 4-digit numbers (e.g. PO-2025, INV-2026) are real references, not years.
_DOC_REF_PREFIXES = {
    'INV', 'PO', 'CN', 'DN', 'PV', 'RV', 'JV', 'SO', 'DO', 'PR', 'GRN', 'REC', 'REF',
    'TXN', 'TRN', 'EMP', 'WO', 'RFQ', 'QT', 'BILL', 'CHQ', 'CHK', 'OR', 'SI', 'CR', 'DR',
}
_AMOUNT_RE = re.compile(r'(?<![\d.])(\d{1,3}(?:,\d{3})+(?:\.\d{2})|\d{1,9}\.\d{2})(?!\d)')


def _norm_ref(text: str) -> str:
    m = _REF_RE.fullmatch((text or '').strip())
    if m:
        return f'{m.group(1).upper()}-{m.group(2)}'
    return re.sub(r'[_/#]+', '-', (text or '').strip().upper())


def _extract_refs(text: str) -> list[str]:
    out: list[str] = []
    for match in _REF_RE.finditer(text or ''):
        prefix = match.group(1).upper()
        digits = match.group(2)
        if prefix in _IGNORED_REF_PREFIXES:
            continue
        if prefix not in _DOC_REF_PREFIXES and len(digits) == 4 and 1900 <= int(digits) <= 2099:
            continue
        out.append(f'{prefix}-{digits}')
    return _dedupe(out, limit=None)
_DATE_RE = re.compile(
    r'\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{2,4})\b',
    re.I,
)


def _norm_amount(text: str) -> str:
    cleaned = re.sub(r'[^\d.]', '', text or '')
    if not cleaned:
        return ''
    try:
        val = float(cleaned)
    except ValueError:
        return cleaned
    return f'{val:.2f}'


def _dedupe(items: list[str], limit: int | None = 40) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
            if limit is not None and len(out) >= limit:
                break
    return out


@dataclass
class IndexedDocument:
    path: str
    name: str
    folder: str
    size: int
    file_type: str
    references: list[str] = field(default_factory=list)
    ref_keys: set[str] = field(default_factory=set, repr=False)
    amounts: list[str] = field(default_factory=list)
    amount_keys: set[str] = field(default_factory=set, repr=False)
    dates: list[str] = field(default_factory=list)
    pages_count: int = 0
    pages_read: int = 0
    has_doubts: bool = False
    doubts: list[dict] = field(default_factory=list)
    text: str = field(default='', repr=False)

    def to_summary(self) -> dict:
        return {
            'path': self.path,
            'name': self.name,
            'folder': self.folder,
            'bytes': self.size,
            'type': self.file_type,
            'references': self.references,
            'amounts': self.amounts,
            'dates': self.dates,
            'pages': self.pages_count,
            'has_doubts': self.has_doubts,
            'doubts': self.doubts,
        }


class DocumentIndex:
    """In-memory searchable index over a run's packet files and scan readings."""

    def __init__(self, docs: list[IndexedDocument]):
        self.docs = docs
        self.by_path = {d.path: d for d in docs}

    @classmethod
    def build(cls, files: list[dict], readings: reader.Readings | None = None) -> 'DocumentIndex':
        pages_by_file: dict[str, list[reader.Page]] = {}
        if readings is not None:
            for p in readings.pages:
                pages_by_file.setdefault(p.file, []).append(p)

        indexed: list[IndexedDocument] = []
        for entry in files:
            if entry.get('junk'):
                continue
            path = str(entry.get('path') or '')
            if not path:
                continue
            pp = PurePosixPath(path)
            folder = '/'.join(pp.parts[:-1]) if len(pp.parts) > 1 else ''
            pages = pages_by_file.get(path, [])

            text_parts: list[str] = []
            doubts: list[dict] = []
            pages_read = 0
            for p in pages:
                rd = readings.readings.get(p.key) if readings else None
                if rd is None:
                    continue
                if rd.confidence != 'not read':
                    pages_read += 1
                if rd.text:
                    text_parts.append(rd.text)
                if rd.confidence != 'high' or rd.unsure:
                    doubts.append(
                        {
                            'page': p.number,
                            'confidence': rd.confidence,
                            'unsure': rd.unsure or 'uncertain reading',
                        }
                    )

            joined = '\n'.join(text_parts)
            ref_source = f'{pp.stem}\n{joined}'
            all_refs = _extract_refs(ref_source)
            refs = all_refs[:50]
            all_amounts = [m.group(1) for m in _AMOUNT_RE.finditer(joined)]
            raw_amounts = _dedupe(all_amounts, limit=50)
            amount_keys = {_norm_amount(a) for a in all_amounts if _norm_amount(a)}
            dates = _dedupe([m.group(0) for m in _DATE_RE.finditer(joined)], limit=30)

            indexed.append(
                IndexedDocument(
                    path=path,
                    name=pp.name,
                    folder=folder,
                    size=int(entry.get('bytes') or entry.get('size') or 0),
                    file_type=str(entry.get('type') or pp.suffix.lower()),
                    references=refs,
                    ref_keys=set(all_refs),
                    amounts=raw_amounts,
                    amount_keys=amount_keys,
                    dates=dates,
                    pages_count=len(pages),
                    pages_read=pages_read,
                    has_doubts=bool(doubts),
                    doubts=doubts,
                    text=joined,
                )
            )
        return cls(indexed)

    def to_json_bytes(self) -> bytes:
        payload = {
            'total_documents': len(self.docs),
            'documents_with_doubts': sum(1 for d in self.docs if d.has_doubts),
            'documents': [d.to_summary() for d in self.docs],
        }
        return json.dumps(payload, indent=1, ensure_ascii=False).encode('utf-8')

    def query(
        self,
        query: str = '',
        reference: str = '',
        amount: str = '',
        folder: str = '',
        only_uncertain: bool = False,
        limit: int = 25,
    ) -> dict:
        """Search indexed documents by keyword, reference code, amount, folder, or reader doubts."""
        q = (query or '').strip().lower()
        ref = _norm_ref(reference) if (reference or '').strip() else ''
        amt = _norm_amount(amount) if (amount or '').strip() else ''
        fld = (folder or '').strip().lower()
        cap = max(1, min(int(limit or 25), 100))

        matches: list[dict] = []
        for doc in self.docs:
            if only_uncertain and not doc.has_doubts:
                continue
            if fld and fld not in doc.folder.lower():
                continue
            if ref and not any(ref in r for r in (doc.ref_keys or doc.references)) and ref.lower() not in doc.path.lower():
                continue
            if amt and amt not in doc.amount_keys:
                continue
            snippet = ''
            if q:
                haystack_path = doc.path.lower()
                haystack_text = doc.text.lower()
                pos = haystack_text.find(q)
                if pos == -1 and q not in haystack_path:
                    continue
                if pos != -1:
                    start = max(0, pos - 60)
                    end = min(len(doc.text), pos + len(q) + 100)
                    snippet = ' '.join(doc.text[start:end].split())
            hit = doc.to_summary()
            if snippet:
                hit['snippet'] = snippet
            matches.append(hit)

        # Files whose body/cell text is not full-text indexed (spreadsheets, CSV, Word/text files, or unread pages).
        NON_PAGE_TEXT = {'.xlsx', '.xls', '.csv', '.docx', '.doc', '.txt', '.json', '.pptx', '.rtf'}
        unindexed = [
            d for d in self.docs
            if d.file_type in NON_PAGE_TEXT
            or (d.pages_count == 0 and not d.text)
            or (d.pages_count > 0 and d.pages_read < d.pages_count)
        ]
        partial_pages = sum(1 for d in self.docs if d.pages_count > 0 and d.pages_read < d.pages_count)
        unindexed_types = sorted({d.file_type for d in unindexed if d.file_type})
        note = 'Index matches are leads only; verify figures against the source document or reading.'
        if unindexed:
            types_str = ', '.join(unindexed_types) if unindexed_types else 'non-page files'
            extra = f' ({partial_pages} with unread/skipped pages)' if partial_pages else ''
            note += (
                f' {len(unindexed)} packet file(s) ({types_str}){extra} are not fully text-indexed '
                '(only filenames and completed scan/PDF page readings are searched); inspect those files directly with Python.'
            )

        return {
            'total_matches': len(matches),
            'returned': min(len(matches), cap),
            'matches': matches[:cap],
            'unindexed_count': len(unindexed),
            'unindexed_types': unindexed_types,
            'partial_pages_count': partial_pages,
            'note': note,
        }
