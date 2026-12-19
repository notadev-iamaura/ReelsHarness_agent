"""Check local memory using fictional edit history and a generated video."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import agent
import analytics
import feedback
import reel
import quality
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

    def vote(self, name, size):
        parent = agent.load(self.base)
        parent["title"] = name
        parent["style"].update(profile="family", variant="diary")
        base = self.root / (name + ".json")
        child = self.root / (name + "-edited.json")
        agent.save(self.base, base, parent, None, [])
        key = agent.projectid(parent)
        patch = dict(
            base=key, changes=[dict(clip="cut01", cue="c", set={"size": size})]
        )
        revised, edits = agent.plan(parent, patch, self.root)
        agent.save(base, child, revised, key, edits)
        return feedback.add(self.db, base, child, "매번 더 크게", "preference", name)[
            "id"
        ]

    def test_approval_conflict_and_cancel(self):
        settings = self.root / "current.json"
        updated = self.root / "new.json"
        settings.write_text('{"schema":1,"commercial":{"size":66}}')
        self.vote("a", 70)
        self.assertEqual(feedback.candidates(self.db)[0]["status"], "insufficient")
        b = self.vote("b", 70)
        (candidate,) = self.cli("candidates")
        self.assertEqual(candidate["status"], "ready")
        c = self.vote("c", 72)
        self.assertEqual(
            {r["status"] for r in feedback.candidates(self.db)}, {"conflict"}
        )
        with self.assertRaises(ValueError):
            feedback.approve(self.db, candidate["id"], settings, updated)
        feedback.cancel(self.db, c)
        self.cli("approve", candidate["id"], "--settings", settings, "--out", updated)
        self.assertEqual(
            agent.read(updated),
            dict(schema=1, commercial=dict(size=66), family=dict(diary_size=70)),
        )
        self.assertNotIn("family", agent.read(settings))
        with self.assertRaises(FileExistsError):
            feedback.approve(self.db, candidate["id"], settings, updated)
        feedback.cancel(self.db, b)
        with self.assertRaises(ValueError):
            feedback.approve(
                self.db, candidate["id"], settings, self.root / "stale.json"
            )

    def test_remember(self):
        video, notes, qa = [
            self.root / name for name in ("x-out.mp4", "notes.json", "qa.json")
        ]
        reel.render(agent.load(self.child), self.root, video, 360, False)
        review = quality.template(self.child, video)
        review.update(
            editor="a",
            reviewer="b",
            decision="approve",
            checks=dict.fromkeys(quality.CHECKS, True),
            scores=quality.LIMITS,
            evidence="synthetic",
        )
        notes.write_text(json.dumps(review))
        test = quality.evaluate(self.child, video, notes, True)
        qa.write_text(json.dumps(test))
        command = [
            "remember",
            self.child,
            video,
            qa,
            "--reason",
            "구도 유지",
            "--tags",
            "도입",
            "정면",
        ]
        self.assertTrue(self.cli(*command)["created"])
        self.assertFalse(self.cli(*command)["created"])
        (item,) = self.cli("search", "도입 static line")
        self.assertEqual(item["project"], reel.digest(agent.load(self.child)))
        self.assertEqual(item["sequence"][0]["subtitles"][0]["style"], "line")
        self.assertFalse(feedback.search(self.db, "도입", "commercial"))
        linked = self.root / "metrics.json"
        row = dict(
            platform="instagram",
            post_id="p1",
            views=42,
            published_at="2020-01-01T12:00:00Z",
            observed_at="2020-01-02T12:00:00Z",
            age_hours=24.0,
            project=test["project"],
            sha256=test["sha256"],
        )
        linked.write_text(json.dumps(analytics.build([row])))
        self.assertTrue(self.cli(*command, "--analytics", linked)["created"])
        self.assertEqual(
            feedback.search(self.db, "instagram")[0]["observations"][0]["views"], 42
        )
        linked.write_text(json.dumps(analytics.build([dict(row, sha256="0" * 64)])))
        with self.assertRaises(ValueError):
            feedback.remember(
                self.db, self.child, video, qa, "reason", ["intro"], linked
            )
        test["passed"] = False
        qa.write_text(json.dumps(test))
        with self.assertRaises(ValueError):
            feedback.remember(self.db, self.child, video, qa, "reason", ["intro"])

    def test_no_symlinks(self):
        link = self.root / "link.sqlite"
        link.symlink_to(self.db)
        with self.assertRaises(ValueError):
            feedback.add(link, self.base, self.child, "blocked")
        self.assertFalse(self.db.exists())


if __name__ == "__main__":
    unittest.main()
