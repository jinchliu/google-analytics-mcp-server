"""One authorized execution path with policy, serialization and bounded retries."""

import http.client
import json
import random
import threading
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httplib2
from google.auth.exceptions import RefreshError, TransportError
from google_auth_httplib2 import AuthorizedHttp
from googleapiclient.discovery import build_from_document, fix_method_name, key2param
from googleapiclient.errors import HttpError
from mcp.server.mcpserver.exceptions import ToolError

from google_analytics_mcp_server import (
    auth,
    catalog,
    config,
    contracts,
    package_version,
    policy,
)
from google_analytics_mcp_server.capabilities import TRANSPORT_OVERRIDES
from google_analytics_mcp_server.catalog import Method

# OAuth errors that another login with the same client cannot fix.
UNUSABLE_CLIENT = {'deleted_client', 'disabled_client', 'invalid_client'}

_lock = threading.RLock()
_services: dict[tuple[str, str], Any] = {}


class _SendOnce(httplib2.HTTPSConnectionWithTimeout):  # type: ignore[misc]
    """A connection that reports a missing answer instead of asking again.

    httplib2 takes these two errors for a stale connection and sends the request
    once more, whatever its method and httplib2.RETRIES.
    """

    def getresponse(self) -> Any:
        try:
            return super().getresponse()
        except (http.client.BadStatusLine, http.client.ResponseNotReady) as error:
            raise ConnectionError(str(error)) from error


class _WriteTransport:
    """Sends an API request at most once, on a connection of its own.

    A kept connection may have gone stale, and without the resend a write on it
    would fail for no reason. Token refreshes inside the wrapped transport keep
    the resend, because they change nothing in Analytics.
    """

    def __init__(self, transport: Any) -> None:
        self._transport = transport

    def request(self, *args: Any, **kwargs: Any) -> Any:
        self._transport.close()
        try:
            return self._transport.request(*args, connection_type=_SendOnce, **kwargs)
        finally:
            # Reads keep the resend, so they must not reuse this connection.
            self._transport.close()


def service(item: Method) -> Any:
    """Build the exact vendored service while holding the transport lock."""
    if auth.changed():
        _forget_credentials()
    key = (item.api, item.version)
    if key not in _services:
        transport = httplib2.Http(timeout=config.positive_int('HTTP_TIMEOUT', 60))
        _services[key] = build_from_document(
            json.dumps(catalog.document(*key)),
            http=AuthorizedHttp(auth.credentials(), http=transport),
        )
    return _services[key]


def _forget_credentials() -> None:
    """Drop the services and their credentials, so a new login needs no restart."""
    with _lock:
        _services.clear()
        auth.forget()


def _refresh_failure(error: RefreshError) -> str:
    """Explain why Google issued no access token, and what helps."""
    message = f'Google credentials could not refresh: {auth.reason(error)}.'
    if error.retryable:
        return f'{message} Retry in a minute; no new login is needed.'
    # google-auth puts the OAuth error code first.
    code = auth.reason(error).partition(':')[0]
    hint = auth.renew_hint(new_client=code in UNUSABLE_CLIENT)
    _forget_credentials()
    return f'{message} {hint}'


def execute(
    item: Method,
    params: dict[str, Any] | None = None,
    body: dict[str, Any] | None = None,
    *,
    confirm: bool = False,
) -> dict[str, Any]:
    """Send a validated request; native and raw calls both enter here."""
    config.validate_settings()
    wire_params = dict(params or {})
    policy.guard(item, wire_params, body, confirm)
    available = {
        **catalog.document(item.api, item.version).get('parameters', {}),
        **item.parameters,
    }
    unknown = set(wire_params) - set(available)
    if unknown:
        raise ToolError(
            f'{item.key} has no query/path parameter: {", ".join(sorted(unknown))}.'
        )
    if set(wire_params) & TRANSPORT_OVERRIDES:
        raise ToolError(
            'Authentication and upload transport overrides are not supported; configure credentials on the server.'
        )
    if wire_params.get('alt', 'json') != 'json':
        raise ToolError('MCP responses require alt=json.')
    for key, spec in item.parameters.items():
        if spec.get('required') and key not in wire_params:
            raise ToolError(f'{item.key} requires parameter {key}.')
    wire_params = {
        k: contracts.validate(
            v,
            {'type': 'array', 'items': available[k]}
            if available[k].get('repeated')
            else available[k],
            item,
            k,
        )
        for k, v in wire_params.items()
    }
    for key in item.path_parameters:
        contracts.path_value(wire_params[key], key)
    if body is not None and not item.request_schema:
        raise ToolError(f'{item.id} does not accept a body.')
    if item.request_schema:
        body = contracts.validate(
            body if body is not None else {}, {'$ref': item.request_schema}, item
        )
        contracts.enforce_request(item, body, wire_params)
    # Run the policy on the exact normalized payload that is about to be sent.
    policy.guard(item, wire_params, body, confirm)
    with _lock:
        try:
            resource = service(item)
            for part in item.resource.split('.'):
                resource = getattr(resource, fix_method_name(part))()
            kwargs = {key2param(k): v for k, v in wire_params.items()}
            if body is not None:
                kwargs['body'] = body
            request = getattr(resource, fix_method_name(item.name))(**kwargs)
            request.headers['user-agent'] = (
                f'google-analytics-mcp-server/{package_version()}'
            )
            return _send(request, item)
        except RefreshError as error:
            raise ToolError(_refresh_failure(error)) from error
        except (TypeError, ValueError) as error:
            raise ToolError(f'{item.key}: {error}') from error
        except (
            OSError,
            http.client.HTTPException,
            httplib2.HttpLib2Error,
            TransportError,
        ) as error:
            hint = (
                ''
                if policy.is_read(item)
                else ' The outcome may be unknown; inspect the target before repeating this mutation.'
            )
            raise ToolError(
                f'Network request to {catalog.SERVICES[item.api]}.googleapis.com failed: {error}.{hint}'
            ) from error


