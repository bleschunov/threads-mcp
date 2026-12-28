# Publishing media

A public source URL goes directly to Meta. Use an HTTP or HTTPS URL with a path ending in `.jpg`, `.jpeg`, `.png`, `.mov` or `.mp4`. Meta must be able to fetch it without authentication. The server cannot strip metadata or validate the bytes of remote files.

## Enable local files

**Anyone with a temporary URL can download its file while the tunnel is open.** Only allow a dedicated directory containing files you are willing to share. [Cloudflare Quick Tunnels](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/trycloudflare/) are intended for testing and have no uptime guarantee.

1. Install [cloudflared](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/downloads/) using Homebrew (`brew install cloudflared`) on macOS, Cloudflare's package repository on Linux or the Windows download on PATH. Verify `cloudflared --version` in the same environment as the MCP client. The server starts it automatically.
2. Edit the `[media]` section of [config.toml](architecture.md). Local access defaults to disabled. Use absolute paths or a home-relative path. On Windows use forward slashes such as `C:/Users/Alice/Pictures/Threads`.
3. Restart the client. If the tunnel fails, check network access, the executable path and Cloudflare's Quick Tunnel configuration restrictions. Public URLs still work independently.

```toml
[media]
allowed_media_dirs = ["~/Pictures/Threads"]
tunnel_timeout = 300
```

## Example

Replace the illustrative sources with files you control. Pass these arguments to `publish_post`.

```json
{
  "account": "alice",
  "text": "Sunset over Belgrade",
  "media": [
    {"source": "~/Pictures/Threads/sunset.jpg", "alt_text": "Pink clouds above the river"},
    {"source": "https://media.example.org/sunset.mp4"}
  ]
}
```

A single item becomes an image or video post. Two to twenty items become an ordered carousel. Keep optional alt text within 1,000 characters. Local images are limited to 8 MB and videos to 1 GB. Check [Meta's file requirements](https://developers.facebook.com/documentation/threads/posts) before publishing. The server does not transcode or resize media.

Local paths must identify regular files under an allowed directory without traversal or symbolic links. The server checks file contents and strips EXIF including GPS from temporary image copies. Originals stay untouched. Review videos and visible details yourself before sharing.

Each operation uses one tunnel, including across a thread. Only selected files receive unpredictable URLs. Directory listings are disabled. The MCP transport remains local. The server closes temporary delivery and removes snapshots after processing, failure, timeout or cancellation.
