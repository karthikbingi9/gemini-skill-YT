import contextlib
import io
import json
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import core
import google_api
import yt


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p = Path(self.tmp.name)
        self.s = core.State(self.p / "db")
        self.addCleanup(self.s.db.close)
        self.c = {"channel_id": "UC" + "a"*22, "source": "local", "folder": ".",
                  "timezone": "Asia/Kolkata", "times": ["09:00", "05:00", "07:00"],
                  "made_for_kids": False, "allow_live_uploads": False, "rights_confirmed": False}
        self.channel = self.c["channel_id"]
        self.cfg = self.p / "config.json"
        self.cfg.write_text(json.dumps(self.c))
        for name, value in [("10.mp4", b"ten"), ("2.mp4", b"two"), ("1.mp4", b"one"), ("3.mp4", b"two")]:
            (self.p / name).write_bytes(value)
        self.now = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
        self.slots = core.slots(self.c, self.now)

    def test_sort_schedule_and_dedupe(self):
        self.assertEqual(self.slots, ["2026-12-16T23:30:00Z", "2026-12-17T01:30:00Z", "2026-12-17T03:30:00Z"])
        files = list(core.local_files(self.p))
        self.assertEqual([x["name"] for x in files], ["1.mp4", "2.mp4", "3.mp4", "10.mp4"])
        result = list(core.plan(files, [], self.slots))
        self.assertEqual([f["name"] for f,t in result], ["1.mp4", "2.mp4", "10.mp4"])

    def test_pending_blocks_and_persists(self):
        f = next(core.local_files(self.p))
        self.s.reserve(self.channel, f, self.slots[0])
        reopened = core.State(self.p / "db")
        self.addCleanup(reopened.db.close)
        with self.assertRaises(ValueError):
            list(core.plan([f], reopened.rows(self.channel), self.slots))
        with self.assertRaises(ValueError):
            reopened.reserve(self.channel, f, self.slots[1])
        self.s.complete(self.channel, f["id"], "abc12345678")
        self.assertEqual(reopened.rows(self.channel)[0]["status"], "uploaded")
        self.assertEqual(list(core.plan([f], reopened.rows(self.channel), self.slots)), [])
        with self.assertRaises(sqlite3.IntegrityError):
            reopened.reserve(self.channel, dict(f, id="other"), self.slots[1])

    def test_config_and_dry_run(self):
        c = core.config(self.cfg)
        self.assertEqual(c["folder"], str(self.p.resolve()))
        args = yt.parser().parse_args(["queue", "--config", str(self.cfg)])
        with patch.object(google_api, "root", return_value=self.p), patch.object(google_api, "upload") as upload:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                yt.queue(args)
            self.assertEqual(len(json.loads(out.getvalue())["queue"]), 3)
            upload.assert_not_called()
        args.apply = True
        with self.assertRaises(ValueError):
            yt.queue(args)

    def test_live_mock_success_and_no_reupload(self):
        self.c.update(allow_live_uploads=True, rights_confirmed=True)
        self.cfg.write_text(json.dumps(self.c))
        args = yt.parser().parse_args(["queue", "--config", str(self.cfg), "--apply"])
        with patch.object(google_api, "root", return_value=self.p), patch.object(google_api, "session"), patch.object(google_api, "verify_channel"), patch.object(google_api, "upload", return_value="abc12345678") as upload, contextlib.redirect_stdout(io.StringIO()):
            yt.queue(args)
            yt.queue(args)
            self.assertEqual(upload.call_count, 3)
            self.assertEqual(upload.call_args.args[2]["status"]["privacyStatus"], "private")

    def test_live_mock_ambiguous_blocks(self):
        self.c.update(allow_live_uploads=True, rights_confirmed=True)
        self.cfg.write_text(json.dumps(self.c))
        args = yt.parser().parse_args(["queue", "--config", str(self.cfg), "--apply"])
        with patch.object(google_api, "root", return_value=self.p), patch.object(google_api, "session"), patch.object(google_api, "verify_channel"), patch.object(google_api, "upload", side_effect=ValueError("uncertain")) as upload:
            with self.assertRaises(ValueError):
                yt.queue(args)
            with self.assertRaises(ValueError):
                yt.queue(args)
            self.assertEqual(upload.call_count, 1)

    def test_reply_dry_run_and_existing_reply(self):
        from unittest.mock import Mock
        text = self.p / "reply.txt"
        text.write_text("Thank you!")
        args = yt.parser().parse_args(["reply", "parent", "--text-file", str(text), "--config", str(self.cfg)])
        client = Mock()
        with patch.object(google_api, "session", return_value=client) as session, contextlib.redirect_stdout(io.StringIO()):
            yt.reply(args)
            session.assert_not_called()
        args.apply = True
        parent = {"items": [{"snippet": {"channelId": self.channel}}]}
        prior = [{"id": "reply", "snippet": {"authorChannelId": {"value": self.channel}, "textOriginal": "Thank you!"}}]
        with patch.object(google_api, "session", return_value=client), patch.object(google_api, "verify_channel"), patch.object(google_api, "get", return_value=parent), patch.object(google_api, "pages", return_value=prior), contextlib.redirect_stdout(io.StringIO()):
            yt.reply(args)
            client.post.assert_not_called()

    def test_per_video_metadata(self):
        self.c["video_metadata"] = {"1.mp4": {"title": "Approved title", "description": "Approved description", "tags": ["shorts"]}}
        self.cfg.write_text(json.dumps(self.c))
        c = core.config(self.cfg)
        body = core.metadata(c, "1.mp4", self.slots[0])
        self.assertEqual(body["snippet"]["title"], "Approved title")
        self.assertEqual(body["snippet"]["tags"], ["shorts"])
        self.c["video_metadata"]["1.mp4"]["title"] = "<bad>"
        self.cfg.write_text(json.dumps(self.c))
        with self.assertRaises(ValueError):
            core.config(self.cfg)

    def test_metadata_and_url_validation(self):
        self.assertEqual(core.metadata(self.c, "1.mp4", self.slots[0])["status"]["privacyStatus"], "private")
        for url in ("http://www.googleapis.com/x", "https://googleapis.com.evil.test", "https://x@www.googleapis.com"):
            with self.assertRaises(ValueError):
                google_api.session_url(url)
        self.assertEqual(google_api.session_url("https://www.googleapis.com/x"), "https://www.googleapis.com/x")


class Response:
    def __init__(self, code, headers=None, data=None):
        self.status_code = code
        self.headers = headers or {}
        self.data = data or {}
    def json(self):
        return self.data


class UploadTests(unittest.TestCase):
    def test_same_session_recovery(self):
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "video.mp4"
            p.write_bytes(b"abc")
            s = Mock()
            s.post.return_value = Response(200, {"Location": "https://www.googleapis.com/upload/session"})
            s.put.side_effect = [Response(503), Response(308), Response(200, data={"id": "abc12345678"})]
            with patch.object(google_api.time, "sleep"):
                self.assertEqual(google_api.upload(s, p, {}), "abc12345678")
            self.assertEqual(s.post.call_count, 1)
            self.assertEqual(s.put.call_count, 3)
            self.assertEqual(s.put.call_args_list[1].kwargs["headers"]["Content-Range"], "bytes */3")


if __name__ == "__main__":
    unittest.main()
