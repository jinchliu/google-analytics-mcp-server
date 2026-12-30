"""The ``login`` command: signs in to Google without gcloud.

Runs in the user's terminal, never inside the server, so printing to stdout is
fine here. The OAuth client is the user's own; its id and secret are saved next
to the refresh token, which lets a later login do without the JSON file.
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import webbrowser
from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Any, NoReturn

from google_auth_oauthlib.flow import InstalledAppFlow, WSGITimeoutError
from mcp.server.mcpserver.exceptions import ToolError
from oauthlib.oauth2 import OAuth2Error

from google_analytics_mcp_server import auth, catalog, client

TIMEOUT_SECONDS = 300
# The link runs to ten lines in a terminal, so it is shown only on request.
BROWSER_PROMPT = (
    'Opening your browser to sign in to Google...\n'
    '  A Personal mode client accepts only the account that created it.\n'
    '  No window, or the wrong browser? Press Ctrl-C and add --no-browser for a link.\n'
)
LINK_PROMPT = 'Open this link on this computer to sign in to Google:\n\n{url}\n'
SUCCESS_PAGE = 'Signed in. You can close this tab and return to the terminal.'


def _fail(message: str) -> NoReturn:
    raise SystemExit(f'Login failed: {message}')


def parse_scopes(text: str) -> list[str]:
    """Turn ``--scopes`` into full scope URLs; ``all`` includes the chat scope."""
    if text.strip() == auth.EVERY_SCOPE:
        return list(auth.EVERY_LOGIN_SCOPE)
    names = [name.strip().removeprefix(auth.PREFIX) for name in text.split(',')]
    scopes = [auth.PREFIX + name for name in names if name]
    unknown = [scope for scope in scopes if scope not in auth.LOGIN_SCOPES]
    if unknown or not scopes:
        _fail(
            f'unknown scopes: {auth.short(unknown) or "none given"}.'
            f' Choose from: {auth.EVERY_SCOPE},{auth.short(auth.LOGIN_SCOPES)}'
        )
    return scopes


def _kept_client(client_id: str) -> Path:
    """Where ``keep_replaced_client`` keeps a client."""
    name = client_id.removesuffix('.apps.googleusercontent.com')
    return auth.CREDENTIALS_FILE.with_name(f'client-{name}.json')


def _analytics_scopes(client: dict[str, Any]) -> list[str]:
    saved = client.get('scopes', ())
    return [scope for scope in auth.LOGIN_SCOPES if scope in saved]


def _last_scopes(client_id: str) -> list[str]:
    """Find the scopes of the last login with a client, or none if it is new."""
    for path in (auth.CREDENTIALS_FILE, _kept_client(client_id)):
        try:
            content = json.loads(path.read_text(encoding='utf-8'))
            client = content.get('installed', content)
            if client['client_id'] == client_id:
                return _analytics_scopes(client)
        except OSError, ValueError, KeyError, TypeError, AttributeError:
            continue
    return []


def read_client(path: Path | None) -> tuple[str, str, list[str]]:
    """Read the OAuth client from ``path`` or the last login.

    Besides the JSON from Google, ``path`` may be a file that a login saved, here or
    in google-tag-manager-mcp: Google offers the JSON only once, so that may be the
    only copy left. Only the client is taken from it, never the refresh token.

    Returns:
        The client's id, its secret and the scopes to ask for by default: those in
        ``path``, else those of the last login with the client, else the default
        ones. The JSON from Google lists no scopes.
    """
    if path is not None:
        # Not every shell expands ~, and an agent may start this without one.
        path = Path(os.path.expanduser(path))
    source = path or auth.CREDENTIALS_FILE
    if path is None and not source.exists():
        _fail(f'no OAuth client yet.\n{auth.SETUP_HINT}')
    try:
        content = json.loads(source.read_text(encoding='utf-8'))
        if path is not None and 'web' in content:
            _fail(f'{path} is a Web application client; create a Desktop app client.')
        saved = path is None or content.get('type') == 'authorized_user'
        found = content if saved else content['installed']
        client_id, client_secret = found['client_id'], found['client_secret']
        scopes = _analytics_scopes(found) or _last_scopes(client_id)
        return client_id, client_secret, scopes or list(auth.DEFAULT_LOGIN_SCOPES)
    except OSError as error:
        _fail(f'cannot read {source}: {error.strerror}')
    except ValueError, KeyError, TypeError, AttributeError:
        _fail(f'{source} is not the JSON of a Desktop app OAuth client.')


def authorize(
    client_id: str, client_secret: str, scopes: Sequence[str], *, open_browser: bool
) -> Any:
    """Run the browser sign-in and return the resulting credentials."""
    # Google lets people untick scopes, and oauthlib raises when it gets fewer
    # than it asked for. login() reports the missing ones instead.
    os.environ['OAUTHLIB_RELAX_TOKEN_SCOPE'] = '1'
    flow = InstalledAppFlow.from_client_config(
        {
            'installed': {
                'client_id': client_id,
                'client_secret': client_secret,
                'auth_uri': 'https://accounts.google.com/o/oauth2/v2/auth',
                'token_uri': 'https://oauth2.googleapis.com/token',
            }
        },
        scopes,
    )
    try:
        return flow.run_local_server(
            host='127.0.0.1',
            port=0,
            open_browser=open_browser,
            authorization_prompt_message=(
                BROWSER_PROMPT if open_browser else LINK_PROMPT
            ),
            success_message=SUCCESS_PAGE,
            timeout_seconds=TIMEOUT_SECONDS,
            # Always offers the account chooser, and always returns a refresh token.
            prompt='select_account consent',
        )
    except WSGITimeoutError:
        _fail(
            f'no answer from the browser within {TIMEOUT_SECONDS // 60} minutes. If'
            ' Google showed client_user_mismatch, the client is in Personal mode and'
            ' only the account that created it can sign in.'
        )
    except webbrowser.Error:
        _fail('no browser found. Add --no-browser to get a link instead.')
    except KeyboardInterrupt:
        _fail('cancelled.')
    except (OAuth2Error, OSError) as error:
        _fail(str(error))


def save(path: Path, content: dict[str, Any]) -> None:
    """Write a JSON file that only the current user can read."""
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # mkstemp() creates the file with mode 0600; replace() keeps that mode and
        # leaves the previous login intact if anything before it fails.
        descriptor, temporary = tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(descriptor, 'w', encoding='utf-8') as file:
                json.dump(content, file, indent=2)
            os.replace(temporary, path)
        except BaseException:
            # The file holds secrets, and nothing else would ever remove it.
            with contextlib.suppress(OSError):
                os.unlink(temporary)
            raise
    except OSError as error:
        _fail(f'cannot write {path}: {error.strerror}')


def keep_replaced_client(new_client_id: str) -> Path | None:
    """Keep the client of the last login if another one is about to replace it.

    Google offers the JSON of a client only once, and the user may have deleted it.
    The copy looks like that JSON plus the scopes, so ``login`` accepts it. It
    leaves out the refresh token, which would stay valid in a forgotten file.

    Returns:
        The path of the copy, or None if there was nothing to keep.
    """
    try:
        last = json.loads(auth.CREDENTIALS_FILE.read_text(encoding='utf-8'))
        kept = {
            'client_id': last['client_id'],
            'client_secret': last['client_secret'],
            'scopes': last.get('scopes', auth.DEFAULT_LOGIN_SCOPES),
        }
    except OSError, ValueError, KeyError, TypeError:
        return None
    if kept['client_id'] == new_client_id:
        return None
    path = _kept_client(kept['client_id'])
    save(path, {'installed': kept})
    return path


def check(granted: Collection[str]) -> None:
    """Call both APIs once, since each has to be enabled on its own.

    Calls that the granted scopes do not allow are skipped. The Data API is asked for
    the metadata common to all properties, which needs no property of the user's.
    """
    calls = (
        ('Admin', 'admin', 'accounts.list', {'pageSize': 200}),
        (
            'Data',
            'data',
            'properties.getMetadata',
            {'name': 'properties/0/metadata', 'fields': 'name'},
        ),
    )
    problems = []
    for label, api, identity, params in calls:
        method = catalog.method(api, identity)
        if not set(method.spec['scopes']) & set(granted):
            print(f'{label} API: not checked, the granted scopes do not cover it.')
            continue
        try:
            found = client.execute(method, params)
        except ToolError as error:
            problems.append(str(error))
            continue
        if api == 'admin':
            more = ' or more' if found.get('nextPageToken') else ''
            count = f'{len(found.get("accounts", []))}{more}'
            print(f'Google Analytics accounts you can reach: {count}')
        else:
            print(f'{label} API: ready for reports.')
    if problems:
        raise SystemExit(
            'NOT READY YET: the login is saved, but these test calls failed.\n\n'
            + '\n\n'.join(problems)
        )


def login(
    client_file: Path | None, scopes: str | None, *, open_browser: bool = True
) -> None:
    """Sign in, save the credentials and check them against both APIs."""
    if isinstance(sys.stdout, io.TextIOWrapper):
        # Shows the prompt at once when an agent runs this through a pipe.
        sys.stdout.reconfigure(line_buffering=True)

    chosen = None if scopes is None else parse_scopes(scopes)
    client_id, client_secret, default_scopes = read_client(client_file)
    wanted = chosen or default_scopes
    if chosen is None and set(wanted) != set(auth.DEFAULT_LOGIN_SCOPES):
        print(
            f'Asking for the same scopes as last time: {auth.short(wanted)}\n'
            '  To change them, add --scopes.'
        )
    credentials = authorize(client_id, client_secret, wanted, open_browser=open_browser)

    # Only the granted scopes: google-auth warns on every refresh that returns fewer.
    granted_scopes = set(credentials.granted_scopes or wanted)
    granted = [scope for scope in wanted if scope in granted_scopes]
    if not granted:
        _fail(
            'no Google Analytics scope was granted. Tick the boxes on the consent page.'
        )
    kept = keep_replaced_client(client_id)
    save(
        auth.CREDENTIALS_FILE,
        {
            'type': 'authorized_user',
            'client_id': client_id,
            'client_secret': client_secret,
            'refresh_token': credentials.refresh_token,
            'scopes': granted,
        },
    )
    print(f'Signed in. Saved to {auth.CREDENTIALS_FILE}')
    if kept:
        print(
            'This replaced the login of another OAuth client. To switch back, run:\n'
            f'  {auth.LOGIN_COMMAND} "{kept}"'
        )
    missing = [scope for scope in wanted if scope not in granted]
    if missing:
        print(
            f'Not granted, so the tools that need them will fail: {auth.short(missing)}\n'
            '  To be asked for them again, sign in with --scopes.'
        )

    if auth.uses_variable():
        print('GOOGLE_APPLICATION_CREDENTIALS is set and wins over this login.')
        return
    check(granted)
    print('If your MCP client is already running, restart it to use this login.')
