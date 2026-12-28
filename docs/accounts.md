# Connect accounts

Register the Threads use case in [Meta for Developers](https://developers.facebook.com/documentation/threads/get-started). Use the Threads App ID and Threads App Secret from that app. Grant `threads_basic` and the permissions required for your operations. Obtain a [long-lived user token](https://developers.facebook.com/documentation/threads/get-started/long-lived-tokens) for each account. Never paste credentials into chat or shell arguments.

## Set up the app

1. In [Meta's app dashboard](https://developers.facebook.com/apps/), [create an app](https://developers.facebook.com/documentation/threads/get-started/create-an-app) with **Access the Threads API**. Customize its permissions and open the use case settings to find the Threads-specific credentials.
2. For personal testing, add the desired usernames as Threads testers under App roles. Sign into each Threads account and accept its invitation under [Settings → Account → Website permissions](https://www.threads.com/settings/account). Users outside the app's roles may require App Review and publication.
3. Use the dashboard's Threads user token generator if available for the tester. Verify the user, expiry and permissions privately in [Meta's debugger](https://developers.facebook.com/tools/debug/accesstoken/). If starting with a short-lived token, follow [Meta's server-side exchange](https://developers.facebook.com/documentation/threads/get-started/long-lived-tokens) first. This CLI accepts existing long-lived tokens and has no browser login.

## Permissions

Start with `threads_basic` for all accounts and add only the operations you intend to use.

| Permission | Enables |
| --- | --- |
| `threads_profile_discovery` | Named public profile and post listings |
| `threads_keyword_search` | Keyword and tag search |
| `threads_manage_mentions` | Mentions |
| `threads_content_publish` | Posts, quotes, reposts and publishing limits |
| `threads_read_replies` | Replies, conversations, author threads and pending queue |
| `threads_manage_replies` | Visibility and approval changes, plus replies, reply quota and connected publishing together with `threads_content_publish` |
| `threads_delete` | Individual deletions |
| `threads_manage_insights` | Account and post measurements |

## Terminal commands

1. Run `threads-mcp auth setup` per app. Enter the ID and then the secret at the hidden prompt. Repeat with the same ID to update its secret.
2. Run `threads-mcp auth add` and enter the long-lived token at the hidden prompt. With multiple apps, select the issuing app when prompted or specify `--app 123`.
3. Run `threads-mcp auth list` for local metadata or `threads-mcp auth doctor` for a live check of identities, permissions and capabilities. Expiry uses Unix seconds. A rename updates the username to use on future calls.
4. Run `threads-mcp auth refresh alice` for manual renewal. Meta requires an unexpired long-lived token at least 24 hours old. The server checks at startup and during use and renews with less than 14 days left. For expired or revoked tokens, or after granting new permissions, use `auth add` with a new token.
5. Run `threads-mcp auth remove alice` to delete the local account and token. This leaves the app and other connections intact. Use Meta's settings to revoke remote authorization.

For matching usernames, supply `--app 123` on refresh or removal. If verification is unavailable, unlock the system keyring, check connectivity and rerun doctor. On Linux, configure a supported keyring such as Secret Service in the session running both CLI and MCP. Both processes must have access to the same OS account and keyring. The local `accounts.json` stores app IDs, account IDs, usernames and expiry. Credentials stay in the keyring, and permissions are fetched from [Meta's debugger](https://developers.facebook.com/documentation/threads/reference/debug).

Check `active`, `expired`, `revoked` and `unavailable` independently for each connection. Unavailable verification can reflect a temporary outage. Long-lived tokens last 60 days. For private profiles, refreshing the token does not extend the separate 90-day permission grant. Reauthorize when required.
