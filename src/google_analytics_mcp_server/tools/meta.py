"""Offline schema help and opt-in raw versioned dispatch."""

import json
import re
from importlib.resources import files
from typing import Any, Literal

from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult

from google_analytics_mcp_server import (
    capabilities,
    catalog,
    client,
    config,
    policy,
    render,
)
from google_analytics_mcp_server.config import ApiVersion
from google_analytics_mcp_server.registry import tool

NARROW_SCHEMA = 'Pass a longer fields path, describe a nested schema by its own name, or raise the budget.'


def fields_under(item: catalog.Method, path: str) -> list[dict[str, Any]]:
    """Select the request fields at or below a path, or all of them for *."""
    routes = capabilities.request_fields(item)
    if path == '*':
        return routes
    below = re.compile(re.escape(path) + r'(\.|\[|$)')
    found = [route for route in routes if below.match(route['path'])]
    if not found:
        top = dict.fromkeys(re.split(r'[.\[]', route['path'])[0] for route in routes)
        raise ToolError(
            f'{item.key} has no request field {path}. Top-level fields: {", ".join(top) or "none"}.'
        )
    return found


@tool()
def ga_describe_schema(
    name: str,
    api: Literal['admin', 'data'] | None = None,
    fields: str | None = None,
    *,
    api_version: ApiVersion = 'auto',
) -> CallToolResult:
    """Describe an API schema/method offline, without credentials or quota.

    Args:
        name: Schema (Audience, RunReportRequest), method (properties.runReport),
            or qualified identity such as admin:v1alpha:Audience. Use catalog to
            list all versioned methods and their native tools.
        api: Disambiguates shared short names such as NumericValue.
        fields: For a method, also list each request field under this path with its
            type and tool argument, e.g. funnelBreakdown; * lists all of them.
        api_version: Reviewed default or explicit version for schema fields.
    """
    if name == 'catalog':
        return render.result(capabilities.ledger(), advice=NARROW_SCHEMA)
    result = catalog.describe(name, api, api_version)
    if 'method' in result:
        service, version, identity = result['method'].split(':')
        item = catalog.method(service, identity, version)
        result['capabilities'] = capabilities.endpoint(item)
        if fields is not None:
            result['capabilities']['request_fields'] = fields_under(item, fields)
        example_schema = item.request_schema
        selected = item.version
    else:
        if fields is not None:
            raise ToolError(
                'fields needs the name of a method, such as properties.runReport.'
            )
        example_schema = result['name']
        service = result['api']
        selected = result['api_version']
    short = catalog.short_schema(example_schema or '')
    example = files('google_analytics_mcp_server').joinpath(
        'examples', f'{service}.json'
    )
    if example.is_file():
        examples = json.loads(example.read_text('utf-8')).get(short, [])
        result['examples'] = [
            entry for entry in examples if selected in entry['api_versions']
        ]
    return render.result(result, advice=NARROW_SCHEMA)


@tool(tier='mixed', feature='ENABLE_RAW_API')
def ga_call_api(
    api: Literal['admin', 'data'],
    api_version: Literal['v1beta', 'v1alpha'],
    method: str,
    params: dict[str, Any] | None = None,
    body: dict[str, Any] | None = None,
    confirm: bool = False,
) -> dict[str, Any]:
    """Call any pinned versioned method, preserving official fields and parameters.

    Requires GA_MCP_ENABLE_RAW_API=1. All method policies still apply, including
    chat enablement, access changes and destructive confirmation. No convenience
    defaults are injected. Explicit broad update masks also require confirmation.
    Args:
        api: admin or data.
        api_version: Explicit v1beta or v1alpha.
        method: Dotted discovery ID, e.g. properties.runReport.
        params: Official path/query names, including global query controls.
        body: Complete official request body, when supported.
        confirm: True only after user approval of an operation requiring it.
    """
    if not config.enabled('ENABLE_RAW_API') or config.read_only():
        raise ToolError('Raw dispatch is disabled by the current server profile.')
    item = catalog.method(api, method, api_version)
    return render.entity(
        client.execute(item, params, body, confirm=confirm),
        item,
        mutating=not policy.is_read(item),
    )
