"""Reporting adapters with explicit versions and complete official body support."""

import re
from typing import Any, Literal

from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult

from google_analytics_mcp_server import catalog, client, contracts, names, render
from google_analytics_mcp_server.config import ApiVersion, ResponseFormat
from google_analytics_mcp_server.registry import tool

# The text of a metadata entry; its other values are types and flags.
SEARCHED_FIELDS = (
    'apiName',
    'deprecatedApiNames',
    'uiName',
    'description',
    'category',
    'expression',
    'displayName',
    'conversionAction',
)
# Such as eventCount or averageCustomEvent:level[registered], but not the e of 2e3.
FIELD_IN_EXPRESSION = r'(?<![\w:])[A-Za-z][\w:]*(?:\[[^\]]*\])?'


def matches(field: dict[str, Any], search: str | None) -> bool:
    """Search the text of a metadata entry, but not its JSON keys."""
    if search is None:
        return True
    needle = search.casefold()
    for key in SEARCHED_FIELDS:
        value = field.get(key, '')
        for text in value if isinstance(value, list) else [value]:
            if needle in str(text).casefold():
                return True
    return False


def named_fields(body: dict[str, Any]) -> set[str]:
    """Collect the API names that a request uses, looking through expressions."""
    labels: set[str] = set()
    aliases: set[str] = set()
    computed: set[str] = set()

    def visit(value: Any) -> None:
        if isinstance(value, list):
            for child in value:
                visit(child)
        if not isinstance(value, dict):
            return
        if 'expression' in value or 'dimensionExpression' in value:
            # The name of a computed field is the caller's own, filters included.
            aliases.add(str(value.get('name')))
        for key, child in value.items():
            if key in {'name', 'fieldName'}:
                labels.add(str(child))
            elif key == 'dimensionName':
                computed.add(str(child))
            elif key == 'dimensionNames' and isinstance(child, list):
                computed.update(map(str, child))
            elif key == 'expression':
                computed.update(re.findall(FIELD_IN_EXPRESSION, str(child)))
            else:
                visit(child)

    visit(body)
    return (labels - aliases) | computed


def run(
    name: str,
    property: str,
    body: dict[str, Any],
    fmt: ResponseFormat,
    version: ApiVersion,
) -> CallToolResult:
    """Apply a method-specific adapter before the shared transport."""
    item = catalog.method('data', f'properties.{name}', version)
    params = {'property': names.property_name(property)}
    payload = contracts.report_body(item, body, params)
    return render.report_result(
        item, payload, client.execute(item, params, payload), fmt
    )


@tool()
def ga_run_report(
    property: str,
    metrics: list[str | dict[str, Any]] | None = None,
    dimensions: list[str | dict[str, Any]] | None = None,
    date_ranges: list[dict[str, Any]] | None = None,
    dimension_filter: dict[str, Any] | None = None,
    metric_filter: dict[str, Any] | None = None,
    order_bys: list[dict[str, Any]] | None = None,
    limit: int | None = None,
    offset: int | None = None,
    keep_empty_rows: bool | None = None,
    metric_aggregations: list[str] | None = None,
    comparisons: list[dict[str, Any]] | None = None,
    cohort_spec: dict[str, Any] | None = None,
    currency_code: str | None = None,
    conversion_spec: dict[str, Any] | None = None,
    body: dict[str, Any] | None = None,
    response_format: ResponseFormat = 'markdown',
    *,
    api_version: ApiVersion = 'auto',
) -> CallToolResult:
    """Run a GA4 report with named metrics/dimensions or a full official body.

    Defaults: 100 rows and 28daysAgo..yesterday, except cohort requests omit
    dateRanges. Use metadata and check_compatibility for valid field names.
    Alpha conversionSpec requires api_version=v1alpha. No parameter is silently
    overwritten: provide each field either in body or through its shortcut.

    Args:
        property: properties/N or its numeric ID.
        metrics: Names or full Metric objects; may instead be supplied in body.
        dimensions: Names or full Dimension objects.
        date_ranges: Explicit date ranges; incompatible with cohort_spec.
        dimension_filter: Official FilterExpression on dimensions.
        metric_filter: Official FilterExpression on metrics.
        order_bys: Official OrderBy objects.
        limit: Requested rows, default 100.
        offset: Starting row, default zero.
        keep_empty_rows: Preserve zero metric rows when supported.
        metric_aggregations: Requested totals/minima/maxima.
        comparisons: Official comparison definitions.
        cohort_spec: Cohort request; omit date_ranges.
        currency_code: Currency override.
        conversion_spec: Alpha conversion reporting options.
        body: Complete version-specific body, including fields without shortcuts.
        response_format: markdown, json or json_full.
        api_version: auto, v1beta or v1alpha.
    """
    payload = contracts.merge_body(
        body,
        metrics=contracts.dimensions_metrics(metrics),
        dimensions=contracts.dimensions_metrics(dimensions),
        dateRanges=date_ranges,
        dimensionFilter=dimension_filter,
        metricFilter=metric_filter,
        orderBys=order_bys,
        limit=limit,
        offset=offset,
        keepEmptyRows=keep_empty_rows,
        metricAggregations=metric_aggregations,
        comparisons=comparisons,
        cohortSpec=cohort_spec,
        currencyCode=currency_code,
        conversionSpec=conversion_spec,
    )
    return run('runReport', property, payload, response_format, api_version)


