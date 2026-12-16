# Porting notes

Upstream: https://github.com/pedrambuilds/youtube-agent-skill (MIT; pedrambuilds, 2026). The reference tree contains Claude marketplace/plugin metadata, twelve skill manifests, seven standard-library Python helpers, templates, dictionaries and six example files. All seven helpers and data/examples are retained. The retention helper now writes under ~/.gemini/youtube instead of ~/.claude/youtube. The twelve instruction files were rewritten for the shared native Agent Skills workspace standard; the new yt-automation skill exposes a separate Python CLI. Claude-specific marketplace metadata was deliberately omitted.

Original browser workflows: competitor research and public comments now use YouTube Data API, owner metrics and retention use Analytics API, weekly audience timing and unavailable Studio metrics use owner-supplied exports. Exact Studio graph hovering is not emulated; sampled retention is clearly labeled. Comment replies use a separately authorized, owner-reviewed single reply command; hearts and thumbnail A/B tests remain manual (no official API for hearts or Studio test workflow). Existing local FFmpeg/browser rendering helpers remain upstream code, not a new fully audited media engine. No browser login cookies or MCP dependency. Gemini runs scripts and generates text directly; no invented Gemini API response.

Security changes: explicit authorization, per-role tokens, channel identity validation, no default publishing, private scheduled inserts, same-session recovery, durable pending records, unique content hash/source/slot constraints, bounded timeouts, manual reconciliation and sanitized request errors. Limits: no cross-process resumable session recovery; pending records require owner checks. No external upload history import, reviewed per-file metadata supported, but no video-aware unattended metadata generation, no live OAuth/API tests without credentials, no runtime verification of Gemini/Antigravity discovery here. Do not assume a full vulnerability audit or dependency CVE scan.

Official references:
- https://geminicli.com/docs/cli/using-agent-skills/
- https://antigravity.google/docs/skills/
- https://developers.google.com/youtube/data/guides/using_resumable_upload_protocol
- https://developers.google.com/youtube/data/reference/rest/v3/videos/insert
- https://developers.google.com/youtube/data/reference/rest/v3/videos
- https://developers.google.com/youtube/analytics/reference/reports/query
- https://developers.google.com/identity/protocols/oauth2/native-app
