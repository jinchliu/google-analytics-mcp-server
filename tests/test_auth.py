"""Credential precedence, lazy lookup and stdin-isolated gcloud discovery."""

import json
import subprocess
from unittest.mock import Mock

import google.auth
import pytest
from google.auth.credentials import AnonymousCredentials
from google.auth.exceptions import DefaultCredentialsError
from mcp.server.mcpserver.exceptions import ToolError

from google_analytics_mcp_server import auth

READONLY, EDIT = auth.BASE_SCOPES[:2]
DEFAULT = google.auth.default  # Before conftest's offline guard replaces it.
SAVED = {
    'type': 'authorized_user',
    'client_id': 'id',
    'client_secret': 'secret',
    'refresh_token': 'refresh',
    'scopes': [auth.PREFIX + READONLY],
}


@pytest.fixture
def adc(monkeypatch):
    default = Mock(side_effect=lambda scopes: (AnonymousCredentials(), None))
    monkeypatch.setattr(google.auth, 'default', default)
    return default


def save(path, content):
    path.parent.mkdir(parents=True)
    path.write_text(content)


def test_credentials_are_lazy_cached_and_scoped(monkeypatch):
    credentials = AnonymousCredentials()
    default = Mock(return_value=(credentials, 'synthetic-project'))
    monkeypatch.setattr(google.auth, 'default', default)
    assert auth._credentials is None
    assert auth.credentials() is credentials
    assert auth.credentials() is credentials
    default.assert_called_once_with(scopes=auth.scopes())
    assert len(auth.scopes()) == 3


def test_chat_scope_is_only_requested_for_enabled_writable_profile(monkeypatch):
    assert not any('chatbot' in scope for scope in auth.scopes())
    monkeypatch.setenv('GA_MCP_ENABLE_CHAT', 'true')
    assert any('chatbot' in scope for scope in auth.scopes())
    monkeypatch.setenv('GA_MCP_READ_ONLY', '1')
    assert not any('chatbot' in scope for scope in auth.scopes())


@pytest.mark.parametrize(
    'error,hint',
    [
        (DefaultCredentialsError('missing'), 'No usable Google credentials'),
        (subprocess.TimeoutExpired('gcloud', 30), 'timed out'),
    ],
)
def test_failed_credentials_offer_setup_and_restore_helper(error, hint, monkeypatch):
    from google.auth import _cloud_sdk

    original = _cloud_sdk._run_subprocess_ignore_stderr
    monkeypatch.setattr(google.auth, 'default', Mock(side_effect=error))
    with pytest.raises(ToolError, match=hint):
        auth.credentials()
    assert _cloud_sdk._run_subprocess_ignore_stderr is original
    assert auth._credentials is None


def test_gcloud_lookup_never_inherits_mcp_stdin(monkeypatch):
    check_output = Mock(return_value=b'synthetic-project')
    monkeypatch.setattr(subprocess, 'check_output', check_output)
    assert (
        auth._gcloud_output(['gcloud', 'config', 'get', 'project'])
        == b'synthetic-project'
    )
    check_output.assert_called_once_with(
        ['gcloud', 'config', 'get', 'project'],
        stdin=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=30,
    )


def test_missing_credentials_give_the_setup_steps(monkeypatch):
    missing = Mock(side_effect=DefaultCredentialsError('none'))
    monkeypatch.setattr(google.auth, 'default', missing)
    with pytest.raises(ToolError) as info:
        auth.credentials()
    for step in (
        auth.PERSONAL_MODE_URL,
        auth.ENABLE_API_URL,
        f'Run: {auth.LOGIN_COMMAND} ',
        f'uvx {auth.LOGIN_COMMAND} ',
    ):
        assert step in str(info.value)


def test_a_saved_login_wins_over_gcloud(adc, login_file, monkeypatch):
    # The quota project needs a cloud-platform scope that a login does not have.
    monkeypatch.setenv('GOOGLE_CLOUD_QUOTA_PROJECT', 'other-project')
    save(login_file, json.dumps(SAVED))
    credentials = auth.credentials()
    assert credentials.refresh_token == 'refresh'
    assert credentials.scopes == SAVED['scopes']
    assert credentials.quota_project_id is None
    assert credentials.expired
    adc.assert_not_called()


