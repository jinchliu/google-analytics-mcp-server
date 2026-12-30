# google-analytics-mcp-server

MCP server for the Google Analytics Admin and Data APIs, an alpha release. Read `ARCHITECTURE.md` before adding a tool or changing how requests are sent, and update it when a design decision changes.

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
uv run google-analytics-mcp-server login path/to/client.json
```

After packaging changes, also run the [installed wheel check](tests/README.md#installed-wheel).

## Workflow

- Branch off `main` for production code changes as `<type>/<description>` with a Conventional Commits type, e.g. `fix/tool-annotations`.
- Commit, push, tag, publish, change MCP host configuration or mutate real Analytics data only on user instruction. Dry-run production scripts first.
- Keep credentials and sensitive test data outside version control.

## Conventions

Requests and tools:

- Send API calls through `client.execute`. Resolve the exact API version before validation or defaults, and keep it fixed throughout execution.
- Raise `ToolError` for anything the model should read. The SDK hides the message of every other exception.
- Keep startup, tool listing and schema help offline and independent of credentials.
- Keep every API field reachable. Declare query controls and value restrictions that only `ga_call_api` offers separately from method ownership.
- Keep each tool description and the server instructions below 2,048 UTF-8 bytes.
- Reserve the server's stdout for MCP messages and send diagnostics to stderr. Only the `login` command prints to stdout, opens a browser or writes credentials.

Writes:

- All single and batch access writes require confirmation, because `roles=[]` deletes an AccessBinding. Generic create, update and delete must refuse them.
- Native updates use writable leaf masks; broad masks require `ga_call_api` and confirmation. Clear and array semantics differ by method.
- Never retry exhausted token or unknown quotas, or replay writes, chat or job creation after ambiguous failures.
- Keep the completion state and identifiers of a mutation even if its output is large or formatting fails.

Results:

- Return each upstream list page intact with its matching continuation token.
- Release the shared transport lock between two polls of a job.

Credentials:

- They come from `GOOGLE_APPLICATION_CREDENTIALS`, then the saved login, then gcloud's ADC. Ship no OAuth client.
- Signing in again must not widen the saved scopes or lose the previous client.
- Offline tests and dry runs must block `auth.credentials`, because a saved login bypasses `google.auth.default`.

Docs:

- Write comments and docs in English, and docstrings in Google style.
- `README.md` is for a wide audience: keep it to benefits and steps, for any MCP client. Technical detail goes in `docs/` or `ARCHITECTURE.md`. It is also the PyPI page, so its links are absolute.
- List a new tool in the table in `README.md`, with a `*` if it requires confirmation.
- Keep `README.md`, `docs/authentication.md`, `CHANGELOG.md` and `tests/README.md` aligned with verified capabilities and limits.

## Testing

- Default tests and CI are offline. Use the real discovery client with a recording HTTP fake. Cover the combinations of feature flags and the versioned native and raw routes, and validate examples against every version they are meant for.
- Live tests require explicit authorization of targets, principals, operations and retained grants. Follow [tests/README.md](tests/README.md#sandbox-writes): preview first, preserve original administrators and never replay a started sandbox case.
- Verify live behavior against the current checkout or a freshly built wheel, and check the registered version in MCP hosts.

## Gotchas

- MCP clients load tools at startup. Restart the client after a code change.
- A new API method needs an entry in `discovery/routes.json` with its tool and default version, or the catalog refuses to load.
- `auth.py` patches a private google-auth helper so that its gcloud lookup cannot read MCP's stdin. Check the patch when upgrading google-auth.
