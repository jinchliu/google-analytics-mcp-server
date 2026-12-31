"""Finds the Google credentials that API calls run with.

No OAuth client ships with this package; every user brings their own. The first
of these that exists wins:

1. ``GOOGLE_APPLICATION_CREDENTIALS``, the standard variable.
2. ``CREDENTIALS_FILE``, written by ``google-analytics-mcp-server login``.
3. gcloud's Application Default Credentials (ADC) file.

``google.auth.default()`` handles 1 and 3, including their quota project.
"""

import os
import subprocess
import threading
from collections.abc import Collection
from pathlib import Path
from unittest.mock import patch

import google.auth
from google.auth import _cloud_sdk
from google.auth.credentials import Credentials
from google.auth.exceptions import DefaultCredentialsError, GoogleAuthError
from google.oauth2.credentials import Credentials as UserCredentials
from mcp.server.mcpserver.exceptions import ToolError

from google_analytics_mcp_server import config

PREFIX = 'https://www.googleapis.com/auth/'
BASE_SCOPES = ('analytics.readonly', 'analytics.edit', 'analytics.manage.users')
CHAT_SCOPE = 'analytics.chatbot.read'
# What ``login`` accepts, narrowest first, so that the first match for a method is
# the least access that lets it run.
LOGIN_SCOPES = tuple(
    PREFIX + name
    for name in (
        'analytics.readonly',
        'analytics.manage.users.readonly',
        'analytics.edit',
        'analytics.manage.users',
        CHAT_SCOPE,
    )
)
# Chat is experimental and off by default, so a login asks for its scope only when told.
DEFAULT_LOGIN_SCOPES = tuple(PREFIX + name for name in BASE_SCOPES)
EVERY_LOGIN_SCOPE = (*DEFAULT_LOGIN_SCOPES, PREFIX + CHAT_SCOPE)
EVERY_SCOPE = 'all'  # The value of --scopes that asks for EVERY_LOGIN_SCOPE.

# expanduser() rather than Path.home(), which raises when there is no home directory.
CREDENTIALS_FILE = Path(
    os.path.expanduser('~/.config/google-analytics-mcp-server/credentials.json')
)

# Google's one-page setup for a client that only its creator can sign in with.
PERSONAL_MODE_URL = 'https://console.cloud.google.com/auth/overview/personal'
ENABLE_API_URL = (
    'https://console.cloud.google.com/flows/enableapi'
    '?apiid=analyticsadmin.googleapis.com,analyticsdata.googleapis.com'
)
LOGIN_COMMAND = 'google-analytics-mcp-server login'
SETUP_HINT = (
    'The user sets this up once, in a browser and a terminal:\n'
    f'  1. Open {PERSONAL_MODE_URL}\n'
    '     with the Google account that has access to Google Analytics, create a\n'
    '     Desktop app client for an AI-powered agent and download its JSON.\n'
    '  2. Enable the Google Analytics Admin and Data APIs in the project that\n'
    '     step 1 created:\n'
    f'     {ENABLE_API_URL}\n'
    f'  3. Run: {LOGIN_COMMAND} PATH_TO_THAT_JSON\n'
    # A client that starts the server with uvx puts no command on the PATH.
    '     If the command is not found, put uvx in front of it:\n'
    f'     uvx {LOGIN_COMMAND} PATH_TO_THAT_JSON\n'
    'Other ways to sign in, such as a service account:\n'
    'https://github.com/jinchliu/google-analytics-mcp-server/blob/main/docs/'
    'authentication.md'
)

_lock = threading.Lock()
_credentials: Credentials | None = None
# The state of the credential files when _credentials was loaded.
_loaded_from: tuple[object, ...] | None = None


def _gcloud_output(command: list[str]) -> bytes:
    """Keep google-auth's project lookup subprocess off MCP's stdin."""
    return subprocess.check_output(
        command, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30
    )


def scopes() -> tuple[str, ...]:
    """Request chat scope from ADC only when the chat tool can be registered."""
    extra = (
        (CHAT_SCOPE,)
        if config.enabled('ENABLE_CHAT') and not config.read_only()
        else ()
    )
    return tuple(PREFIX + scope for scope in (*BASE_SCOPES, *extra))


def short(names: Collection[str]) -> str:
    """List scopes without their common prefix, as ``--scopes`` takes them."""
    return ','.join(name.removeprefix(PREFIX) for name in names)


def uses_variable() -> bool:
    """Whether the standard variable overrides a saved login."""
    return bool(os.environ.get('GOOGLE_APPLICATION_CREDENTIALS'))


def reason(error: GoogleAuthError) -> str:
    """Return the message of a google-auth error on its own, without a final period.

    ``str(error)`` would add the parsed response, and a server error may come with a
    whole HTML page as its message.
    """
    return str(error.args[0] if error.args else error)[:300].rstrip('.')


def _uses_login_file() -> bool:
    return not uses_variable() and CREDENTIALS_FILE.exists()


