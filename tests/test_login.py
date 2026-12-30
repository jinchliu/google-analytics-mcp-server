"""The login command, with Google replaced at the browser and HTTP level."""

import base64
import hashlib
import json
import socket
import stat
import sys
import threading
import webbrowser
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import ProxyHandler, build_opener

import pytest
import requests
from google_auth_oauthlib import flow

from google_analytics_mcp_server import auth, main
from google_analytics_mcp_server import login as login_module

CLIENT = {'client_id': '1-a.apps.googleusercontent.com', 'client_secret': 'shh'}
OTHER_CLIENT = {'client_id': '2-b.apps.googleusercontent.com', 'client_secret': 'psst'}
READONLY = 'analytics.readonly'
# Taken at import, before conftest's offline guard replaces them.
CONNECT, CREATE_CONNECTION = socket.socket.connect, socket.create_connection


class FakeGoogle:
    """Answers the consent page and the token endpoint."""

    def __init__(self):
        self.granted = None
        self.error = None
        self.consent = {}
        self.exchange = {}

    def open(self, url, **kwargs):
        """Stand in for the browser: consent, then follow the redirect."""
        self.consent = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        answer = {'state': self.consent['state']}
        answer |= {'error': self.error} if self.error else {'code': 'the-code'}
        target = f'{self.consent["redirect_uri"]}?{urlencode(answer)}'
        browser = build_opener(ProxyHandler({}))
        threading.Thread(
            target=lambda: browser.open(target).read(), daemon=True
        ).start()

    def send(self, adapter, request, **kwargs):
        """Stand in for the network: the token endpoint."""
        assert request.url == 'https://oauth2.googleapis.com/token'
        self.exchange = {k: v[0] for k, v in parse_qs(request.body).items()}
        scope = self.consent['scope'] if self.granted is None else self.granted
        response = requests.Response()
        response.status_code = 200
        response.request = request
        response._content = json.dumps(
            {
                'access_token': 'access',
                'refresh_token': 'refresh',
                'expires_in': 3599,
                'token_type': 'Bearer',
                'scope': scope,
            }
        ).encode()
        return response


def loopback_only(connection, address):
    """Let the fake browser reach the login's own server, and nothing else."""
    assert address[0] == '127.0.0.1', 'Offline tests must not access the network.'
    return CONNECT(connection, address)


@pytest.fixture
def google(monkeypatch, login_file):
    fake = FakeGoogle()
    monkeypatch.setenv('OAUTHLIB_RELAX_TOKEN_SCOPE', '')  # login sets it; undo after
    monkeypatch.setattr(webbrowser, 'get', lambda browser=None: fake)
    monkeypatch.setattr(socket.socket, 'connect', loopback_only)
    monkeypatch.setattr(socket, 'create_connection', CREATE_CONNECTION)
    monkeypatch.setattr(
        requests.adapters.HTTPAdapter, 'send', lambda *a, **k: fake.send(*a, **k)
    )
    return fake


def full(*names):
    """Write scopes the way Google does."""
    return [auth.PREFIX + name for name in names]


@pytest.fixture
def client_file(tmp_path):
    path = tmp_path / 'client.json'
    path.write_text(json.dumps({'installed': CLIENT}))
    return path


@pytest.fixture
def run(monkeypatch):
    def run_login(*args):
        monkeypatch.setattr(
            sys, 'argv', ['google-analytics-mcp-server', 'login', *args]
        )
        main()

    return run_login


def test_login_saves_a_private_file_and_checks_it(
    google, http, run, client_file, login_file, capsys
):
    http.queue({'accounts': [{'name': 'accounts/1'}, {'name': 'accounts/2'}]})
    run(str(client_file))

    assert json.loads(login_file.read_text()) == {
        'type': 'authorized_user',
        **CLIENT,
        'refresh_token': 'refresh',
        'scopes': list(auth.DEFAULT_LOGIN_SCOPES),
    }
    if sys.platform != 'win32':
        assert stat.S_IMODE(login_file.stat().st_mode) == 0o600
    assert [p.name for p in login_file.parent.iterdir()] == [login_file.name]
    assert auth.credentials().refresh_token == 'refresh'
    # Each API is enabled on its own, so each one is called.
    admin, data = (urlsplit(request.uri) for request in http.requests)
    assert (admin.netloc, admin.path) == (
        'analyticsadmin.googleapis.com',
        '/v1beta/accounts',
    )
    assert (data.netloc, data.path) == (
        'analyticsdata.googleapis.com',
        '/v1beta/properties/0/metadata',
    )
    output = capsys.readouterr().out
    assert 'accounts you can reach: 2\n' in output
    assert 'Data API: ready' in output


