"""Local exports, version links and matched-age comparison on synthetic data."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import agent
import analytics as a
import reel
import start


class AnalyticsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = r = Path(temp.name).resolve()
        reel.ff(
            "-f",
            "lavfi",
            "-i",
            "color=gray:size=180x320:rate=30:duration=1",
            "-c:v",
            "libx264",
            r / "source.mp4",
        )
        start.create(r / "raw.json", [r / "source.mp4"])
        p = agent.read(r / "raw.json")
        agent.save(r / "raw.json", r / "base.json", p, None, [])
        reel.render(p, r, r / "final.mp4", 360, False)
        self.date = "2025-01-01T09:00:00+09:00"
        self.when = "2025-01-02T00:00:00Z"

    def cli(self, *args):
        return subprocess.check_output(
            [sys.executable, "-B", a.__file__, *map(str, args)],
            cwd=self.root,
            text=True,
        )

    def test_cli_csv_and_json(self):
        r = self.root
        self.cli(
            "link",
            "base.json",
            "final.mp4",
            "--platform",
            "instagram",
            "--post-id",
            "007",
            "--published-at",
            self.date,
            "--out",
            "ig.json",
        )
        (r / "metrics.csv").write_text(
            '미디어 ID,조회수,저장 수,공유,도달,평균 시청 시간\n007,"1,000",,10,650,0:02\nother,50,1,1,50,0:01\n',
            encoding="utf-8-sig",
        )
        result = self.cli(
            "import",
            "metrics.csv",
            "--links",
            "ig.json",
            "--observed-at",
            self.when,
            "--out",
            "v1.json",
        )
        self.assertEqual(json.loads(result)["unmatched"], 1)
        (post,) = a.load(r / "v1.json")
        self.assertEqual(post["age_hours"], 24)
        self.assertEqual(post["post_id"], "007")
        self.assertEqual(post["views"], 1000)
        self.assertEqual(post["reach"], 650)
        self.assertEqual(post["avg_watch_seconds"], 2)
        self.assertIsNone(post["saves"])
        self.assertEqual((r / "v1.json").stat().st_mode & 0o077, 0)
        report = json.loads(
            self.cli(
                "analyze", "v1.json", "--platform", "instagram", "--post-id", "007"
            )
        )
        self.assertIsNone(report["observation"]["views_percentile"])
        self.assertEqual(report["observation"]["ratios"]["shares_per_view"], 0.01)
        self.assertIsNone(report["observation"]["ratios"]["saves_per_view"])
        a.save(
            r / "yt.json",
            a.link(
                r / "base.json",
                r / "final.mp4",
                "youtube",
                "007",
                self.date,
                dict(theme="family"),
            ),
        )
        a.save(
            r / "insight.json",
            dict(
                data=[
                    {
                        "Content": "007",
                        "Total plays": 200,
                        "Average view duration": "0:00:09",
                        "observed_at": self.when,
                    }
                ]
            ),
        )
        history, skipped = a.ingest(
            r / "insight.json",
            [r / "yt.json"],
            mapping=dict(views="Total plays"),
            history=r / "v1.json",
        )
        self.assertEqual(skipped, 0)
        self.assertEqual(len(history["rows"]), 2)
        self.assertEqual(history["rows"][1]["avg_watch_seconds"], 9)
        self.assertEqual(len(a.peers(post, history["rows"])), 0)

    def test_validation(self):
        r = self.root
        link = a.link(r / "base.json", r / "final.mp4", "youtube", "q", self.date)
        a.save(r / "linked.json", link)
        records = [r / "linked.json"]
        (r / "yt.csv").write_text("Video ID,Views,Plays,Likes\nq,0,123,0\n")
        with self.assertRaisesRegex(ValueError, "explicit"):
            a.ingest(r / "yt.csv", records, self.when)
        with self.assertRaisesRegex(ValueError, "age"):
            a.ingest(r / "yt.csv", records, "2024-01-01T00:00:00Z", dict(views="Views"))
        history, _ = a.ingest(r / "yt.csv", records, self.when, dict(views="Views"))
        (post,) = history["rows"]
        self.assertEqual(a.build([post, post]), history)
        with self.assertRaisesRegex(ValueError, "conflicting"):
            a.build([post, dict(post, views=20)])
        self.assertIsNone(
            a.analyze([post], "youtube", "q")["observation"]["ratios"]["likes_per_view"]
        )
        (r / "final.mp4").write_bytes(b"changed fixture")
        with self.assertRaisesRegex(ValueError, "must agree"):
            a.link(r / "base.json", r / "final.mp4", "youtube", "q", self.date)

    def test_peer_matching(self):
        def post(i, age=24):
            return dict(
                platform="youtube",
                post_id=str(i),
                age_hours=age,
                views=i * 5,
                features=dict(title_at_start=i % 2 == 0),
            )

        rows = [post(i) for i in range(7)] + [
            post(1, 25),
            post(3, 240),
            post(7, 240),
            dict(post(8), platform="instagram"),
        ]
        result = a.analyze(rows, "youtube", "0")
        self.assertEqual(result["observation"]["peer_count"], 6)
        self.assertEqual(result["observation"]["peer_median_views"], 17.5)
        self.assertEqual(result["observation"]["views_percentile"], 0)
        self.assertEqual(result["experiment"]["factor"], "title_at_start")
        self.assertEqual(result["experiment"]["variants"], [True, False])
        self.assertEqual(len(a.latest(rows)), 9)


if __name__ == "__main__":
    unittest.main()
