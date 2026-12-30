# Authentication

The [Setup section of the README](../README.md#-setup) covers the usual case. This
page explains how signing in works, and what to do when that case does not fit.

## How the login works

You sign in with an OAuth client of your own, so nothing passes through a third
party and the API quota is yours alone. Google's
[Personal mode page](https://console.cloud.google.com/auth/overview/personal)
creates the client and its Google Cloud project, and the client needs no app
verification.

`google-analytics-mcp-server login` saves the login in
`~/.config/google-analytics-mcp-server/credentials.json`, readable by you alone. The
file includes the client, so you can delete the downloaded JSON.

- **Sign in again:** run `google-analytics-mcp-server login` without a file. It asks
  for the scopes you granted last time.
- **Switch to another client:** run `login` with its JSON. The client it replaces is
  kept in the same folder as `client-<id>.json`, and `login` prints the command that
  switches back to it.
- **Use another browser or profile:** add `--no-browser` and open the link it prints.
- **An API is not enabled:** enable the
  [Admin and Data APIs](https://console.cloud.google.com/flows/enableapi?apiid=analyticsadmin.googleapis.com,analyticsdata.googleapis.com)
  in the project that owns the client. Google may need a few minutes to apply it, and
  there is no need to sign in again.

The server looks for credentials in this order:

1. `GOOGLE_APPLICATION_CREDENTIALS`
2. The file that `login` saved
3. gcloud's Application Default Credentials (ADC) file

Setups from before `login` existed therefore keep working until you run it.

## Together with google-tag-manager-mcp

[google-tag-manager-mcp](https://github.com/jinchliu/google-tag-manager-mcp) 0.3.0
and later signs in the same way, and each server keeps its own login. Both can use
the same client: enable the two Analytics APIs in its project, then run `login` here
with the same JSON. If you deleted that JSON, use the file that the other server saved:

```bash
google-analytics-mcp-server login ~/.config/google-tag-manager-mcp/credentials.json
```

This reads the client from the file and leaves the Tag Manager login as it is.

## Scopes

With a new client, `login` asks for the first three scopes below. To choose others,
pass `--scopes` with a comma-separated list, or `--scopes all` to add the chat scope to
the default ones. Signing in again without a file keeps that choice.

| Scope | Asked for by default | Unlocks |
|---|---|---|
| `analytics.readonly` | Yes | Most resource reads and reports |
| `analytics.edit` | Yes | Configuration writes and change-history reads |
| `analytics.manage.users` | Yes | Access-binding reads and writes |
| `analytics.manage.users.readonly` | No | Access-binding reads with limited credentials |
| `analytics.chatbot.read` | No, only with `all` | Optional [Analytics Chat](https://developers.google.com/analytics/devguides/reporting/data/v1/advisor-basics) |

For limited read credentials:

```bash
google-analytics-mcp-server login path/to/client.json \
  --scopes analytics.readonly,analytics.manage.users.readonly
```

Change-history reads still require `analytics.edit`. Tools that need a scope you did
not grant fail with a message that names it and the command that adds it.

Chat also needs `GA_MCP_ENABLE_CHAT=1` in the server's environment.

## When Personal mode does not fit

A Personal mode client works only for the Google account that created it. Anyone else
gets `client_user_mismatch`, and a project that already has a consent screen cannot
switch to it.

| Your case | What to do |
|---|---|
| You use several Google accounts | Create one client per account, and run `login` with the JSON of the one you need. To go back to an earlier one, use the command that `login` printed when you switched |
| Your company does not let you create projects | Ask an admin for a project or for a client from the next row |
| Several people share one client | [Create a Desktop app client](https://support.google.com/cloud/answer/15549257) in a normal project with both Analytics APIs enabled, then everyone runs `login` with its JSON. Set the audience to **Internal** within one Google Workspace organization. Otherwise choose **External** and publish it to production, because [refresh tokens expire after seven days](https://developers.google.com/identity/protocols/oauth2#expiration) while it is in testing; people see an "unverified app" page first |
| Nobody is there to sign in | Use a service account: add its email as a user in Google Analytics and point `GOOGLE_APPLICATION_CREDENTIALS` at its key. Change history then shows the service account, not you |
| Two servers need different identities | Set `GOOGLE_APPLICATION_CREDENTIALS` for each MCP process |
| You already use gcloud credentials | Keep them, see below |

## Using gcloud credentials

Without a saved login, the server uses
[Application Default Credentials](https://docs.cloud.google.com/docs/authentication/application-default-credentials)
(ADC). They need your own Desktop app client too, and gcloud insists on
`cloud-platform`, which grants no Google Analytics access:

```bash
gcloud auth application-default login \
  --client-id-file=YOUR_DESKTOP_CLIENT.json \
  --scopes=https://www.googleapis.com/auth/analytics.readonly,\
https://www.googleapis.com/auth/analytics.edit,\
https://www.googleapis.com/auth/analytics.manage.users,\
https://www.googleapis.com/auth/cloud-platform
```

For chat, add `https://www.googleapis.com/auth/analytics.chatbot.read`. Other
applications may read the same ADC file, and each login replaces its scopes, so include
theirs too. To share it with google-tag-manager-mcp:

```bash
gcloud auth application-default login \
  --client-id-file=YOUR_DESKTOP_CLIENT.json \
  --scopes=https://www.googleapis.com/auth/analytics.readonly,\
https://www.googleapis.com/auth/analytics.edit,\
https://www.googleapis.com/auth/analytics.manage.users,\
https://www.googleapis.com/auth/tagmanager.readonly,\
https://www.googleapis.com/auth/tagmanager.edit.containers,\
https://www.googleapis.com/auth/tagmanager.delete.containers,\
https://www.googleapis.com/auth/tagmanager.edit.containerversions,\
https://www.googleapis.com/auth/tagmanager.publish,\
https://www.googleapis.com/auth/tagmanager.manage.users,\
https://www.googleapis.com/auth/tagmanager.manage.accounts,\
https://www.googleapis.com/auth/cloud-platform
```

With ADC, API calls count against the first of these projects. The identity needs
permission to consume services on it:

1. `GOOGLE_CLOUD_QUOTA_PROJECT`, set in the `env` of the client configuration.
2. `quota_project_id` in the ADC file.
3. Neither: attribution depends on the credentials and API, commonly the OAuth
   client's project.

## Environment variables

Set these in the `env` of your client's MCP configuration.

| Variable | Effect |
|---|---|
| `GOOGLE_APPLICATION_CREDENTIALS` | Path of an authorized_user or service_account JSON file. It is used before a saved login and before the gcloud credentials |
| `GOOGLE_CLOUD_QUOTA_PROJECT` | Quota project for ADC, instead of the one in its file. A saved login ignores it and uses the project of its OAuth client |
| `GOOGLE_CLOUD_PROJECT` | Optional project ID for ADC; avoids a gcloud project lookup |
