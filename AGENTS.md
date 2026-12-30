# Repository guidance

Local stdio MCP server for the Google Analytics Admin/Data APIs (alpha release).
Python 3.14+, uv, google-api-python-client and MCP SDK 2.x.

## Workflow

- Branch off `main` for production code changes as `<type>/<description>` with a
  Conventional Commits type, e.g. `fix/tool-annotations`.
- Commit, push, tag, publish, change MCP host configuration or mutate real Analytics
  data only on user instruction. Dry-run production scripts first.
- Keep credentials and sensitive test data outside version control.
- Keep [README.md](README.md), [docs/authentication.md](docs/authentication.md),
  [CHANGELOG.md](CHANGELOG.md) and [tests/README.md](tests/README.md) aligned with
  verified capabilities and limits.
- `README.md` is also the PyPI page: keep it to benefits and steps, with absolute links.
  Sign-in details go in `docs/authentication.md`.
- Write comments and project docs in English; use Google-style docstrings.

## Commands

```bash
uv sync --locked
uv run ruff check
uv run ruff format --check
uv run mypy
uv run pytest
uv run python scripts/update_discovery.py --check  # --write refreshes snapshots/hashes
uv run google-analytics-mcp-server login path/to/client.json  # once, for live calls
```

After packaging changes, also run the [installed wheel check](tests/README.md#installed-wheel).

## Invariants

- Every API request goes through `client.execute`. Resolve the exact API version
  before validation or defaults and keep it fixed throughout execution.
- `roles=[]` deletes an AccessBinding. All single/batch access writes require
  confirmation; generic create/update/delete must refuse them.
- Native updates use writable leaf masks; broad masks require raw dispatch and
  confirmation. Clear and array semantics are method-specific.
- Never retry exhausted token or unknown quotas, or replay writes, chat or job
  creation after ambiguous failures.
- Report-job polling releases the shared transport lock.
- Return each upstream list page intact with its matching continuation token.
- Keep full API fields available. Declare raw-only query controls and value
  restrictions separately from method ownership.
- Retain mutation completion state and identifiers even if output is large or
  formatting fails.
- Keep startup, tool listing and schema help offline and independent of credentials.
- Reserve server stdout for MCP messages; send diagnostics to stderr. Only the `login`
  command prints to stdout, opens a browser or writes credentials.
- Credentials come from `GOOGLE_APPLICATION_CREDENTIALS`, then the saved login, then
  gcloud's ADC. Ship no OAuth client. Offline tests and dry runs must block
  `auth.credentials`, because a saved login bypasses `google.auth.default`.
- Signing in again must not widen the saved scopes or lose the previous client.

## Verification

- Default tests and CI are offline. Use the real discovery client with a recording
  HTTP fake; cover feature-flag combinations and versioned native/raw routes, and
  validate examples against every advertised version.
- Live tests require explicit authorization of targets, principals, operations and
  retained grants. Follow [tests/README.md](tests/README.md#sandbox-writes): preview
  first, preserve original administrators and never replay a started sandbox case.
- Verify live behavior against the current checkout or a freshly built wheel, and
  check the registered version in MCP hosts.
- Revalidate the scoped google-auth stdin workaround when upgrading that dependency.
