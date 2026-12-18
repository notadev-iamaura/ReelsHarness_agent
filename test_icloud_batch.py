"""Tests use invented names and timestamps and never sign in."""

import contextlib
import io
import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import discovery as d
import icloud_batch as b

NOW = d.instant("2026-01-02T20:30:00+09:00")


class BatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.work = self.root / "work"
        self.work.mkdir()
        self.c = d.config(self.work)
        self.state = {"pending": {}, "through": None, "schema": 1}

    def line(self, kind, minutes, name):
        ts = (NOW - timedelta(minutes=minutes)).strftime(b.TIME_FORMAT)
        return os.fsencode(self.root / kind / ts / name) + b"\n"

    def test_limit_and_privacy(self):
        rows = (
            self.line("p", 7, "secret.JPEG")
            + self.line("v", 6, "secret.MOV")
            + self.line("s", 1, "example.PNG")
            + self.line("v", 3, "RPReplay_Final1_z.mov")
            + self.line("p", 12000, "old.png")
        )
        values, n, w, i, cross = b.parse(
            rows + b"WARNING library indexing\n",
            b"",
            self.root,
            b"fake",
            NOW - timedelta(days=7),
            NOW,
        )
        self.assertEqual((len(values), n, w, i, cross), (4, 5, 1, True, True))
        updated, stats = b.ingest(self.c, self.state, NOW, values, w, i, False)
        self.assertEqual(
            [stats[k] for k in ["new", "videos", "groups", "excluded", "partial"]],
            [2, 1, 1, 2, 1],
        )
        self.assertIsNone(updated["through"])
        for word in ["secret", "JPEG", "MOV", "example"]:
            self.assertNotIn(word, d.encode(updated))
        next_state, repeat = b.ingest(self.c, updated, NOW, values, 0, False, False)
        self.assertEqual(repeat["new"], 0)
        self.assertEqual(next_state["through"], NOW.isoformat())
        self.assertEqual(
            b.bounds(self.c, next_state, NOW + timedelta(hours=1)),
            NOW - timedelta(hours=71),
        )

    def test_unchanged_checkpoint_when_capped(self):
        self.state["through"] = (NOW - timedelta(hours=12)).isoformat()
        state, stats = b.ingest(self.c, self.state, NOW, [], 0, False, True)
        self.assertEqual(state["through"], self.state["through"])
        self.assertEqual(stats["partial"], 1)

    def test_collect_reload_and_exclusion(self):
        lines = self.line("v", 12, "secret_AAAAAAA.mov") + self.line(
            "p", 1, "secret_BBBBBBB.jpg"
        )
        log = io.StringIO()
        with (
            patch.object(b, "session", return_value="user@example.invalid"),
            patch("subprocess.Popen") as p,
            contextlib.redirect_stdout(log),
        ):
            child = p.return_value.__enter__.return_value
            child.returncode = 0
            child.communicate.return_value = (lines, b"")
            with patch.object(b, "CAPS", (2, 8)):
                b.collect(self.work, self.root, NOW)
            self.assertEqual(p.call_count, 2)
            for call in p.call_args_list:
                cmd = call.args[0]
                self.assertIn("--only-print-filenames", cmd)
                self.assertIn("--mfa-no-auto-push", cmd)
                self.assertFalse(
                    set(cmd)
                    & {
                        "--password",
                        "--delete-after-download",
                        "--auto-delete",
                        "--watch-with-interval",
                    }
                )
                self.assertEqual(call.kwargs["stdin"], b.subprocess.DEVNULL)
            self.assertIn("replay_new=0", log.getvalue())
            before = d.read(self.work / "inventory.json")
            self.assertEqual(len(before["pending"]), 2)
            child.returncode = 1
            child.communicate.return_value = (b"private", b"password for example")
            with tempfile.TemporaryDirectory() as td, self.assertRaises(RuntimeError):
                b.collect(self.work, Path(td), NOW)
            self.assertEqual(before, d.read(self.work / "inventory.json"))
            for s in ["secret", "example", "private", "user@"]:
                self.assertNotIn(s, log.getvalue())

    def test_invalid_time(self):
        with self.assertRaises(ValueError):
            b.parse(
                os.fsencode(self.root / "v/bad/secret.mov"),
                b"",
                self.root,
                b"fake",
                NOW,
                NOW,
            )


if __name__ == "__main__":
    unittest.main()
