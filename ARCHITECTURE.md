# Architecture

How the server works and the decisions behind it. The commands and conventions for changing the code are in [AGENTS.md](AGENTS.md), and the ways to sign in are in [docs/authentication.md](docs/authentication.md).

## Overview

The server is local by design: one process speaks MCP over stdio and calls the Google Analytics Admin and Data APIs with the user's own Google credentials. Credentials and API clients load on the first API call, so the server starts, lists its tools and describes schemas without them. Only the `login` command writes to disk.

Methods, parameters, schemas, scopes and resource name patterns come from four bundled discovery documents, Google's machine-readable API descriptions: Admin and Data, each in `v1beta` and `v1alpha`.

## File map

```
src/google_analytics_mcp_server/
├── __init__.py      # the command line: runs the server, or `login`
├── server.py        # create_server(), INSTRUCTIONS, stdio transport
├── registry.py      # @tool, feature switches, MCP annotations
├── config.py        # the GA_MCP_* settings
├── auth.py          # which credentials to use, and setup hints
├── login.py         # the `login` command: browser sign-in, saves the credentials
├── client.py        # execute(): lock, retries, HttpError -> ToolError
├── policy.py        # read-only mode, confirmations, access-binding checks
├── catalog.py       # index over the discovery documents, default versions
├── capabilities.py  # which tool and argument reaches each API field
├── contracts.py     # request validation, report defaults, row limits, update masks
├── names.py         # resource name -> API method
├── projection.py    # compact rows for lists and reports
├── render.py        # Markdown tables, paging hints, output limit
├── discovery/       # API snapshots, and routes.json: the tool and default version of each method
├── examples/        # example bodies served by ga_describe_schema
└── tools/           # generic.py has the six verbs; reports, admin, jobs, chat, meta the rest
scripts/
├── update_discovery.py  # compares the snapshots with the live documents
└── check_wheel.py       # checks an installed wheel offline
tests/
├── conftest.py      # blocks credentials and network for offline tests
├── helpers.py       # RecordingHttp (HTTP fake under the real client), FakeClock
├── test_coverage.py # sends every endpoint through its own tool and ga_call_api
├── test_protocol.py # tool counts, annotations, 2 KB limits, a real stdio session
└── e2e/             # opt-in live tests; the scripts that write explain their steps with --help
docs/
└── authentication.md # how signing in works, scopes, service accounts, gcloud
server.json          # the entry in the MCP Registry, published by release.yml
```

## What happens on a tool call

