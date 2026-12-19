"""Check isolated video layers and integrity-checked, independent audio reuse."""

import copy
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
            reel.ff(
                "-f",
                "lavfi",
                "-i",
                "color=gray:size=360x640:rate=30:duration=1",
                "-c:v",
                "libx264",
                movie,
            )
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


def test_audio():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        movie = root / "media.mp4"
        reel.ff(
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=360x640:rate=30:duration=2",
            "-f",
            "lavfi",
            "-i",
            "anoisesrc=d=2:r=24000:amplitude=0.1:seed=17",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            movie,
        )
        path = root / "sample.json"
        start.create(path, [movie])
        project = json.loads(path.read_text())
        first = project["clips"][0]
        second = copy.deepcopy(first)
        first.update(
            end=1, cues=[dict(id="t", text="장면", style="title", start=0, end=0.7)]
        )
        second.update(id="cut02", start=1)
        project["clips"].append(second)

        def render(name):
            out = root / (name + ".mp4")
            reel.render(project, root, out, 360, False)
            report = json.loads(out.with_suffix(".report.json").read_text())
            return report, media(out, "a")

        base, original = render("base")
        assert not base["audio"]["reused"]
        first["cues"][0]["text"] = "첫 장면"
        edit, edited = render("caption")
        assert [s["reused"] for s in edit["shots"]] == [False, True]
        assert edit["audio"]["reused"] and original == edited
        assert base["audio"]["hash"] == edit["audio"]["hash"]
        print(
            "cold, caption-only audio stage (s)",
            base["audio"]["seconds"],
            edit["audio"]["seconds"],
        )
        first["gain"] = -6
        gain, lowered = render("gain")
        assert all(s["reused"] for s in gain["shots"])
        assert not gain["audio"]["reused"] and lowered != original
        assert gain["audio"]["hash"] != base["audio"]["hash"]

        cache = root / ".cache"
        mixed = cache / (gain["audio"]["hash"] + ".m4a")
        mixed.write_bytes(b"corrupt")
        next(cache.glob("*.f32")).write_bytes(b"corrupt")
        repaired, recovered = render("repaired")
        assert not repaired["audio"]["reused"] and recovered == lowered
        assert repaired["audio"]["sha256"] == gain["audio"]["sha256"]
        project["voice_filter"] = True
        filtered, _ = render("filtered")
        assert all(s["reused"] for s in filtered["shots"])
        assert not filtered["audio"]["reused"]
        second["end"] = 1.8
        trimmed, _ = render("trimmed")
        assert [s["reused"] for s in trimmed["shots"]] == [True, False]
        assert not trimmed["audio"]["reused"]
    print("PASS caption, gain, filter, duration and corrupt audio cache")


if __name__ == "__main__":
    test_modes()
    test_audio()
