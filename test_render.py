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


def planning():
    from PIL import Image
    import storyboard as sb

    assert sb.clock(0.96) == "00:00.96" and sb.clock(59.967) == "00:59.967"
    import copy

    def reject(fn):
        try:
            fn()
        except ValueError:
            return
        raise AssertionError("expected preflight rejection")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=360x640:rate=30:duration=1",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=24000:cl=mono:d=1",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                str(root / "a.mp4"),
            ],
            check=True,
        )
        Image.new("RGB", (321, 243), "#42809A").save(root / "b.jpg")
        p = sb.index(root / "inventory.json", [root / "a.mp4", root / "b.jpg"])
        p["subject"] = "테스트 촬영"
        p["sources"]["S01"]["scene"] = "영상"
        p["sources"]["S02"]["scene"] = "사진"
        reject(lambda: sb.confirm(p, root))
        p["sources"]["S01"]["speech"] = "use"
        reject(lambda: sb.confirm(p, root))
        p["dialogue"]["q"] = dict(source="S01", start=0.1, end=0.5, status="uncertain")
        assert sb.confirm(p, root) == ["q"]
        reject(lambda: sb.checkboards(p, root))
        p["sources"]["S01"].update(speech="skip", reason="체험단 현장음")
        p["dialogue"] = {}
        p["recommend"] = "B"
        beats = [
            dict(
                source=s,
                at=t,
                seconds=1,
                action="장면 확인",
                label="화면",
                copy="정보 자막",
            )
            for s, t in [("S01", 0.1), ("S02", 0), ("S01", 0.7)]
        ]
        for i, k in enumerate("ABC"):
            p["options"].append(
                dict(
                    id=k,
                    title="기획 " + k,
                    angle="시점 " + k,
                    ending="끝",
                    beats=copy.deepcopy(beats[i:] + beats[:i]),
                )
            )
        bad = copy.deepcopy(p)
        bad["options"].pop()
        reject(lambda: sb.checkboards(bad, root))
        bad = copy.deepcopy(p)
        bad["options"][0]["beats"][0]["at"] = 3
        reject(lambda: sb.checkboards(bad, root))
        sb.put(root / "ready.json", p)
        sb.export(root / "ready.json", root / "boards")
        assert (root / "boards/storyboards.pdf").stat().st_size > 1024
        sb.choose(root / "boards/review.json", "B", root / "selected.json")
        r = sb.seed(root / "selected.json", root / "raw.json")
        assert r["choice"] == "B" and len(r["sources"]) == 2
        assert sb.get(root / "raw.json")["clips"][0]["end"] >= 0.96
        print(
            "PASS mixed media, dialogue check, three boards, selection and photo seed"
        )


if __name__ == "__main__":
    planning()


def family_test():
    import reel
    import copy

    def rejects(func, *args):
        try:
            func(*args)
        except ValueError:
            return
        raise AssertionError("expected failure")

    c = dict(
        start=0,
        end=5,
        camera=[[180, 320, 360]] * 2,
        reaction=dict(target=[142, 265, 260], times=[0, 2, 3, 5]),
    )
    p = dict(style={"profile": "family"}, clips=[c])
    reel.check_motion(p)
    positions = [reel.camera_at(c, i) for i in range(150)]
    assert positions[0] == positions[-1] == (180, 320, 360)
    assert positions[60] == positions[90] == (142, 265, 260)
    assert all(positions[i][2] >= positions[i + 1][2] for i in range(60))
    assert all(positions[i][2] <= positions[i + 1][2] for i in range(90, 149))
    rejects(reel.check_motion, dict(style=p["style"], clips=[c, c]))
    fast = copy.deepcopy(p)
    fast["clips"][0]["reaction"]["times"][1] = 0.35
    rejects(reel.check_motion, fast)
    for bad in ["아ㅁ", "켜�"]:
        rejects(reel.caption_check, dict(id="sample", text=bad))
    for good in ["와ㅋㅋㅋ", "어... (다시) 시작", "이런ㅠㅠ"]:
        reel.caption_check(dict(id="q", text=good))
    sty = json.loads(Path(__file__).with_name("preset.json").read_text())["style"]
    sty["profile"] = "family"
    for role in ["title", "lyric", "line", "note"]:
        reel.overlay(dict(id="caption", text="다시 시작해 볼까?", style=role), sty, 360)
    print("PASS soft title and serif, Hangul checks, single slow return zoom")


if __name__ == "__main__":
    family_test()
