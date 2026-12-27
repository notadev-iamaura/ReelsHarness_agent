"""Exercise timed typography, design summaries, revisions and cache isolation."""

from pathlib import Path
from tempfile import TemporaryDirectory

import agent
import quality
import reel
from start import create
from verify import media


def run(root, width=360):
    src, raw = root / "source.mp4", root / "project.json"
    reel.ff(
        "-f",
        "lavfi",
        "-i",
        "color=white:size=360x640:rate=30:duration=1.4",
        "-f",
        "lavfi",
        "-i",
        "anoisesrc=r=24000:d=1.4:a=0.05:seed=8",
        "-c:v",
        "libx264",
        "-c:a",
        "aac",
        src,
    )
    create(raw, [src])
    original = agent.read(raw)
    original["style"].update(profile="family", design="comedy")
    span = dict(text="구름", at=0.55, motion="pop", scale=1.18)
    cue = dict(
        id="answer",
        style="line",
        start=0.1,
        end=1.3,
        text="저거 구름이지?",
        speaker="A",
        locked=True,
        spans=[span],
        emotion="curious",
    )
    original["clips"][0]["cues"] = [cue]
    original["clips"][0]["graphics"] = [
        dict(kind="card", text="바다 산책", x=0.47, y=0.28, start=0.12, end=1.12)
    ]
    agent.save(raw, root / "base.json", original, None, [])

    def output(p, name, clean=False):
        out = root / (name + ".mp4")
        reel.render(p, root, out, width, clean)
        return out, agent.read(out.with_suffix(".report.json"))["shots"][0]

    left, s = output(original, "before")
    stats = s["design"]["answer"]
    assert stats["min_before"] < 1.5 and stats["min_after"] >= 4.5 and stats["adjusted"]
    copy, s2 = output(original, "repeat")
    assert s2["reused"] and s2["design"] == s["design"]
    clean, sc = output(original, "source_only", True)
    assert not sc["reused"] and "design" not in sc
    patch = dict(
        base=agent.projectid(original),
        changes=[
            dict(
                clip="cut01",
                cue="answer",
                set=dict(spans=[dict(span, color="#FF9176")]),
            )
        ],
    )
    child, edits = agent.plan(original, patch, root)
    agent.save(raw, root / "child.json", child, patch["base"], edits)
    right, s3 = output(child, "after")
    assert (
        not s3["reused"]
        and agent.audit(original, child, left, right)["decodedAudioIdentical"]
    )
    a, b = media(left, "v"), media(right, "v")
    assert a == media(copy, "v") and a != b and a != media(clean, "v")
    assert left.with_suffix(".srt").read_text() == right.with_suffix(".srt").read_text()
    assert agent.read(root / "child.json")["clips"][0]["cues"][0]["text"] == cue["text"]
    review = quality.template(root / "base.json", left)
    assert all(k in review["checks"] for k in quality.DESIGN_CHECKS)
    assert not review["visual_review"]
    original["clips"][0]["graphics"][0]["y"] = 0.71
    assert (
        quality.inspect_design(original, agent.read(left.with_suffix(".report.json")))[
            0
        ]["kind"]
        == "caption_overlap"
    )
    print("PASS", width, stats)


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        run(Path(folder))
