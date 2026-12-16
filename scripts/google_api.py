"""Official Google OAuth and REST clients. No browser scraping."""
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

YT = "https://www.googleapis.com/youtube/v3/"
DRIVE = "https://www.googleapis.com/drive/v3/"
ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
SCOPES = {
    "read": ["https://www.googleapis.com/auth/youtube.readonly"],
    "upload": ["https://www.googleapis.com/auth/youtube.upload",
               "https://www.googleapis.com/auth/youtube.readonly"],
    "drive": ["https://www.googleapis.com/auth/drive.readonly"],
    "analytics": ["https://www.googleapis.com/auth/yt-analytics.readonly",
                  "https://www.googleapis.com/auth/youtube.readonly"],
    "reply": ["https://www.googleapis.com/auth/youtube.force-ssl"],
}
TRANSIENT = {429, 500, 502, 503, 504}


def root():
    p = Path(os.environ.get("YT_AGENT_STATE", str(Path.home() / ".gemini-youtube-agent"))).expanduser()
    p.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != "nt":
        p.chmod(0o700)
    return p


def save_private(path, content):
    import tempfile
    fd, name = tempfile.mkstemp(prefix=".token-", dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        if os.name != "nt":
            tmp.chmod(0o600)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def session(role, authorize=False):
    from google.auth.transport.requests import AuthorizedSession, Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    p = root() / (role + ".json")
    scopes = SCOPES[role]
    if authorize:
        client = os.environ.get("GOOGLE_OAUTH_CLIENT_FILE")
        if not client:
            raise ValueError("Set GOOGLE_OAUTH_CLIENT_FILE to desktop OAuth client JSON")
        flow = InstalledAppFlow.from_client_secrets_file(client, scopes)
        creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
        if not creds.refresh_token:
            raise ValueError("No refresh token returned; revoke access and authorize again")
    else:
        if not p.is_file():
            raise ValueError("Run auth " + role + " interactively first")
        creds = Credentials.from_authorized_user_file(str(p), scopes)
        if not creds.valid:
            if not creds.refresh_token:
                raise ValueError("Missing refresh token; authorize again")
            creds.refresh(Request())
    if not creds.has_scopes(scopes):
        raise ValueError("Required OAuth scopes not granted")
    save_private(p, creds.to_json())
    return AuthorizedSession(creds, max_refresh_attempts=0)


def public_client():
    import requests
    key = os.environ.get("YOUTUBE_API_KEY")
    if key:
        s = requests.Session()
        s.headers["X-Goog-Api-Key"] = key
        return s
    return session("read")


def get(s, url, params=None):
    for i in range(5):
        try:
            r = s.get(url, params=params, timeout=60)
        except (OSError, TimeoutError):
            if i == 4:
                raise ValueError("Read request failed after retries") from None
        else:
            if r.ok:
                return r.json()
            if r.status_code not in TRANSIENT or i == 4:
                raise ValueError("Google read failed: HTTP " + str(r.status_code))
        time.sleep(2 ** i)
    raise ValueError("Read retries exhausted")


def pages(s, url, params, limit=None):
    token = None
    count = 0
    while True:
        data = get(s, url, dict(params, **({"pageToken": token} if token else {})))
        for item in data.get("items", data.get("files", [])):
            yield item
            count += 1
            if limit is not None and count >= limit:
                return
        token = data.get("nextPageToken")
        if not token:
            return


def channel(s, ident=None):
    params = {"part": "snippet,statistics,contentDetails", "maxResults": 1}
    if ident is None:
        params["mine"] = "true"
    elif ident.startswith("@"):
        params["forHandle"] = ident
    else:
        params["id"] = ident
    items = get(s, YT + "channels", params).get("items", [])
    if len(items) != 1:
        raise ValueError("Channel unavailable or ambiguous")
    return items[0]


def verify_channel(s, expected):
    if channel(s)["id"] != expected:
        raise ValueError("Authenticated YouTube channel does not match configuration")


def drive_files(s, folder):
    from core import natural, VIDEO_EXT
    files = pages(s, DRIVE + "files", {"q": "'" + folder + "' in parents and trashed = false",
                  "fields": "nextPageToken,files(id,name,mimeType,size,md5Checksum)", "pageSize": 1000})
    items = [{"id": "drive:" + f["id"], "name": f["name"], "size": int(f.get("size", 0)),
              "md5": f.get("md5Checksum")}
             for f in files if f.get("mimeType", "").startswith("video/")
             and Path(f["name"]).suffix.lower() in VIDEO_EXT and int(f.get("size", 0)) > 0]
    return sorted(items, key=lambda f: (natural(f["name"]), f["name"], f["id"]))


def download(s, f, dst):
    import hashlib
    h = hashlib.md5(usedforsecurity=False)
    r = s.get(DRIVE + "files/" + f["id"].split(":", 1)[1], params={"alt": "media"},
              stream=True, timeout=120)
    with r:
        if not r.ok:
            raise ValueError("Drive download failed: HTTP " + str(r.status_code))
        with open(dst, "wb") as out:
            for chunk in r.iter_content(1024 * 1024):
                out.write(chunk)
                h.update(chunk)
    if dst.stat().st_size != f["size"] or (f.get("md5") and h.hexdigest() != f["md5"]):
        raise ValueError("Drive file changed or download incomplete")


def session_url(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or not (
        parsed.hostname == "googleapis.com" or parsed.hostname.endswith(".googleapis.com")
    ) or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError("Unexpected resumable session host")
    return url


def upload(s, path, body):
    """One session only. Any unresolved outcome remains pending in SQLite."""
    import mimetypes
    size = path.stat().st_size
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    r = s.post("https://www.googleapis.com/upload/youtube/v3/videos",
               params={"uploadType": "resumable", "part": "snippet,status", "notifySubscribers": "false"},
               json=body, headers={"X-Upload-Content-Length": str(size), "X-Upload-Content-Type": mime},
               timeout=60, allow_redirects=False)
    if r.status_code not in (200, 201) or "Location" not in r.headers:
        raise ValueError("Upload initiation failed: HTTP " + str(r.status_code))
    url = session_url(r.headers["Location"])
    offset = 0
    failures = 0
    probe = False
    with path.open("rb") as file:
        while offset < size or probe:
            try:
                if probe:
                    headers = {"Content-Length": "0", "Content-Range": "bytes */" + str(size)}
                    r = s.put(url, data=b"", headers=headers, timeout=120, allow_redirects=False)
                else:
                    file.seek(offset)
                    data = file.read(min(8 * 1024 * 1024, size - offset))
                    if not data:
                        raise ValueError("Source changed during upload")
                    headers = {"Content-Type": mime, "Content-Length": str(len(data)),
                               "Content-Range": f"bytes {offset}-{offset+len(data)-1}/{size}"}
                    r = s.put(url, data=data, headers=headers, timeout=120, allow_redirects=False)
            except (OSError, TimeoutError):
                failures += 1
                if failures >= 5:
                    raise ValueError("Upload outcome uncertain; reconcile in Studio") from None
                probe = True
                time.sleep(2 ** failures)
                continue
            if r.status_code in (200, 201):
                video = r.json().get("id")
                if not isinstance(video, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video):
                    raise ValueError("Upload response did not contain a valid ID")
                return video
            if r.status_code == 308:
                m = re.fullmatch(r"bytes=0-(\d+)", r.headers.get("Range", ""))
                new = int(m.group(1)) + 1 if m else 0
                if new < offset or new > size:
                    raise ValueError("Invalid resumable upload range")
                failures = failures + 1 if new == offset else 0
                if failures >= 5:
                    raise ValueError("Upload stalled; reconcile in Studio")
                offset = new
                probe = offset == size
                continue
            if r.status_code in TRANSIENT:
                failures += 1
                if failures >= 5:
                    raise ValueError("Upload retry limit reached; reconcile in Studio")
                probe = True
                time.sleep(2 ** failures)
                continue
            raise ValueError("Upload stopped: HTTP " + str(r.status_code) + "; reconcile in Studio")
    raise ValueError("Upload outcome uncertain; reconcile in Studio")