@tool()
def ga_run_realtime_report(
    property: str,
    metrics: list[str | dict[str, Any]] | None = None,
    dimensions: list[str | dict[str, Any]] | None = None,
    limit: int | None = None,
    body: dict[str, Any] | None = None,
    response_format: ResponseFormat = 'markdown',
    *,
    api_version: ApiVersion = 'auto',
) -> CallToolResult:
    """Run a realtime report. No offset pagination is supported.

    Args:
        property: properties/N or its numeric ID.
        metrics: Metric names or official Metric objects.
        dimensions: Dimension names or official Dimension objects.
        limit: Maximum rows, default 100.
        body: Full body for minuteRanges, filters, ordering, aggregation and quota.
        response_format: markdown, json or json_full.
        api_version: Published version or reviewed default.
    """
    payload = contracts.merge_body(
        body,
        metrics=contracts.dimensions_metrics(metrics),
        dimensions=contracts.dimensions_metrics(dimensions),
        limit=limit,
    )
    return run('runRealtimeReport', property, payload, response_format, api_version)


@tool()
def ga_run_pivot_report(
    property: str,
    body: dict[str, Any],
    response_format: ResponseFormat = 'markdown',
    *,
    api_version: ApiVersion = 'auto',
) -> CallToolResult:
    """Run a pivot report using the full official body.

    Each pivot has its own limit and offset; limits multiply against the row budget.
    Args:
        property: properties/N or its numeric ID.
        body: Dimensions, metrics, pivots and all other official request fields.
        response_format: markdown, json or json_full.
        api_version: Published version or reviewed default.
    """
    return run('runPivotReport', property, body, response_format, api_version)


@tool()
def ga_batch_run_reports(
    property: str,
    body: dict[str, Any],
    pivot: bool = False,
    response_format: ResponseFormat = 'markdown',
    *,
    api_version: ApiVersion = 'auto',
) -> CallToolResult:
    """Run up to five standard or pivot reports in one API request.

    Args:
        property: properties/N or its numeric ID.
        body: Official batch body containing requests, each with its own options.
        pivot: Select batchRunPivotReports instead of batchRunReports.
        response_format: markdown, json or json_full.
        api_version: Published version or reviewed default.
    """
    return run(
        'batchRunPivotReports' if pivot else 'batchRunReports',
        property,
        body,
        response_format,
        api_version,
    )


@tool()
def ga_run_funnel_report(
    property: str,
    body: dict[str, Any],
    response_format: ResponseFormat = 'markdown',
    *,
    api_version: ApiVersion = 'auto',
) -> CallToolResult:
    """Run an alpha funnel report; no offset pagination is supported.

    Args:
        property: properties/N or its numeric ID.
        body: Official Funnel request, including steps, breakdown and segments.
        response_format: markdown, json or json_full.
        api_version: auto or v1alpha for the pinned API surface.
    """
    return run('runFunnelReport', property, body, response_format, api_version)


