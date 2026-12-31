"""Schema help stays within the output limit and leads to the details."""

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from google_analytics_mcp_server import capabilities, catalog
from google_analytics_mcp_server.tools.meta import ga_describe_schema

FUNNEL = 'properties.runFunnelReport'


@pytest.mark.parametrize('item', catalog.methods(), ids=lambda item: item.key)
def test_every_method_fits_the_default_limit(item):
    described = ga_describe_schema(item.id, item.api, api_version=item.version)
    result = described.structured_content
    assert result['method'] == item.key
    assert 'request_fields' not in result['capabilities']


@pytest.mark.parametrize('api', catalog.SERVICES)
@pytest.mark.parametrize('version', catalog.VERSIONS)
def test_every_schema_fits_the_default_limit(api, version):
    for name in catalog.document(api, version)['schemas']:
        described = ga_describe_schema(name, api, api_version=version)
        assert described.structured_content['name'] == name


def test_catalog_fits_the_default_limit_and_lists_every_method_once():
    ledger = ga_describe_schema('catalog').structured_content
    listed = [
        (tool, key, version)
        for tool, entry in ledger['tools'].items()
        for key, versions in entry['methods'].items()
        for version in versions
    ]
    assert sorted(listed) == sorted(
        (item.owner, item.logical_key, item.version) for item in catalog.methods()
    )
    for entry in ledger['tools'].values():
        for key, versions in entry['methods'].items():
            assert versions[0] == catalog.routes()[key]['default_version']


def test_catalog_states_the_availability_of_each_tool(monkeypatch):
    monkeypatch.setenv('GA_MCP_READ_ONLY', '1')
    tools = ga_describe_schema('catalog').structured_content['tools']
    for item in catalog.methods():
        for key, value in capabilities.availability(item).items():
            assert tools[item.owner][key] == value


def test_request_fields_are_listed_on_request():
    item = catalog.method('data', 'properties.runReport')
    every = ga_describe_schema(item.id, fields='*').structured_content
    routes = capabilities.request_fields(item)
    assert every['capabilities']['request_fields'] == routes
    some = ga_describe_schema(item.id, fields='metrics').structured_content
    paths = [route['path'] for route in some['capabilities']['request_fields']]
    # metricFilter and metricAggregations start with the same letters.
    assert set(paths) == {
        'metrics[].name',
        'metrics[].expression',
        'metrics[].invisible',
    }


def test_large_field_lists_can_be_narrowed():
    with pytest.raises(ToolError, match='longer fields path'):
        ga_describe_schema(FUNNEL, fields='*')
    described = ga_describe_schema(FUNNEL, fields='funnel.steps')
    assert described.structured_content['capabilities']['request_fields']


@pytest.mark.parametrize(
    'name,fields,message',
    [
        (FUNNEL, 'steps', 'Top-level fields: .*funnelBreakdown'),
        ('data:v1beta:RunReportRequest', '*', 'name of a method'),
    ],
)
def test_wrong_field_paths_say_what_exists(name, fields, message):
    with pytest.raises(ToolError, match=message):
        ga_describe_schema(name, fields=fields)
