"""The door every web request passes before it reaches the app: which address was asked for, which page is asking,
whether the access token is right and how large the request may be. It also puts the browser's own protections on
every answer, refusals included.

The app is made for one person on their own computer, with no sign-in there. So without an access token it answers only
that computer, asked for by its own name, and never another website open in the same browser.
"""

from __future__ import annotations

import hmac
import ipaddress
import logging
import re
import time

from fastapi import HTTPException
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from .config import Settings
from .voice import FILE_LIMIT_BYTES

log = logging.getLogger(__name__)

HOST = re.compile(r'(\[[0-9a-f:.]+\]|[a-z0-9._-]+)(?::\d{1,5})?', re.I)
MEGABYTE = 1024**2
FORM_EXTRA = 10 * MEGABYTE  # what a form of 2,000 files adds around their contents
PLAIN_LIMIT = 8 * MEGABYTE  # any other request: the longest texts and lists the app takes, several times over
UPLOADS = re.compile(r'/api/(?:jobs|intake/inspect|jobs/[^/]+/message)/?')
RECORDING = '/api/voice/transcribe'
MAX_WRONG, WRONG_WINDOW = 30, 60  # wrong tokens from one address, and the seconds they count for

EVERYWHERE = {
    'X-Content-Type-Options': 'nosniff',  # a file is what the app says it is, never what it looks like
    'X-Frame-Options': 'DENY',  # no other page can show the app inside itself and steer a click onto it
    'Referrer-Policy': 'no-referrer',
    'Cross-Origin-Opener-Policy': 'same-origin',
    'Cross-Origin-Resource-Policy': 'same-origin',
    'Permissions-Policy': 'camera=(), geolocation=(), microphone=(self)',
}
# The page runs its own scripts and styles and nothing else, and talks only to this app. style= attributes are
# allowed because the screens place pins, boxes and column widths with them; a style attribute cannot run anything.
PAGE_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; "
    "img-src 'self' data: blob:; connect-src 'self'; worker-src 'self'; form-action 'self'; base-uri 'none'; "
    "frame-ancestors 'none'"
)
DATA_POLICY = "default-src 'none'; frame-ancestors 'none'; sandbox"  # a file opened by its address does nothing


def on_this_machine(scope) -> bool:
    """Whether a request comes from this computer. uvicorn gives the caller's network address, or the one a proxy on
    this computer passed on; a caller without an address is not on a network (a local socket, the tests' client)."""
    caller, served = ((scope.get(side) or ('',))[0] for side in ('client', 'server'))
    try:
        address = ipaddress.ip_address(caller)
    except ValueError:
        return True
    address = getattr(address, 'ipv4_mapped', None) or address
    return address.is_loopback or caller == served