@tool()
def ga_check_compatibility(
    property: str,
    body: dict[str, Any],
    search: str | None = None,
    response_format: ResponseFormat = 'markdown',
    *,
    api_version: ApiVersion = 'auto',
) -> CallToolResult:
    """Check compatibility of dimensions, metrics and filters before a report.

    Fails if the fields in body cannot be combined. Google answers with every field
    of the property; by default only those that body names are returned. To find
    fields that could be added, pass search, or compatibilityFilter in body.

    Args:
        property: properties/N or its numeric ID.
        body: Full CheckCompatibilityRequest; discover names with ga_get_metadata.
        search: Return the fields whose name, description or category has this text.
        response_format: json_full retains the entire unfiltered API response.
        api_version: Published version or reviewed default.
    """
    item = catalog.method('data', 'properties.checkCompatibility', api_version)
    response = client.execute(item, {'property': names.property_name(property)}, body)
    if response_format == 'json_full':
        return render.result(response)
    wanted = named_fields(body)
    everything = search is not None or 'compatibilityFilter' in body or not wanted
    selected: dict[str, dict[str, list[str]]] = {}
    returned: dict[str, int] = {}
    blocked: dict[str, list[str]] = {}
    listed: set[str] = set()
    for kind in ('dimension', 'metric'):
        entries = response.get(f'{kind}Compatibilities', [])
        returned[f'{kind}s'] = len(entries)
        groups = selected[f'{kind}s'] = {}
        for entry in entries:
            field = entry.get(f'{kind}Metadata', {})
            name = field.get('apiName', '')
            known = {name, *field.get('deprecatedApiNames', [])}
            listed |= known
            if matches(field, search) and (everything or known & wanted):
                state = entry.get('compatibility', 'COMPATIBILITY_UNSPECIFIED')
                groups.setdefault(state, []).append(name)
                if field.get('blockedReasons'):
                    blocked[name] = field['blockedReasons']
    metadata: dict[str, Any] = {
        'api_version': item.version,
        'fields_checked_by_google': returned,
    }
    if blocked:
        metadata['blocked_metrics'] = blocked
    # With a filter, Google leaves out the fields that do not pass it.
    if 'compatibilityFilter' not in body and (absent := sorted(wanted - listed)):
        metadata['not_in_response'] = absent
    rows = [
        {'fields': kind, 'compatibility': state, 'names': ', '.join(found)}
        for kind, groups in selected.items()
        for state, found in groups.items()
    ]
    return render.result(
        {**selected, '_mcp': metadata},
        markdown=f'{render.table(rows)}\n\n{render.json_text(metadata)}'
        if response_format == 'markdown'
        else None,
    )


@tool()
def ga_get_metadata(
    property: str,
    search: str | None = None,
    kind: Literal['all', 'dimensions', 'metrics', 'conversions'] = 'all',
    custom_only: bool = False,
    response_format: ResponseFormat = 'markdown',
    *,
    api_version: ApiVersion = 'auto',
) -> CallToolResult:
    """Discover report field names; property=0 requests universal metadata.

    Args:
        property: Property name/ID, optionally ending in /metadata.
        search: Case-insensitive text in a field's names, description or category.
        kind: all, dimensions, metrics or alpha conversions.
        custom_only: Return custom definitions only.
        response_format: json_full retains the entire unfiltered API response.
        api_version: Use v1alpha for conversion metadata; auto defaults to beta.
    """
    item = catalog.method('data', 'properties.getMetadata', api_version)
    if kind == 'conversions' and item.version != 'v1alpha':
        raise ToolError('Conversion metadata requires api_version=v1alpha.')
    prop = names.property_name(property.removesuffix('/metadata'))
    response = client.execute(item, {'name': f'{prop}/metadata'})
    if response_format == 'json_full':
        return render.result(response)
    selected: dict[str, Any] = {
        'api_version': item.version,
        'name': response.get('name', f'{prop}/metadata'),
    }
    for key, values in response.items():
        if not isinstance(values, list) or (kind != 'all' and key != kind):
            continue
        selected[key] = [
            v
            for v in values
            if (not custom_only or v.get('customDefinition')) and matches(v, search)
        ]
    return render.result(
        selected,
        markdown='\n\n'.join(
            f'{key}\n{render.table(value)}'
            for key, value in selected.items()
            if isinstance(value, list)
        )
        if response_format == 'markdown'
        else None,
    )
