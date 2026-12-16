"""Deterministic queue, configuration and durable upload state."""
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

UTC = timezone.utc
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
ID = re.compile(r"^[A-Za-z0-9_-]+$")


def config(path):
    p = Path(path)
    c = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(c, dict):
        raise ValueError("Configuration must be an object")
    if not isinstance(c.get("channel_id"), str) or not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", c["channel_id"]):
        raise ValueError("Set the exact UC channel ID")
    if c.get("source") not in ("local", "drive"):
        raise ValueError("source must be local or drive")
    if c["source"] == "drive":
        if not isinstance(c.get("folder_id"), str) or not ID.fullmatch(c["folder_id"]):
            raise ValueError("Set the Drive folder ID")
    elif not isinstance(c.get("folder"), str) or not c["folder"]:
        raise ValueError("Set folder to a local directory")
    ZoneInfo(c["timezone"])
    times = c.get("times")
    if not isinstance(times, list) or not 1 <= len(times) <= 24:
        raise ValueError("Provide 1–24 unique daily times")
    if any(not isinstance(t, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", t) for t in times) or len(set(times)) != len(times):
        raise ValueError("Use unique HH:MM times")
    if type(c.get("days_ahead", 1)) is not int or not 1 <= c.get("days_ahead", 1) <= 7:
        raise ValueError("days_ahead must be 1–7")
    if type(c.get("made_for_kids")) is not bool:
        raise ValueError("Explicit made_for_kids boolean required")
    if type(c.get("contains_synthetic_media", False)) is not bool:
        raise ValueError("contains_synthetic_media must be boolean")
    for k in ("allow_live_uploads", "rights_confirmed"):
        if type(c.get(k, False)) is not bool:
            raise ValueError(k + " must be boolean")
    if not isinstance(c.get("description", ""), str) or len(c.get("description", "").encode()) > 5000:
        raise ValueError("Description exceeds 5000 UTF-8 bytes")
    tags = c.get("tags", [])
    if not isinstance(tags, list) or any(not isinstance(t, str) or not t or "<" in t or ">" in t for t in tags):
        raise ValueError("tags must be nonempty strings")
    if sum(len(t) + 3 for t in tags) > 500:
        raise ValueError("Tags exceed conservative 500-character limit")
    if not isinstance(c.get("category_id", "22"), str) or not c.get("category_id", "22").isdigit():
        raise ValueError("category_id must be a numeric string")
    if any(x in c.get("description", "") for x in "<>"):
        raise ValueError("Description cannot contain angle brackets")
    c.setdefault("allow_live_uploads", False)
    c.setdefault("rights_confirmed", False)
    overrides = c.get("video_metadata", {})
    if not isinstance(overrides, dict):
        raise ValueError("video_metadata must map exact filenames to metadata objects")
    for name, item in overrides.items():
        if not isinstance(name, str) or not name or not isinstance(item, dict):
            raise ValueError("Invalid per-video metadata")
        if set(item) - {"title", "description", "tags", "made_for_kids", "contains_synthetic_media"}:
            raise ValueError("Unknown per-video metadata field")
        if "title" in item and (not isinstance(item["title"], str) or not item["title"].strip() or len(item["title"]) > 100 or any(x in item["title"] for x in "<>")):
            raise ValueError("Per-video title must be 1–100 characters without angle brackets")
        if "description" in item and (not isinstance(item["description"], str) or len(item["description"].encode()) > 5000 or any(x in item["description"] for x in "<>")):
            raise ValueError("Invalid per-video description")
        if "tags" in item and (not isinstance(item["tags"], list) or any(not isinstance(t, str) or not t or "<" in t or ">" in t for t in item["tags"]) or sum(len(t)+3 for t in item["tags"]) > 500):
            raise ValueError("Invalid per-video tags")
        for k in ("made_for_kids", "contains_synthetic_media"):
            if k in item and type(item[k]) is not bool:
                raise ValueError("Per-video disclosure must be boolean")
    if c["source"] == "local":
        c["folder"] = str((p.parent / c["folder"]).resolve())
    return c


def natural(name):
    return tuple((0, int(x)) if x.isdigit() else (1, x.casefold())
                 for x in re.split(r"(\d+)", name))


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for data in iter(lambda: f.read(1024 * 1024), b""):
            h.update(data)
    return h.hexdigest()


def local_files(folder):
    p = Path(folder)
    if not p.is_dir():
        raise ValueError("Local source folder does not exist")
    for f in sorted(p.iterdir(), key=lambda x: (natural(x.name), x.name)):
        if f.is_file() and not f.is_symlink() and f.suffix.lower() in VIDEO_EXT and f.stat().st_size > 0:
            yield {"id": "local:" + str(f.resolve()), "name": f.name,
                   "sha": digest(f), "path": str(f)}


def slots(c, now=None):
    now = now or datetime.now(UTC)
    tz = ZoneInfo(c["timezone"])
    day = now.astimezone(tz).date()
    result = []
    for n in range(1, c.get("days_ahead", 1) + 1):
        for t in sorted(c["times"]):
            dt = datetime.fromisoformat(str(day + timedelta(days=n)) + "T" + t).replace(tzinfo=tz)
            u = dt.astimezone(UTC)
            # Skip nonexistent wall-clock times; choose first fold on ambiguous times.
            if u.astimezone(tz).replace(tzinfo=None) != dt.replace(tzinfo=None):
                continue
            result.append(u.isoformat().replace("+00:00", "Z"))
    return result


def metadata(c, name, slot):
    title = Path(name).stem.replace("_", " ").strip()
    title = re.sub(r"[<>]", "", title).strip()[:100]
    override = c.get("video_metadata", {}).get(name, {})
    title = override.get("title", title)
    if not title:
        raise ValueError("Filename does not provide a valid title")
    return {"snippet": {"title": title, "description": override.get("description", c.get("description", "")),
                        "tags": override.get("tags", c.get("tags", [])), "categoryId": c.get("category_id", "22")},
            "status": {"privacyStatus": "private", "publishAt": slot,
                       "selfDeclaredMadeForKids": override.get("made_for_kids", c["made_for_kids"]),
                       "containsSyntheticMedia": override.get("contains_synthetic_media", c.get("contains_synthetic_media", False))}}


class State:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=10, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS uploads (
          channel TEXT NOT NULL, source TEXT NOT NULL, sha TEXT NOT NULL,
          slot TEXT NOT NULL, name TEXT NOT NULL, status TEXT NOT NULL,
          video_id TEXT, PRIMARY KEY(channel,source),
          UNIQUE(channel,sha), UNIQUE(channel,slot))""")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.db.close()

    def rows(self, channel):
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM uploads WHERE channel=? ORDER BY slot", (channel,))]

    def reserve(self, channel, f, slot):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if self.db.execute("SELECT 1 FROM uploads WHERE channel=? AND status='pending'", (channel,)).fetchone():
                raise ValueError("Uncertain upload exists; reconcile before proceeding")
            self.db.execute("INSERT INTO uploads VALUES(?,?,?,?,?,'pending',NULL)",
                            (channel, f["id"], f["sha"], slot, f["name"]))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def complete(self, channel, source, video):
        cur = self.db.execute("UPDATE uploads SET status='uploaded',video_id=? WHERE channel=? AND source=? AND status='pending'",
                              (video, channel, source))
        if cur.rowcount != 1:
            raise ValueError("No pending record")

    def clear(self, channel, source):
        cur = self.db.execute("DELETE FROM uploads WHERE channel=? AND source=? AND status='pending'", (channel, source))
        if cur.rowcount != 1:
            raise ValueError("No pending record")


def plan(files, existing, available):
    if any(x["status"] == "pending" for x in existing):
        raise ValueError("Pending upload: inspect status and reconcile before further uploads")
    used = {x["slot"] for x in existing}
    seen = {x["source"] for x in existing}
    hashes = {x["sha"] for x in existing}
    it = iter(t for t in available if t not in used)
    for f in files:
        if f["id"] in seen or f.get("sha") in hashes:
            continue
        t = next(it, None)
        if t is None:
            break
        seen.add(f["id"])
        if f.get("sha"):
            hashes.add(f["sha"])
        yield f, t