class NoSearches(logging.Filter):
    """Keeps what was asked for out of the access log: an address's query holds file names and searched words."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) == 5:
            caller, method, address, *rest = record.args
            record.args = (caller, method, str(address).partition('?')[0], *rest)
        return True


class Guard:
    """The questions a request must pass, kept in one place for ordinary requests and the live voice connection."""

    def __init__(self, conf: Settings):
        self.conf = conf
        self.hosts = conf.trusted_hosts()
        self.origins = {o.rstrip('/') for o in conf.allowed_origins}
        self.wrong: dict[str, list[float]] = {}  # address -> when it gave a wrong token
        access = logging.getLogger('uvicorn.access')
        if not any(isinstance(f, NoSearches) for f in access.filters):
            access.addFilter(NoSearches())

    def known_host(self, header: str) -> bool:
        """A DNS-rebinding page sends its own name as Host, so unknown names are refused."""
        match = HOST.fullmatch(header)
        return bool(match) and ('*' in self.hosts or match[1].strip('[]').lower() in self.hosts)

    def own_page(self, origin: str, scheme: str, host: str) -> bool:
        origin = origin.rstrip('/')
        return origin in self.origins or origin.lower() == f'{scheme}://{host}'.lower()

    def may_connect(self, scope) -> bool:
        """Without a token, only this computer: a wrong start-up setting must not open the app to a network."""
        return bool(self.conf.access_token) or on_this_machine(scope)

    def right_token(self, scope, token: str) -> bool | None:
        """Whether the token is right, or None when this address has guessed wrong too often to be answered."""
        if not self.conf.access_token:
            return True
        caller, now = (scope.get('client') or ('',))[0], time.monotonic()
        tries = [t for t in self.wrong.get(caller, ()) if now - t < WRONG_WINDOW]
        if len(tries) >= MAX_WRONG:
            return None
        if hmac.compare_digest(token.encode(), self.conf.access_token.encode()):
            return True
        if token:  # a page that has not asked for the token yet sends none, and that is no guess
            if len(self.wrong) > 1000:
                self.wrong = {who: kept for who, kept in self.wrong.items() if now - kept[-1] < WRONG_WINDOW}
            self.wrong[caller] = [*tries, now]
            log.warning('A wrong access token came from %s', caller)
        return False

    def refusal(self, scope, headers: Headers) -> JSONResponse | None:
        if not self.known_host(headers.get('host', '')):
            return JSONResponse({'detail': 'Unknown host name. Add it to DI_ALLOWED_HOSTS.'}, 400)
        if not self.may_connect(scope):
            return JSONResponse({'detail': 'Set DI_ACCESS_TOKEN to use the app from another computer.'}, 403)
        if not scope['path'].startswith('/api/'):
            return None
        origin = headers.get('origin', '')
        allowed = origin.rstrip('/') in self.origins
        # Every browser the app supports says where a request comes from; Origin alone is left off some of them.
        elsewhere = headers.get('sec-fetch-site', '') in ('cross-site', 'same-site')
        if not allowed and (elsewhere or (origin and not self.own_page(origin, scope['scheme'], headers['host']))):
            return JSONResponse({'detail': 'Cross-origin requests are not allowed.'}, 403)
        right = self.right_token(scope, headers.get('authorization', '').removeprefix('Bearer '))
        if right is None:
            return JSONResponse({'detail': 'Too many wrong access tokens. Wait a minute, then try again.'}, 429)
        return None if right else JSONResponse({'detail': 'Access token required.'}, 401)

    def limit(self, path: str) -> int:
        if UPLOADS.fullmatch(path):
            return self.conf.max_upload_mb * MEGABYTE + FORM_EXTRA
        return FILE_LIMIT_BYTES + MEGABYTE if path == RECORDING else PLAIN_LIMIT


class Guarded:
    """The app behind its guard."""

    def __init__(self, app, guard: Guard):
        self.app, self.guard = app, guard

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        headers, path, started = Headers(scope=scope), scope['path'], False
        data = path.startswith('/api/')

        async def answer(message):
            nonlocal started
            if message['type'] == 'http.response.start':
                started = True
                out = MutableHeaders(scope=message)
                for name, value in EVERYWHERE.items():
                    out.setdefault(name, value)
                out.setdefault('Content-Security-Policy', DATA_POLICY if data else PAGE_POLICY)
                if data:
                    out.setdefault('Cache-Control', 'no-store')
            await send(message)

        limit, received = self.guard.limit(path), 0
        # Said in the page's own words by the app's error handling when it is raised while the body is being read.
        too_big = HTTPException(413, f'The request is larger than the {limit // MEGABYTE} MB this takes.')

        async def counted():
            nonlocal received
            message = await receive()
            received += len(message.get('body') or b'')
            if received > limit:
                raise too_big
            return message

        refused = self.guard.refusal(scope, headers)
        stated = headers.get('content-length', '')
        if refused is None and stated.isdecimal() and int(stated) > limit:
            refused = JSONResponse({'detail': too_big.detail}, 413)
        if refused is not None:
            return await refused(scope, receive, answer)
        try:
            await self.app(scope, counted, answer)
        except Exception:
            if not started:  # with the same headers as any answer, and nothing about the inside of the app
                sorry = 'Something went wrong in the app. Try again; the details are in its server log.'
                await JSONResponse({'detail': sorry}, 500)(scope, receive, answer)
            raise
