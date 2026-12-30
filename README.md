# google-analytics-mcp-server

A stdio [MCP](https://modelcontextprotocol.io/) server for Google Analytics with
full coverage of the [Admin](https://developers.google.com/analytics/devguides/config/admin/v1)
and [Data](https://developers.google.com/analytics/devguides/reporting/data/v1) APIs.
Empower your AI agent to explore data, run reports, manage configuration and
control access in Google Analytics. 🚀

## ✨ Highlights

- **Full API surface, compact tool set.** 28 tools cover the pinned Admin and Data
  alpha/beta APIs, with 26 enabled by default.
- **Built for context windows.** Returns Markdown tables by default, with `json`
  and `json_full` available.
- **Controlled writes.** Writable leaf patches, confirmation for sensitive
  operations and a strict read-only mode.
- **Runs as you.** You sign in with your own Google account and OAuth client, with
  no third party in between.

Compared with [Google's official MCP](https://github.com/googleanalytics/google-analytics-mcp),
this server adds configuration and access management, pivot/batch reports and async
jobs.

## 🧰 Tools

| Tier | Tools |
|---|---|
| Read (13) | `ga_list`, `ga_get`, `ga_query`, `ga_run_report`, `ga_run_realtime_report`, `ga_run_pivot_report`, `ga_batch_run_reports`, `ga_run_funnel_report`, `ga_check_compatibility`, `ga_get_metadata`, `ga_run_access_report`, `ga_search_change_history`, `ga_describe_schema` |
| Write (6) | `ga_create`, `ga_update`, `ga_provision_account_ticket`, `ga_create_rollup_property`, `ga_provision_subproperty`, `ga_reorder_event_edit_rules` |
| Destructive (6), explicit confirm required | `ga_delete`, `ga_update_settings`, `ga_manage_access_bindings`, `ga_submit_user_deletion`, `ga_acknowledge_user_data_collection`, `ga_review_dv360_link_proposal` |
| Job (1) | `ga_start_async_job` |
| Optional (2) | `ga_chat` (job/session), `ga_call_api` (mixed effects) |

Chat and raw API access are optional. For feature settings and strict read-only
mode, see [Appendix A: Environment Variables](#appendix-a-environment-variables).

Available operations depend on your Google Analytics permissions and property
eligibility. See [Coverage and known limitations](#-coverage-and-known-limitations)
for current limitations.

## 🔑 Setup

You do this once, in a browser and a terminal.

### 1. Create a client in Personal mode

Open Google's [Personal mode page](https://console.cloud.google.com/auth/overview/personal)
with the Google account you use for Google Analytics. Select **Desktop app**, tick
**Use this client for an AI-powered agent**, accept the terms and click **Continue**.
Then click **Download JSON**. Google offers this download only once.

[Personal mode](https://support.google.com/cloud/answer/15544987#personal-mode-onboarding)
is Google's quick setup for your own use: only your account can use the client, and
Google does not have to review it.

### 2. Enable the APIs

Open [the API page](https://console.cloud.google.com/flows/enableapi?apiid=analyticsadmin.googleapis.com,analyticsdata.googleapis.com),
select the project that step 1 created (`personal-mode-app` by default), and enable the
Google Analytics Admin and Data APIs.

### 3. Install the server

Install from PyPI with [uv](https://docs.astral.sh/uv/guides/tools/) (recommended) or pipx:

```bash
uv tool install --python 3.14 google-analytics-mcp-server
```

If your terminal cannot find the command in step 4, run `uv tool update-shell` (or
`pipx ensurepath`) and open a new terminal.

### 4. Sign in

Use the file and the Google account from step 1:

```bash
google-analytics-mcp-server login ~/Downloads/client_secret_XXX.json
```

Your browser opens. Once the terminal shows how many Google Analytics accounts you can
reach and that the Data API is ready, connect your MCP client.

For read-only access, chat, several Google accounts, a team, a service account, gcloud
or a client shared with google-tag-manager-mcp, see
[Authentication](https://github.com/jinchliu/google-analytics-mcp-server/blob/main/docs/authentication.md).

## 🔌 Connect an MCP client

### Claude

Claude Code:

```bash
claude mcp add --scope user google-analytics-mcp-server -- google-analytics-mcp-server
```

Claude Desktop:

1. Find the full path of the server:

   ```bash
   # macOS and Linux
   which google-analytics-mcp-server

   # Windows
   where.exe google-analytics-mcp-server
   ```

2. Open **Settings > Developer > Edit Config** and add the server with that path. On
   Windows, write each `\` in the path as `\\`.

   ```json
   {
     "mcpServers": {
       "google-analytics-mcp-server": {
         "command": "/full/path/to/google-analytics-mcp-server"
       }
     }
   }
   ```

3. Quit Claude Desktop and open it again.

### ChatGPT / Codex

In the desktop app, go to **Settings > MCP servers > Add server** and choose
**STDIO**. Use `google-analytics-mcp-server` as the command.

Or add the server with the Codex CLI:

```bash
codex mcp add google-analytics-mcp-server -- google-analytics-mcp-server
```

### Other clients

Add a local (stdio) server with the command `google-analytics-mcp-server` and no
arguments. Many clients accept the JSON shown for Claude Desktop. If yours cannot find
the command, use the full path.

### Try it out

After connecting the server, try asking your AI agent:

- “List my Google Analytics accounts and properties.”
- “Compare purchase revenue by country over the last 28 days.”
- “Create an event-scoped custom dimension for `membership_level`.”

## 🛡️ Safety model

- **Your approval.** Sensitive actions require you to approve what will change
  and where.
- **Read-only mode.** Limits your agent to viewing data and running reports;
  changes, new background jobs and chat are disabled.
- **Access management.** Specify every role a user should have when changing
  their access. Removing all roles deletes that direct access assignment.
- **Sensitive output.** Detailed results may include Measurement Protocol API
  secrets. Summary lists hide those values.
- **Your login stays on your computer.** `login` saves it in your home folder,
  readable by you alone.

## 🧪 Coverage and known limitations

This server is in alpha. It supports the [bundled Admin/Data API versions](https://github.com/jinchliu/google-analytics-mcp-server/blob/main/src/google_analytics_mcp_server/discovery/SOURCES.md).
Features depend on your Analytics permissions and property eligibility.

- **Chat:** Experimental and disabled by default. Successful sessions remain
  unverified.
- **Account provisioning and Analytics 360:** These workflows
  remain unverified; see [known limitations](https://github.com/jinchliu/google-analytics-mcp-server/blob/main/CHANGELOG.md#known-limitations).
- **Outside scope:** Universal Analytics, Measurement Protocol event collection
  and BigQuery export queries.

## 🔄 Update

```bash
uv tool upgrade google-analytics-mcp-server
```

Restart your MCP client afterwards. Existing gcloud credentials keep working; switching
to `login` is optional.

## Development

For development from a source checkout:

```bash
uv sync --locked
uv run pytest
```

Tests run offline by default. See the [test guide](https://github.com/jinchliu/google-analytics-mcp-server/blob/main/tests/README.md) for packaging
checks and opt-in live tests.

## License

MIT, see [LICENSE](https://github.com/jinchliu/google-analytics-mcp-server/blob/main/LICENSE).

## Appendix A: Environment Variables

The defaults suit most people. To change one, set it in your client's MCP configuration,
for example `"env": {"GA_MCP_READ_ONLY": "1"}` next to `"command"`.

| Variable | Default | Effect |
|---|---|---|
| `GA_MCP_READ_ONLY` | `0` | Registers the 13 read tools and blocks mutations at execution |
| `GA_MCP_ENABLE_CHAT` | `0` | Enables experimental chat outside read-only mode; requires its extra scope |
| `GA_MCP_ENABLE_RAW_API` | `0` | Enables `ga_call_api` outside read-only mode |
| `GA_MCP_MAX_LIST_ITEMS` | `1000` | Maximum requested list size; upstream limits also apply |
| `GA_MCP_MAX_ROWS` | `10000` | Aggregate requested report/query rows; pivot limits multiply |
| `GA_MCP_MAX_OUTPUT_BYTES` | `65536` | Combined text and structured read-output budget |
| `GA_MCP_HTTP_TIMEOUT` | `60` | Timeout in seconds per HTTP request |
| `GA_MCP_LOG_LEVEL` | `INFO` | Log level; output goes to stderr |

Flags accept `1`, `true` or `yes`. Restart after environment changes. The variables for
Google credentials are in [Authentication](https://github.com/jinchliu/google-analytics-mcp-server/blob/main/docs/authentication.md#environment-variables).
