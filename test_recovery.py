"""End-to-end staging, retry limits, gates and non-destructive recovery."""

import errno
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import agent
import recovery
import reel
import start
import workflow as wf


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = r = Path(tmp.name).resolve()
        self.run = r / "run.json"
        reel.ff(
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=180x320:rate=30:duration=0.5",
            "-an",
            "-c:v",
            "libx264",
            r / "v.mp4",
        )
        start.create(r / "raw.json", [r / "v.mp4"])
        agent.save(
            r / "raw.json", r / "base.json", agent.read(r / "raw.json"), None, []
        )
        wf.init(self.run, "direct")
        wf.record(self.run, "snapshot", "base.json")

    def test_retry_and_recover(self):
        r = self.root
        (r / "final.srt").write_text("earlier")
        real = reel.render

        def transient(p, root, out, width, clean):
            if call.call_count == 1:
                out.write_bytes(b"incomplete")
                raise TimeoutError("test")
            real(p, root, out, width, clean)

        with patch("reel.render", side_effect=transient) as call:
            result = recovery.render(self.run, "final.mp4", 360)
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["output"], "final-r2.mp4")
        self.assertEqual((r / "final.srt").read_text(), "earlier")
        self.assertEqual(result["next"], "qa")
        self.assertFalse(list(r.glob(".attempt-*")))
        with self.assertRaises(ValueError):
            recovery.render(self.run, "final.mp4", 360)
        original = self.run.read_bytes()
        (r / result["output"]).unlink()
        self.assertEqual(recovery.status(self.run)["category"], "integrity")
        with self.assertRaises(ValueError):
            recovery.branch(self.run, r / "retry.json", "render")
        new = recovery.branch(self.run, r / "retry.json")
        self.assertEqual(new["next"], "render")
        self.assertNotEqual(new["id"], result["id"])
        self.assertEqual(self.run.read_bytes(), original)

    def test_fail_closed(self):
        self.assertEqual(recovery.classify(OSError(errno.ENOSPC, "test"))[0], "storage")
        with self.assertRaises(ValueError):
            recovery.render(self.run, "../out.mp4", 360)
        with self.assertRaises(ValueError):
            recovery.render(self.run, "out.mp4", 360, 3)
        for exc, expected in [
            (PermissionError(), 1),
            (TimeoutError(), 2),
            (ValueError("bad mask"), 1),
        ]:
            with patch("reel.render", side_effect=exc) as call:
                with self.assertRaises(type(exc)):
                    recovery.render(self.run, "out.mp4", 360)
                self.assertEqual(call.call_count, expected)
        with patch("quality.technical", side_effect=ValueError("QC failed")) as check:
            with self.assertRaisesRegex(ValueError, "QC failed"):
                recovery.render(self.run, "out.mp4", 360)
            self.assertEqual(check.call_count, 1)
        self.assertFalse(list(self.root.glob("out.*")))
        self.assertEqual(wf.resume(self.run)["next"], "render")


if __name__ == "__main__":
    unittest.main()
