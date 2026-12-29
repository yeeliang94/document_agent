"""The door every request passes (app/guard.py) and the start-up settings that open it."""

import logging

import pytest
from fastapi.testclient import TestClient

from app import guard
from app.config import Settings
from app.guard import NoSearches
from app.main import create_app

from helpers import LOCAL, create_job

TOKEN = 'a-token-long-enough-to-be-safe'
SIGNED_IN = {'Authorization': f'Bearer {TOKEN}'}


def test_unknown_host_is_rejected_without_token(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path, api_key='')), base_url='http://attacker.example') as client:
        assert client.get('/api/jobs').status_code == 400
        assert client.get('/').status_code == 400
    for host in ('http://localhost:8003', 'http://[::1]:8003'):
        with TestClient(create_app(Settings(data_dir=tmp_path, api_key='')), base_url=host) as client:
            assert client.get('/api/jobs').status_code == 200, host


def test_allowed_hosts_and_token_open_other_host_names(tmp_path):
    settings = Settings(data_dir=tmp_path, api_key='', allowed_hosts=('payroll.internal',), access_token=TOKEN)
    with TestClient(create_app(settings), base_url='http://payroll.internal', headers=SIGNED_IN) as client:
        assert client.get('/api/jobs').status_code == 200
    settings = Settings(data_dir=tmp_path, api_key='', host='0.0.0.0', access_token=TOKEN)
    with TestClient(create_app(settings), base_url='http://10.0.0.5') as client:
        assert client.get('/api/jobs').status_code == 401
        assert client.get('/api/jobs', headers=SIGNED_IN).status_code == 200


def test_non_ascii_token_is_refused_not_a_server_error(tmp_path):
    settings = Settings(data_dir=tmp_path, api_key='', access_token=TOKEN)
    with TestClient(create_app(settings), base_url=LOCAL) as client:
        response = client.get('/api/jobs', headers={'Authorization': 'Bearer pässwörd'.encode()})
        assert response.status_code == 401


def test_extra_origin_is_allowed_only_when_configured(tmp_path):
    origin = {'Origin': 'https://payroll.example.com'}
    with TestClient(create_app(Settings(data_dir=tmp_path, api_key='')), base_url=LOCAL) as client:
        assert client.get('/api/jobs', headers=origin).status_code == 403
    settings = Settings(data_dir=tmp_path, api_key='', allowed_origins=('https://payroll.example.com/',), access_token=TOKEN)
    with TestClient(create_app(settings), base_url=LOCAL, headers=SIGNED_IN) as client:
        assert client.get('/api/jobs', headers=origin).status_code == 200


@pytest.mark.parametrize(
    'url,ok',
    [
        ('http://localhost.evil.com/v1', False),
        ('http://127.0.0.1.nip.io/v1', False),
        ('http://localhost:11434/v1', True),
        ('https://gateway.example.com/v1', True),
    ],
)
def test_base_url_must_be_https_or_real_loopback(url, ok):
    settings = Settings(base_url=url)
    if ok:
        settings.validate()
    else:
        with pytest.raises(ValueError):
            settings.validate()


def app_client(tmp_path, base_url=LOCAL, caller='127.0.0.1', headers=None, **settings):
    app = create_app(Settings(data_dir=tmp_path, api_key='', **settings))
    return TestClient(app, base_url=base_url, client=(caller, 50000), headers=headers, raise_server_exceptions=False)


@pytest.mark.parametrize(
    'exposed',
    [
        {'host': '0.0.0.0'},
        {'allowed_hosts': ('payroll.internal',)},
        {'allowed_hosts': ('*',)},
        {'allowed_origins': ('https://payroll.example.com',)},
    ],
)
def test_every_way_of_opening_the_app_to_others_needs_a_long_token(exposed):
    with pytest.raises(ValueError, match='DI_ACCESS_TOKEN'):
        Settings(**exposed).validate()
    with pytest.raises(ValueError, match='too short'):
        Settings(**exposed, access_token='s3cret').validate()
    Settings(**exposed, access_token=TOKEN).validate()


def test_without_a_token_only_this_computer_is_answered_however_the_server_was_started(tmp_path):
    # As under "uvicorn --host 0.0.0.0" or in a container, where the settings still say loopback.
    for caller, code in (('192.168.1.50', 403), ('::ffff:192.168.1.50', 403), ('127.0.0.1', 200), ('::1', 200)):
        with app_client(tmp_path, caller=caller) as client:
            assert client.get('/api/jobs').status_code == code, caller
            assert client.get('/').status_code == code, caller
    with app_client(tmp_path, caller='192.168.1.50', access_token=TOKEN, headers=SIGNED_IN) as client:
        assert client.get('/api/jobs').status_code == 200
        assert client.get('/health/readiness').json() == {'app': 'document-intelligence', 'ready': True}  # no pid


def test_another_website_is_refused_even_when_it_names_no_origin(tmp_path):
    with app_client(tmp_path) as client:
        for site in ('cross-site', 'same-site'):
            assert client.get('/api/jobs', headers={'Sec-Fetch-Site': site}).status_code == 403
        for site in ('same-origin', 'none'):
            assert client.get('/api/jobs', headers={'Sec-Fetch-Site': site}).status_code == 200
        for host in ('evil@localhost', 'localhost/evil', 'localhost.', '127.1', ''):
            assert client.get('/api/jobs', headers={'Host': host}).status_code == 400, host


