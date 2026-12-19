"""Synthetic, local-only tests for the inventory → preview → storyboard bridge."""

import copy
import tempfile
import unittest
from pathlib import Path
from PIL import Image

import discovery as d
import intake
import reel
import storyboard
import workflow


class IntakeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        root = cls.root = Path(folder.name).resolve()
        cls.paths, cls.inventory, cls.batch = (
            root / "paths.json",
            root / "inventory.json",
            root / "batch",
        )
        reel.ff(
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=180x320:rate=30:duration=1",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=24000:cl=mono:d=1",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            root / "video.mp4",
        )
        Image.new("RGB", (300, 480), "#AB9022").save(root / "photo.png")
        pending = {
            "video": dict(
                id="video",
                captured_at="2026-03-02T01:02:03Z",
                kind="video",
                audio=False,
            ),
            "photo": dict(
                id="photo",
                captured_at="2026-03-02T01:03:05Z",
                kind="photo",
                sha256=reel.sha(root / "photo.png"),
            ),
            "unmapped": dict(
                id="unmapped", captured_at="2026-03-02T02:04:05Z", kind="video"
            ),
        }
        d.save(
            cls.inventory,
            dict(schema=1, pending=pending, last_run="2026-03-02T03:00:00Z"),
        )
        d.save(cls.paths, {"video": "video.mp4", "photo": "photo.png"})
        r = intake.prepare(cls.inventory, cls.paths, cls.batch)
        assert r["events"] == 2 and r["held_assets"] == ["unmapped"]
        cls.good = d.read(cls.batch / "reviews.json")
        cls.event = next(iter(cls.good["events"]))
        review = cls.good["events"][cls.event]
        review.update(
            privacy_safe=True, audio_checked=True, ratings=dict.fromkeys(d.FACTORS, 9)
        )
        for item in review["assets"].values():
            item.update(frames_checked=True, expression="인물 없음", action="화면 확인")
        review["assets"]["video"].update(skip_reason="무음 트랙")
        cls.checked = root / "checked.json"
        d.save(cls.checked, cls.good)

    def test_promote(self):
        result, plan, _ = intake.rank(self.batch, self.checked)
        self.assertEqual(result["held"], 1)
        self.assertEqual(
            result["selected"], [dict(event=self.event, score=90, priority=True)]
        )
        src = plan["events"][0]["new"][0]
        self.assertTrue(src["audio_review"])
        self.assertEqual(len(src["media"]["frames"]), 3)
        self.assertIn("voice_ms", src["media"])
        job = self.root / "new"
        intake.scan(self.batch, self.checked, self.paths, self.event, job)
        doc = d.read(job / "scan.json")
        self.assertEqual(storyboard.confirm(doc, job), [])
        self.assertEqual(doc["intake"]["assets"]["S01"]["id"], "video")
        self.assertEqual(doc["sources"]["S01"]["speech"], "skip")
        self.assertEqual(doc["sources"]["S02"]["speech"], "none")
        self.assertFalse((self.root / "seen.json").exists())
        workflow.init(job / "run.json")
        workflow.record(job / "run.json", "scan", "scan.json")
        self.assertEqual(workflow.resume(job / "run.json")["next"], "boards")

    def test_holds(self):
        for kind in ("privacy", "audio", "frames", "silent", "rating", "uncertain"):
            form = copy.deepcopy(self.good)
            review = form["events"][self.event]
            item = review["assets"]["video"]
            if kind == "privacy":
                review["privacy_safe"] = False
            if kind == "audio":
                review["audio_checked"] = False
            if kind == "frames":
                item["frames_checked"] = None
            if kind == "silent":
                item["skip_reason"] = ""
            if kind == "rating":
                review["ratings"] = dict.fromkeys(d.FACTORS, 2)
            if kind == "uncertain":
                item["dialogue"] = [{"status": "uncertain"}]
            path = self.root / "invalid.json"
            d.save(path, form)
            self.assertFalse(intake.rank(self.batch, path)[0]["selected"], kind)
            with self.assertRaisesRegex(ValueError, "not shortlisted"):
                intake.scan(
                    self.batch, path, self.paths, self.event, self.root / "held"
                )
        self.assertFalse((self.root / "held").exists())

    def test_reviewed_dialogue(self):
        form = copy.deepcopy(self.good)
        asset = form["events"][self.event]["assets"]["video"]
        asset.update(
            dialogue=[
                dict(status="checked", start=0.2, end=0.4, speaker="A", text="예시")
            ],
            skip_reason="",
        )
        path = self.root / "speech.json"
        d.save(path, form)
        job = self.root / "with-speech"
        intake.scan(self.batch, path, self.paths, self.event, job)
        p = d.read(job / "scan.json")
        self.assertEqual(p["dialogue"]["S01_q1"]["source"], "S01")
        self.assertEqual(p["sources"]["S01"]["speech"], "use")
        self.assertEqual(storyboard.confirm(p, job), [])

    def test_mapping_and_review(self):
        path = self.root / "diff.json"
        d.save(path, {"video": "photo.png", "photo": "photo.png"})
        with self.assertRaisesRegex(ValueError, "source changed"):
            intake.scan(self.batch, self.checked, path, self.event, self.root / "wrong")
        self.assertFalse((self.root / "wrong").exists())
        with self.assertRaisesRegex(ValueError, "source outside"):
            intake.local(self.paths, __file__)
        form = copy.deepcopy(self.good)
        form["batch"] = "expired"
        d.save(path, form)
        with self.assertRaisesRegex(ValueError, "another batch"):
            intake.rank(self.batch, path)


if __name__ == "__main__":
    unittest.main()