1. **Choose the method.** The tool turns its arguments into one API method in one version. `api_version=auto` takes the default from `routes.json`; an explicit version never falls back to the other.
2. **Build the body.** Shortcut arguments such as `metrics` are merged into `body`, and a field given in both is an error. Reports get defaults (100 rows, the last 28 days), and updates get a mask.
3. **Apply the policy.** `client.execute()` calls `policy.guard()`, which checks the feature switches, read-only mode, the update mask and `confirm=true`. A refused call never loads credentials.
4. **Validate.** `contracts.py` checks parameters and body against the schema of that exact version and adds up the requested rows. It refuses a resource name that would change the URL, because the client puts names into it unescaped. The policy then runs again on the final body.
5. **Send.** One lock covers the whole process, so requests run one at a time and a slow report holds up the next call.
6. **Retry** [what is safe](#retries).
7. **Translate errors.** A failure becomes a `ToolError` that says what to do next, such as log in with a missing scope, enable the API or check a name.
8. **Shape the result.** `projection.py` picks the fields, and `render.py` turns them into a Markdown table or JSON, with the arguments for the next page.

## Design decisions

### Tools and methods

28 tools cover 191 methods, or 248 endpoints counting both versions.

- **Six generic tools** cover 150 methods: `ga_list`, `ga_get`, `ga_create`, `ga_update`, `ga_delete` and `ga_query`.
- **20 dedicated tools** cover the other 41, which need their own arguments or safeguards, such as reports, access bindings and settings.
- **`ga_describe_schema`** looks up types, methods and examples offline. It lists the request fields of a method one by one only when `fields` asks for them, because nested filters turn some methods into hundreds of KB.
- **`ga_call_api`** reaches any method by id, for fields and query parameters that the other tools do not offer. It is off by default.

`routes.json` names the one tool that owns each method, and the server refuses to work with a snapshot that contains a method without an owner. `tests/test_coverage.py` sends all 248 endpoints through both their own tool and `ga_call_api`.

### Default versions

Of the 191 methods, 125 exist only in `v1alpha`, 9 only in `v1beta` and 57 in both. With `api_version=auto`, methods in both use `v1beta`, except `accounts.searchChangeHistoryEvents`, whose alpha version covers more resource types.

The defaults are set by hand in `routes.json`. `scripts/update_discovery.py --write` replaces the snapshots and leaves that file alone.

### Resource names

Tools take the full `name` from an earlier result, for example `properties/123/keyEvents/456`. `names.py` matches it against the path patterns in the discovery document to find the API method. A bare number works only where a single resource type is possible, such as the `property` of a report.

### Request bodies

`body` and `patch` are the API's own camelCase JSON, checked against the discovery schema before anything is sent. Unknown fields, wrong types and invalid enum values fail with the path of the field. 64-bit integers are sent as strings. Business rules, roles and feature eligibility are left to Google.

### Updates

`ga_update` sends the fields in `patch` with a mask that lists exactly those leaves. It does not read the resource first.

- Read-only and immutable fields are refused.
- `null` is refused, because clearing works differently from field to field. The exception is `webStreamData.defaultUri`, which is documented to accept an empty value.
- A mask for a whole object, or `*`, also resets fields the caller did not mention. It needs `ga_call_api` and `confirm=true`.

### Tiers, confirmation and read-only mode

| Tier | Tools | `confirm=true` |
|---|---|---|
| Read | 13 | no |
| Write | 6 | no |
| Job | 2: `ga_start_async_job` and the optional `ga_chat` | no |
| Destructive | 6 | required |

`ga_call_api` has no tier of its own: each call follows the policy of the method it names.

The model sets `confirm=true` itself, so it is not a security boundary. For a hard limit, use `GA_MCP_READ_ONLY=1`, which registers the read tier only and blocks everything else at execution, or log in with fewer scopes. A switch with an unknown value stops the server, so a typo cannot turn read-only mode off unnoticed.

An access-binding update with `roles: []` deletes the binding. All access writes therefore go through `ga_manage_access_bindings`, need a confirmation and must state the complete list of roles. The generic tools refuse them.

### Retries

- **Writes, chat and job creation** are not repeated. After a network or server error their outcome is unknown, and the error says to look at the target first. `httplib2` sends any request a second time when the connection closes without an answer, so these get a new connection with that resend switched off.
- **Reads** are retried after an Admin API rate limit (up to five times), a limit on concurrent requests (three) and a server error (three for the Admin API, one for the Data API and access reports).
- **Used-up quotas** are not retried, and neither are quota errors the server does not recognise.
- **A wait of more than 30 seconds** is left to the caller. The lock stays held while a retry waits.

### Results

Lists and reports default to a compact Markdown table. `json` returns the same rows as structured data, and `json_full` returns the complete API response, which can include Measurement Protocol API secrets.

- **Lists** return one page as Google sent it, with its token and the arguments for the next one. Only the token says whether there is more, because Google may return a short page that is not the last.
- **Reports** differ: standard reports page by offset, pivot reports by pivot, and realtime and funnel reports not at all.
- **Trashed accounts and properties** carry their deletion fields in the compact list too, so `show_deleted` does not mix them up with active ones.
- **A read over `GA_MCP_MAX_OUTPUT_BYTES`** is an error that says how to narrow it, never a cut result.
- **A finished write is reported as finished.** When its response is too large, the server returns a short summary with the resource names and says not to repeat it.

### Background jobs

`ga_start_async_job` creates a report task, audience export or audience list and returns its name. It can wait up to 60 seconds, and the lock is free between two status checks. After a timeout the job still exists: call `ga_get` with that name, then `ga_query` once it is `ACTIVE`.

### Credentials

The package ships no OAuth client, because Google's [OAuth policies](https://developers.google.com/identity/protocols/oauth2/policies) forbid committing client credentials to a public repository. The order in which credentials are looked up is in [docs/authentication.md](docs/authentication.md#how-the-login-works).

`google-analytics-mcp-server login` runs the browser flow for desktop apps (loopback redirect with PKCE):

- **Scopes.** It asks for Analytics scopes only, and for the chat scope only with `--scopes`. Without a client file it asks for the saved scopes, so signing in again does not widen a read-only login. The error for a missing scope adds only the narrowest scope that the call needs.
- **Saved file.** It holds the client, the refresh token and the scopes that were granted. If it held the requested ones, google-auth would warn on every refresh after a partial grant.
- **Path.** It ignores `XDG_CONFIG_HOME`, because desktop apps do not inherit shell variables.
- **Another client.** The old client and its scopes are first copied to `client-<id>.json` next to the saved file, without the refresh token.

The server itself never opens a browser. An expired login becomes an error that names the command to run, and the next call reads the credentials again, so no restart is needed.

## Observed API behaviour

- **A disabled API** answers 403 `SERVICE_DISABLED` with a link to the project that needs it (2026-12). The server passes that link on.
- **A missing scope** answers 403 with `insufficient authentication scopes` (2026-12). Do not match on "scope" alone: custom dimensions have a `scope` field, and a bad value there is a 400.
- **`properties/0/metadata`** returns the fields common to all properties and needs no property of the user's. `login` uses it to check the Data API.
- **`checkCompatibility`** returns the whole catalog of compatible fields, even for a request with one dimension and one metric. `ga_check_compatibility` therefore returns only the fields that the request names, unless `search` or a `compatibilityFilter` asks for others.
- **Deleted annotations** can answer 403 instead of 404, so only a complete list proves that one is gone.
- **Chat** answered the one live request with HTTP 500 and no session id (2026-10).

## Known limits

- **Not verified live:** successful chat sessions, Analytics 360 features, account provisioning, used-up quotas, and batch access changes for several users.
