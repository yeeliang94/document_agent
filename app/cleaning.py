"""Timestamps, and the clean-up every stored log entry passes through: no keys, no image data, no huge strings.

The app tells this module its own keys as it starts (hide), because a gateway key can look like anything. What looks
like a key or a password is taken out as well, for those of other systems.
"""

import re
from datetime import datetime, timezone


def now():
    return datetime.now(timezone.utc).isoformat()


_secrets: set[str] = set()
# Fields whose value is a secret whatever it looks like. "tokens" (a count) and "token_limit" are not among them.
SECRET_FIELD = re.compile(r'(?:^|[_-])(?:api[_-]?key|apikey|authorization|token|password|passwd|secret|credentials?)$', re.I)
LOOKS_SECRET = (
    re.compile(r'\bsk-[A-Za-z0-9_-]{12,}'),
    # With a digit, or longer than any word: "Bearer certificates" are a thing in the papers this app reads.
    re.compile(r'(?<=\bBearer )(?:(?=\S*\d)[A-Za-z0-9._~+/=-]{16,}|[A-Za-z0-9._~+/=-]{24,})', re.I),
    re.compile(r'(?<=\bBasic )(?=\S*[\d=])[A-Za-z0-9+/=]{16,}'),
    re.compile(r'(?<=://)[^/\s:@]+:[^/\s@]+(?=@)'),  # a name and password inside an address
    re.compile(r'(?<=[\'"]password[\'"]: )[\'"][^\'"]+[\'"]', re.I),  # a JSON text or a printed record
)


def hide(*secrets: str) -> None:
    """Never let these exact values into a log, however they get there. Very short ones would match ordinary text."""
    _secrets.update(s for s in secrets if s and len(s) >= 8)


def redact(text: str) -> str:
    for secret in _secrets:
        text = text.replace(secret, '[credential omitted]')
    for pattern in LOOKS_SECRET:
        text = pattern.sub('[credential omitted]', text)
    return text


def _short(text: str) -> str:
    text = redact(re.sub(r'data:image/[^;]+;base64,[A-Za-z0-9+/=]+', '[image payload omitted]', text))
    return text[:24000] + (' [truncated]' if len(text) > 24000 else '')


def _copy(value, text, pictures: bool):
    """A copy with every secret field blanked, text() applied to each string and, without pictures, those left out."""
    if isinstance(value, dict):
        kind, media = value.get('kind'), value.get('media_type')
        if not pictures and (kind in ('binary', 'binary-content') or str(media or '').startswith('image/')):
            return {'kind': 'image', 'media_type': media, 'data': '[image payload omitted]'}
        return {
            k: '[redacted]'
            if SECRET_FIELD.search(str(k)) and not isinstance(v, (int, float, type(None)))
            else _copy(v, text, pictures)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_copy(v, text, pictures) for v in value]
    return text(value) if isinstance(value, str) else value


def clean(value):
    """For an event the screen shows: no secrets, no pictures, no huge strings."""
    return _copy(value, _short, pictures=False)


def without_secrets(value):
    """For a run's own record, which is kept whole. Done before it is written as JSON: there a line break before a key
    is the letters "\\n", and the key no longer stands by itself."""
    return _copy(value, redact, pictures=True)
