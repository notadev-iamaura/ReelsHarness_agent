"""Verify temporal and spatial protection on a generated single-shot title edit."""

import json
import tempfile
from pathlib import Path

import agent
import reel
from start import create


def run():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        source, raw = root / "input.mp4", root / "source.json"
        reel.ff(
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=360x640:rate=30:duration=2",
            "-an",
            "-c:v",
            "libx264",
            source,
        )
        create(raw, [source])
        a = agent.read(raw)
        a["style"].update(profile="family", variant="diary")
        a["clips"][0]["cues"] = [
            dict(id="title", style="title", start=0, end=0.5, text="첫 장면")
        ]
        agent.save(raw, root / "base.json", a, None, [])
        patch = dict(
            base=agent.projectid(a),
            changes=[
                dict(
                    clip="cut01",
                    cue="title",
                    set=dict(start=0.6, end=1.0, text="둘째 장면"),
                )
            ],
        )
        b, changes = agent.plan(a, patch, root)
        agent.save(raw, root / "child.json", b, patch["base"], changes)
        left, right = root / "before.mp4", root / "after.mp4"
        reel.render(a, root, left, 360, False)
        reel.render(b, root, right, 360, False)
        report = agent.audit(a, b, left, right)
        assert report["protectedFrames"] == 33
        assert report["cueScope"]["cut01"]["maskedFrames"] == 27
        assert report["decodedAudioIdentical"]

        def reject(video, message):
            # Even a matching file hash must not excuse unrelated changes.
            actual = agent.read(right.with_suffix(".report.json"))
            actual["sha256"] = reel.sha(video)
            video.with_suffix(".report.json").write_text(json.dumps(actual))
            try:
                agent.audit(a, b, left, video)
            except ValueError as exc:
                assert message in str(exc), exc
            else:
                raise AssertionError("expected rejection: " + message)

        for name, y, at in [("elsewhere", 360, 20), ("late", 100, 43)]:
            video = root / (name + ".mp4")
            reel.ff(
                "-i",
                right,
                "-vf",
                f"drawbox=x=150:y={y}:w=50:h=28:c=white:t=fill:enable='eq(n,{at})'",
                "-c:v",
                "libx264",
                "-crf",
                "12",
                "-c:a",
                "copy",
                video,
            )
            reject(video, "outside cue scope")
        noop = root / "noop.mp4"
        noop.write_bytes(left.read_bytes())
        reject(noop, "no visible change")
        print("PASS single-shot caption timing, masks, out-of-scope edits and no-op")


if __name__ == "__main__":
    run()
