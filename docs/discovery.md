# Reading Threads

Choose a connected viewer with `account`. The optional `username` in `get_profile` and `list_posts` selects the public subject. Omit it for your own account. [Meta's profile lookup](https://developers.facebook.com/documentation/threads/threads-profiles) requires an exact public username and at least 100 followers. Without advanced mentions access, [mentions](https://developers.facebook.com/documentation/threads/threads-mentions) may include only testers.

For paginated tools, request `limit` from 1 through 100 (default 20). Read `items`. When the result contains `cursor`, pass it unchanged to the same tool with the same viewer and filters. The final page omits the cursor. Content is fetched on demand and can change between calls.

## Post references

Use a numeric ID string whenever possible. For example, call `get_post` with `{"account":"alice","post":"12345"}`. An HTTPS link like `https://www.threads.com/@alice/post/ABC123` also works if the shortcode appears in up to five pages of 100 posts from the author's accessible listing. Legacy threads.net links in that format are accepted. Another author's listing needs `threads_profile_discovery`.

The [media reference](https://developers.facebook.com/documentation/threads/reference/media-retrieval) documents retrieval by ID. [oEmbed](https://developers.facebook.com/documentation/threads/tools-and-resources/embed-a-threads-post) is restricted to display use. The server does not open supplied links or scrape pages. For share links, older posts and replies outside those listings, get the ID from an authorized list, mention, search or conversation result.

## Conversations

[Meta limits reply management](https://developers.facebook.com/documentation/threads/retrieve-and-manage-replies) to the connected user's posts. Visibility of someone else's post does not imply access to its conversation.

- `list_replies` returns direct replies.
- `get_conversation` returns a flat page. A `parent_id` may reference another page. A missing parent stays unknown.
- `get_thread` reads available conversation pages and follows same-author parent links from the supplied post. `complete` refers to visible data. `ambiguous` stops before multiple plausible continuations. `incomplete` flags gaps. Inspect the conversation to decide how to proceed.

## Measurements

[Meta insights](https://developers.facebook.com/documentation/threads/insights) default here to views, likes, replies, reposts and quotes. Request a subset using `metrics`. Read the original `data` entries, including time series and total values. A missing metric differs from a measured zero.

- `get_account_insights` accepts paired ISO dates with `since` earlier than `until`, starting 2024-04-13. Meta defaults to yesterday through today. Account-only extras include `clicks`, `followers_count` and `follower_demographics`. Omit dates for both follower metrics. Demographics need at least 100 followers and one `breakdown` of `country`, `city`, `age` or `gender`.
- Post insights are lifetime measurements. They additionally support `shares`. The batch tool processes up to four targets concurrently, returning `results` and `errors` keyed by the original references. A rate limit stops new work.
