import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / '.env')

LOOPBACK = ('127.0.0.1', 'localhost', '::1')
MIN_TOKEN = 16  # characters: a random token this long cannot be found by guessing


def _list(name):
    return tuple(x.strip() for x in os.getenv(name, '').split(',') if x.strip())


@dataclass(frozen=True)
class Settings:
    api_key: str = field(default=os.getenv('OPENAI_API_KEY', ''), repr=False)
    model: str = os.getenv('OPENAI_MODEL', 'gpt-5.4-mini')
    base_url: str = os.getenv('OPENAI_BASE_URL', 'https://api.openai.com/v1')
    host: str = os.getenv('DI_HOST', '127.0.0.1')
    port: int = int(os.getenv('DI_PORT', '8003'))
    data_dir: Path = Path(os.getenv('DI_DATA_DIR', str(ROOT / 'data'))).expanduser().resolve()
    max_upload_mb: int = 200
    max_files: int = 2000
    access_token: str = field(default=os.getenv('DI_ACCESS_TOKEN', ''), repr=False)
    # Host names the browser may use to reach the app. Blank: loopback names only,
    # or any name when an access token protects the API. Any other name or origin needs the token.
    allowed_hosts: tuple[str, ...] = _list('DI_ALLOWED_HOSTS')
    # Extra browser origins (e.g. https://payroll.example.com behind a TLS proxy).
    allowed_origins: tuple[str, ...] = _list('DI_ALLOWED_ORIGINS')

    def validate(self):
        origins = [urlparse(o).hostname for o in self.allowed_origins]
        if not self.access_token and any(h not in LOOPBACK for h in (self.host, *self.allowed_hosts, *origins)):
            raise ValueError('Set DI_ACCESS_TOKEN before exposing the app beyond loopback.')
        if self.access_token and len(self.access_token) < MIN_TOKEN:
            raise ValueError(f'DI_ACCESS_TOKEN is too short to be safe. Use at least {MIN_TOKEN} random characters.')
        url = urlparse(self.base_url)
        if url.username or url.password:
            raise ValueError('OPENAI_BASE_URL must not hold a user name or password.')
        if not url.hostname or not (url.scheme == 'https' or (url.scheme == 'http' and url.hostname in LOOPBACK)):
            raise ValueError('OPENAI_BASE_URL must use HTTPS or loopback HTTP.')

    def trusted_hosts(self):
        """Host header values accepted; blocks DNS-rebinding pages from reaching a token-less API."""
        if self.allowed_hosts:
            return [*self.allowed_hosts, *LOOPBACK]
        if self.access_token:
            return ['*']
        return [*LOOPBACK]


settings = Settings()