def _login_credentials() -> Credentials:
    """Read the file that the login command wrote.

    ``GOOGLE_CLOUD_QUOTA_PROJECT`` is not applied here: a login asks for no
    cloud-platform scope, so it uses the quota of the client's own project.
    """
    try:
        saved: Credentials = UserCredentials.from_authorized_user_file(  # type: ignore[no-untyped-call]
            str(CREDENTIALS_FILE)
        )
    except (OSError, ValueError) as error:
        raise ToolError(
            f'Cannot read the saved login in {CREDENTIALS_FILE}: {error}\n{SETUP_HINT}'
        ) from error
    return saved


def _default_credentials() -> Credentials:
    try:
        # The installed google-auth helper inherits stdin by default.
        # Patch only its project-lookup helper, not process-wide Popen.
        with patch(
            'google.auth._cloud_sdk._run_subprocess_ignore_stderr',
            _gcloud_output,
        ):
            found, _ = google.auth.default(scopes=scopes())
            return found
    except DefaultCredentialsError as error:
        if uses_variable():
            # A login would not help: the variable wins over it.
            raise ToolError(
                'GOOGLE_APPLICATION_CREDENTIALS selects the credentials, but they'
                f' cannot be used: {reason(error)}. Fix the file it names, or change'
                ' or remove the variable where this server is configured and restart'
                ' the server.'
            ) from error
        raise ToolError(f'No usable Google credentials. {SETUP_HINT}') from error
    except subprocess.TimeoutExpired as error:
        raise ToolError(
            'gcloud project lookup timed out. Set GOOGLE_CLOUD_PROJECT explicitly or repair the local gcloud setup.'
        ) from error


def _files_state() -> tuple[object, ...]:
    """Identify the files that credentials may come from, without reading them."""
    files = (
        [os.environ['GOOGLE_APPLICATION_CREDENTIALS']]
        if uses_variable()
        else [
            CREDENTIALS_FILE,
            _cloud_sdk.get_application_default_credentials_path(),  # type: ignore[no-untyped-call]
        ]
    )
    state: list[object] = []
    for file in files:
        try:
            found = os.stat(file)
        except OSError:
            state.append(None)
        else:
            state.append((found.st_ino, found.st_mtime_ns, found.st_size))
    return tuple(state)


def changed() -> bool:
    """Whether a login since the credentials were loaded may have replaced them."""
    return _loaded_from is not None and _loaded_from != _files_state()


def credentials() -> Credentials:
    """Load credentials on the first permitted API request, or after ``forget()``."""
    global _credentials, _loaded_from
    with _lock:
        if _credentials is None:
            # Taken first, so that a login during the load counts as a change.
            _loaded_from = _files_state()
            _credentials = (
                _login_credentials() if _uses_login_file() else _default_credentials()
            )
        return _credentials


def forget() -> None:
    """Drop the loaded credentials, so that the next call reads them again."""
    global _credentials, _loaded_from
    with _lock:
        _credentials = _loaded_from = None


def renew_hint(accepted: Collection[str] = (), *, new_client: bool = False) -> str:
    """Explain how to renew the credentials now in use.

    Args:
        accepted: Scopes of which the failed method needs one. The hint then adds the
            narrowest of them to the scopes in use, instead of asking for all, so
            that a limited login is not widened further than the call needs.
        new_client: Whether the OAuth client itself no longer works, so that logging
            in again with it would fail too.
    """
    needed = [scope for scope in LOGIN_SCOPES if scope in accepted][:1]
    if uses_variable():
        extra = f' with {short(needed)} granted' if needed else ''
        return (
            'GOOGLE_APPLICATION_CREDENTIALS selects the credentials: renew or replace'
            f' the file it names{extra}, then retry.'
        )
    steps = 'Log in again, then retry'
    if new_client:
        steps = (
            f'The OAuth client no longer works. Open {PERSONAL_MODE_URL}, create a'
            ' Desktop app client and download its JSON. Log in with it, then retry'
        )
    if _uses_login_file():
        command = LOGIN_COMMAND
        if new_client:
            command += ' PATH_TO_THAT_JSON'
        current = getattr(_credentials, 'scopes', None) or ()
        wanted = [s for s in LOGIN_SCOPES if s in current or s in needed]
        # A login keeps the scopes of its client, but a new client has none yet.
        if wanted and (needed or new_client):
            command += f' --scopes {short(wanted)}'
    else:
        # cloud-platform unlocks nothing in Google Analytics, but gcloud rejects a
        # login without it, and other quota projects need it.
        wanted = [*dict.fromkeys((*scopes(), *needed)), PREFIX + 'cloud-platform']
        command = (
            'gcloud auth application-default login'
            f' --client-id-file=YOUR_DESKTOP_CLIENT.json --scopes={",".join(wanted)}'
        )
        steps += (
            '. This replaces all scopes in the gcloud credentials file, so add the'
            ' scopes that other applications, such as a Tag Manager server, use from it'
        )
    return f'{steps}:\n  {command}'
