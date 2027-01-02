"""Loaded before every test: the app's settings start from their defaults, not from this computer's .env, and the app
that app/main.py makes when it is imported keeps its data in a temporary folder.

Without this a test would use the owner's own endpoint and open the owner's own data, and a test that forgets to set a
key could make a paid call.
"""

import atexit
import os
import shutil
import tempfile
from unittest import mock

for name in [n for n in os.environ if n.startswith(('OPENAI_', 'DI_'))]:
    del os.environ[name]
os.environ['DI_DATA_DIR'] = tempfile.mkdtemp(prefix='document-agent-tests-')
atexit.register(shutil.rmtree, os.environ['DI_DATA_DIR'], ignore_errors=True)

with mock.patch('dotenv.load_dotenv'):  # app/config.py reads .env once, when it is first imported
    import app.config  # noqa: F401
