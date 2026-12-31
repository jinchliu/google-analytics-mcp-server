"""Checks on server.json, the entry this project publishes to the MCP Registry."""

import json
import tomllib
from importlib.metadata import PackageNotFoundError
from pathlib import Path

import pytest

import google_analytics_mcp_server as package

ROOT = Path(__file__).parent.parent


@pytest.fixture(scope='module')
def entry():
    return json.loads((ROOT / 'server.json').read_text(encoding='utf-8'))


@pytest.fixture(scope='module')
def project():
    pyproject = (ROOT / 'pyproject.toml').read_text(encoding='utf-8')
    return tomllib.loads(pyproject)['project']


def test_versions_match_pyproject(entry, project, monkeypatch):
    # The registry never lets a published version change, so a stale number here
    # either fails the release or points the entry at the wrong PyPI version.
    [published] = entry['packages']
    assert entry['version'] == project['version']
    assert published['version'] == project['version']

    def not_installed(name):
        raise PackageNotFoundError(name)

    monkeypatch.setattr(package, 'version', not_installed)
    assert package.package_version() == project['version']


def test_package_and_description_match_pyproject(entry, project):
    [published] = entry['packages']
    assert published['identifier'] == project['name']
    assert entry['description'] == project['description']
    # The registry rejects a longer one.
    assert len(entry['description']) <= 100


def test_readme_carries_the_ownership_marker(entry):
    # The registry looks for this text in the README that PyPI shows.
    readme = (ROOT / 'README.md').read_text(encoding='utf-8')
    assert f'<!-- mcp-name: {entry["name"]} -->' in readme
