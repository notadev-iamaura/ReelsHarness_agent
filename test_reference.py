"""Round-trip the local reference scanner with synthetic clips and no private inputs."""

import hashlib
import json
import subprocess as sp
import sys
import tempfile
import unittest
from pathlib import Path

import cv2 as cv
import numpy as np

import reference


class Reference(unittest.TestCase):
    def test_subtle_card_cut(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "cards.mp4"
            sp.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=0x104c4a:s=160x96:r=24:d=1[a];color=0x182751:s=160x96:r=24:d=1[b];"
                    "[a][b]concat=n=2:v=1:a=0,drawbox=x=32:y=20:w=48:h=25:color=white:t=fill:enable='between(t,0.4,0.7)'",
                    "-c:v",
                    "libx264",
                    str(path),
                ],
                check=True,
            )
            report = reference.analyze(path)
            self.assertEqual([s["start"] for s in report["shots"]], [0, 1])

    def test_local_cli(self):
        with tempfile.TemporaryDirectory() as d:
            work = Path(d)
            path = work / "sensitive-filename.mp4"
            sp.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=red:s=160x96:r=24:d=1[r];color=blue:s=160x96:r=24:d=1[b];[r][b]concat=n=2:v=1:a=0",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=f=400:d=2,volume=enable='between(t,0.5,1.15)':volume=0",
                    "-metadata",
                    "title=not-for-export",
                    "-c:v",
                    "libx264",
                    "-c:a",
                    "aac",
                    str(path),
                ],
                check=True,
            )
            expected = [
                {"kind": "hook", "start": 0, "type": "action"},
                {"kind": "caption", "start": 0.03, "end": 1.1, "type": "pop"},
                {"kind": "twist", "start": 1.1, "type": "dialogue"},
                {"kind": "reaction", "start": 1.5, "type": "gesture"},
            ]
            events = work / "notes.json"
            events.write_text(json.dumps(expected[::-1]))
            out = work / "reports"
            cmd = [
                sys.executable,
                "-B",
                str(Path(reference.__file__)),
                str(path),
                "--events",
                str(events),
                "--out",
                str(out),
            ]
            sp.run(cmd, check=True)
            report = (out / "reference.json").read_text()
            summary = (out / "VIDEO.md").read_text()
            for word in (str(work), "sensitive-filename", "not-for-export"):
                self.assertNotIn(word, report + summary)
            data = json.loads(report)
            self.assertEqual(data["events"], expected)
            self.assertEqual(
                data["source_sha256"], hashlib.sha256(path.read_bytes()).hexdigest()
            )
            self.assertAlmostEqual(data["mean_shot_seconds"], 1)
            first, second = data["shots"]
            self.assertEqual(first["end"], second["start"])
            self.assertAlmostEqual(first["end"], 1, delta=0.085)
            self.assertGreater(int(first["color"][1:3], 16), 230)
            self.assertGreater(int(second["color"][5:7], 16), 230)
            self.assertIsNone(first["zoom"])
            self.assertEqual(len(data["silences"]), 1)
            quiet = data["silences"][0]
            self.assertAlmostEqual(quiet["start"], 0.5, delta=0.075)
            self.assertAlmostEqual(quiet["end"], 1.15, delta=0.075)
            self.assertIn("reaction", summary)
            self.assertIn("자동 측정", summary)
            self.assertIn("사람이 표시", summary)
            self.assertNotEqual(
                sp.run(cmd, capture_output=True, check=False).returncode, 0
            )
            self.assertEqual((out / "reference.json").read_text(), report)

    def test_optical_zoom_without_sound(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "zoom.mp4"
            texture = np.random.default_rng(33).integers(
                0, 256, (128, 128), dtype="uint8"
            )
            texture = cv.GaussianBlur(texture, (5, 5), 1.0)
            frames = [
                cv.warpAffine(
                    texture,
                    cv.getRotationMatrix2D((64, 64), 0, 1 + i * 0.0075),
                    (128, 128),
                )
                for i in range(31)
            ]
            sp.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "gray",
                    "-s",
                    "128x128",
                    "-r",
                    "30",
                    "-i",
                    "-",
                    "-vcodec",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(path),
                ],
                input=np.stack(frames).tobytes(),
                check=True,
            )
            data = reference.analyze(path)
            self.assertEqual(data["events"], [])
            self.assertIsNone(data["silences"])
            self.assertEqual(len(data["shots"]), 1)
            shot = data["shots"][0]
            self.assertAlmostEqual(shot["zoom"], 1.225, delta=0.075)
            self.assertGreater(shot["motion"], 0)

    def test_no_unbounded_text_or_invalid_times(self):
        for event in (
            {"kind": "hook", "start": 0, "text": "forbidden"},
            {"kind": "hook", "start": 0, "type": "unknown"},
            {"kind": "unknown", "start": 1},
            {"kind": "hook", "start": True},
            {"kind": "caption", "start": 1, "end": 1},
            {"kind": "reaction", "start": 5},
            {"kind": "twist", "start": float("nan")},
        ):
            with self.subTest(event=event), self.assertRaises(ValueError):
                reference.observations([event], 2)


if __name__ == "__main__":
    unittest.main()