def test_login_uses_loopback_and_pkce(google, http, run, client_file):
    run(str(client_file))
    assert google.consent['redirect_uri'].startswith('http://127.0.0.1:')
    assert google.consent['access_type'] == 'offline'
    assert google.consent['scope'].split() == list(auth.DEFAULT_LOGIN_SCOPES)
    assert 'chatbot' not in google.consent['scope']
    assert 'cloud-platform' not in google.consent['scope']
    digest = hashlib.sha256(google.exchange['code_verifier'].encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip('=')
    assert google.consent['code_challenge_method'] == 'S256'
    assert google.consent['code_challenge'] == challenge


def test_the_link_is_printed_only_on_request(
    google, http, run, client_file, monkeypatch, capsys
):
    run(str(client_file))
    output = capsys.readouterr().out
    assert '--no-browser' in output
    assert 'https://accounts.google.com' not in output

    def no_browser(browser=None):
        raise webbrowser.Error

    def visit_link(text):
        google.open(text.split()[-1])

    monkeypatch.setattr(webbrowser, 'get', no_browser)
    with pytest.raises(SystemExit, match='--no-browser'):
        run()
    monkeypatch.setattr(flow, 'print', visit_link, raising=False)
    google.consent = {}
    run('--no-browser')
    assert google.consent['client_id'] == CLIENT['client_id']
    assert 'Signed in' in capsys.readouterr().out


def test_a_second_login_needs_no_client_file(google, http, run, client_file):
    run(str(client_file))
    client_file.unlink()
    run('--scopes', READONLY)
    assert google.consent['client_id'] == CLIENT['client_id']
    assert google.consent['scope'] == auth.PREFIX + READONLY


def test_signing_in_again_does_not_change_the_scopes(
    google, http, run, client_file, capsys
):
    run(str(client_file), '--scopes', READONLY)
    assert 'same scopes as last time' not in capsys.readouterr().out
    run()
    assert google.consent['scope'] == auth.PREFIX + READONLY
    assert 'same scopes as last time: analytics.readonly' in capsys.readouterr().out
    run('--scopes', 'all')
    assert google.consent['scope'].split() == list(auth.EVERY_LOGIN_SCOPE)
    assert 'chatbot' in google.consent['scope']
    capsys.readouterr()
    run()
    assert set(google.consent['scope'].split()) == set(auth.EVERY_LOGIN_SCOPE)
    assert 'same scopes as last time' in capsys.readouterr().out


@pytest.mark.parametrize('other_login_between', [False, True])
def test_passing_the_same_client_again_does_not_widen_the_scopes(
    google, http, run, client_file, tmp_path, capsys, other_login_between
):
    run(str(client_file), '--scopes', READONLY)
    if other_login_between:
        other = tmp_path / 'other.json'
        other.write_text(json.dumps({'installed': OTHER_CLIENT}))
        run(str(other))
        assert google.consent['scope'].split() == list(auth.DEFAULT_LOGIN_SCOPES)
    capsys.readouterr()
    # Google's JSON lists no scopes, so they have to come from the last login.
    run(str(client_file))
    assert google.consent['client_id'] == CLIENT['client_id']
    assert google.consent['scope'] == auth.PREFIX + READONLY
    assert 'same scopes as last time: analytics.readonly' in capsys.readouterr().out


def test_another_client_does_not_lose_the_previous_one(
    google, http, run, client_file, login_file, capsys
):
    run(str(client_file), '--scopes', READONLY)
    client_file.write_text(json.dumps({'installed': OTHER_CLIENT}))
    run(str(client_file))
    assert json.loads(login_file.read_text())['client_id'] == OTHER_CLIENT['client_id']

    kept = login_file.with_name('client-1-a.json')
    assert f'login "{kept}"' in capsys.readouterr().out
    assert json.loads(kept.read_text()) == {
        'installed': {**CLIENT, 'scopes': full(READONLY)}
    }
    if sys.platform != 'win32':
        assert stat.S_IMODE(kept.stat().st_mode) == 0o600

    # The printed command switches back, with the scopes that client had.
    run(str(kept))
    assert google.consent['client_id'] == CLIENT['client_id']
    assert google.consent['scope'] == auth.PREFIX + READONLY
    assert login_file.with_name('client-2-b.json').exists()


@pytest.mark.parametrize(
    'content',
    [
        # What google-tag-manager-mcp saves: a replaced client, and its login.
        {'installed': {**CLIENT, 'scopes': full('tagmanager.readonly')}},
        {
            'type': 'authorized_user',
            **CLIENT,
            'refresh_token': 'gtm-refresh',
            'scopes': full('tagmanager.readonly'),
        },
    ],
)
def test_a_client_saved_by_the_tag_manager_server_can_be_reused(
    google, http, run, client_file, login_file, content
):
    client_file.write_text(json.dumps(content))
    run(str(client_file))
    assert google.consent['client_id'] == CLIENT['client_id']
    assert google.consent['scope'].split() == list(auth.DEFAULT_LOGIN_SCOPES)
    assert 'gtm-refresh' not in login_file.read_text()
    assert json.loads(client_file.read_text()) == content


def test_the_same_client_is_not_kept_twice(google, http, run, client_file, login_file):
    for _ in range(2):
        run(str(client_file))
    assert [p.name for p in login_file.parent.iterdir()] == [login_file.name]


def test_a_broken_login_file_can_be_replaced(
    google, http, run, client_file, login_file
):
    login_file.parent.mkdir()
    login_file.write_text('not json')
    run(str(client_file))
    assert json.loads(login_file.read_text())['client_id'] == CLIENT['client_id']


def test_a_home_relative_path_works_without_a_shell(
    google, http, run, client_file, tmp_path, monkeypatch
):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('USERPROFILE', str(tmp_path))
    run(f'~/{client_file.name}')
    assert google.consent['client_id'] == CLIENT['client_id']


def test_a_failed_save_leaves_no_secrets_behind(
    google, run, client_file, login_file, monkeypatch
):
    def locked(source, target):
        raise PermissionError(13, 'Permission denied')

    monkeypatch.setattr(login_module.os, 'replace', locked)
    with pytest.raises(SystemExit, match='cannot write .*: Permission denied'):
        run(str(client_file))
    assert list(login_file.parent.iterdir()) == []


def test_only_granted_scopes_are_saved(
    google, http, run, client_file, login_file, capsys
):
    google.granted = auth.PREFIX + READONLY
    run(str(client_file))
    assert json.loads(login_file.read_text())['scopes'] == full(READONLY)
    output = capsys.readouterr().out
    assert 'Not granted' in output
    assert 'sign in with --scopes' in output


def test_a_failed_login_keeps_the_previous_one(google, http, run, client_file):
    run(str(client_file))
    before = auth.CREDENTIALS_FILE.read_text()
    google.error = 'access_denied'
    with pytest.raises(SystemExit, match='Login failed: .*access_denied'):
        run()
    google.error, google.granted = None, 'openid'
    with pytest.raises(SystemExit, match='no Google Analytics scope was granted'):
        run()
    assert auth.CREDENTIALS_FILE.read_text() == before


def test_disabled_apis_are_all_reported_after_saving(
    google, http, run, client_file, login_file
):
    for name in ('Admin', 'Data'):
        error = {
            'code': 403,
            'message': f'Google Analytics {name} API has not been used in project 1.'
            f' Enable it by visiting https://console.developers.google.com/{name}',
            'status': 'PERMISSION_DENIED',
            'details': [{'reason': 'SERVICE_DISABLED'}],
        }
        http.queue({'error': error}, 403)
    with pytest.raises(SystemExit) as info:
        run(str(client_file))
    message = str(info.value)
    assert message.startswith('NOT READY YET: the login is saved')
    assert 'Analytics Admin API has not' in message
    assert 'Analytics Data API has not' in message
    # The general link asks which project to use, and a wrong pick changes nothing.
    assert auth.ENABLE_API_URL not in message
    assert 'No new login is needed' in message
    assert login_file.exists()


def test_apis_outside_the_granted_scopes_are_not_called(
    google, http, run, client_file, capsys
):
    run(str(client_file), '--scopes', 'analytics.edit')
    assert [urlsplit(request.uri).netloc for request in http.requests] == [
        'analyticsadmin.googleapis.com'
    ]
    assert 'Data API: not checked' in capsys.readouterr().out


def test_a_long_account_list_is_not_reported_as_complete(
    google, http, run, client_file, capsys
):
    http.queue({'accounts': [{'name': 'accounts/1'}], 'nextPageToken': 'next'})
    run(str(client_file))
    assert 'accounts you can reach: 1 or more' in capsys.readouterr().out


def test_the_standard_variable_is_pointed_out(
    google, run, client_file, monkeypatch, capsys
):
    monkeypatch.setenv('GOOGLE_APPLICATION_CREDENTIALS', '/key.json')
    run(str(client_file))
    assert 'wins over this login' in capsys.readouterr().out


def test_no_answer_from_the_browser_mentions_personal_mode(
    google, run, client_file, monkeypatch
):
    monkeypatch.setattr(google, 'open', lambda url, **kwargs: None)
    monkeypatch.setattr(login_module, 'TIMEOUT_SECONDS', 0.05)
    with pytest.raises(SystemExit, match='client_user_mismatch'):
        run(str(client_file))


def test_no_client_yet_gives_the_setup_steps(login_file, run):
    with pytest.raises(SystemExit) as info:
        run()
    assert auth.PERSONAL_MODE_URL in str(info.value)


@pytest.mark.parametrize(
    ('content', 'message'),
    [
        ({'web': CLIENT}, 'Web application client'),
        ({'type': 'service_account'}, 'not the JSON of a Desktop app'),
        ({'installed': {'client_id': 'x'}}, 'not the JSON of a Desktop app'),
        ([], 'not the JSON of a Desktop app'),
    ],
)
def test_the_wrong_json_is_explained(login_file, run, client_file, content, message):
    client_file.write_text(json.dumps(content))
    with pytest.raises(SystemExit, match=message):
        run(str(client_file))


def test_unreadable_files_and_unknown_scopes_are_explained(login_file, run, tmp_path):
    with pytest.raises(SystemExit, match='cannot read .*missing.json'):
        run(str(tmp_path / 'missing.json'))
    with pytest.raises(SystemExit, match='unknown scopes: analytics.nope'):
        run('--scopes', 'analytics.nope')
    with pytest.raises(SystemExit, match='none given'):
        run('--scopes', '')
