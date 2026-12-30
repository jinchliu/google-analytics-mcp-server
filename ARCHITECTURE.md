# Architecture

How the server works and why it is built this way. The commands and conventions for changing the code are in [AGENTS.md](AGENTS.md), the ways to sign in are in [docs/authentication.md](docs/authentication.md), and the live tests and their recorded results are in [tests/README.md](tests/README.md).

## Overview

One local process speaks MCP over stdio and calls the Google Analytics Admin and Data APIs with the user's own Google credentials. The server writes nothing to disk; only the `login` command does. Credentials and the API clients live in memory and load on the first API call, so the server starts, lists its tools and describes schemas without them.

What it knows about the APIs comes from four discovery documents, Google's machine-readable descriptions: Admin and Data, each in `v1beta` and `v1alpha`. Methods, parameters, schemas, scopes and resource name patterns are read from there. The documents ship with the package as snapshots, so a change on Google's side reaches users only after someone has reviewed it.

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
└── e2e/             # opt-in live tests, see tests/README.md
docs/
└── authentication.md # how signing in works, scopes, service accounts, gcloud
```

## What happens on a tool call

1. **Choose the method.** The tool turns its arguments into one API method in one version. `api_version=auto` takes the default from `routes.json`; an explicit version never falls back to the other. The version stays fixed from here on.
2. **Build the body.** Shortcut arguments such as `metrics` are merged into `body`, and a field given in both is an error. Reports get defaults (100 rows, the last 28 days), and updates get a mask.
3. **Apply the policy.** `client.execute()` first calls `policy.guard()`, which checks the feature switches, read-only mode, the update mask and `confirm=true`. A refused call never loads credentials.
4. **Validate.** `contracts.py` checks parameters and body against the schema of that exact version and adds up the requested rows. The policy then runs again on the final body.
5. **Send.** One lock covers the whole process, so requests run one at a time.
6. **Retry what is safe.** See [Retries](#retries-only-where-they-help) below.
7. **Translate errors.** A failure becomes a `ToolError` that says what to do next, such as log in with a missing scope, enable the API or check a name. The SDK hides the message of any other exception from the model.
8. **Shape the result.** `projection.py` picks the fields that matter, and `render.py` turns them into a Markdown table or JSON, with the arguments for the next page.

## Design decisions

### 28 tools for 191 methods

One tool per method would fill the model's context with near-identical definitions and make the right one harder to pick. Counting both versions, there are 248 endpoints.

- **Six generic tools** cover 150 methods: `ga_list`, `ga_get`, `ga_create`, `ga_update`, `ga_delete` and `ga_query`.
- **20 dedicated tools** cover the other 41, which need their own arguments or safeguards, such as reports, access bindings and settings.
- **`ga_describe_schema`** calls no API method. It looks up types, methods and examples offline.
- **`ga_call_api`** reaches any method by id, for fields and query parameters that the other tools do not offer. It is off by default.

`routes.json` names the one tool that owns each method, and the server refuses to work with a snapshot that contains a method without an owner. `tests/test_coverage.py` sends all 248 endpoints through both their own tool and `ga_call_api`.

### Default versions are reviewed, not computed

Of the 191 methods, 125 exist only in `v1alpha`, 9 only in `v1beta` and 57 in both. With `api_version=auto`, methods in both use `v1beta`. The one exception is `accounts.searchChangeHistoryEvents`, whose alpha version covers more resource types. Ask for `v1alpha` explicitly to use fields that only alpha has.

These choices are written down in `routes.json`. `scripts/update_discovery.py --write` replaces the snapshots and leaves that file alone, so a new API revision cannot switch a tool to another version.

### Resource names as the locator

Tools take the full `name` from an earlier result, for example `properties/123/keyEvents/456`. `names.py` matches it against the path patterns in the discovery document, which tells a generic tool the API method to call. A bare number works only where a single resource type is possible, such as the `property` of a report.

### Plain API JSON for bodies

`body` and `patch` are the API's own camelCase JSON, checked against the discovery schema before anything is sent. Unknown fields, wrong types and invalid enum values fail with the path of the field. 64-bit integers are sent as strings, so they keep their precision. Business rules, roles and feature eligibility are left to Google.

`ga_describe_schema` returns the fields of a type with example bodies, and the tests validate each example against every version it is meant for.

### Updates name every field they change

`ga_update` sends the fields in `patch` with a mask that lists exactly those leaves. It does not read the resource first, so there is no merge that could undo someone else's edit.

- Read-only and immutable fields are refused.
- `null` is refused, because clearing works differently from field to field. The exception is `webStreamData.defaultUri`, which is documented to accept an empty value.
- A mask for a whole object, or `*`, would also reset fields the caller did not mention. It needs `ga_call_api` and `confirm=true`.

### Tiers, confirmation and read-only mode

| Tier | Tools | `confirm=true` |
|---|---|---|
| Read | 13 | no |
| Write | 6 | no |
| Job | 2: `ga_start_async_job` and the optional `ga_chat` | no |
| Destructive | 6 | required |

`ga_call_api` has no tier of its own: each call follows the policy of the method it names, because the policy sits in `client.execute()` and not in the tools.

`confirm=true` makes the model stop and ask. It is not a security boundary, because the model sets it itself. For a hard limit, use `GA_MCP_READ_ONLY=1`, which registers the read tier only and blocks everything else at execution, or log in with fewer scopes. This matters more here than in a product with drafts: Google Analytics applies configuration changes at once.

Access bindings have a trap: an update with `roles: []` deletes the binding. All access writes therefore go through `ga_manage_access_bindings`, need a confirmation and must state the complete list of roles. The generic tools refuse them.

### Retries only where they help

- **Writes, chat and job creation** are not repeated. After a network or server error their outcome is unknown, and the error says to look at the target first. One case in the HTTP library escapes this, see [Known limits](#known-limits).
- **Reads** are retried after an Admin API rate limit (up to five times), a limit on concurrent requests (three) and a server error (three for the Admin API, one for the Data API and access reports).
- **Used-up quotas** are not retried, and neither are quota errors the server does not recognise. The Data API counts tokens per hour and per day, so a few seconds of waiting do not help.
- **A wait of more than 30 seconds** is left to the caller. The lock stays held while a retry waits.

### Results say what is missing

Lists and reports default to a compact Markdown table. `json` returns the same rows as structured data, and `json_full` returns the complete API response. That can include Measurement Protocol API secrets, which the compact list leaves out.

- **Pages stay whole.** A list returns one page as Google sent it, with its token and the arguments for the next one. Google may return a short page that is not the last, so only the token says whether there is more.
- **Paging hints match the method.** Standard reports page by offset, pivot reports by pivot, and realtime and funnel reports not at all.
- **Nothing is cut silently.** A read over `GA_MCP_MAX_OUTPUT_BYTES` is an error that says how to narrow it.
- **A finished write is reported as finished.** When its response is too large, the server returns a short summary with the resource names and says not to repeat it.

### Background jobs are created once

`ga_start_async_job` creates a report task, audience export or audience list and returns its name. It can wait up to 60 seconds, and the lock is free between two status checks. After a timeout the job still exists, so the next step is `ga_get` with that name, then `ga_query` once it is `ACTIVE`.

### The user's own Google credentials

Every user brings an OAuth client of their own. The package ships none:

- Google's [OAuth policies](https://developers.google.com/identity/protocols/oauth2/policies) forbid committing client credentials to a public repository.
- Some API quotas count per project, so users of a shared client would share them.

Two things keep that setup short:

- **Personal mode** in the Google Cloud console creates the project and the client on one page, with no consent screen to configure and no verification. Enabling the two APIs stays a step of its own. The client works only for the account that created it, which suits a local server.
- **`google-analytics-mcp-server login`** replaces gcloud. It runs the browser flow for desktop apps (loopback redirect with PKCE) and asks for Analytics scopes only, whereas gcloud insists on `cloud-platform`. Chat is experimental, so its scope is asked for only with `--scopes`.

Credentials are looked up in this order, so setups from before `login` existed keep working:

1. `GOOGLE_APPLICATION_CREDENTIALS`
2. `~/.config/google-analytics-mcp-server/credentials.json`, written by `login`
3. gcloud's Application Default Credentials file

The saved file holds the client, the refresh token and the scopes that were granted, not the ones asked for, because google-auth logs a warning on every refresh that returns fewer scopes than it requested. The path ignores `XDG_CONFIG_HOME`: desktop apps do not inherit shell variables, so the server could look elsewhere than `login` wrote.

Signing in again does not silently undo the last login:

- Without a client file, `login` asks for the saved scopes. Asking for the default ones would turn a read-only login into a full one when it expires and the user runs the command from the error. The error for a missing scope adds only the narrowest scope that the call needs.
- When another client replaces the saved one, `login` first copies the old client and its scopes to `client-<id>.json` next to it, in the format of Google's JSON. Google offers that JSON only once. The copy has no refresh token, because the token would stay valid in a file nobody looks at.

Only `login` opens a browser. An MCP client may run it unattended or time out while someone signs in, so in the server an expired login becomes an error that names the command to run. After such an error the server drops its credentials and reads them again on the next call, so it needs no restart.

## Observed API behaviour

Seen in live tests, and easy to get wrong:

- **A disabled API** answers 403 `SERVICE_DISABLED` with a link to the project that needs it (2026-12). The server passes that link on and adds none of its own, because a general link would leave the choice of project to the user.
- **A missing scope** answers 403 with `insufficient authentication scopes` (2026-12). The word "scope" alone proves nothing: custom dimensions have a `scope` field, and a bad value there is a 400.
- **`properties/0/metadata`** returns the fields common to all properties and needs no property of the user's. `login` uses it to check the Data API.
- **`checkCompatibility`** returns the whole catalog of compatible fields, even for a request with one dimension and one metric.
- **Deleted annotations** can answer 403 instead of 404, so only a complete list proves that one is gone.
- **Chat** answered the one live request with HTTP 500 and no session id (2026-10).

## Known limits

- **stdio only.** Clients that accept only remote servers cannot use it.
- **One request at a time.** A slow report holds up the next call in the same process. Several servers on one property share its quota and do not know about each other.
- **A dropped connection can send a write twice.** When the connection closes without an answer, `httplib2` sends the request once more, whatever its method. Reproduced against a local server (2026-12), not seen with Google.
- **Not verified live:** successful chat sessions, Analytics 360 features and account provisioning. [tests/README.md](tests/README.md#recorded-verification) lists what was.
