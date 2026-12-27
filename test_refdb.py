"""Private reference indexing with synthetic and intentionally malformed inputs."""

import json
import os
import sqlite3
import subprocess as sp
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import refdb
import reference


def report(key="a", length=8, n=2, *, motion=0.11):
    shots = [
        {
            "start": i * length / n,
            "end": (i + 1) * length / n,
            "duration": length / n,
            "color": "#EEAAFF",
            "zoom": None,
            "zoom_coverage": 0,
            "motion": motion,
        }
        for i in range(n)
    ]
    return {
        "schema": 1,
        "source_sha256": key * 64,
        "duration": length,
        "sample_fps": 12,
        "mean_shot_seconds": round(length / n, 4),
        "shots": shots,
        "silences": [{"start": 0.25, "end": 0.75}],
        "events": [{"kind": "hook", "start": 0.3, "type": "question"}],
    }


class Index(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.db = Path(work.name) / "private.db"
        refdb.init(self.db)

    def test_duplicate_tags_filters_ranking(self):
        data = report()
        self.assertTrue(refdb.add(self.db, data, "comedy", "pop,caption")["created"])
        self.assertFalse(refdb.add(self.db, data, "experience", "pause")["created"])
        refdb.add(self.db, report("b", 10), "comedy", "reaction")
        refdb.add(self.db, report("c", 18, n=6), "travel", "pop")
        self.assertEqual(len(refdb.search(self.db)), 3)
        (one,) = refdb.search(
            self.db, style="comedy", tags="pop,question", min_seconds=7, max_seconds=9
        )
        self.assertEqual(one["tags"], ["caption", "hook", "pop", "question"])
        self.assertEqual(one["silence_fraction"], 0.0625)
        self.assertEqual(refdb.search(self.db, tags="pause"), [])
        near, far = refdb.search(self.db, target=data)
        self.assertLess(near["distance"], far["distance"])
        self.assertEqual(near["delta"]["duration"], 2)
        self.assertEqual(near["delta"]["mean_shot_seconds"], 1)
        self.assertEqual(near["source_sha256"], "b" * 64)
        other = dict(
            data, source_sha256="d" * 64, sample_fps=8, silences=None, events=[]
        )
        (same,) = refdb.search(self.db, target=other, limit=1)
        self.assertEqual(same["distance"], 0)
        self.assertEqual(set(same["delta"]), {"duration", "mean_shot_seconds"})

    def test_reject_private_text_and_bad_metrics(self):
        data = report()
        for item in (
            dict(data, source="private"),
            dict(data, events=[{"kind": "hook", "text": "private"}]),
            dict(data, shots=[dict(data["shots"][0], end=99)]),
            report(motion=float("inf")),
            dict(data, events=[{"kind": "hook", "type": "private", "start": 0}]),
            dict(data, source_sha256="private"),
        ):
            with self.assertRaises(ValueError):
                refdb.add(self.db, item, "natural")
        for tags in ("name", "hook,unlisted", "pop' OR '1'='1"):
            with self.assertRaises(ValueError):
                refdb.add(self.db, data, "natural", tags)
        self.assertEqual(refdb.search(self.db), [])
        self.assertNotIn(b"private", self.db.read_bytes())

    def test_foreign_database_and_links(self):
        foreign = self.db.with_name("other.sqlite")
        with closing(sqlite3.connect(foreign)) as conn:
            conn.execute("CREATE TABLE other(name TEXT)")
            conn.execute(f"PRAGMA application_id={refdb.APP_ID}")
            conn.execute("PRAGMA user_version=1")
        foreign.chmod(0o600)
        snapshot = foreign.read_bytes()
        with self.assertRaises(FileExistsError):
            refdb.init(foreign)
        with self.assertRaises(ValueError):
            refdb.add(foreign, report(), "travel")
        self.assertEqual(snapshot, foreign.read_bytes())
        alias = self.db.with_name("alias.sqlite")
        alias.symlink_to(self.db)
        with self.assertRaises(ValueError):
            refdb.add(alias, report(), "travel")
        self.assertEqual(refdb.search(self.db), [])
        if hasattr(os, "geteuid"):
            self.assertEqual(self.db.stat().st_mode & 0o077, 0)
            self.db.chmod(0o644)
            with self.assertRaises(ValueError):
                refdb.add(self.db, report(), "travel")

    def test_cli_real_report(self):
        path = self.db.with_name("private-source.mp4")
        sp.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=red:s=128x128:d=0.7:r=12",
                "-vcodec",
                "libx264",
                str(path),
            ],
            check=True,
        )
        data = reference.analyze(path)
        doc = self.db.with_name("reference.json")
        doc.write_text(json.dumps(data))
        cmd = [sys.executable, "-B", str(Path(refdb.__file__))]

        def run(action, *args):
            return json.loads(sp.check_output([*cmd, action, str(self.db), *args]))

        self.assertTrue(
            run("add", str(doc), "--type", "homecam", "--tags", "hook,pop")["created"]
        )
        self.assertEqual(run("recommend", str(doc)), [])
        self.assertEqual(run("search", "--tags", "pop")[0]["type"], "homecam")
        self.assertNotIn(b"private-source", self.db.read_bytes())


if __name__ == "__main__":
    unittest.main()
