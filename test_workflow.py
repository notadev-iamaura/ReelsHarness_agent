"""Cross-stage checks with generated video, simulated reviews and real checkpoints."""

import tempfile
import unittest
from pathlib import Path
import agent
import pack
import quality
import reel
import storyboard as sb
import workflow as wf


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = r = Path(tmp.name).resolve()
        self.run = r / "run.json"
        reel.ff(
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=180x320:rate=30:duration=2",
            "-an",
            "-c:v",
            "libx264",
            r / "v.mp4",
        )
        p = sb.index(r / "scan.json", [r / "v.mp4"])
        p.update(subject="Test", recommend="A")
        p["sources"]["S01"].update(scene="sample")
        beats = [
            dict(
                source="S01",
                at=t,
                seconds=0.4,
                action="hold",
                label="test",
                copy="정보",
            )
            for t in (0.3, 0.9, 1.6)
        ]
        p["options"] = [
            dict(
                id=k,
                title="Story " + k,
                angle="Angle " + k,
                ending="Done",
                beats=beats[i:] + beats[:i],
            )
            for i, k in enumerate("ABC")
        ]
        sb.put(r / "brief.json", p)
        sb.export(r / "brief.json", r / "boards")
        sb.choose(r / "boards/review.json", "B", r / "selected.json")
        sb.seed(r / "selected.json", r / "raw.json")
        self.project = sb.get(r / "raw.json")
        agent.save(r / "raw.json", r / "base.json", self.project, None, [])

    def record(self, stage, file):
        return wf.record(self.run, stage, file)

    def boards(self, mode="new"):
        self.assertEqual(wf.init(self.run, mode)["next"], "scan")
        self.record("scan", "scan.json")
        return self.record("boards", "boards/review.json")

    def test_complete_then_branch(self):
        r = self.root
        self.assertTrue(self.boards()["awaiting_choice"])
        self.record("choose", "selected.json")
        self.record("seed", "raw.json")
        self.record("snapshot", "base.json")
        self.assertEqual(wf.resume(self.run)["next"], "render")
        reel.render(self.project, r, r / "v1.mp4", 360, False)
        self.record("render", "v1.mp4")
        review = quality.template(r / "base.json", r / "v1.mp4")
        review.update(
            editor="synthetic-a",
            reviewer="synthetic-b",
            decision="approve",
            scores=quality.LIMITS,
            checks=dict.fromkeys(quality.CHECKS, True),
            evidence="synthetic fixture",
        )
        sb.put(r / "notes.json", review)
        qa = quality.evaluate(r / "base.json", r / "v1.mp4", r / "notes.json", True)
        self.assertTrue(qa["passed"], qa)
        sb.put(r / "qa.json", qa)
        for field, value in (("passed", False), ("sha256", "stale")):
            name = field + ".json"
            sb.put(r / name, dict(qa, **{field: value}))
            with self.assertRaises(ValueError):
                self.record("qa", name)
        self.record("qa", "qa.json")
        pack.pack(r / "base.json", r / "v1.mp4", r / "private.zip")
        self.assertIsNone(self.record("pack", "private.zip")["next"])
        old = self.run
        self.run = r / "revision.json"
        wf.init(self.run, "revision")
        self.record("base", "base.json")
        patch = dict(
            base=agent.projectid(self.project),
            changes=[dict(clip="cut02", set={"mute": True})],
        )
        edited, ops = agent.plan(self.project, patch, r)
        agent.save(r / "base.json", r / "edited.json", edited, patch["base"], ops)
        self.record("snapshot", "edited.json")
        reel.render(edited, r, r / "v2.mp4", 360, False)
        self.record("render", "v2.mp4")
        with self.assertRaises(ValueError):
            self.record("qa", "qa.json")
        self.assertEqual(self.record("verify", "v1.mp4")["next"], "qa")
        self.assertIsNone(wf.resume(old)["next"])
        (r / "v1.srt").write_text("oops")
        broken = wf.resume(old)
        self.assertEqual(broken["next"], "render")
        self.assertIn("v1.srt", broken["problem"])
        before = old.read_bytes()
        branch = wf.fork(old, r / "retry.json", "snapshot")
        self.assertNotIn("problem", branch)
        self.assertNotEqual(branch["id"], broken["id"])
        self.assertEqual(before, old.read_bytes())

    def test_reject_bad_inputs(self):
        r = self.root
        self.assertFalse(self.boards("delegated")["awaiting_choice"])
        with self.assertRaises(ValueError):
            self.record("choose", "../selected.json")
        with self.assertRaises(ValueError):
            self.record("seed", "raw.json")
        self.record("choose", "selected.json")
        sb.choose(r / "boards/review.json", "C", r / "other.json")
        sb.seed(r / "other.json", r / "mismatch.json")
        with self.assertRaises(ValueError):
            self.record("seed", "mismatch.json")
        self.record("seed", "raw.json")
        (r / "boards/B.jpg").unlink()
        self.assertEqual(wf.resume(self.run)["next"], "boards")
        with self.assertRaises(ValueError):
            self.record("snapshot", "base.json")
        (r / "v.mp4").unlink()
        self.assertEqual(wf.resume(self.run)["next"], "scan")

    def test_direct(self):
        wf.init(self.run, "direct")
        self.assertEqual(self.record("snapshot", "base.json")["next"], "render")
        with self.assertRaises(FileExistsError):
            wf.init(self.run, "direct")
        self.run.write_text(self.run.read_text().replace('"direct"', '"revision"'))
        with self.assertRaises(ValueError):
            wf.resume(self.run)


if __name__ == "__main__":
    unittest.main()
