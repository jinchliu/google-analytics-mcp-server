# Google Analytics MCP

[![PyPI](https://img.shields.io/pypi/v/google-analytics-mcp-server)](https://pypi.org/project/google-analytics-mcp-server/)
[![MCP Registry](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fregistry.modelcontextprotocol.io%2Fv0.1%2Fservers%2Fio.github.jinchliu%252Fgoogle-analytics-mcp-server%2Fversions%2Flatest&query=%24.server.version&prefix=v&label=MCP%20Registry&color=blue)](https://registry.modelcontextprotocol.io/?q=io.github.jinchliu/google-analytics-mcp-server)

🚀🚀🚀 Empower your AI agent with the whole [Google Analytics](https://marketingplatform.google.com/about/analytics/) workflow: explore, report, configure, manage access.

This [MCP](https://modelcontextprotocol.io/) server runs on your computer, connects your AI app to Google Analytics with your own Google account, and covers the full [Admin](https://developers.google.com/analytics/devguides/config/admin/v1) and [Data](https://developers.google.com/analytics/devguides/reporting/data/v1) APIs. It is an alpha release, see [Status and limits](#-status-and-limits).

## ✨ Highlights

- **The whole job, in one place.** Everything the Admin and Data APIs can do, all 191 methods in alpha and beta, through 28 tools.
- **Every kind of report.** Standard, realtime, pivot, funnel and cohort reports, and background jobs for large ones.
- **Careful with changes.** Deleting, changing access and editing sensitive settings need a confirmation, and a read-only mode rules out changes altogether.
- **Ready for long conversations.** Compact tables keep the agent focused, and complete API responses are there when it needs them.
- **Runs as you.** You sign in with your own Google account, with no third party in between.

[Google's official MCP server](https://github.com/googleanalytics/google-analytics-mcp) covers the common reads and reports and a few changes. This one adds the rest of the configuration, access management, pivot and batch reports, and background jobs.

## 🔑 Setup

1. **Create a client in Personal mode.** Open Google's [Personal mode page](https://console.cloud.google.com/auth/overview/personal) with the Google account you use for Google Analytics. Select **Desktop app**, tick **Use this client for an AI-powered agent**, accept the terms and click **Continue**. Then click **Download JSON**. Google offers this download only once.

   [Personal mode](https://support.google.com/cloud/answer/15544987#personal-mode-onboarding) is for your own use: only your account can use the client.

2. **Turn on the two Analytics APIs.** Open [the API page](https://console.cloud.google.com/flows/enableapi?apiid=analyticsadmin.googleapis.com,analyticsdata.googleapis.com), select the project that step 1 created (`personal-mode-app` by default), and enable the Google Analytics Admin and Data APIs.

3. **Install the server** with [uv](https://docs.astral.sh/uv/getting-started/installation/) (recommended) or pipx:

   ```bash
   uv tool install google-analytics-mcp-server
   ```

   If your terminal cannot find the command in step 4, run `uv tool update-shell` (or `pipx ensurepath`) and open a new terminal.

4. **Sign in** with the file and the Google account from step 1:

   ```bash
   google-analytics-mcp-server login path/to/client_secret_xxx.json
   ```

   Your browser opens. Once the terminal shows how many Google Analytics accounts you can reach and that the Data API is ready, connect your MCP client.

   If your MCP client installed the server from the [MCP Registry](https://registry.modelcontextprotocol.io/), or runs it with `uvx`, you can skip step 3. Put `uvx` in front of the command instead:

   ```bash
   uvx google-analytics-mcp-server login path/to/client_secret_xxx.json
   ```

For read-only access, chat, several Google accounts, a team, a service account, gcloud or a client shared with google-tag-manager-mcp, see [Authentication](https://github.com/jinchliu/google-analytics-mcp-server/blob/main/docs/authentication.md).

## 🔌 Connect an MCP client

### Claude Code

```bash
claude mcp add --scope user google-analytics-mcp-server -- google-analytics-mcp-server
```

### Claude Desktop

1. Find the full path of the server:

   ```bash
   # macOS and Linux
   which google-analytics-mcp-server

   # Windows
   where.exe google-analytics-mcp-server
   ```

2. Open Settings > Developer > Edit Config and add the server with that path. On Windows, write each `\` in the path as `\\`.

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

### ChatGPT and Codex

The ChatGPT desktop app, Codex CLI and the Codex IDE extension share one configuration, so a single command covers all three:

```bash
codex mcp add google-analytics-mcp-server -- google-analytics-mcp-server
```

To do the same in the desktop app, open Settings > MCP servers > Add server, choose **STDIO**, enter the command `google-analytics-mcp-server`, save and select Restart. ChatGPT on the web takes remote servers only, so it cannot reach this one.

### Other clients

Add a local (stdio) server with the command `google-analytics-mcp-server` and no arguments. Many clients accept the JSON shown for Claude Desktop. If yours cannot find the command, use the full path.

## 💬 Try it

Ask your agent, for example:

- "List my Google Analytics accounts and properties."
- "Compare purchase revenue by country over the last 28 days."
- "Who has access to this property, and with which roles?"
- "Create an event-scoped custom dimension for `membership_level`."

## 🧰 Tools

Tools marked with \* are sensitive or hard to undo. They run only with `confirm=true`, and the agent is told to ask you first.

| Purpose | Tools |
|---|---|
| **Find and read** accounts, properties and settings | `ga_list`, `ga_get`, `ga_search_change_history`, `ga_describe_schema` |
| **Report** on your data | `ga_run_report`, `ga_run_realtime_report`, `ga_run_pivot_report`, `ga_batch_run_reports`, `ga_run_funnel_report`, `ga_get_metadata`, `ga_check_compatibility` |
| **Run large reports in the background**, and export audiences | `ga_start_async_job`, `ga_query` |
| **Configure** key events, custom dimensions, data streams and more | `ga_create`, `ga_update`, `ga_delete`\*, `ga_update_settings`\*, `ga_reorder_event_edit_rules` |
| **Manage access and privacy** | `ga_manage_access_bindings`\*, `ga_run_access_report`, `ga_submit_user_deletion`\*, `ga_acknowledge_user_data_collection`\* |
| **Set up accounts, Analytics 360 properties and links**, for rare cases | `ga_provision_account_ticket`, `ga_create_rollup_property`, `ga_provision_subproperty`, `ga_review_dv360_link_proposal`\* |
| **Optional**, off by default | `ga_chat` asks Google's Analytics chat, `ga_call_api` calls any API method by id and needs a confirmation where the method does |

## ⚙️ Configuration

Set these as environment variables in your client's MCP configuration, for example `"env": {"GA_MCP_READ_ONLY": "1"}` next to `"command"`, and restart the client.

| Variable | Default | Effect |
|---|---|---|
| `GA_MCP_READ_ONLY` | 0 | `1` offers only the 13 tools that read, so the agent cannot change anything, start a job or chat |
| `GA_MCP_ENABLE_CHAT` | 0 | `1` adds `ga_chat`, which is experimental and needs [an extra scope](https://github.com/jinchliu/google-analytics-mcp-server/blob/main/docs/authentication.md#scopes) |
| `GA_MCP_ENABLE_RAW_API` | 0 | `1` adds `ga_call_api`, which calls any API method by id |
| `GA_MCP_MAX_LIST_ITEMS` | 1000 | The most items the agent may ask for in one list; Google's own limits are often lower |
| `GA_MCP_MAX_ROWS` | 10000 | The most rows it may ask for in one report call; the limits of pivots multiply |
| `GA_MCP_MAX_OUTPUT_BYTES` | 65536 | The largest result a read may return |
| `GA_MCP_HTTP_TIMEOUT` | 60 | Seconds to wait for each request to Google |
| `GA_MCP_LOG_LEVEL` | INFO | How much the server logs; logs go to stderr |

Switches also accept `true`, `yes` or `on`. With a value it does not recognize, the server does not start, so a typo cannot leave read-only mode off. Read-only mode wins over the two switches that add tools. The variables for Google credentials are in [Authentication](https://github.com/jinchliu/google-analytics-mcp-server/blob/main/docs/authentication.md#environment-variables).

## 🛡️ Safety

- **Changes apply at once.** Google Analytics has no drafts and no publish step. To rule out changes altogether, set `GA_MCP_READ_ONLY=1`.
- **Access changes are explicit.** The agent has to state every role a user should have. Removing all roles deletes that direct access.
- **Some results are sensitive.** Complete results may include Measurement Protocol API secrets. The compact lists hide them.
- **Your login stays on your computer.** `login` saves it in your home folder, readable by you alone.

## 🧪 Status and limits

- **API versions** are the ones [bundled with the release](https://github.com/jinchliu/google-analytics-mcp-server/blob/main/src/google_analytics_mcp_server/discovery/SOURCES.md).
- **Chat** is experimental. No session has succeeded in our tests so far.
- **Account provisioning and Analytics 360 features** have not been tested against the real API, see the [known limitations](https://github.com/jinchliu/google-analytics-mcp-server/blob/main/CHANGELOG.md#known-limitations).
- **Not covered:** Universal Analytics, sending events with the Measurement Protocol, and queries on the BigQuery export.

## 🔄 Update

```bash
uv tool upgrade google-analytics-mcp-server
```

Restart your MCP client afterwards. Existing gcloud credentials keep working; switching to `login` is optional. What changed is in the [changelog](https://github.com/jinchliu/google-analytics-mcp-server/blob/main/CHANGELOG.md).

## Development

- [ARCHITECTURE.md](https://github.com/jinchliu/google-analytics-mcp-server/blob/main/ARCHITECTURE.md): how the server works, its design decisions and the file map.
- [AGENTS.md](https://github.com/jinchliu/google-analytics-mcp-server/blob/main/AGENTS.md): the commands and conventions for changing the code.

## License

MIT, see [LICENSE](https://github.com/jinchliu/google-analytics-mcp-server/blob/main/LICENSE).

<!-- The MCP Registry reads this line on PyPI to verify who owns the package. -->
<!-- mcp-name: io.github.jinchliu/google-analytics-mcp-server -->
