"""Integration smoke test. All footage is generated locally in a temporary directory."""

from pathlib import Path
import json, sys, tempfile, subprocess
from start import create
from verify import compare


def run():
    with tempfile.TemporaryDirectory() as temp:
        d = Path(temp)
        for stem, size in [("p", "360x640"), ("w", "640x360")]:
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=" + size + ":rate=30:duration=1",
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=r=24000:cl=mono:d=1",
                    "-c:v",
                    "libx264",
                    "-c:a",
                    "aac",
                    str(d / (stem + ".mp4")),
                ],
                check=True,
            )
        src = d / "source.json"
        create(src, [d / "p.mp4", d / "w.mp4"])
        p = json.loads(src.read_text())
        p["clips"][0]["cues"] = [
            dict(
                id="test",
                style="line",
                speaker="A",
                text="처음",
                start=0,
                end=0.8,
                locked=True,
            )
        ]
        p["clips"][1]["blur"] = [[50, 50, 60, 70]]
        src.write_text(json.dumps(p))

        def cli(*args, deny=False):
            r = subprocess.run(
                [sys.executable, str(Path(__file__).with_name("reel.py")), *args],
                cwd=d,
                capture_output=True,
                text=True,
            )
            if deny:
                if r.returncode == 0 or "dialogue is locked" not in r.stderr:
                    raise ValueError("lock check failed")
            elif r.returncode:
                raise RuntimeError(r.stderr)

        cli(src, "--width", "360", "-o", "before.mp4")
        cli(src, "--edit", "test", "수정", "-o", "new.json", deny=True)
        cli(src, "--edit", "test", "수정", "--confirmed", "-o", "new.json")
        cli("new.json", "--width", "360", "-o", "after.mp4")
        compare(d / "before.mp4", d / "after.mp4", "cut01")
        if "수정" not in (d / "after.srt").read_text():
            raise ValueError("SRT mismatch")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Use normal Python without -O")
    run()


def regression():
    import agent, pack, contextlib, io

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        video = d / "input.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=360x640:rate=30:duration=1",
                "-an",
                "-c:v",
                "libx264",
                str(video),
            ],
            check=True,
        )
        src = d / "raw.json"
        create(src, [video])
        p = json.loads(src.read_text())
        p["clips"][0]["cues"] = [
            dict(
                id="line",
                style="line",
                speaker="A",
                text="기본",
                start=0,
                end=0.9,
                locked=True,
            )
        ]
        base = d / "base.json"
        agent.save(src, base, p, None, [])
        parent = agent.load(base)
        patch = dict(
            base=agent.projectid(parent),
            changes=[dict(clip="cut01", cue="line", set={"color": "#ffeebb"})],
        )
        child, diff = agent.plan(parent, patch, d)
        agent.save(base, d / "child.json", child, patch["base"], diff)
        for wrong in [
            dict(patch, base="expired"),
            dict(patch, changes=[dict(clip="cut01", cue="line", set={"text": "변경"})]),
        ]:
            try:
                agent.plan(parent, wrong, d)
            except ValueError:
                pass
            else:
                raise ValueError("expected edit rejection")
        with contextlib.redirect_stdout(io.StringIO()):
            for x, n in [(parent, "a"), (child, "b")]:
                agent.reel.render(x, d, d / (n + ".mp4"), 360, False)
        assert agent.audit(parent, child, d / "a.mp4", d / "b.mp4")["visibleChange"]
        pack.pack(base, d / "a.mp4", d / "private.zip")
        pack.restore(d / "private.zip", d / "restored")
        assert agent.load(d / "restored/project.json") == parent


if __name__ == "__main__":
    regression()
