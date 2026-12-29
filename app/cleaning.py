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
    re.compile(r'(?<=\bBearer )(?=\S*\d)[A-Za-z0-9._~+/=-]{16,}', re.I),
    re.compile(r'(?<=://)[^/\s:@]+:[^/\s@]+(?=@)'),  # a name and password inside an address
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


def clean(value):
    if isinstance(value, dict):
        if value.get('kind') in ('binary', 'binary-content') or value.get('media_type', '').startswith('image/'):
            return {'kind': 'image', 'media_type': value.get('media_type'), 'data': '[image payload omitted]'}
        return {
            k: ('[redacted]' if isinstance(v, str) and SECRET_FIELD.search(str(k)) else clean(v))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, str):
        value = re.sub(r'data:image/[^;]+;base64,[A-Za-z0-9+/=]+', '[image payload omitted]', value)
        value = redact(value)
        return value[:24000] + (' [truncated]' if len(value) > 24000 else '')
    return value
