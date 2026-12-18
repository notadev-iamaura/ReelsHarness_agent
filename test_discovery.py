"""Offline synthetic coverage for the discovery pipeline."""

import subprocess
import tempfile
import unittest
from argparse import Namespace
from datetime import timedelta
from pathlib import Path

import discovery as d

NOW = d.instant("2026-12-18T20:30:00+09:00")


def item(uid, ago=0, **kw):
    return {
        "id": uid,
        "captured_at": (NOW - timedelta(minutes=ago)).isoformat(),
        "kind": "video",
        **kw,
    }


class TestDiscovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.work = self.root / "state"
        self.work.mkdir()
        self.c = d.config(self.work)
        self.state = {"seen": [], "through": None}

    def call(self, command, **kw):
        return d.run(self.work, Namespace(command=command, **kw))

    def batch(self, *rows, complete=True, c=None):
        return d.plan(
            c or self.c,
            self.state,
            {
                "complete": complete,
                "from": (NOW - timedelta(days=7)).isoformat(),
                "until": NOW.isoformat(),
                "assets": rows,
            },
            NOW,
        )

    def test_update_and_restore(self):
        first = self.batch(item("one", 12), item("two"))
        self.assertEqual(len(first["events"]), 2)
        patch = self.root / "patch.json"
        d.save(patch, {"group_gap_minutes": 15, "review_limit": 2})
        version = self.call("update", patch=patch)
        next_c = self.call("show")
        self.assertEqual(
            len(self.batch(item("one", 12), item("two"), c=next_c)["events"]), 1
        )
        self.assertEqual(first["settings"]["group_gap_minutes"], 10)
        for invalid in (
            {"review_limit": False},
            {"group_gap_minutes": -1},
            {"publish": True},
            {"weights": {"hook": 100}},
            {"batch_times": ["24:00"]},
            {"exclude": ["typo"]},
        ):
            d.save(patch, invalid)
            with self.assertRaises(ValueError):
                self.call("update", patch=patch)
            self.assertEqual(self.call("show"), next_c)
        self.call("restore", version=version["previous"])
        self.assertEqual(self.call("show"), self.c)

    def test_window(self):
        self.assertEqual(d.window(self.c, NOW, None), NOW - timedelta(days=7))
        self.assertEqual(
            d.window(self.c, NOW, NOW - timedelta(hours=7)), NOW - timedelta(hours=72)
        )
        sunday = d.instant("2026-12-20T01:00:00+09:00")
        self.assertEqual(d.window(self.c, sunday, NOW), sunday - timedelta(days=7))
        self.state["through"] = (NOW - timedelta(days=8)).isoformat()
        gap = self.batch()
        self.assertTrue(gap["gap_before_window"])
        self.assertFalse(gap["covered"])

    def test_filters(self):
        h = "a" * 64
        rows = [
            item("a", 10, sha256=h),
            item("b", 9, sha256=h),
            item("a", 10, sha256=h),
            item("d", kind="photo"),
            item("old", 60 * 24 * 8),
            item("new", 60 * 24 * 8, added_at=NOW.isoformat()),
            item("future", -1),
        ]
        rows.extend(item(tag, tags=[tag]) for tag in d.TYPES)
        result = self.batch(*rows)
        self.assertEqual(
            result["counts"], {"duplicate": 2, "outside": 2, "excluded": 3, "new": 3}
        )
        self.assertEqual(len(result["events"]), 2)
        self.assertEqual(
            self.batch(*rows, c=dict(self.c, include_photos=False))["counts"]["new"], 2
        )

    def test_checkpoint(self):
        a, b = item("a", 3), item("b")
        batch = self.batch(a, b, complete=False)
        self.state = d.finish(self.state, batch, ["a"])
        self.assertIsNone(self.state["through"])
        pending = self.batch(a, b)
        self.assertEqual(pending["events"][0]["context"], ["a"])
        self.assertEqual(pending["counts"], {"new": 1, "seen": 1})
        self.assertIsNone(d.finish(self.state, pending, [])["through"])
        self.state = d.finish(self.state, pending, ["b"])
        self.assertEqual(self.state["through"], NOW.isoformat())
        self.assertFalse(self.batch(a, b)["events"])
        self.assertEqual(self.batch(item("a", revision="2"))["counts"]["new"], 1)
        with self.assertRaises(ValueError):
            d.finish(self.state, pending, ["unknown"])

    def test_review_gates(self):
        report = self.batch(*(item(str(n), n * 20) for n in range(8)))
        reviews = {
            g["event"]: {
                "privacy_safe": True,
                "audio_checked": True,
                "ratings": dict.fromkeys(d.FACTORS, 9),
            }
            for g in report["events"]
        }
        self.assertEqual(len(d.rank(report, reviews)), 5)
        a, b, *_ = list(reviews)
        reviews[a]["audio_checked"] = False
        reviews[b]["privacy_safe"] = False
        ranked = d.rank(report, reviews)
        self.assertTrue(all(x["priority"] and x["event"] not in (a, b) for x in ranked))
        self.assertFalse(d.rank(report, {a: reviews[a], b: reviews[b]}))

    def test_rerank_without_reopening_inputs(self):
        manifest = self.root / "m.json"
        d.save(manifest, {"assets": [item("v")]})
        batch = self.call("plan", manifest=manifest, at=NOW.isoformat())["batch"]
        report = d.read(self.work / "batches" / (batch + ".json"))
        reviews = self.root / "reviews.json"
        event = report["events"][0]["event"]
        d.save(
            reviews,
            {
                event: {
                    "privacy_safe": True,
                    "audio_checked": True,
                    "ratings": dict.fromkeys(d.FACTORS, 8),
                }
            },
        )
        patch = self.root / "patch.json"
        d.save(
            patch, {"minimum_score": 81, "weights": {"interaction": 25, "surprise": 20}}
        )
        self.call("update", patch=patch)
        self.assertEqual(self.call("rank", batch=batch, reviews=reviews)["selected"], 1)
        self.assertEqual(
            self.call("rerank", batch=batch, reviews=reviews)["selected"], 0
        )
        self.assertEqual(d.read(self.work / "batches" / (batch + ".json")), report)

    def test_media(self):
        import webrtcvad

        self.assertTrue(webrtcvad.Vad)
        video = self.root / "silent.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=black:size=160x240:d=1",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=16000:cl=mono:d=1",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                str(video),
            ],
            check=True,
        )
        from PIL import Image

        Image.new("RGB", (120, 160), "teal").save(self.root / "photo.jpg")
        manifest = self.root / "manifest.json"
        d.save(manifest, {"assets": [item("v"), item("p", kind="photo")]})
        key = self.call("plan", manifest=manifest, at=NOW.isoformat())["batch"]
        paths = self.root / "paths.json"
        d.save(paths, {"v": "silent.mp4", "p": "photo.jpg"})
        result = self.call("preview", paths=paths, batch=key)
        self.assertEqual(result["ready"], 2)
        folder = self.work / "batches" / key
        meta = [d.read(f) for f in folder.glob("*/review.json")]
        clip = next(m for m in meta if m["kind"] == "video")
        self.assertEqual(len(clip["frames"]), 3)
        self.assertEqual(clip["voice_ms"], [])
        self.assertNotIn("vad_unavailable", clip)
        self.assertTrue(clip["audio_review"])
        self.assertEqual(self.call("preview", paths=paths, batch=key), result)
        d.save(paths, {"v": "missing.mp4"})
        self.assertEqual(self.call("preview", paths=paths, batch=key)["failed"], 1)
        ids = self.root / "ids.json"
        d.save(ids, ["v"])
        with self.assertRaises(ValueError):
            self.call("reviewed", ids=ids, batch=key)
        d.save(paths, {"v": "silent.mp4"})
        self.assertEqual(self.call("preview", paths=paths, batch=key)["ready"], 1)
        self.call("reviewed", ids=ids, batch=key)
        self.assertIn("sha:" + clip["sha256"], d.read(self.work / "seen.json")["seen"])


if __name__ == "__main__":
    unittest.main()
