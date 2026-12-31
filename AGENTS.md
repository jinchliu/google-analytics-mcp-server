# google-analytics-mcp-server

MCP server for the Google Analytics Admin and Data APIs. Read `ARCHITECTURE.md` before adding a tool or changing how requests are sent, retried or confirmed, and update it when a design decision changes.

## Commands

```bash
# Install
uv sync --locked

# Test: everything offline, or one file
uv run pytest
uv run pytest tests/test_client.py

# Lint, format and types
uv run ruff check && uv run ruff format --check && uv run mypy

# Compare the bundled API documents with the live ones; --write refreshes snapshots and hashes
uv run python scripts/update_discovery.py --check

# Sign in, once, for calls to the real API
uv run google-analytics-mcp-server login path/to/client_secret_XXX.json

# Read-only tests against the real API
uv run pytest tests/e2e --live --property=PROPERTY_ID

# After packaging changes: check the installed wheel, offline
uv build --clear
uv run --isolated --no-project --with dist/*.whl python -I scripts/check_wheel.py
```

## Conventions

- Send API calls through `client.execute`, which applies the policy, the lock and the retries.
- Raise `ToolError` for anything the model should read. The SDK hides the message of every other exception.
- Keep the server's stdout for MCP messages and send diagnostics to stderr.
- `README.md` is for a wide audience: keep it to benefits and steps, for any MCP client. Technical detail goes in `docs/` or `ARCHITECTURE.md`. It is also the PyPI page, so its links are absolute.
- List a new tool in the table in `README.md`, with a `*` if it requires confirmation.
- A release needs one version in `pyproject.toml`, `uv.lock`, `server.json` (twice there) and the fallback in `__init__.py`. Pushing the `v*` tag publishes to PyPI, then to the MCP Registry.

## Real data

- Publish, change MCP host configuration or mutate real Analytics data only on user instruction.
- Live tests require explicit authorization of targets, principals, operations and retained grants. For tests that write, follow the steps in `uv run python -m tests.e2e.sandbox --help`, or the same for `advanced`, `access` and `account_access`. Never replay a started sandbox case.

## Gotchas

- A new API method needs an entry in `discovery/routes.json` with its tool and default version, or the catalog refuses to load.
- A saved login bypasses `google.auth.default`. Offline tests and dry runs must block `auth.credentials` as well.
- `auth.py` patches a private google-auth helper so that its gcloud lookup cannot read MCP's stdin. Check the patch when upgrading google-auth.
