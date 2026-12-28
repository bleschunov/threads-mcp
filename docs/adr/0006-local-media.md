# Serve local media through Cloudflare Quick Tunnels

The Threads API can fetch media from public URLs. To support local images and videos without requiring users to provision storage, expose the selected media temporarily through a Cloudflare Quick Tunnel. Existing public URLs can go directly to Threads.

This adds a dependency on Cloudflare and makes the media reachable by anyone with its URL while the tunnel is open. The MCP server remains local over stdio. Only the media delivery endpoint needs public access.

[Cloudflare Quick Tunnels](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/trycloudflare/) are intended for testing and development. Availability is a trade-off for avoiding persistent infrastructure.
