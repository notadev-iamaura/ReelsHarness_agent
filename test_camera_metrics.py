"""Travel camera, non-invasive defaults and exact-version observation tests."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import copy

import agent
import analytics
import reel
import start
import verify


class Travel(unittest.TestCase):
    def test_camera_analytics(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp).resolve()
            raw = folder / "trip.json"
            src = folder / "sample.mp4"
            reel.ff(
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=360x640:rate=30:d=1",
                "-c:v",
                "libx264",
                src,
            )
            start.create(raw, [src])
            p = agent.read(raw)
            p["style"]["design"] = "travel"
            c = p["clips"][0]
            a, b = c["camera"]
            c["camera_path"] = [[0, *a], [0.4, 185, 330, 300], [0.9, *b]]
            c["graphics"] = [
                dict(kind="pin3d", x=0.46, y=0.42, size=0.4, start=0.2, end=0.85)
            ]
            c["cues"] = [
                dict(
                    id="note1",
                    style="note",
                    start=0,
                    end=0.9,
                    text="둘째 날",
                    spans=[dict(text="날", at=0.4)],
                )
            ]
            self.assertEqual(reel.camera_at(c, 12), (185, 330, 300))
            self.assertTrue(300 < reel.camera_at(c, 6)[2] < 360)
            for event in ("limit", "family", "conflict"):
                bad = copy.deepcopy(p)
                if event == "family":
                    bad["style"]["profile"] = "family"
                elif event == "limit":
                    bad["clips"][0]["camera_path"][1][1] = 400
                else:
                    bad["clips"][0]["camera_path"][1][0] = 0
                with self.assertRaises(ValueError):
                    reel.validate(bad, folder)
            base = folder / "base.json"
            video = folder / "output.mp4"
            agent.save(raw, base, p, None, [])
            reel.render(p, folder, video, 360, False)
            static = copy.deepcopy(p)
            del static["clips"][0]["camera_path"]
            still = folder / "static.mp4"
            reel.render(static, folder, still, 360, False)
            self.assertNotEqual(verify.media(still, "v"), verify.media(video, "v"))
            link = analytics.link(
                base, video, "instagram", "01", "2026-01-01T00:00:00Z"
            )
            f = link["features"]
            self.assertTrue(f["spatial_graphics"] and f["timed_words"] and f["motion"])
            self.assertNotIn("둘째", str(f))
            observed = "2026-01-02T00:00:00Z"
            row = dict(link, observed_at=observed)
            curve = dict(
                platform="instagram",
                post_id="01",
                observed_at=observed,
                sha256=link["sha256"],
                points=[[0, 98], [0.3, 91], [0.5, 88], [0.9, 82]],
            )
            measured = analytics.retention_events(row, curve)
            self.assertEqual(
                next(m for m in measured if m["event"] == "reveal")["delta_pp"], -3
            )
            self.assertIsNone(measured[0]["delta_pp"])
            with self.assertRaises(ValueError):
                analytics.retention_events(row, dict(curve, sha256="a" * 64))
            with self.assertRaises(ValueError):
                analytics.retention_events(
                    row, dict(curve, points=[[0.4, 80], [0.2, 100]])
                )


if __name__ == "__main__":
    unittest.main()
