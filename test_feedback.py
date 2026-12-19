"""Check local memory using fictional edit history and a generated video."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import agent
import feedback
import reel
import start


class FeedbackTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        r = self.root = Path(temp.name).resolve()
        self.db = r / "local.sqlite"
        self.base, self.child = r / "base.json", r / "child.json"
        reel.ff(
            "-f",
            "lavfi",
            "-i",
            "color=gray:size=180x320:rate=30:duration=1",
            "-c:v",
            "libx264",
            r / "x.mp4",
        )
        raw = r / "raw.json"
        start.create(raw, [r / "x.mp4"])
        p = agent.read(raw)
        p["clips"][0]["cues"] = [
            dict(
                id="c",
                start=0,
                end=0.8,
                style="line",
                size=65,
                text="안녕",
                locked=True,
            )
        ]
        agent.save(raw, self.base, p, None, [])
        changes = [
            dict(clip="cut01", cue="c", set={"size": 69}),
            dict(clip="cut01", set={"gain": 2}),
        ]
        patch = dict(base=agent.projectid(p), changes=changes)
        updated, edits = agent.plan(p, patch, r)
        agent.save(self.base, self.child, updated, patch["base"], edits)

    def cli(self, task, *args):
        return json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    feedback.__file__,
                    task,
                    str(self.db),
                    *map(str, args),
                ]
            )
        )

    def test_lifecycle(self):
        args = self.base, self.child, "--reason", "조금 더 크게", "--project", "alpha"
        saved = self.cli("add", *args)
        self.assertTrue(saved["created"])
        self.assertFalse(self.cli("add", *args)["created"])
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError):
            feedback.add(self.db, self.base, self.child, "new", "preference", "alpha")
        (row,) = self.cli("list", "--project", "alpha")
        self.assertEqual(row["scope"], "once")
        self.assertEqual(row["edits"][0]["before"], 65)
        self.assertEqual(row["edits"][1]["after"], 2)
        self.assertEqual(row["revision"], agent.projectid(agent.load(self.child)))
        self.assertFalse(self.cli("list", "--scope", "preference"))
        self.assertTrue(self.cli("cancel", saved["id"])["cancelled"])
        self.assertFalse(self.cli("list"))
        self.assertTrue(self.cli("list", "--all")[0]["cancelled_at"])
        self.cli("add", *args, "--scope", "preference")
        self.assertEqual(len(feedback.records(self.db, scope="preference")), 1)

    def test_mismatches(self):
        with self.assertRaises(ValueError):
            feedback.add(self.db, self.child, self.base, "wrong pair")
        for key, value in [("before", 22), ("after", 72)]:
            bad = agent.read(self.child)
            bad["_checkpoint"]["edits"][0][key] = value
            file = self.root / f"{key}.json"
            file.write_text(json.dumps(bad))
            with self.assertRaises(ValueError):
                feedback.add(self.db, self.base, file, "untrusted")
        self.assertFalse(self.db.exists())

    def test_no_symlinks(self):
        link = self.root / "link.sqlite"
        link.symlink_to(self.db)
        with self.assertRaises(ValueError):
            feedback.add(link, self.base, self.child, "blocked")
        self.assertFalse(self.db.exists())


if __name__ == "__main__":
    unittest.main()
