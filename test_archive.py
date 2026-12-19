"""Old inventory routing, platform comparisons and local intake handoff."""

import tempfile
import unittest
from pathlib import Path

from PIL import Image

import archive
import discovery as d
import intake
import reel


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = r = Path(folder.name).resolve()
        self.source = r / "inventory.json"
        self.out = r / "out"
        self.rows = {
            key: dict(id=key, captured_at="2024-01-01T00:00:00Z", kind="photo")
            for key in ("unseen", "recent", "seen", "banned", "alias", "hidden")
        }
        self.rows["recent"]["captured_at"] = "2026-01-10T11:00:00Z"
        self.rows["banned"]["sha256"] = self.rows["alias"]["sha256"] = "a" * 64
        self.rows["hidden"]["tags"] = ["screenshot"]
        Image.new("RGB", (64, 96), "gray").save(r / "x.png")
        self.rows["unseen"]["sha256"] = reel.sha(r / "x.png")
        d.save(
            self.source,
            dict(schema=1, last_run="2026-01-11T00:00:00Z", pending=self.rows),
        )
        d.save(
            r / "seen.json", {"seen": d.identity(self.rows["seen"]), "through": None}
        )
        self.links = r / "links.json"
        d.save(
            self.links,
            dict(schema=1, projects={"p": {"assets": ["banned"], "remade": True}}),
        )

    def test_normal_and_intake(self):
        before = reel.sha(self.source)
        archive.build(self.source, self.out, links=self.links)
        target = self.out / "inventory.json"
        self.assertEqual(set(d.read(target)["pending"]), {"unseen"})
        p = self.root / "paths.json"
        d.save(p, {"unseen": "x.png"})
        result = intake.prepare(target, p, self.root / "batch")
        self.assertEqual((result["events"], result["held_assets"]), (1, []))
        self.assertEqual(reel.sha(self.source), before)
        self.assertEqual(
            d.read(target)["pending"]["unseen"]["captured_at"],
            self.rows["unseen"]["captured_at"],
        )

    def test_explicit(self):
        archive.build(
            self.source, self.out, links=self.links, revisit=["seen", "banned", "alias"]
        )
        queue = d.read(self.out / "inventory.json")
        self.assertEqual(set(queue["pending"]), {"seen", "unseen"})
        self.assertEqual(queue["archive"]["reasons"]["seen"]["reason"], "requested")
        with self.assertRaises(ValueError):
            archive.build(self.source, self.out)
        with self.assertRaisesRegex(ValueError, "unknown revisit"):
            archive.build(self.source, self.root / "unknown", revisit=["unknown"])

    def test_veto(self):
        links = {
            "schema": 1,
            "projects": {
                "p": {"assets": ["a", "b", "c", "d"]},
                "q": {"assets": ["b"], "successful": True},
                "r": {"assets": ["c"]},
            },
            "excluded": ["d"],
        }
        low = {"percentile": 0, "peers": 3}
        high = {"percentile": 70, "peers": 10}
        blocked, candidates = archive.project_rules(
            links, {"p": [low], "q": [low], "r": [low, high]}
        )
        self.assertEqual(set(candidates) - blocked, {"a"})

    def test_performance(self):
        from datetime import datetime, timezone, timedelta
        import analytics

        def post(i, views, age=24, platform="instagram"):
            start = datetime(2025, 1, 1, tzinfo=timezone.utc)
            return dict(
                platform=platform,
                post_id=str(i),
                project=d.digest(i),
                revision=d.digest(i),
                sha256=d.digest(["media", i]),
                project_group=d.digest(["group", i]),
                age_hours=age,
                published_at=start.isoformat(),
                observed_at=(start + timedelta(hours=age)).isoformat(),
                views=views,
                features={},
            )

        rows = [post(i, 100 * i) for i in range(1, 5)]
        rows += [post(5, 1, 600), post(6, 1, 24, "youtube")]
        projects = {
            d.digest(k): {"assets": [uid]}
            for k, uid in [(1, "seen"), (4, "unseen"), (5, "alias"), (6, "banned")]
        }
        d.save(self.links, dict(schema=1, projects=projects))
        metrics = self.root / "metrics.json"
        d.save(metrics, analytics.build(rows))
        archive.build(self.source, self.out, links=self.links, metrics=metrics)
        queue = d.read(self.out / "inventory.json")
        self.assertEqual(set(queue["pending"]), {"seen"})
        self.assertEqual(
            queue["archive"]["reasons"]["seen"]["evidence"][d.digest(1)][0]["peers"], 3
        )


if __name__ == "__main__":
    unittest.main()
