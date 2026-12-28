# Run locally over stdio

Each user runs threads-mcp locally over stdio. This avoids operating a network service and managing remote clients. HTTP transport is outside the project scope.

Launching with `uvx` gives the process access to the user's system credential store. Remove the template's Docker and Compose setup and container publishing workflow. Use GitHub Actions for checks and PyPI releases.
