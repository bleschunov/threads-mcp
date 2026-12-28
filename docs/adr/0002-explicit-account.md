# Require an explicit account for each Threads operation

One server supports multiple connected accounts. Requiring the agent to choose an account for every operation prevents a change in one conversation from silently changing the author in another.

The agent selects an account by username, for example `account="bleschunov"`. At startup the server validates each token and retrieves the account ID and username. The `list_accounts` tool reports each account's capabilities. When a permission is missing, the server explains which permission the operation requires.
