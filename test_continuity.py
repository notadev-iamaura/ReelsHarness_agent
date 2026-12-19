"""Exercise repeated-source boards without private footage or credentials."""

import copy
import tempfile
import unittest
from pathlib import Path
import continuity
import reel
import storyboard as sb


class BoardContinuity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = cls.root = Path(tmp.name).resolve()
        movie = root / "video.mp4"
        reel.ff(
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=180x320:rate=30:duration=3",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=24000:cl=mono:d=3",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            movie,
        )
        p = sb.index(root / "scan.json", [movie])
        p.update(subject="Test", recommend="A")
        p["sources"]["S01"].update(scene="Test", speech="use")
        p["dialogue"]["q1"] = dict(
            source="S01",
            start=0.7,
            end=1.4,
            speaker="A",
            text="첫 마디",
            status="confirmed",
        )
        beats = [
            dict(
                source="S01",
                at=0.2,
                seconds=0.5,
                label="intro",
                action="context",
                copy="Start",
            ),
            dict(
                source="S01",
                at=1,
                seconds=0.2,
                label="speech",
                action="line",
                quote="q1",
                blur=[[0.125, 0.125, 0.25, 0.3]],
                crop=[0.1, 0.1, 0.8, 0.8],
            ),
            dict(
                source="S01", at=2.9, seconds=1, label="end", action="hold", copy="End"
            ),
        ]
        for i, k in enumerate("ABC"):
            p["options"].append(
                dict(
                    id=k,
                    title="Story " + k,
                    angle="View " + k,
                    ending="Done",
                    beats=beats[i:] + beats[:i],
                )
            )
        sb.checkboards(p, root)
        sb.put(root / "review.json", dict(state="choose", id=reel.digest(p), brief=p))
        sb.choose(root / "review.json", "A", root / "chosen.json")
        sb.seed(root / "chosen.json", root / "draft.json")
        cls.p = sb.get(root / "draft.json")
        cls.files = reel.validate(cls.p, root)

    def test_selection_integrity(self):
        s = sb.get(self.root / "chosen.json")
        s["option"]["beats"][1]["blur"] = []
        sb.put(self.root / "changed.json", s)
        with self.assertRaisesRegex(ValueError, "selection changed"):
            sb.seed(self.root / "changed.json", self.root / "variant.json")

    def test_draft(self):
        p = copy.deepcopy(self.p)
        self.assertEqual(len(p["sources"]), 1)
        self.assertEqual([c["beat_id"] for c in p["clips"]], ["A01", "A02", "A03"])
        self.assertEqual(
            [b["clip"] for b in p["planning"]["beats"]], ["cut01", "cut02", "cut03"]
        )
        c = p["clips"][1]
        q = c["cues"][0]
        self.assertEqual(c["blur"], [[22, 40, 46, 96]])
        self.assertTrue(q["locked"] and q["show_label"])
        self.assertAlmostEqual(c["start"] + q["end"], 1.4)
        # A longer handle, re-timed subtitle and larger mask are allowed.
        c["start"] -= 0.1
        q["start"] += 0.1
        q["end"] += 0.1
        c["blur"] = [[0, 0, 90, 200]]
        reel.validate(p, self.root)
        continuity.validate_project(p, self.files)

    def test_guardrails(self):
        for op in [
            lambda p, c, q: p["clips"].reverse(),
            lambda p, c, q: p["clips"].pop(),
            lambda p, c, q: p.pop("planning"),
            lambda p, c, q: p["planning"]["beats"][1].update(blur=[]),
            lambda p, c, q: p["clips"][0].update(end=1.5),
            lambda p, c, q: c.update(blur=[[23, 40, 45, 96]]),
            lambda p, c, q: c.update(mute=True),
            lambda p, c, q: c.update(start=0.85),
            lambda p, c, q: c["cues"].clear(),
            lambda p, c, q: q.update(text="changed"),
            lambda p, c, q: q.update(speaker="B"),
            lambda p, c, q: q.update(show_label=False),
            lambda p, c, q: q.update(locked=False),
        ]:
            p = copy.deepcopy(self.p)
            c = p["clips"][1]
            op(p, c, c["cues"][0])
            with self.assertRaises(ValueError):
                continuity.validate_project(p, self.files)

    def test_approved_patch(self):
        p = copy.deepcopy(self.p)
        c = p["clips"][1]
        q = c["cues"][0]
        diff = [dict(clip=c["id"], cue=q["id"], field="speaker", before="A", after="B")]
        q["speaker"] = "B"
        continuity.confirm_edits(p, diff)
        continuity.validate_project(p, self.files)
        with self.assertRaisesRegex(ValueError, "stale"):
            continuity.confirm_edits(p, diff)

    def test_legacy(self):
        continuity.validate_project(
            dict(clips=[dict(cues=[])], planning={"choice": "A"}), {}
        )


if __name__ == "__main__":
    unittest.main()
