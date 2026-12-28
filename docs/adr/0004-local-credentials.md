# Use individual Meta apps and the system credential store

Users configure their own Meta apps. Each account is associated with the app that issued its token, so one installation can manage accounts across multiple apps. In the first release, users supply long-lived tokens manually. This avoids operating a shared app or configuring an HTTPS redirect for browser authorization.

The server stores tokens in the system credential store through `keyring`, refreshes them before expiry and saves the result there. The local process needs access to that store.
