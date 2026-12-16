# Gemini Skill YT

A Gemini CLI and Google Antigravity workspace for YouTube research, original content creation, local media processing and owner-authorized scheduling. Based on [pedrambuilds/youtube-agent-skill](https://github.com/pedrambuilds/youtube-agent-skill), MIT; the original copyright and license are preserved. No Claude extension or browser sign-in automation is required. No MCP server is necessary: the agent uses local Python commands and official Google APIs.

## Install

Prerequisites: Git, Python 3.10+ (3.11/3.12 recommended), and a currently supported Gemini CLI or Antigravity installation. Install Node.js as required by Gemini CLI and run `npm install -g @google/gemini-cli` if needed. Media features also need ffmpeg/ffprobe, with a supported text renderer (ffmpeg drawtext/subtitles or Chrome, depending on the helper); install on Debian/Ubuntu with `sudo apt install ffmpeg`, macOS with `brew install ffmpeg`, Windows with `winget install Gyan.FFmpeg`. Do not run untrusted media on a privileged machine.

Linux/macOS:
```bash
git clone https://github.com/karthikbingi9/gemini-skill-YT.git
cd gemini-skill-YT
bash install.sh
source .venv/bin/activate
gemini
```

Windows PowerShell:
```powershell
git clone https://github.com/karthikbingi9/gemini-skill-YT.git
cd gemini-skill-YT
powershell -ExecutionPolicy Bypass -File install.ps1
.\.venv\Scripts\python.exe scripts\yt.py --help
gemini
```

On Windows use `.\.venv\Scripts\python.exe` in place of `python` below, or activate the environment under your usual execution policy. Open this cloned folder as your Antigravity workspace; both tools discover the committed `.agents/skills/<name>/SKILL.md` layout. In Gemini CLI run `/skills list` and reload if needed. In Antigravity check Customizations > Skills and invoke e.g. `/yt-script`. Approve skill activation only after reviewing source. Keep the workspace root as current directory; copying individual skills elsewhere will break relative helper paths. Hosted/remote Antigravity requires its own installed dependencies and secure credential setup; local scheduling is the recommended execution model.

## What it does

| Skill | Purpose |
|---|---|
| yt-script / yt-hook | Original scripts, three hooks, voice profile, retention-aware revisions |
| yt-title / yt-seo / yt-human | Titles, metadata, chapters, tags, hashtags and natural-language edits |
| yt-thumb / yt-shorts | Local frame-based thumbnails and captioned vertical clips |
| yt-ideas / yt-stats | Competitor and channel research, popular video discovery, owner analytics |
| yt-retention | Sampled audience-retention data, local drop detection, transcript alignment |
| yt-reply / yt-plan | Comment-reply drafts, optional approved single reply and weekly plans; manual hearts |
| yt-automation | Numerical file order, Drive or local source, dry run, durable scheduling |

Gemini itself generates scripts, titles, ideas and other editorial drafts. No paid Gemini API key is needed by the Python uploader. Filename-based upload titles and configured common metadata are deterministic, not AI-generated or video-aware. Gemini can draft reviewed per-video metadata in config/local.json using video_metadata, keyed by exact filename. Each entry supports title, description, tags, made_for_kids and contains_synthetic_media. Review in dry run before applying. The suite does not render whole original videos from scripts.

## Google authorization

1. Create a project at https://console.cloud.google.com/. Enable YouTube Data API v3, Drive API (Drive source only), and YouTube Analytics API (owner reports only).
2. Configure OAuth consent (audience/test users as appropriate); create an OAuth **Desktop app** client. Download its JSON to a private path outside the repo. Never upload this JSON or tokens to GitHub.
3. Set the path in your shell:
   - Linux/macOS: `export GOOGLE_OAUTH_CLIENT_FILE="$HOME/private/client_secret.json"`
   - PowerShell: `$env:GOOGLE_OAUTH_CLIENT_FILE = "$HOME\private\client_secret.json"`
4. Authorize only the roles you need, locally with a browser:
```bash
python scripts/yt.py auth upload
python scripts/yt.py auth drive
python scripts/yt.py auth analytics
python scripts/yt.py auth read
```
   Upload requests youtube.upload and youtube.readonly (channel identity check); Drive uses drive.readonly to discover existing arbitrary files; analytics uses yt-analytics.readonly and youtube.readonly (required by the current reports endpoint); optional single-reply authorization uses youtube.force-ssl; public research uses youtube.readonly or an optional restricted YOUTUBE_API_KEY environment variable. Approve the correct YouTube channel/Brand Account. No Gmail permissions, no service-account workaround. Drive read-only is a broad restricted scope: use a dedicated account/folder where appropriate. OAuth verification, consent requirements and refresh-token lifetime depend on project/audience; External Testing tokens may expire after seven days. Reauthorize if revoked. Never use an agent to read the credentials.
5. Credentials and SQLite state are stored under ~/.gemini-youtube-agent by default (override YT_AGENT_STATE with an absolute private persistent path). POSIX directory/file modes are restricted; on Windows use an account-private NTFS directory, verify ACLs, and preferably full-disk encryption. Tokens are plaintext at rest, not a system keychain; protect backups and do not sync this directory to public/cloud storage. Revoke access in Google Account and delete tokens/state when no longer needed, honoring applicable API data deletion requirements. Retain a private state backup while operating to avoid losing duplicate protection.

## Schedule videos

Copy config/example.json to config/local.json (ignored by Git). For local videos set source to local, folder to a path relative to the config file or an absolute path. For Drive set source to drive and folder_id to the ID after /folders/ in the exact source folder URL. Only direct video files are processed; nested folders and shortcuts are not followed. Set channel_id to the 24-character UC channel ID, not a handle. Use `python scripts/yt.py channel @yourhandle` to find it. Set timezone, times, days_ahead (1–7), category, approved metadata, made_for_kids and synthetic-content disclosure accurately. The example uses 05:00, 07:00, 09:00 Asia/Kolkata. Example per-video metadata: `"video_metadata": {"001.mp4": {"title": "An approved title", "description": "An accurate description", "tags": ["shorts"]}}`. Use distinct filenames or separate source folders. Default schedules **tomorrow**, not today; days_ahead fills a rolling horizon, excluding occupied state slots. DST nonexistent wall times are skipped, repeated ones use first fold. Never choose audience/disclosure based on automated guesses.

```bash
python scripts/yt.py queue --config config/local.json
python scripts/yt.py status --config config/local.json
```

Dry run does not upload or reserve slots. Drive preview lists file IDs and names; duplicate content across different IDs is verified after download on apply. Local dry run hashes candidate files. Files are naturally sorted (1, 2, 10). The owner must approve the plan, ensure rights and compliance, set rights_confirmed and allow_live_uploads to true, then personally run:
```bash
python scripts/yt.py queue --config config/local.json --apply
```
This actually uploads private videos and requests future publication via status.publishAt; do not run it just to test. It checks the authorized channel before uploading. YouTube controls processing, scheduling and actual publication; verify in Studio. The output records the requested schedule, not confirmation of publication. Do not independently schedule overlapping slots in Studio or other software; the database tracks only this installation's uploads. One durable state directory and one scheduler per channel; do not share the DB over a network filesystem.

### Unattended execution

First do interactive OAuth and dry run as the same OS user that will run the scheduled task. Keep the machine online and its timezone correctly configured. Schedule a daily job at e.g. 20:00 local time to fill tomorrow's slots. Linux/macOS crontab example (replace paths):
```cron
0 20 * * * cd /absolute/gemini-skill-YT && /absolute/gemini-skill-YT/.venv/bin/python scripts/yt.py queue --config config/local.json --apply >> "$HOME/yt-queue.log" 2>&1
```
On Windows Task Scheduler create a daily trigger, program `C:\path\gemini-skill-YT\.venv\Scripts\python.exe`, arguments `scripts\yt.py queue --config config/local.json --apply`, Start in `C:\path\gemini-skill-YT`. Run with your normal account, not SYSTEM. Use the same persistent state directory and ensure the computer can wake/run. The upload token refreshes without a browser while valid. Never schedule the agent's interactive prompt itself; no AI quota is consumed by scheduled uploads. Disable the task immediately if permission is revoked, channel changes, or rights change.

### Failure recovery

SQLite commits an intent before an upload begins. Same-session transient errors trigger bounded retries and server-offset checks, not a second insert. A crash, expired session, ambiguous response or failed initiation leaves a pending record; later runs stop. Inspect:
```bash
python scripts/yt.py status
python scripts/yt.py resolve "SOURCE_ID" --video-id VIDEO_ID
```
Use the video ID only after you have independently confirmed in Studio that it matches the pending asset. The tool checks ownership but cannot compare the uploaded bytes. If you are certain no upload exists, including delayed processing, use `python scripts/yt.py resolve "SOURCE_ID" --confirmed-not-uploaded`. Never clear a pending record while a worker is still active. No automatic restart of an ambiguous insert or guaranteed exactly-once semantics across lost databases/external uploaders. Restarting a failed Drive download before reservation is safe. No video deletions.

## Research and performance

```bash
python scripts/yt.py channel @yourhandle
python scripts/yt.py recent @yourhandle --limit 15
python scripts/yt.py trends --region IN
python scripts/yt.py comments VIDEO_ID --limit 15
python scripts/yt.py analytics --start 2026-11-01 --end 2026-11-07
python scripts/yt.py retention VIDEO_ID --start 2026-11-01 --end 2026-11-07 --duration 120 > curve.txt
```
Popular videos are the API's mostPopular results, not a comprehensive trending list or Google Trends feed. Public views and dates support competitor research; private retention is not accessible for competitors. Analytics results may be delayed, unavailable or sampled; retention causes are hypotheses. Use owner-provided Studio exports for audience online times, CTR, and unavailable metrics. Public comment reads do not post or heart. For an optional owner-reviewed single reply, save approved text to a local file, authorize `python scripts/yt.py auth reply` (the separate, broader youtube.force-ssl scope), then run `python scripts/yt.py reply COMMENT_ID --text-file reply.txt`. After inspecting the preview, the owner can run the same command with `--apply`. It checks the channel and existing identical replies; do not retry after an uncertain response until you inspect Studio. No automatic bulk replies or hearts; use Studio for hearts.

Example prompts in Gemini or Antigravity:
- "Use yt-ideas to research these three competitor handles, compare recent videos and propose ten original Shorts."
- "Use yt-script and yt-hook to write a 45-second original script. Give me three openings."
- "Use yt-title and yt-seo to write and validate metadata for my transcript."
- "Use yt-shorts to cut five captioned clips from my local video and SRT."
- "Use yt-automation to preview tomorrow's next files. Do not apply."

## Quotas, limits and compliance

As of December 2026, the official default quota is 100 video inserts per day, 100 search calls per day, and 10,000 combined daily units for other endpoints. Consult the current [quota calculator](https://developers.google.com/youtube/data/determine_quota_cost), [upload method](https://developers.google.com/youtube/data/reference/rest/v3/videos/insert), [audit guidance](https://developers.google.com/youtube/data/guides/quota_and_compliance_audits) and your Cloud Console before operating. API limits and audit/verification rules change; channel-level restrictions and processing delays are separate. Google may restrict publishing or authorization based on project status. Do not bypass restrictions with extra projects or accounts. API access generally has quota rather than per-upload fees; Gemini CLI usage, hosting, storage and network usage may incur costs. Local tools are free/open source except optional browser/host services. Follow [YouTube API developer policies](https://developers.google.com/youtube/terms/developer-policies), copyright, platform spam policies and content disclosures. Use only authorized assets and review every batch's metadata. Avoid unauthorized scraping, false engagement and mass repetitive uploads.

## Testing

```bash
python -m unittest discover -s tests -v
python -m compileall -q scripts .agents/skills tests
python .agents/skills/yt-title/titlecheck.py check examples/titles.txt
python .agents/skills/yt-retention/retention.py drops examples/curve.txt --srt examples/transcript.srt
```
Tests mock upload and auth; no real videos are published. CI covers Python syntax, queue logic, retry behavior and selected original helper smoke tests. Live Google APIs, Gemini/Antigravity runtime discovery, platform-specific installation and rendering require an appropriately configured host and are not represented as verified unless separately tested.

## Troubleshooting

- OAuth 401/403: correct account, API enabled, scope granted and project authorized; check quota and consent status. Reauthorize the specific role.
- No files: verify folder ID, folder sharing, file MIME/extension and direct children.
- No slots: tomorrow's slots may already be occupied in state; inspect status.
- Pending: reconcile in Studio rather than blindly clearing or deleting the database.
- ffmpeg error: verify ffmpeg/ffprobe and text filters or Chrome, check original helper --help.
- Missing skill: open the repo root and reload; verify your installed CLI supports .agents/skills.

See references/PORTING.md for the upstream mapping and limitations.