def test_the_standard_variable_wins_over_a_saved_login(adc, login_file, monkeypatch):
    monkeypatch.setenv('GOOGLE_APPLICATION_CREDENTIALS', '/key.json')
    save(login_file, json.dumps(SAVED))
    auth.credentials()
    adc.assert_called_once_with(scopes=auth.scopes())
    # Neither login command changes that file, so the hint names no command.
    hint = auth.renew_hint([auth.PREFIX + EDIT])
    assert 'the file it names with analytics.edit granted' in hint
    assert 'login' not in hint


@pytest.mark.parametrize(
    'content,reason',
    [(None, 'was not found'), ('not json', 'is not a valid json file')],
)
def test_an_unusable_variable_is_named_instead_of_a_login(
    content, reason, login_file, tmp_path, monkeypatch
):
    key = tmp_path / 'key.json'
    if content is not None:
        key.write_text(content)
    monkeypatch.setattr(google.auth, 'default', DEFAULT)
    monkeypatch.setenv('GOOGLE_APPLICATION_CREDENTIALS', str(key))
    # A saved login changes nothing while the variable is set.
    save(login_file, json.dumps(SAVED))
    with pytest.raises(ToolError) as info:
        auth.credentials()
    message = str(info.value)
    assert 'GOOGLE_APPLICATION_CREDENTIALS' in message
    assert f'File {key} {reason}' in message
    assert auth.LOGIN_COMMAND not in message


@pytest.mark.parametrize('content', ['', '{}', 'not json'])
def test_a_broken_login_file_says_which_file(login_file, content):
    save(login_file, content)
    with pytest.raises(ToolError, match='Cannot read the saved login') as info:
        auth.credentials()
    assert str(login_file) in str(info.value)


def test_a_new_login_is_read_after_forgetting_the_old_one(adc, login_file):
    first = auth.credentials()
    save(login_file, json.dumps(SAVED))
    assert auth.credentials() is first
    auth.forget()
    assert auth.credentials().refresh_token == 'refresh'


@pytest.mark.parametrize(
    'accepted,expected',
    [
        ((), ''),
        ((EDIT,), ' --scopes analytics.readonly,analytics.edit'),
        # The narrowest accepted scope is enough; write access is not suggested.
        (
            ('analytics.manage.users', 'analytics.manage.users.readonly'),
            ' --scopes analytics.readonly,analytics.manage.users.readonly',
        ),
    ],
)
def test_renewing_a_login_adds_only_the_scope_a_call_needs(
    login_file, accepted, expected
):
    save(login_file, json.dumps(SAVED))
    auth.credentials()
    hint = auth.renew_hint([auth.PREFIX + scope for scope in accepted])
    assert hint.splitlines()[-1].strip() == auth.LOGIN_COMMAND + expected


def test_renewing_gcloud_credentials_keeps_the_scope_gcloud_requires():
    hint = auth.renew_hint([auth.PREFIX + auth.CHAT_SCOPE])
    requested = hint.rpartition('--scopes=')[2].split(',')
    assert requested == [
        *auth.EVERY_LOGIN_SCOPE,
        auth.PREFIX + 'cloud-platform',
    ]
    # The command replaces the scopes that other applications use from the same file.
    assert 'add the scopes that other applications' in hint


def test_replacing_a_client_keeps_a_limited_login_limited(login_file):
    save(login_file, json.dumps(SAVED))
    auth.credentials()
    hint = auth.renew_hint(new_client=True)
    assert auth.PERSONAL_MODE_URL in hint
    assert hint.splitlines()[-1].strip() == (
        f'{auth.LOGIN_COMMAND} PATH_TO_THAT_JSON --scopes {READONLY}'
    )


@pytest.mark.parametrize(
    'variable,name',
    [
        (None, 'credentials.json'),
        ('GOOGLE_APPLICATION_CREDENTIALS', 'key.json'),
        ('CLOUDSDK_CONFIG', 'application_default_credentials.json'),
    ],
)
def test_a_changed_credentials_file_is_noticed(
    variable, name, adc, login_file, monkeypatch
):
    path = login_file.with_name(name)
    if variable:
        folder = variable == 'CLOUDSDK_CONFIG'
        monkeypatch.setenv(variable, str(path.parent if folder else path))
    assert not auth.changed()
    auth.credentials()
    assert not auth.changed()
    save(path, json.dumps(SAVED))
    assert auth.changed()
    auth.forget()
    auth.credentials()
    assert not auth.changed()
