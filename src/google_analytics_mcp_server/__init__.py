"""Google Analytics MCP server entry point."""

import argparse
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

_DISTRIBUTION = 'google-analytics-mcp-server'


def package_version() -> str:
    """Return the installed distribution version."""
    try:
        return version(_DISTRIBUTION)
    except PackageNotFoundError:
        return '0.2.1'


def main() -> None:
    """Serve MCP over stdio, or run ``login``.

    The server writes no application output to stdout; only ``login`` does.
    """
    parser = argparse.ArgumentParser(
        prog=_DISTRIBUTION,
        description='Serves the Google Analytics APIs over MCP on stdio.',
    )
    login_parser = parser.add_subparsers(dest='command').add_parser(
        'login', help='sign in to Google with your own OAuth client'
    )
    login_parser.add_argument(
        'client_file',
        nargs='?',
        type=Path,
        help='JSON of a Desktop app OAuth client; leave it out to sign in again',
    )
    login_parser.add_argument(
        '--scopes',
        help='comma-separated scopes to ask for, such as analytics.readonly, or all'
        ' (default: every scope but chat with a new client file, else those of the'
        ' last login)',
    )
    login_parser.add_argument(
        '--no-browser',
        action='store_true',
        help='print the sign-in link instead of opening the default browser',
    )
    args = parser.parse_args()

    if args.command == 'login':
        from google_analytics_mcp_server.login import login

        login(args.client_file, args.scopes, open_browser=not args.no_browser)
        return

    from google_analytics_mcp_server.server import run_server

    run_server()
