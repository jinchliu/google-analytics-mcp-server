# Changelog

## Unreleased

### Changed

- `ga_check_compatibility` returns only the fields that the request names, so its answer
  fits the default output limit. `search` and `compatibilityFilter` find other fields,
  and `response_format=json_full` returns the complete response. Not tested against the
  real API.
- `ga_describe_schema` keeps to `GA_MCP_MAX_OUTPUT_BYTES`. A method no longer comes with
  a list of all its request fields; the new `fields` argument lists those under a path.
  `catalog` groups the methods by tool.
- The server does not start when `GA_MCP_READ_ONLY`, `GA_MCP_ENABLE_CHAT` or
  `GA_MCP_ENABLE_RAW_API` has a value it does not recognize. Such a value used to count
  as off, so read-only mode could be missing unnoticed. `on` now works too.

### Fixed

- A resource name can no longer add query parameters to a request. A name such as
  `properties/1?updateMask=*` could reset fields without a confirmation.
- Compact lists with `show_deleted` mark the accounts and properties in the trash.
- `ga_get_metadata` searches the text of a field, not its JSON keys, so a search for
  `category` no longer returns every field.

## 0.2.1

### Added

- The server is listed in the [MCP Registry](https://registry.modelcontextprotocol.io/)
  as `io.github.jinchliu/google-analytics-mcp-server`.

### Changed

- The setup steps in credential errors also give the `uvx` form of the login command,
  for clients that run the server without installing it.

## 0.2.0

### Added

- `google-analytics-mcp-server login` signs in with your own OAuth client, such as one
  from Google's Personal mode, so setup no longer needs gcloud. The saved login comes
  after `GOOGLE_APPLICATION_CREDENTIALS` and before gcloud's ADC file, so existing setups
  keep working. It ignores `GOOGLE_CLOUD_QUOTA_PROJECT`. The chat scope and live writes
  were not tested with it.
- Python 3.15 is supported and tested alongside 3.14.

### Changed

- Credential errors show the reason and name the command that fixes them, and a new
  login is picked up without restarting the server.
- The command line rejects unknown arguments, which it used to ignore.
- Refreshed the bundled discovery snapshots: Admin API revision 20261215 and Data API
  revision 20261216. No methods or default routes changed.

### Fixed

- Admin v1alpha `Audience` and `ExpandedDataSet` filters now accept `emptyFilter`.
  Not tested against the real API.
- API errors about a field named `scope`, such as that of a custom dimension, no longer
  tell the user to log in again.
- A write, chat message or job creation is no longer sent a second time when the
  connection drops. Reproduced against a local server, not seen with Google.
- A connection that drops in the middle of an answer gives the usual network error,
  which warns that the outcome of a write may be unknown.

## 0.1.0

Initial alpha release for local stdio MCP clients. Requires Python 3.14+.

### Added

- Google Analytics Admin/Data alpha and beta API support with bundled schemas,
  26 default tools, optional Chat/raw dispatch and a strict read-only mode.
- Resource and access management, reports, metadata, change history and asynchronous
  report/audience jobs.
- ADC authentication, confirmation guards, writable leaf masks and bounded read retries.
- Markdown/JSON output with lossless metrics, intact pagination and retained
  mutation identifiers.
- Offline schema help and examples, discovery maintenance, tests and CI/release workflows.

### Verification

Local static checks, offline tests, packaging checks and selected live workflows
passed through 2026-10-06. API coverage describes routing and request schemas;
live eligibility is verified only for selected workflows. Local results do not
establish hosted CI success or publication.

Selected account/property access lifecycles passed for single and batch create,
role replacement, delete and empty-role deletion, preserving existing administrators.

### Known limitations

- Chat is experimental and disabled by default. A live request returned HTTP 500
  without a session ID; the creation outcome is unknown and was not replayed.
  Session creation and continuation remain unverified.
- Account provisioning's redirect/consent flow and Analytics 360 have not been
  live-tested.
- Quota failure handling uses synthetic fixtures; live quota exhaustion is untested.
  Other preview eligibility and business rules remain method-specific.
- Universal Analytics, Measurement Protocol collection, BigQuery export queries
  and remote MCP transports are outside the project scope.