def _retry_delay(error: HttpError, attempt: int) -> float:
    value = error.resp.get('retry-after')
    if value:
        try:
            return max(0.0, float(value))
        except ValueError:
            try:
                return max(
                    0.0,
                    (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds(),
                )
            except ValueError, TypeError:
                pass
    return min(16.0, 2.0**attempt + random.random())


def _retry_limit(error: HttpError, item: Method) -> int:
    if not policy.is_read(item):
        return 0
    status = int(error.resp.status)
    text = error.content.decode('utf-8', errors='replace').lower()
    if status in {429, 403}:
        if any(
            word in text
            for word in (
                'token',
                'daily',
                'per day',
                'per hour',
                'threshold',
                'server error',
            )
        ):
            return 0
        if 'concurrent' in text:
            return 3
        if item.api == 'admin' and any(
            word in text for word in ('ratelimitexceeded', 'rate limit', 'per minute')
        ):
            return 5
        return 0
    if 500 <= status < 600:
        return 1 if item.api == 'data' or item.name == 'runAccessReport' else 3
    return 0


def _send(request: Any, item: Method) -> dict[str, Any]:
    transport = request.http if policy.is_read(item) else _WriteTransport(request.http)
    attempt = 0
    while True:
        try:
            response = request.execute(http=transport, num_retries=0)
            return response if isinstance(response, dict) else {'response': response}
        except HttpError as error:
            if attempt < _retry_limit(error, item):
                delay = _retry_delay(error, attempt)
                if delay <= 30:
                    time.sleep(delay)
                    attempt += 1
                    continue
            message = error.content.decode('utf-8', errors='replace')
            try:
                data = json.loads(message).get('error', {})
                message = data.get('message', message)
            except json.JSONDecodeError, AttributeError:
                pass
            hints = ''
            lower = error.content.decode('utf-8', errors='replace').lower()
            # Match Google's wording, not just 'scope': custom dimensions have a scope
            # too, and a bad one must not send the user to log in again.
            if error.resp.status == 403 and (
                'access_token_scope_insufficient' in lower
                or 'insufficient authentication scopes' in lower
            ):
                needed = item.spec.get('scopes', [])
                hints = (
                    f' Required scopes (one of): {needed}. {auth.renew_hint(needed)}'
                )
                _forget_credentials()
            elif 'service_disabled' in lower or 'accessnotconfigured' in lower:
                # Google's message links to the right project, so add no link that
                # leaves the choice of project to the user.
                hints = (
                    f' Enable {catalog.SERVICES[item.api]}.googleapis.com on the project named in the error.'
                    ' No new login is needed.'
                    ' With gcloud credentials, GOOGLE_CLOUD_QUOTA_PROJECT can name a project that has it enabled.'
                )
            elif error.resp.status == 403:
                hints = ' Check the account/property role and any Analytics 360 or preview eligibility.'
            elif error.resp.status == 400:
                hints = ' Inspect ga_describe_schema; report dimensions/metrics can be checked with ga_get_metadata and ga_check_compatibility.'
            elif error.resp.status == 404:
                hints = ' Copy an existing resource name from ga_list.'
            elif error.resp.status == 429:
                hints = ' Do not retry exhausted or unknown quotas. Hourly quotas refresh within an hour, not necessarily at a whole-hour boundary.'
            if error.resp.status >= 500 and not policy.is_read(item):
                hints += ' The mutation was not retried. Its outcome may be unknown; inspect the target before repeating it.'
            raise ToolError(
                f'{item.key}: HTTP {error.resp.status}: {message}.{hints}'
            ) from error