def test_every_answer_carries_the_browser_protections_refusals_and_faults_included(tmp_path, monkeypatch):
    with app_client(tmp_path, access_token=TOKEN) as client:
        page = client.get('/')
        refused = client.get('/api/jobs')
        unknown = client.get('/', headers={'Host': 'evil@example'})
        monkeypatch.setattr(client.app.state.store, 'summaries', lambda: 1 / 0)
        fault = client.get('/api/jobs', headers=SIGNED_IN)
    assert [r.status_code for r in (page, refused, unknown, fault)] == [200, 401, 400, 500]
    for answer in (page, refused, unknown, fault):
        assert answer.headers['x-frame-options'] == 'DENY' and answer.headers['x-content-type-options'] == 'nosniff'
        assert "frame-ancestors 'none'" in answer.headers['content-security-policy']
    assert "script-src 'self';" in page.headers['content-security-policy']  # no inline script can run
    assert refused.headers['cache-control'] == 'no-store'
    assert 'ZeroDivision' not in fault.text and 'server log' in fault.json()['detail']


def test_the_api_describes_itself_to_no_one(tmp_path):
    with app_client(tmp_path) as client:
        assert [client.get(p).status_code for p in ('/docs', '/redoc', '/openapi.json')] == [404, 404, 404]


def test_guessing_the_token_is_slow_and_never_locks_anyone_out(tmp_path, monkeypatch, caplog):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(guard.asyncio, 'sleep', sleep)
    with app_client(tmp_path, access_token=TOKEN) as client:
        assert client.get('/api/jobs').status_code == 401 and waits == []  # a page that has not asked for it yet
        assert client.get('/api/jobs', headers={'Authorization': 'Bearer wrong'}).status_code == 401
        assert waits == [guard.WRONG_WAIT] and 'A wrong access token came from 127.0.0.1' in caplog.text
        assert client.get('/api/jobs', headers=SIGNED_IN).status_code == 200


def test_behind_a_proxy_that_adds_https_the_app_s_own_page_can_write(tmp_path):
    settings = {'access_token': TOKEN, 'allowed_hosts': ('Payroll.Internal',)}
    with app_client(tmp_path, 'http://payroll.internal', caller='10.0.0.9', headers=SIGNED_IN, **settings) as client:
        page = {'Origin': 'https://payroll.internal', 'Sec-Fetch-Site': 'same-origin'}
        assert client.post('/api/playbooks', json={'name': 'Month end'}, headers=page).status_code == 201
        assert client.post('/api/playbooks', json={'name': 'x'}, headers={'Origin': 'https://evil.example'}).status_code == 403


def test_a_request_too_large_is_refused_while_it_arrives_not_after(tmp_path):
    sent = []

    def endless():
        while len(sent) < 100:  # 100 MB, with no length stated
            sent.append(1)
            yield b' ' * 1024**2

    with app_client(tmp_path, max_upload_mb=1) as client:
        assert client.post('/api/clients/suggest', content=b' ' * 9 * 1024**2).status_code == 413  # by its stated length
        form = {'Content-Type': 'multipart/form-data; boundary=x'}
        for path in ('/api/clients/suggest', '/api/jobs', '/api/intake/inspect'):
            answer = client.post(path, content=endless(), headers=form if path != '/api/clients/suggest' else {})
            assert answer.status_code == 413 and 'larger than' in answer.json()['detail'], path
            sent.clear()


def test_an_event_number_too_large_for_the_database_is_an_ordinary_refusal(tmp_path):
    with app_client(tmp_path) as client:
        job = create_job(client)['id']
        for name in ('after', 'before'):
            assert client.get(f'/api/jobs/{job}/events?{name}={10**26}').status_code == 422


def test_an_upload_that_fails_says_nothing_about_this_computer(tmp_path):
    with app_client(tmp_path) as client:
        answer = client.post('/api/jobs', data={'playbook_id': 'payroll', 'instructions': 'x'}, files=[('files', ('n' * 300 + '.txt', b'x'))])
        assert answer.status_code == 400 and str(tmp_path) not in answer.text and 'Errno' not in answer.text


def test_a_run_takes_as_many_files_as_the_app_says(tmp_path):
    with app_client(tmp_path) as client:  # the web framework alone stops at 1,000
        files = [('files', (f'f{n}.txt', b'x')) for n in range(1100)]
        assert client.post('/api/intake/inspect', files=files).json()['total_files'] == 1100


def test_the_access_log_leaves_out_what_was_searched_for():
    record = logging.LogRecord('uvicorn.access', 20, '', 0, '%s - "%s %s HTTP/%s" %d', ('1.2.3.4:5', 'GET', '/api/jobs/1/find?q=Jane+salary', '1.1', 200), None)
    assert NoSearches().filter(record) and record.getMessage() == '1.2.3.4:5 - "GET /api/jobs/1/find HTTP/1.1" 200'


def test_the_keys_never_show_when_the_settings_are_printed():
    assert 'sk-1' not in repr(Settings(api_key='sk-1')) and TOKEN not in repr(Settings(access_token=TOKEN))
    with pytest.raises(ValueError, match='password'):
        Settings(base_url='https://me:secret@gateway.example.com/v1').validate()
