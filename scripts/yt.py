#!/usr/bin/env python3
"""Gemini YouTube agent: explicit, auditable CLI."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
from zoneinfo import ZoneInfo

import core
import google_api as api


def output(value):
    print(json.dumps(value, indent=2, ensure_ascii=False))


def queue(args):
    c = core.config(args.config)
    if args.apply and not (c["allow_live_uploads"] and c["rights_confirmed"]):
        raise ValueError("Live uploads require allow_live_uploads and rights_confirmed")
    with core.State(api.root() / "uploads.sqlite") as state:
        channel = c["channel_id"]
        old = state.rows(channel)
        if any(r["status"] == "pending" for r in old):
            raise ValueError("Pending upload: run status and reconcile first")
        drive = api.session("drive") if c["source"] == "drive" else None
        files = api.drive_files(drive, c["folder_id"]) if drive else list(core.local_files(c["folder"]))
        available = core.slots(c)
        # Apply downloads and hashes every candidate before assigning a slot.
        # Drive dry-run uses IDs only; content duplicates may be skipped on apply.
        if not args.apply:
            items = [{"source": f["id"], "name": f["name"], "utc": t,
                      "local": datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(ZoneInfo(c["timezone"])).isoformat(),
                      "metadata": core.metadata(c, f["name"], t)}
                     for f, t in core.plan(files, old, available)]
            output({"dry_run": True, "channel_id": channel, "source": c["source"],
                    "drive_content_dedup_deferred": bool(drive), "queue": items})
            return
        yt = api.session("upload")
        api.verify_channel(yt, channel)
        used = {r["slot"] for r in old}
        seen = {r["source"] for r in old}
        hashes = {r["sha"] for r in old}
        available = [t for t in available if t not in used]
        for f in files:
            if not available:
                break
            if f["id"] in seen or f.get("sha") in hashes:
                continue
            with tempfile.TemporaryDirectory(prefix="video-", dir=api.root()) as temp:
                suffix = Path(f["name"]).suffix.lower()
                path = Path(temp) / ("asset" + suffix)
                if drive:
                    api.download(drive, f, path)
                else:
                    shutil.copyfile(f["path"], path)
                sha = core.digest(path)
                if not drive and sha != f["sha"]:
                    raise ValueError("Local file changed since scanning; retry after it stabilizes")
                if sha in hashes:
                    continue
                f["sha"] = sha
                t = available.pop(0)
                if datetime.fromisoformat(t.replace("Z", "+00:00")) <= datetime.now(timezone.utc):
                    raise ValueError("Planned publish time elapsed; refusing upload")
                body = core.metadata(c, f["name"], t)
                state.reserve(channel, f, t)
                video = api.upload(yt, path, body)
                state.complete(channel, f["id"], video)
                seen.add(f["id"])
                hashes.add(sha)
                output({"status": "uploaded", "id": video, "name": f["name"], "publishAt_requested": t})
        output({"queue_finished": True, "unused_slots": available})


def status(args):
    c = core.config(args.config)
    with core.State(api.root() / "uploads.sqlite") as state:
        output(state.rows(c["channel_id"]))


def resolve(args):
    c = core.config(args.config)
    with core.State(api.root() / "uploads.sqlite") as state:
        pending = [r for r in state.rows(c["channel_id"]) if r["status"] == "pending" and r["source"] == args.source_id]
        if len(pending) != 1:
            raise ValueError("No matching pending record")
        if args.video_id:
            if not re.fullmatch(r"[A-Za-z0-9_-]{11}", args.video_id):
                raise ValueError("Invalid video ID")
            yt = api.session("upload")
            api.verify_channel(yt, c["channel_id"])
            videos = api.get(yt, api.YT + "videos", {"part": "snippet,status", "id": args.video_id}).get("items", [])
            if len(videos) != 1 or videos[0]["snippet"]["channelId"] != c["channel_id"]:
                raise ValueError("Video not found on authorized channel")
            state.complete(c["channel_id"], args.source_id, args.video_id)
        else:
            state.clear(c["channel_id"], args.source_id)
        output({"resolved": args.source_id})


def report(args):
    s = api.public_client()
    if args.cmd == "channel":
        output(api.channel(s, args.channel))
    elif args.cmd == "recent":
        ch = api.channel(s, args.channel)
        uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
        ids = [x["contentDetails"]["videoId"] for x in api.pages(s, api.YT + "playlistItems",
               {"part": "contentDetails", "playlistId": uploads, "maxResults": 50}, args.limit)]
        items = []
        for i in range(0, len(ids), 50):
            items.extend(api.get(s, api.YT + "videos", {"part": "snippet,statistics,contentDetails",
                         "id": ",".join(ids[i:i+50])}).get("items", []))
        output(items)
    elif args.cmd == "trends":
        output(api.get(s, api.YT + "videos", {"part": "snippet,statistics", "chart": "mostPopular",
                       "regionCode": args.region, "maxResults": args.limit}))
    elif args.cmd == "comments":
        output(list(api.pages(s, api.YT + "commentThreads", {"part": "snippet", "videoId": args.video_id,
                         "maxResults": 100, "textFormat": "plainText"}, args.limit)))


def reply(args):
    """Send only a specific, owner-reviewed reply on the authorized channel."""
    c = core.config(args.config)
    message = Path(args.text_file).read_text(encoding="utf-8").strip()
    if not message or len(message) > 10000:
        raise ValueError("Reply text must be nonempty and at most 10000 characters")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,200}", args.parent_id):
        raise ValueError("Invalid parent comment ID")
    body = {"snippet": {"parentId": args.parent_id, "textOriginal": message}}
    if not args.apply:
        output({"dry_run": True, "channel_id": c["channel_id"], "body": body})
        return
    s = api.session("reply")
    api.verify_channel(s, c["channel_id"])
    parent = api.get(s, api.YT + "comments", {"part": "snippet", "id": args.parent_id}).get("items", [])
    if len(parent) != 1 or parent[0]["snippet"].get("channelId") != c["channel_id"] or parent[0]["snippet"].get("parentId"):
        raise ValueError("Parent must be a top-level comment on the authorized channel")
    for item in api.pages(s, api.YT + "comments", {"part": "snippet", "parentId": args.parent_id, "maxResults": 100, "textFormat": "plainText"}):
        snippet = item["snippet"]
        if snippet.get("authorChannelId", {}).get("value") == c["channel_id"] and snippet.get("textOriginal", snippet.get("textDisplay", "")).strip() == message:
            output({"status": "already_replied", "id": item["id"]})
            return
    # No retry on POST: if outcome is uncertain, inspect Studio first.
    r = s.post(api.YT + "comments", params={"part": "snippet"}, json=body, timeout=60, allow_redirects=False)
    if not r.ok:
        raise ValueError("Reply failed: HTTP " + str(r.status_code) + "; check Studio before retrying")
    output({"status": "posted", "id": r.json()["id"]})


def analytics(args):
    from datetime import date
    if date.fromisoformat(args.start) > date.fromisoformat(args.end):
        raise ValueError("Start must not be after end")
    s = api.session("analytics")
    params = {"ids": "channel==MINE", "startDate": args.start, "endDate": args.end}
    if args.cmd == "retention":
        if args.duration <= 0 or not re.fullmatch(r"[A-Za-z0-9_-]{11}", args.video_id):
            raise ValueError("Provide valid video ID and positive duration")
        params.update({"metrics": "audienceWatchRatio", "dimensions": "elapsedVideoTimeRatio",
                       "filters": "video==" + args.video_id, "sort": "elapsedVideoTimeRatio"})
        rows = api.get(s, api.ANALYTICS, params).get("rows", [])
        if not rows:
            raise ValueError("No retention data available for this period")
        # API provides sampled elapsed ratios, not exact event timestamps.
        samples = {}
        for ratio, watch in rows:
            samples[round(ratio * args.duration)] = watch * 100
        for seconds, watch in sorted(samples.items()):
            print(f"{seconds // 60}:{seconds % 60:02d} {watch:.2f}%")
    else:
        params["metrics"] = "views,estimatedMinutesWatched,subscribersGained,subscribersLost,averageViewDuration,averageViewPercentage"
        output(api.get(s, api.ANALYTICS, params))


def bounded(n):
    value = int(n)
    if not 1 <= value <= 50:
        raise argparse.ArgumentTypeError("limit must be 1–50")
    return value


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    auth = sub.add_parser("auth", help="Authorize one API role using desktop OAuth")
    auth.add_argument("role", choices=api.SCOPES)
    auth.set_defaults(run=lambda a: (api.session(a.role, authorize=True), print("Authorization saved")))
    for name, run in (("queue", queue), ("status", status), ("resolve", resolve)):
        x = sub.add_parser(name)
        x.add_argument("--config", default="config/local.json")
        x.set_defaults(run=run)
        if name == "queue":
            x.add_argument("--apply", action="store_true", help="Actually upload and request future publication")
        if name == "resolve":
            x.add_argument("source_id")
            g = x.add_mutually_exclusive_group(required=True)
            g.add_argument("--video-id", help="Owner-verified matching upload")
            g.add_argument("--confirmed-not-uploaded", action="store_true",
                           help="Only after owner verified no upload exists in Studio")
    x = sub.add_parser("reply", help="Preview or send a single reviewed comment reply")
    x.add_argument("parent_id")
    x.add_argument("--text-file", required=True)
    x.add_argument("--config", default="config/local.json")
    x.add_argument("--apply", action="store_true")
    x.set_defaults(run=reply)
    for name in ("channel", "recent", "trends", "comments"):
        x = sub.add_parser(name)
        if name in ("channel", "recent"):
            x.add_argument("channel")
        if name == "comments":
            x.add_argument("video_id")
        if name == "trends":
            x.add_argument("--region", default="IN")
        if name != "channel":
            x.add_argument("--limit", type=bounded, default=15)
        x.set_defaults(run=report)
    for name in ("analytics", "retention"):
        x = sub.add_parser(name)
        x.add_argument("--start", required=True)
        x.add_argument("--end", required=True)
        if name == "retention":
            x.add_argument("video_id")
            x.add_argument("--duration", type=int, required=True)
        x.set_defaults(run=analytics)
    return p


def main():
    args = parser().parse_args()
    try:
        args.run(args)
        return 0
    except KeyboardInterrupt:
        print("Interrupted; check status before retrying uploads.", file=sys.stderr)
        return 130
    except ValueError as exc:
        print("Error: " + str(exc), file=sys.stderr)
        return 1
    except Exception as exc:
        # Requests exceptions can include OAuth credentials or resumable URLs.
        print("Operation failed (" + type(exc).__name__ + "); check config, authorization and status.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
