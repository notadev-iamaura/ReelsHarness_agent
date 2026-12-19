"""Output mode must be part of every shot's identity in both render orders."""
import json
import tempfile
from pathlib import Path

import reel
import start
from verify import media


def test_modes():
    for initial in [True, False]:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            movie = root / "sample.mp4"
            reel.ff("-f", "lavfi", "-i", "color=gray:size=360x640:rate=30:duration=1",
                    "-c:v", "libx264", movie)
            path = root / "sample.json"
            start.create(path, [movie])
            project = json.loads(path.read_text())
            project["style"].update(profile="family", variant="diary")
            project["clips"][0]["cues"].append(
                dict(id="t", text="안녕하세요", style="title", start=0, end=0.7)
            )
            hashes, frames = [], []
            for i, mode in enumerate([initial, not initial, initial]):
                out = root / f"v{i}.mp4"
                reel.render(project, root, out, 360, mode)
                report = json.loads(out.with_suffix(".report.json").read_text())
                shot = report["shots"][0]
                assert shot["reused"] == (i == 2)
                hashes.append(shot["hash"])
                frames.append(media(out, "v"))
            assert hashes[0] == hashes[2] != hashes[1]
            assert frames[0] == frames[2] != frames[1]
    print("PASS captions and clean outputs are isolated in both orders")


if __name__ == "__main__":
    test_modes()
