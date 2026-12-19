"""Exercise reviewed timing, crop safety and emotion-based movement on synthetic files."""

import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import direction
import reel
import start


class DirectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = root = Path(folder.name).resolve()
        reel.ff(
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=640x360:d=6:r=30",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=24000:cl=mono:d=6",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            root / "test.mp4",
        )
        start.create(root / "draft.json", [root / "test.mp4"])

    def setUp(self):
        self.project = json.loads((self.root / "draft.json").read_text())
        self.project["style"].update(profile="family", variant="diary")
        self.c = self.project["clips"][0]
        self.c.update(
            start=1,
            end=5,
            cues=[
                dict(
                    id="line",
                    text="안녕",
                    speaker="A",
                    locked=True,
                    style="line",
                    start=0,
                    end=0.7,
                )
            ],
        )
        self.notes = direction.template(self.project)
        self.n = self.notes["clips"]["cut01"]
        self.n.update(
            speech={"line": [2.25, 2.9]},
            emotion="laughter",
            at=3,
            samples=[
                {
                    "at": 2,
                    "boxes": [
                        ["face", 0.48, 0.21, 0.10, 0.21],
                        ["gaze", 0.65, 0.29, 0.06, 0.05],
                    ],
                },
                {"at": 3.7, "boxes": [["hand", 0.35, 0.58, 0.07, 0.14]]},
            ],
        )

    def apply_notes(self):
        return direction.direct(self.project, self.notes, self.root)["clips"][0]

    def test_alignment_and_zoom(self):
        c = self.apply_notes()
        q = c["cues"][0]
        self.assertEqual((q["start"], q["end"]), (1.25, 1.9))
        self.assertTrue(q["locked"])
        self.assertEqual(q["text"], "안녕")
        self.assertEqual(self.c["cues"][0]["start"], 0)
        self.assertIn("reaction", c)
        self.assertEqual(reel.camera_at(c, 0), reel.camera_at(c, reel.frames(c) - 1))
        for index in range(reel.frames(c)):
            x, y, w = reel.camera_at(c, index)
            for sample in self.n["samples"]:
                for _, bx, by, bw, bh in sample["boxes"]:
                    self.assertLessEqual(x - w / 2, 640 * bx)
                    self.assertGreaterEqual(x + w / 2, 640 * (bx + bw))
                    self.assertLessEqual(y - w * 8 / 9, 360 * by)
                    self.assertGreaterEqual(y + w * 8 / 9, 360 * (by + bh))

    def test_static_and_settle(self):
        self.n["subject"] = "demonstration"
        self.assertNotIn("reaction", self.apply_notes())
        self.n["subject"] = "gesture"
        c = self.apply_notes()
        self.assertEqual(c["settle"]["times"][1], 2)
        self.n["at"] = 1.2
        self.assertNotIn("settle", self.apply_notes())

    def test_multiple_events_one_move(self):
        other = copy.deepcopy(self.c)
        other.update(id="cut02", start=2, end=6, cues=[])
        self.project["clips"].append(other)
        self.notes["project"] = reel.digest(self.project)
        self.notes["clips"]["cut02"] = dict(self.n, speech={}, at=5, emotion="tender")
        clips = direction.direct(self.project, self.notes, self.root)["clips"]
        self.assertNotIn("reaction", clips[0])
        self.assertIn("settle", clips[1])

    def test_invalid_or_stale_inputs(self):
        for patch in [
            dict(speech={"line": [0.8, 1.6]}),
            dict(speech={"other": [2, 3]}),
            dict(samples=[dict(at=3, boxes=[["face", 1, 1, 0.1, 0.1]])]),
            dict(at=8),
            dict(mode="reaction", at=1.1),
        ]:
            old = self.n.copy()
            self.n.update(patch)
            with self.assertRaises(ValueError):
                self.apply_notes()
            self.n.update(old)
        self.c["end"] = 4.99
        with self.assertRaisesRegex(ValueError, "stale"):
            self.apply_notes()
        self.project["_checkpoint"] = {}
        with self.assertRaisesRegex(ValueError, "draft"):
            self.apply_notes()

    def test_cli_render(self):
        path, notes, out = [
            self.root / f"{n}.json" for n in ("project", "notes", "directed")
        ]
        path.write_text(json.dumps(self.project))
        command = [sys.executable, "-B", direction.__file__, path]
        subprocess.run([*command, "--template", notes], check=True)
        self.assertEqual(
            json.loads(notes.read_text()), direction.template(self.project)
        )
        notes.write_text(json.dumps(self.notes))
        subprocess.run([*command, notes, "--out", out], check=True)
        self.assertEqual(json.loads(path.read_text()), self.project)
        reel.render(
            json.loads(out.read_text()), self.root, self.root / "result.mp4", 360, False
        )
        self.assertIn(
            "00:00:01,250 --> 00:00:01,900", (self.root / "result.srt").read_text()
        )


if __name__ == "__main__":
    unittest.main()
