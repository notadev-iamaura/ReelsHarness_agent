"""Offline synthetic media and private handoff checks."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import agent
import handoff
import quality
import reel
import start


class QualityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = root = Path(tmp.name).resolve()
        cls.video = root / "final.mp4"
        cls.base = root / "base.json"
        cls.report = cls.video.with_suffix(".report.json")
        cls.qa = root / "qa.json"
        cls.review = root / "review.json"
        source = root / "sample.mp4"
        raw = root / "raw.json"
        reel.ff(
            "-f",
            "lavfi",
            "-i",
            "color=gray:size=180x320:rate=30:duration=1",
            "-c:v",
            "libx264",
            source,
        )
        start.create(raw, [source])
        p = agent.read(raw)
        p["clips"][0]["cues"] = [
            dict(id="line", text="Test", style="line", start=0.1, end=0.6)
        ]
        agent.save(raw, cls.base, p, None, [])
        reel.render(p, root, cls.video, 360, False)
        cls.ids = quality.identity(cls.base, cls.video)
        cls.record = dict(
            quality.template(cls.base, cls.video),
            editor="editor-test",
            reviewer="reviewer-test",
            decision="approve",
            checks=dict.fromkeys(quality.CHECKS, True),
            scores=quality.LIMITS,
            evidence="Synthetic picture and captions from 0.1s",
        )
        cls.review.write_text(json.dumps(cls.record))
        cls.assets = dict(checkpoint=cls.base, video=cls.video, report=cls.report)

    def test_review(self):
        qa = quality.evaluate(self.base, self.video, self.review, True)
        self.assertTrue(qa["passed"], qa)
        self.assertEqual(qa["content"]["total"], 100)
        self.assertEqual(qa["technical"]["frames"], 30)
        for key in quality.CHECKS:
            r = dict(self.record, checks=dict(self.record["checks"], **{key: False}))
            self.assertFalse(quality.content(r, self.ids)["passed"])
        for changes in (
            dict(scores={}),
            dict(reviewer="editor-test"),
            dict(evidence=" "),
            dict(sha256="wrong"),
            dict(scores=dict(quality.LIMITS, hook=True)),
        ):
            with self.assertRaises(ValueError):
                quality.content(dict(self.record, **changes), self.ids, True)

    def test_bad_report_or_srt(self):
        for path, bad in [
            (self.report, "{}"),
            (self.video.with_suffix(".srt"), "changed"),
        ]:
            original = path.read_bytes()
            try:
                path.write_text(bad)
                row = quality.evaluate(self.base, self.video, self.review)
                self.assertFalse(row["passed"])
                self.assertFalse(row["technical"]["passed"])
            finally:
                path.write_bytes(original)

    def test_cli(self):
        def run(script, *args, expected=0):
            cmd = [sys.executable, "-B", Path(__file__).with_name(script), *args]
            proc = subprocess.run(cmd, cwd=self.root, capture_output=True, text=True)
            self.assertEqual(proc.returncode, expected, proc.stderr)
            return json.loads(proc.stdout)

        run("quality.py", "template", self.base, self.video, "--out", "blank.json")
        pending = run(
            "quality.py",
            "check",
            self.base,
            self.video,
            "--review",
            "blank.json",
            "--out",
            "fail.json",
            expected=1,
        )
        self.assertTrue(pending["technical"]["passed"])
        self.assertFalse(pending["passed"])
        ok = run(
            "quality.py",
            "check",
            self.base,
            self.video,
            "--review",
            self.review,
            "--out",
            self.qa,
            "--independent",
        )
        self.assertTrue(ok["passed"])
        self.assertIn("reviewer", run("handoff.py", "spec"))
        row = run(
            "handoff.py",
            "create",
            "reviewer",
            "--actor",
            "reviewer-test",
            "--input",
            "checkpoint=base.json",
            "--input",
            "report=final.report.json",
            "--input",
            "video=final.mp4",
            "--output",
            "qa=qa.json",
            "--out",
            "ticket.json",
        )
        self.assertEqual(run("handoff.py", "verify", "ticket.json"), row)
        with self.assertRaises(ValueError):
            handoff.build(
                self.root, "reviewer", "someone", self.assets, dict(qa=self.qa)
            )
        self.qa.write_text("{}")
        with self.assertRaises((KeyError, ValueError)):
            handoff.verify(self.root / "ticket.json")

    def test_contract(self):
        inputs = dict(brief=self.root / "raw.json")
        ticket = handoff.build(self.root, "editor", "e", inputs, self.assets)
        self.assertEqual(ticket["outputs"]["video"]["sha256"], self.ids["sha256"])
        with self.assertRaises(ValueError):
            handoff.build(self.root, "editor", "e", {}, self.assets)
        with self.assertRaises(ValueError):
            handoff.artifact(self.root, Path(__file__))
        with self.assertRaises(ValueError):
            handoff.paths(["x=input.mp4", "x=output.mp4"])


if __name__ == "__main__":
    unittest.main()
